/* The single poll() loop, the event queue, and the byte buffer they share.
 *
 * rt_poll waits on the keyboard, the signal pipe, the server's pipes and every
 * socket at once. It turns readiness into events, which the frontend drains with
 * rt_event_next and rt_event_take. The frontend passes the timeout: 33 ms while
 * something animates, longer when idle. */
#include "rt.h"
#include <errno.h>
#include <poll.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

/* ---- buffer ---- */

void buf_put(Buf *b, const void *data, size_t len) {
    if (!len) return;
    if (b->len + len > b->cap) {
        size_t cap = b->cap ? b->cap : 256;
        while (cap < b->len + len) cap *= 2;
        uint8_t *p = realloc(b->ptr, cap);
        if (!p) abort();
        b->ptr = p;
        b->cap = cap;
    }
    memcpy(b->ptr + b->len, data, len);
    b->len += len;
}

void buf_str(Buf *b, const char *z) { buf_put(b, z, strlen(z)); }

void buf_free(Buf *b) {
    free(b->ptr);
    memset(b, 0, sizeof *b);
}

/* ---- events ---- */

typedef struct Ev {
    RtEvent head;
    struct Ev *next;
    uint8_t data[];
} Ev;

static Ev *first, *last, *taken;

void rt_push(int kind, int id, int status, const void *data, size_t len) {
    Ev *e = malloc(sizeof *e + len);
    if (!e) abort();
    e->head = (RtEvent){kind, id, status, 0, len};
    e->next = NULL;
    if (len) memcpy(e->data, data, len);
    if (last) last->next = e;
    else first = e;
    last = e;
}

/* Pop one event's header. Its payload stays readable until the next call. */
int32_t rt_event_next(RtEvent *out) {
    free(taken);
    taken = first;
    if (!first) return 0;
    first = first->next;
    if (!first) last = NULL;
    *out = taken->head;
    return 1;
}

size_t rt_event_take(uint8_t *out, size_t cap) {
    if (!taken) return 0;
    size_t n = taken->head.len < cap ? taken->head.len : cap;
    if (n) memcpy(out, taken->data, n);
    return n;
}

/* ---- loop ---- */

int64_t rt_now_ms(void) {
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return (int64_t)t.tv_sec * 1000 + t.tv_nsec / 1000000;
}

int64_t rt_clock_ms(void) {
    struct timespec t;
    clock_gettime(CLOCK_REALTIME, &t);
    return (int64_t)t.tv_sec * 1000 + t.tv_nsec / 1000000;
}

static void read_input(void) {
    static uint8_t b[65536];
    ssize_t n = read(STDIN_FILENO, b, sizeof b);
    if (n > 0) rt_push(EV_INPUT, 0, 0, b, (size_t)n);
    else if (n == 0 || (errno != EINTR && errno != EAGAIN)) rt_push(EV_INPUT_EOF, 0, 0, NULL, 0);
}

static void read_wake(void) {
    char b[64];
    ssize_t n;
    int resized = 0;
    while ((n = read(rt_wake_fd(), b, sizeof b)) > 0)
        for (ssize_t i = 0; i < n; i++) resized |= b[i] == 'W';
    if (resized) {
        int cols, rows;
        rt_term_size(&cols, &rows);
        rt_push(EV_RESIZE, cols, rows, NULL, 0);
    }
}

/* Wait up to timeout_ms (negative: no limit) and queue whatever happened.
 * Returns 1 when events are waiting. */
int32_t rt_poll(int32_t timeout_ms) {
    struct pollfd fds[5 + RT_MAX_CONNS];
    int slots[RT_MAX_CONNS];
    fds[0] = (struct pollfd){STDIN_FILENO, POLLIN, 0};
    fds[1] = (struct pollfd){rt_wake_fd(), POLLIN, 0};
    int n = 2 + server_pollfds(fds + 2, 2);
    int curl = n;
    n += fetch_pollfd(fds + n);
    int web = n;
    n += http_pollfds(fds + n, slots, RT_MAX_CONNS);

    int64_t now = rt_now_ms(), wait = timeout_ms;
    int64_t due = http_next_deadline(), server_due = server_next_deadline();
    if (server_due < due) due = server_due;
    if (due != INT64_MAX) {
        int64_t left = due > now ? due - now : 0;
        if (wait < 0 || left < wait) wait = left;
    }
    if (first) wait = 0;
    int got = poll(fds, (nfds_t)n, (int)wait);
    if (got > 0) {
        if (fds[0].revents) read_input();
        if (fds[1].revents) read_wake();
        for (int i = 2; i < curl; i++)
            if (fds[i].revents) server_ready(fds[i].fd);
        if (curl < web && fds[curl].revents) fetch_ready();
        for (int i = web; i < n; i++)
            if (fds[i].revents) http_ready(slots[i - web], fds[i].revents);
    }
    now = rt_now_ms();
    http_check_deadlines(now);
    server_check(now);
    fetch_reap();
    return first != NULL;
}
