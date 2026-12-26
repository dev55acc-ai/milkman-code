/* One HTTPS request to the MilkMan account API, made by a curl process whose output is a
 * pipe in the poll loop, so nothing ever waits for it.
 *
 * The key goes to curl on stdin as part of its configuration, never in argv, where other
 * users could read it. It is only sent over HTTPS, or to this machine. */
#include "rt.h"
#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/wait.h>
#include <unistd.h>

#define DEFAULT_BASE "https://milkmaninc.com/api/v1"
#define LARGEST 65536

static pid_t child = 0;
static int out_fd = -1;
static Buf body;

static int plain(const char *s) {
    for (; *s; s++)
        if ((unsigned char)*s <= 32 || *s == 127 || *s == '"' || *s == '\\') return 0;
    return 1;
}

static int starts(const char *s, const char *with) { return strncmp(s, with, strlen(with)) == 0; }

/* Ask for the balance of MILKMAN_API_KEY. Returns 1 when it started, 0 without a key,
 * and -errno otherwise. The answer arrives as EV_ACCOUNT. */
int32_t rt_account_fetch(void) {
    const char *key = getenv("MILKMAN_API_KEY"), *base = getenv("MILKMAN_BASE_URL");
    if (!key || !*key) return 0;
    if (out_fd >= 0) return -EBUSY;
    fetch_stop(); /* the last curl has closed its output, and may still be exiting */
    if (!base || !*base) base = DEFAULT_BASE;
    int safe = starts(base, "https://") || starts(base, "http://127.0.0.1:") || starts(base, "http://localhost:");
    int len = (int)strlen(base);
    while (len && base[len - 1] == '/') len--;
    char conf[4096]; /* fits in a pipe, so writing it can't block */
    int n = snprintf(conf, sizeof conf,
                     "url = \"%.*s/me\"\nheader = \"Authorization: Bearer %s\"\nsilent\nmax-time = 10\n"
                     "max-filesize = %d\nwrite-out = \"\\n%%{http_code}\"\n",
                     len, base, key, LARGEST);
    if (!safe || !plain(key) || !plain(base) || n >= (int)sizeof conf) return -EINVAL;

    int in[2] = {-1, -1}, out[2] = {-1, -1};
    pid_t pid = -1;
    if (pipe2(in, O_CLOEXEC) == 0 && pipe2(out, O_CLOEXEC) == 0) pid = fork();
    if (pid == 0) {
        setsid();
        signal(SIGPIPE, SIG_DFL);
        int null = open("/dev/null", O_WRONLY);
        if (dup2(in[0], 0) < 0 || dup2(out[1], 1) < 0 || dup2(null, 2) < 0) _exit(127);
        execlp("curl", "curl", "-q", "-K", "-", (char *)NULL);
        _exit(127);
    }
    int err = errno;
    if (pid > 0 && write(in[1], conf, (size_t)n) != n) kill(pid, SIGKILL);
    memset(conf, 0, sizeof conf);
    for (int i = 0; i < 2; i++)
        if (in[i] >= 0) close(in[i]);
    if (out[1] >= 0) close(out[1]);
    if (pid < 0) {
        if (out[0] >= 0) close(out[0]);
        return -err;
    }
    child = pid;
    out_fd = out[0];
    fcntl(out_fd, F_SETFL, O_NONBLOCK);
    body.len = 0;
    return 1;
}

int fetch_pollfd(struct pollfd *fd) {
    if (out_fd < 0) return 0;
    *fd = (struct pollfd){out_fd, POLLIN, 0};
    return 1;
}

/* curl prints the reply, a newline and the status, which is 000 when there was none. */
void fetch_ready(void) {
    uint8_t b[4096];
    ssize_t n;
    while ((n = read(out_fd, b, sizeof b)) > 0)
        if (body.len <= LARGEST) buf_put(&body, b, (size_t)n);
    if (n < 0 && (errno == EAGAIN || errno == EINTR)) return;
    close(out_fd);
    out_fd = -1;
    int status = 0;
    if (body.len >= 4 && body.ptr[body.len - 4] == '\n') {
        for (size_t i = body.len - 3; i < body.len; i++) status = status * 10 + (body.ptr[i] - '0');
        body.len -= 4;
    }
    rt_push(EV_ACCOUNT, 0, status, body.ptr, body.len);
    body.len = 0;
}

/* Collect the process once it is gone. SIGCHLD wakes the loop for this. */
void fetch_reap(void) {
    if (child && waitpid(child, NULL, WNOHANG) != 0) child = 0;
}

void fetch_stop(void) {
    if (child) {
        kill(child, SIGKILL);
        waitpid(child, NULL, 0);
        child = 0;
    }
    if (out_fd >= 0) close(out_fd);
    out_fd = -1;
}
