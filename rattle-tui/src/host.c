/* POSIX helper for the Rattle TUI. Rattle's std cannot start a process, so this
 * file does fork + execve of curl and waits for the child. It also owns termios
 * and signal restore, because the Rattle ioctl_tcgets wrapper is TCGETS-only. */

#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <termios.h>
#include <unistd.h>

static struct termios saved_term;
static int term_saved = 0;
static volatile sig_atomic_t tui_active = 0;

static void write_restore_seq(void) {
    const char seq[] = "\033[0m\033[?25h\033[?1049l";
    (void)write(STDOUT_FILENO, seq, sizeof seq - 1);
}

static void restore_tty(void) {
    if (term_saved) {
        tcsetattr(STDIN_FILENO, TCSANOW, &saved_term);
        term_saved = 0;
    }
    if (tui_active) {
        write_restore_seq();
        tui_active = 0;
    }
}

static void on_fatal_signal(int sig) {
    restore_tty();
    _exit(128 + sig);
}

int milkman_tty_enter(void) {
    if (!isatty(STDIN_FILENO) || !isatty(STDOUT_FILENO)) return 0;
    if (tcgetattr(STDIN_FILENO, &saved_term) != 0) return 0;
    struct termios raw = saved_term;
    raw.c_lflag &= (tcflag_t)~(ICANON | ECHO | ISIG);
    raw.c_cc[VMIN] = 0;
    raw.c_cc[VTIME] = 0;
    if (tcsetattr(STDIN_FILENO, TCSANOW, &raw) != 0) return 0;
    term_saved = 1;
    tui_active = 1;
    signal(SIGINT, on_fatal_signal);
    signal(SIGTERM, on_fatal_signal);
    signal(SIGHUP, on_fatal_signal);
    return 1;
}

void milkman_tty_leave(void) {
    restore_tty();
    signal(SIGINT, SIG_DFL);
    signal(SIGTERM, SIG_DFL);
    signal(SIGHUP, SIG_DFL);
}

int milkman_tty_cols(void) {
    struct winsize ws;
    if (ioctl(STDOUT_FILENO, TIOCGWINSZ, &ws) == 0 && ws.ws_col > 0) {
        return (int)ws.ws_col;
    }
    return 80;
}

static int write_all(int fd, const unsigned char *buf, unsigned long len) {
    unsigned long off = 0;
    while (off < len) {
        ssize_t n = write(fd, buf + off, len - off);
        if (n < 0) {
            if (errno == EINTR) continue;
            return -1;
        }
        if (n == 0) return -1;
        off += (unsigned long)n;
    }
    return 0;
}

static int find_curl(char *path, size_t cap) {
    const char *candidates[] = {"/usr/bin/curl", "/bin/curl", NULL};
    for (int i = 0; candidates[i]; i++) {
        if (access(candidates[i], X_OK) == 0) {
            if (strlen(candidates[i]) + 1 > cap) return -1;
            memcpy(path, candidates[i], strlen(candidates[i]) + 1);
            return 0;
        }
    }
    return -1;
}

/* GET when body_len == 0, otherwise POST JSON.
 * Returns bytes written to out, or a negative errno-style code. */
long milkman_http(
    const unsigned char *url, unsigned long url_len,
    const unsigned char *bearer, unsigned long bearer_len,
    const unsigned char *body, unsigned long body_len,
    unsigned char *out, unsigned long cap
) {
    if (!url || url_len == 0 || !out || cap == 0) return -EINVAL;

    char curl_path[64];
    if (find_curl(curl_path, sizeof curl_path) != 0) return -ENOENT;

    char url_z[512];
    char auth_z[768];
    if (url_len >= sizeof url_z) return -ENAMETOOLONG;
    memcpy(url_z, url, url_len);
    url_z[url_len] = 0;

    int have_auth = bearer && bearer_len > 0;
    if (have_auth) {
        if (bearer_len + 32 >= sizeof auth_z) return -ENAMETOOLONG;
        memcpy(auth_z, "Authorization: Bearer ", 22);
        memcpy(auth_z + 22, bearer, bearer_len);
        auth_z[22 + bearer_len] = 0;
    }

    int outpipe[2];
    int inpipe[2] = {-1, -1};
    if (pipe(outpipe) != 0) return -errno;
    if (body_len > 0 && pipe(inpipe) != 0) {
        close(outpipe[0]);
        close(outpipe[1]);
        return -errno;
    }

    pid_t pid = fork();
    if (pid < 0) {
        close(outpipe[0]);
        close(outpipe[1]);
        if (inpipe[0] >= 0) {
            close(inpipe[0]);
            close(inpipe[1]);
        }
        return -errno;
    }

    if (pid == 0) {
        /* Child: only async-signal-safe work, then execve. */
        close(outpipe[0]);
        if (dup2(outpipe[1], STDOUT_FILENO) < 0) _exit(127);
        if (dup2(outpipe[1], STDERR_FILENO) < 0) _exit(127);
        close(outpipe[1]);

        if (body_len > 0) {
            close(inpipe[1]);
            if (dup2(inpipe[0], STDIN_FILENO) < 0) _exit(127);
            close(inpipe[0]);
        } else {
            int nullfd = open("/dev/null", O_RDONLY);
            if (nullfd >= 0) {
                dup2(nullfd, STDIN_FILENO);
                close(nullfd);
            }
        }

        char *argv[16];
        int argc = 0;
        argv[argc++] = curl_path;
        argv[argc++] = "-sS";
        argv[argc++] = "--max-time";
        argv[argc++] = "60";
        argv[argc++] = "-H";
        argv[argc++] = "Accept: application/json";
        if (have_auth) {
            argv[argc++] = "-H";
            argv[argc++] = auth_z;
        }
        if (body_len > 0) {
            argv[argc++] = "-H";
            argv[argc++] = "Content-Type: application/json";
            argv[argc++] = "-d";
            argv[argc++] = "@-";
        }
        argv[argc++] = url_z;
        argv[argc] = NULL;

        char *envp[] = {
            "PATH=/usr/bin:/bin",
            "HOME=/tmp",
            NULL,
        };
        execve(curl_path, argv, envp);
        _exit(127);
    }

    close(outpipe[1]);
    if (body_len > 0) {
        close(inpipe[0]);
        if (write_all(inpipe[1], body, body_len) != 0) {
            close(inpipe[1]);
            close(outpipe[0]);
            waitpid(pid, NULL, 0);
            return -EIO;
        }
        close(inpipe[1]);
    }

    unsigned long got = 0;
    while (got < cap) {
        ssize_t n = read(outpipe[0], out + got, cap - got);
        if (n < 0) {
            if (errno == EINTR) continue;
            close(outpipe[0]);
            waitpid(pid, NULL, 0);
            return -errno;
        }
        if (n == 0) break;
        got += (unsigned long)n;
    }
    close(outpipe[0]);

    int status = 0;
    waitpid(pid, &status, 0);
    if (got == 0 && (!WIFEXITED(status) || WEXITSTATUS(status) != 0)) {
        return -EIO;
    }
    return (long)got;
}
