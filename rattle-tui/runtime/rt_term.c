/* Terminal ownership: raw mode, alternate screen, and restore on every exit path.
 *
 * A Rattle panic aborts with SIGILL and runs no destructors, so the signal
 * handlers here are the only thing that can put the terminal back. They use
 * nothing but write, tcsetattr, kill, sigaction and raise. */
#include "rt.h"
#include <errno.h>
#include <fcntl.h>
#include <signal.h>
#include <string.h>
#include <sys/ioctl.h>
#include <termios.h>
#include <unistd.h>

static struct termios saved;
static volatile sig_atomic_t active = 0;
static int wake[2] = {-1, -1};
static uint8_t alt_stack[32768];

/* The first frame clears the screen. Alternate screen, no autowrap, bracketed paste, and the kitty keyboard flag
 * that makes Shift+Enter distinguishable. Terminals ignore what they lack. */
static const char ENTER_SEQ[] =
    "\x1b[?1049h\x1b[?7l\x1b[?2004h\x1b[>1u\x1b[?25l";
static const char LEAVE_SEQ[] =
    "\x1b[?2026l\x1b[<u\x1b[?2004l\x1b[0m\x1b[?7h\x1b[?25h\x1b[?1049l";

static void restore(void) {
    if (!active) return;
    active = 0;
    ssize_t n = write(STDOUT_FILENO, LEAVE_SEQ, sizeof LEAVE_SEQ - 1);
    (void)n;
    tcsetattr(STDIN_FILENO, TCSANOW, &saved);
}

static void on_wake(int sig) {
    int keep = errno;
    char b = sig == SIGWINCH ? 'W' : 'C';
    ssize_t n = write(wake[1], &b, 1);
    (void)n;
    errno = keep;
}

static void on_quit(int sig) {
    restore();
    server_kill_from_signal();
    _exit(128 + sig);
}

static void on_crash(int sig) {
    static const char msg[] = "milkman-rattle crashed; the terminal was restored\n";
    restore();
    server_kill_from_signal();
    ssize_t n = write(STDERR_FILENO, msg, sizeof msg - 1);
    (void)n;
    /* SA_RESETHAND put the default action back, so this reports the real signal. */
    raise(sig);
}

static void hook(int sig, void (*fn)(int), int flags) {
    struct sigaction sa;
    memset(&sa, 0, sizeof sa);
    sa.sa_handler = fn;
    sa.sa_flags = flags;
    sigfillset(&sa.sa_mask);
    sigaction(sig, &sa, NULL);
}

int32_t rt_term_is_tty(void) { return isatty(STDIN_FILENO) && isatty(STDOUT_FILENO); }

int rt_wake_fd(void) { return wake[0]; }

void rt_term_size(int *cols, int *rows) {
    struct winsize ws;
    *cols = 80;
    *rows = 24;
    if (ioctl(STDOUT_FILENO, TIOCGWINSZ, &ws) == 0 && ws.ws_col > 0 && ws.ws_row > 0) {
        *cols = ws.ws_col;
        *rows = ws.ws_row;
    }
}

int32_t rt_term_enter(void) {
    if (!rt_term_is_tty() || tcgetattr(STDIN_FILENO, &saved) != 0) return 0;
    if (wake[0] < 0 && pipe2(wake, O_NONBLOCK | O_CLOEXEC) != 0) return 0;

    stack_t ss;
    memset(&ss, 0, sizeof ss);
    ss.ss_sp = alt_stack;
    ss.ss_size = sizeof alt_stack;
    sigaltstack(&ss, NULL);

    signal(SIGPIPE, SIG_IGN);
    hook(SIGWINCH, on_wake, SA_RESTART);
    hook(SIGCHLD, on_wake, SA_RESTART | SA_NOCLDSTOP);
    hook(SIGINT, on_quit, 0);
    hook(SIGTERM, on_quit, 0);
    hook(SIGHUP, on_quit, 0);
    hook(SIGQUIT, on_quit, 0);
    hook(SIGILL, on_crash, SA_RESETHAND | SA_ONSTACK);
    hook(SIGABRT, on_crash, SA_RESETHAND | SA_ONSTACK);
    hook(SIGSEGV, on_crash, SA_RESETHAND | SA_ONSTACK);
    hook(SIGBUS, on_crash, SA_RESETHAND | SA_ONSTACK);
    hook(SIGFPE, on_crash, SA_RESETHAND | SA_ONSTACK);

    struct termios raw = saved;
    raw.c_iflag &= (tcflag_t) ~(IXON | ICRNL | INLCR | IGNCR | ISTRIP | BRKINT);
    raw.c_lflag &= (tcflag_t) ~(ICANON | ECHO | ISIG | IEXTEN);
    raw.c_cc[VMIN] = 1;
    raw.c_cc[VTIME] = 0;
    active = 1;
    if (tcsetattr(STDIN_FILENO, TCSANOW, &raw) != 0) {
        active = 0;
        return 0;
    }
    rt_write_all(STDOUT_FILENO, ENTER_SEQ, sizeof ENTER_SEQ - 1);

    int cols, rows;
    rt_term_size(&cols, &rows);
    rt_push(EV_RESIZE, cols, rows, NULL, 0);
    return 1;
}

void rt_term_leave(void) { restore(); }
