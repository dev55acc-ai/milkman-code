/* Shared declarations for the MilkMan Rattle TUI runtime.
 *
 * Functions marked "FFI" are called from src/ffi.rt. They only take integers,
 * raw pointers with a length, and a pointer to RtEvent. Rattle String and Vec
 * never cross the boundary. Everything runs on one thread. */
#ifndef MILKMAN_RT_H
#define MILKMAN_RT_H

#define _GNU_SOURCE
#include <stddef.h>
#include <stdint.h>
#include <sys/types.h>

/* ---- growable byte buffer (rt_loop.c) ---- */
typedef struct {
    uint8_t *ptr;
    size_t len, cap;
} Buf;

void buf_put(Buf *b, const void *data, size_t len);
void buf_str(Buf *b, const char *z);
void buf_free(Buf *b);

/* ---- events (rt_loop.c) ---- */
enum {
    EV_NONE = 0,
    EV_INPUT = 1,        /* payload: raw terminal bytes */
    EV_RESIZE = 2,       /* id: cols, status: rows */
    EV_HTTP = 3,         /* id: request, status: HTTP code or -errno, payload: body */
    EV_SSE_DATA = 4,     /* id: stream, payload: one complete SSE data field */
    EV_SSE_CLOSED = 5,   /* id: stream, status: HTTP code or -errno */
    EV_SERVER_READY = 6, /* payload: base URL */
    EV_SERVER_EXIT = 7,  /* payload: why */
    EV_INPUT_EOF = 8,
    EV_ACCOUNT = 9,      /* status: HTTP code or 0, payload: body */
};

typedef struct {
    int32_t kind, id, status, reserved;
    size_t len;
} RtEvent;

void rt_push(int kind, int id, int status, const void *data, size_t len);

int64_t rt_now_ms(void);                               /* FFI */
int64_t rt_clock_ms(void);                             /* FFI */
int32_t rt_poll(int32_t timeout_ms);                   /* FFI */
int32_t rt_event_next(RtEvent *out);                   /* FFI */
size_t rt_event_take(uint8_t *out, size_t cap);        /* FFI */

/* ---- terminal (rt_term.c) ---- */
int32_t rt_term_enter(void);                           /* FFI */
void rt_term_leave(void);                              /* FFI */
int32_t rt_term_is_tty(void);                          /* FFI */
void rt_term_size(int *cols, int *rows);
int rt_wake_fd(void);

/* ---- renderer (rt_render.c) ---- */
int32_t rt_width(uint32_t cp);                         /* FFI */
void rt_screen_resize(int32_t cols, int32_t rows);     /* FFI */
void rt_screen_clear(uint32_t bg);                     /* FFI */
int32_t rt_screen_put(int32_t x, int32_t y, const uint8_t *text, size_t len,
                      uint32_t fg, uint32_t bg, int32_t attrs, int32_t max_w); /* FFI */
int64_t rt_screen_present(int32_t cx, int32_t cy);     /* FFI, microseconds */
void rt_galaxy(int32_t x, int32_t y, int32_t scale, int32_t angle, int32_t dim, int32_t radius,
               int32_t top, int32_t bottom, int32_t right);
void rt_home_shade(int32_t x, int32_t y, int32_t w, int32_t h, int32_t strength);
void rt_wordmark(int32_t x, int32_t y, int32_t large, int32_t from_x, int32_t from_y, int32_t flight);
void rt_wordmark_shade(int32_t x, int32_t y, int32_t large, int32_t strength);
void rt_emblem(int32_t x, int32_t y, int32_t n, int32_t trail);
void rt_write_all(int fd, const void *data, size_t len);

/* ---- base64 / JSON ---- */
void rt_base64(Buf *out, const uint8_t *in, size_t len);
int64_t rt_json_parse(const uint8_t *text, size_t len);                        /* FFI */
void rt_json_free(int64_t doc);                                                /* FFI */
int64_t rt_json_str(int64_t doc, const uint8_t *path, size_t plen,
                    uint8_t *out, size_t cap);                                 /* FFI */
int64_t rt_json_key(int64_t doc, const uint8_t *path, size_t plen,
                    uint8_t *out, size_t cap);                                 /* FFI */
int64_t rt_json_raw(int64_t doc, const uint8_t *path, size_t plen,
                    uint8_t *out, size_t cap);                                 /* FFI */
int64_t rt_json_count(int64_t doc, const uint8_t *path, size_t plen);          /* FFI */
int32_t rt_json_num(int64_t doc, const uint8_t *path, size_t plen,
                    int64_t scale, int64_t *out);                              /* FFI */

/* ---- SSE framer (rt_sse.c) ---- */
typedef struct {
    Buf line, data;
    int has_data, last_cr;
    void (*emit)(void *ctx, const uint8_t *data, size_t len);
    void *ctx;
} Sse;

int sse_feed(Sse *s, const uint8_t *data, size_t len);
void sse_free(Sse *s);

/* ---- HTTP response parser and client (rt_http.c) ---- */
typedef struct {
    int phase, chunk_phase, status, chunked;
    int64_t remaining; /* -1: body runs to EOF */
    Buf head;
    int (*on_body)(void *ctx, const uint8_t *data, size_t len);
    void *ctx;
} HttpParser;

enum { HTTP_MORE = 0, HTTP_DONE = 1, HTTP_BAD = -1 };
int http_feed(HttpParser *p, const uint8_t *data, size_t len);
int http_eof(HttpParser *p); /* HTTP_DONE when EOF is a valid end */
void http_parser_free(HttpParser *p);

struct pollfd;
#define RT_MAX_CONNS 16
int32_t rt_http_target(const uint8_t *url, size_t ulen,
                       const uint8_t *pw, size_t plen);                        /* FFI */
int32_t rt_http_request(const uint8_t *method, size_t mlen, const uint8_t *path, size_t plen,
                        const uint8_t *body, size_t blen);                     /* FFI */
int32_t rt_sse_open(const uint8_t *path, size_t plen);                         /* FFI */
void rt_http_close_all(void);
int http_pollfds(struct pollfd *fds, int *slots, int max);
void http_ready(int slot, int revents);
int64_t http_next_deadline(void);
void http_check_deadlines(int64_t now);

/* ---- server supervisor (rt_server.c) ---- */
int32_t rt_server_spawn(void);                         /* FFI */
void rt_server_stop(void);                             /* FFI */
const char *rt_server_password(void);
int server_pollfds(struct pollfd *fds, int max);
void server_ready(int fd);
void server_check(int64_t now);
int64_t server_next_deadline(void);
void server_kill_from_signal(void);

/* ---- files for @ mentions (rt_files.c) ---- */
size_t files_scan(const char *root);
size_t rt_files_scan(void);                            /* FFI */
size_t rt_files_take(uint8_t *out, size_t cap);        /* FFI */

/* ---- account balance (rt_fetch.c) ---- */
int32_t rt_account_fetch(void);                        /* FFI */
int fetch_pollfd(struct pollfd *fd);
void fetch_ready(void);
void fetch_reap(void);
void fetch_stop(void);

#endif
