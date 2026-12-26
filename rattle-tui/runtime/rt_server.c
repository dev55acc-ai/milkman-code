/* Supervisor for a private "milkman serve --stdio" child.
 *
 * The child holds the read end of a pipe as stdin and exits when it reaches EOF.
 * That pipe is the lease: the kernel closes it however this process dies, even
 * by SIGKILL, so the server can't be orphaned. The password is random and goes
 * in the child's environment, never in argv, where other users could read it. */
#include "rt.h"
#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/random.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <unistd.h>

#define READY_TIMEOUT_MS 30000

extern char **environ;

static volatile pid_t child = 0;
static int lease = -1, out_fd = -1, err_fd = -1;
static int ready = 0;
static int64_t ready_by = INT64_MAX;
static char password[65];
static Buf line, err_tail;

const char *rt_server_password(void) { return password; }

static int runnable(const char *p) {
    struct stat st;
    return stat(p, &st) == 0 && S_ISREG(st.st_mode) && access(p, X_OK) == 0;
}

/* $MILKMAN_BIN, then PATH, then ~/.local/bin/milkman. */
static int find_milkman(char *out, size_t cap) {
    const char *set = getenv("MILKMAN_BIN");
    if (set && *set) return snprintf(out, cap, "%s", set) < (int)cap && runnable(out);
    const char *path = getenv("PATH");
    while (path && *path) {
        size_t n = strcspn(path, ":");
        if (n && snprintf(out, cap, "%.*s/milkman", (int)n, path) < (int)cap && runnable(out)) return 1;
        path += n + (path[n] == ':');
    }
    const char *home = getenv("HOME");
    return home && snprintf(out, cap, "%s/.local/bin/milkman", home) < (int)cap && runnable(out);
}

static void fail(const char *why) { rt_push(EV_SERVER_EXIT, 0, 0, why, strlen(why)); }

static void shut(int *fd) {
    if (*fd >= 0) close(*fd);
    *fd = -1;
}

int32_t rt_server_spawn(void) {
    if (child) return 0;
    char bin[4096];
    if (!find_milkman(bin, sizeof bin)) {
        fail("milkman was not found. Install it, or set MILKMAN_BIN.");
        return 0;
    }
    uint8_t rnd[32];
    if (getrandom(rnd, sizeof rnd, 0) != (ssize_t)sizeof rnd) {
        fail("no randomness for a server password");
        return 0;
    }
    for (size_t i = 0; i < sizeof rnd; i++) snprintf(password + i * 2, 3, "%02x", rnd[i]);

    /* Build everything before fork. The child only makes async-signal-safe calls. */
    size_t n = 0, k = 0;
    while (environ[n]) n++;
    char **env = calloc(n + 2, sizeof *env);
    char var[96];
    if (!env) abort();
    snprintf(var, sizeof var, "OPENCODE_PASSWORD=%s", password);
    for (size_t i = 0; i < n; i++)
        if (strncmp(environ[i], "OPENCODE_PASSWORD=", 18) != 0) env[k++] = environ[i];
    env[k] = var;
    char *argv[] = {bin, "serve", "--stdio", "--port", "0", "--hostname", "127.0.0.1", NULL};

    int in[2] = {-1, -1}, out[2] = {-1, -1}, err[2] = {-1, -1};
    pid_t pid = -1;
    if (pipe2(in, O_CLOEXEC) == 0 && pipe2(out, O_CLOEXEC) == 0 && pipe2(err, O_CLOEXEC) == 0) pid = fork();
    if (pid == 0) {
        setsid(); /* its own group, so terminal signals miss it and we can kill it whole */
        signal(SIGPIPE, SIG_DFL);
        if (dup2(in[0], 0) < 0 || dup2(out[1], 1) < 0 || dup2(err[1], 2) < 0) _exit(127);
        execve(bin, argv, env);
        _exit(127);
    }
    free(env);
    shut(&in[0]);
    shut(&out[1]);
    shut(&err[1]);
    if (pid < 0) {
        shut(&in[1]);
        shut(&out[0]);
        shut(&err[0]);
        fail("could not start milkman serve");
        return 0;
    }
    child = pid;
    lease = in[1];
    out_fd = out[0];
    err_fd = err[0];
    fcntl(out_fd, F_SETFL, O_NONBLOCK);
    fcntl(err_fd, F_SETFL, O_NONBLOCK);
    ready = 0;
    ready_by = rt_now_ms() + READY_TIMEOUT_MS;
    return 1;
}

int server_pollfds(struct pollfd *fds, int max) {
    int n = 0;
    int all[2] = {out_fd, err_fd};
    for (int i = 0; i < 2 && n < max; i++)
        if (all[i] >= 0) fds[n++] = (struct pollfd){all[i], POLLIN, 0};
    return n;
}

static void on_ready_line(void) {
    static const uint8_t key[] = "url";
    uint8_t url[128];
    int64_t doc = rt_json_parse(line.ptr, line.len);
    int64_t n = rt_json_str(doc, key, 3, url, sizeof url);
    rt_json_free(doc);
    if (n <= 0 || n > (int64_t)sizeof url) return; /* a log line; keep waiting */
    ready = 1;
    ready_by = INT64_MAX;
    rt_push(EV_SERVER_READY, 0, 0, url, (size_t)n);
}

/* Always drain both pipes, so the server never blocks on a full one. */
void server_ready(int fd) {
    uint8_t b[4096];
    ssize_t n;
    while ((n = read(fd, b, sizeof b)) > 0 || (n < 0 && errno == EINTR)) {
        if (n < 0) continue;
        if (fd == err_fd) {
            buf_put(&err_tail, b, (size_t)n);
            if (err_tail.len > 400) {
                memmove(err_tail.ptr, err_tail.ptr + err_tail.len - 400, 400);
                err_tail.len = 400;
            }
            continue;
        }
        for (ssize_t i = 0; i < n && !ready; i++) {
            if (b[i] == '\n') {
                on_ready_line();
                line.len = 0;
            } else if (line.len < 65536) {
                buf_put(&line, &b[i], 1);
            }
        }
    }
    if (n == 0) shut(fd == out_fd ? &out_fd : &err_fd);
}

int64_t server_next_deadline(void) { return ready_by; }

void server_check(int64_t now) {
    if (!child) return;
    int st;
    if (waitpid(child, &st, WNOHANG) == child) {
        if (err_fd >= 0) server_ready(err_fd);
        char why[512];
        int code = WIFEXITED(st) ? WEXITSTATUS(st) : 128 + WTERMSIG(st);
        snprintf(why, sizeof why, "milkman serve stopped (exit %d) %.*s", code, (int)err_tail.len,
                 err_tail.len ? (const char *)err_tail.ptr : "");
        kill(-child, SIGTERM); /* anything it left behind */
        child = 0;
        ready_by = INT64_MAX;
        shut(&lease);
        shut(&out_fd);
        shut(&err_fd);
        fail(why);
    } else if (now >= ready_by) {
        rt_server_stop();
        fail("milkman serve did not become ready within 30 seconds");
    }
}

/* Close the lease and wait, then use SIGTERM, then SIGKILL. */
void rt_server_stop(void) {
    fetch_stop();
    pid_t pid = child;
    if (!pid) return;
    shut(&lease);
    for (int step = 0; step < 300; step++) {
        if (out_fd >= 0) server_ready(out_fd);
        if (err_fd >= 0) server_ready(err_fd);
        if (waitpid(pid, NULL, WNOHANG) != 0) break;
        if (step == 200) kill(-pid, SIGTERM);
        if (step == 299) {
            kill(-pid, SIGKILL);
            waitpid(pid, NULL, 0);
        }
        usleep(10000);
    }
    child = 0;
    ready_by = INT64_MAX;
    shut(&out_fd);
    shut(&err_fd);
}

/* Async-signal-safe. The lease closes when the process exits. */
void server_kill_from_signal(void) {
    pid_t pid = child;
    if (pid > 0) kill(-pid, SIGTERM);
}
