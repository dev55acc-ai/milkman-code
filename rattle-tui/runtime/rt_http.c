/* Non-blocking HTTP/1.1 client for a loopback OpenCode server.
 *
 * Each request owns one connection ("Connection: close"). The event stream uses
 * the same parser and hands its decoded body to the SSE framer. Nothing here
 * waits: rt_poll calls http_ready when a socket can make progress. */
#include "rt.h"
#include <arpa/inet.h>
#include <errno.h>
#include <fcntl.h>
#include <netinet/in.h>
#include <netinet/tcp.h>
#include <poll.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>
#include <sys/socket.h>
#include <unistd.h>

#define MAX_HEAD (64u << 10)
#define MAX_BODY (64u << 20)
#define REQUEST_TIMEOUT_MS 60000
#define SSE_IDLE_MS 45000 /* three missed 15 s heartbeats */

/* ---- response parser ---- */

enum { P_HEAD, P_BODY, P_DONE };
enum { C_SIZE, C_DATA, C_DATA_END, C_TRAILER };

/* Value of a header in the NUL-terminated head, without surrounding space. */
static int header(const char *head, const char *name, char *out, size_t cap) {
    size_t n = strlen(name);
    for (const char *l = strstr(head, "\r\n"); l; l = strstr(l, "\r\n")) {
        l += 2;
        if (strncasecmp(l, name, n) != 0 || l[n] != ':') continue;
        const char *v = l + n + 1;
        v += strspn(v, " \t");
        size_t len = strcspn(v, "\r\n");
        while (len && (v[len - 1] == ' ' || v[len - 1] == '\t')) len--;
        if (len >= cap) len = cap - 1;
        memcpy(out, v, len);
        out[len] = 0;
        return 1;
    }
    return 0;
}

static int parse_head(HttpParser *p) {
    buf_put(&p->head, "", 1);
    const char *h = (const char *)p->head.ptr;
    char v[128];
    if (strncmp(h, "HTTP/1.", 7) != 0 || strlen(h) < 12) return HTTP_BAD;
    p->status = atoi(h + 9);
    if (p->status < 100 || p->status > 599) return HTTP_BAD;
    if (p->status < 200) { /* interim response; the real one follows */
        p->head.len = 0;
        return HTTP_MORE;
    }
    p->phase = P_BODY;
    p->chunked = 0;
    p->remaining = -1;
    if (p->status == 204 || p->status == 304) {
        p->remaining = 0;
    } else if (header(h, "transfer-encoding", v, sizeof v)) {
        if (strcasecmp(v, "chunked") != 0) return HTTP_BAD;
        p->chunked = 1;
        p->chunk_phase = C_SIZE;
    } else if (header(h, "content-length", v, sizeof v)) {
        char *end;
        errno = 0;
        long long n = strtoll(v, &end, 10);
        if (v[0] < '0' || v[0] > '9' || *end || errno) return HTTP_BAD;
        p->remaining = n;
    }
    p->head.len = 0;
    if (p->remaining == 0) p->phase = P_DONE;
    return p->phase == P_DONE ? HTTP_DONE : HTTP_MORE;
}

/* Consume one CRLF line of chunk framing into head. Returns 1 when complete. */
static int chunk_line(HttpParser *p, const uint8_t *d, size_t len, size_t *i) {
    while (*i < len) {
        uint8_t c = d[(*i)++];
        if (c == '\n') {
            if (p->head.len && p->head.ptr[p->head.len - 1] == '\r') p->head.len--;
            buf_put(&p->head, "", 1);
            return 1;
        }
        buf_put(&p->head, &c, 1);
        if (p->head.len > MAX_HEAD) return -1;
    }
    return 0;
}

int http_feed(HttpParser *p, const uint8_t *d, size_t len) {
    size_t i = 0;
    while (p->phase == P_HEAD && i < len) {
        buf_put(&p->head, &d[i++], 1);
        if (p->head.len > MAX_HEAD) return HTTP_BAD;
        if (p->head.len >= 4 && memcmp(p->head.ptr + p->head.len - 4, "\r\n\r\n", 4) == 0) {
            int r = parse_head(p);
            if (r != HTTP_MORE) return r;
        }
    }
    while (p->phase == P_BODY && i < len) {
        if (!p->chunked) {
            size_t n = len - i;
            if (p->remaining >= 0 && (int64_t)n > p->remaining) n = (size_t)p->remaining;
            if (p->on_body(p->ctx, d + i, n) != 0) return HTTP_BAD;
            i += n;
            if (p->remaining >= 0 && (p->remaining -= (int64_t)n) == 0) p->phase = P_DONE;
        } else if (p->chunk_phase == C_DATA) {
            size_t n = len - i;
            if ((int64_t)n > p->remaining) n = (size_t)p->remaining;
            if (p->on_body(p->ctx, d + i, n) != 0) return HTTP_BAD;
            i += n;
            if ((p->remaining -= (int64_t)n) == 0) p->chunk_phase = C_DATA_END;
        } else {
            int r = chunk_line(p, d, len, &i);
            if (r < 0) return HTTP_BAD;
            if (r == 0) break;
            const char *line = (const char *)p->head.ptr;
            p->head.len = 0;
            if (p->chunk_phase == C_DATA_END) {
                if (*line) return HTTP_BAD;
                p->chunk_phase = C_SIZE;
            } else if (p->chunk_phase == C_SIZE) {
                char *end;
                errno = 0;
                if (!strchr("0123456789abcdefABCDEF", *line) || !*line) return HTTP_BAD;
                p->remaining = strtoll(line, &end, 16);
                if (errno || (*end && *end != ';' && *end != ' ')) return HTTP_BAD;
                p->chunk_phase = p->remaining ? C_DATA : C_TRAILER;
            } else if (!*line) {
                p->phase = P_DONE;
            }
        }
    }
    return p->phase == P_DONE ? HTTP_DONE : HTTP_MORE;
}

int http_eof(HttpParser *p) {
    if (p->phase == P_DONE) return HTTP_DONE;
    return p->phase == P_BODY && !p->chunked && p->remaining < 0 ? HTTP_DONE : HTTP_BAD;
}

void http_parser_free(HttpParser *p) { buf_free(&p->head); }

/* ---- connections ---- */

typedef struct {
    int used, id, fd, connecting, is_sse;
    Buf out, body;
    size_t sent;
    HttpParser p;
    Sse sse;
    int64_t deadline;
} Conn;

static Conn conns[RT_MAX_CONNS];
static struct sockaddr_storage target;
static socklen_t target_len;
static char host[128];
static Buf common; /* Host, Authorization and directory headers */
static int next_id = 1;

static void encode_uri(Buf *b, const char *s) {
    for (; *s; s++) {
        unsigned char c = (unsigned char)*s;
        if ((c >= '0' && c <= '9') || (c >= 'A' && c <= 'Z') || (c >= 'a' && c <= 'z') ||
            strchr("-_.!~*'()", c)) {
            buf_put(b, s, 1);
        } else {
            char hex[4];
            snprintf(hex, sizeof hex, "%%%02X", c);
            buf_put(b, hex, 3);
        }
    }
}

/* Accept http://HOST:PORT for loopback hosts only, since the password travels in
 * clear text. A NULL password means the supervisor's. Returns 0 or -errno. */
int32_t rt_http_target(const uint8_t *url, size_t ulen, const uint8_t *pw, size_t plen) {
    char u[128];
    if (ulen >= sizeof u || ulen < 8) return -EINVAL;
    memcpy(u, url, ulen);
    u[ulen] = 0;
    if (strncmp(u, "http://", 7) != 0) return -EPROTONOSUPPORT;
    char *h = u + 7, *colon = strrchr(h, ':');
    h[strcspn(h, "/")] = 0;
    if (!colon || colon <= h) return -EINVAL;
    char *end;
    long port = strtol(colon + 1, &end, 10);
    if (end == colon + 1 || *end || port < 1 || port > 65535) return -EINVAL;
    snprintf(host, sizeof host, "%s", h);
    *colon = 0;

    memset(&target, 0, sizeof target);
    if (strcmp(h, "[::1]") == 0) {
        struct sockaddr_in6 *a = (struct sockaddr_in6 *)&target;
        a->sin6_family = AF_INET6;
        a->sin6_port = htons((uint16_t)port);
        a->sin6_addr = in6addr_loopback;
        target_len = sizeof *a;
    } else {
        struct sockaddr_in *a = (struct sockaddr_in *)&target;
        a->sin_family = AF_INET;
        a->sin_port = htons((uint16_t)port);
        if (inet_pton(AF_INET, strcmp(h, "localhost") == 0 ? "127.0.0.1" : h, &a->sin_addr) != 1 ||
            ntohl(a->sin_addr.s_addr) >> 24 != 127)
            return -EACCES;
        target_len = sizeof *a;
    }

    Buf cred = {0};
    const char *own = rt_server_password();
    buf_str(&cred, "opencode:");
    if (pw) buf_put(&cred, pw, plen);
    else buf_str(&cred, own);
    common.len = 0;
    buf_str(&common, "\r\nHost: ");
    buf_str(&common, host);
    buf_str(&common, "\r\nAuthorization: Basic ");
    rt_base64(&common, cred.ptr, cred.len);
    buf_free(&cred);
    char *cwd = getcwd(NULL, 0);
    if (cwd) {
        buf_str(&common, "\r\nx-opencode-directory: ");
        encode_uri(&common, cwd);
        free(cwd);
    }
    buf_str(&common, "\r\nConnection: close\r\n");
    return 0;
}

static void conn_close(Conn *c) {
    close(c->fd);
    buf_free(&c->out);
    buf_free(&c->body);
    http_parser_free(&c->p);
    sse_free(&c->sse);
    memset(c, 0, sizeof *c);
}

/* Report the outcome and release the slot. err is 0 or a negative errno. */
static void finish(Conn *c, int err) {
    int status = err ? err : c->p.status;
    if (c->is_sse) rt_push(EV_SSE_CLOSED, c->id, status, NULL, 0);
    else rt_push(EV_HTTP, c->id, status, err ? NULL : c->body.ptr, err ? 0 : c->body.len);
    conn_close(c);
}

static void on_event(void *ctx, const uint8_t *data, size_t len) {
    rt_push(EV_SSE_DATA, ((Conn *)ctx)->id, 0, data, len);
}

static int on_body(void *ctx, const uint8_t *data, size_t len) {
    Conn *c = ctx;
    if (c->is_sse && c->p.status == 200) return sse_feed(&c->sse, data, len);
    if (c->body.len + len > MAX_BODY) return -1;
    buf_put(&c->body, data, len);
    return 0;
}

/* Returns the request id, or -errno. Results arrive later as events. */
static int32_t start(const char *method, size_t mlen, const char *path, size_t plen,
                     const uint8_t *body, size_t blen, int is_sse) {
    if (!common.len) return -ENOTCONN;
    for (size_t i = 0; i < plen; i++)
        if ((unsigned char)path[i] <= ' ' || path[i] == 0x7f) return -EINVAL;
    Conn *c = NULL;
    for (int i = 0; i < RT_MAX_CONNS && !c; i++)
        if (!conns[i].used) c = &conns[i];
    if (!c) return -EMFILE;
    int fd = socket(target.ss_family, SOCK_STREAM | SOCK_NONBLOCK | SOCK_CLOEXEC, 0);
    if (fd < 0) return -errno;
    int one = 1;
    setsockopt(fd, IPPROTO_TCP, TCP_NODELAY, &one, sizeof one);
    if (connect(fd, (struct sockaddr *)&target, target_len) != 0 && errno != EINPROGRESS) {
        int e = errno;
        close(fd);
        return -e;
    }
    memset(c, 0, sizeof *c);
    c->used = c->connecting = 1;
    c->fd = fd;
    c->is_sse = is_sse;
    c->id = next_id;
    next_id = next_id == INT32_MAX ? 1 : next_id + 1;
    c->p.on_body = on_body;
    c->p.ctx = c;
    c->sse.emit = on_event;
    c->sse.ctx = c;
    c->deadline = rt_now_ms() + (is_sse ? SSE_IDLE_MS : REQUEST_TIMEOUT_MS);

    buf_put(&c->out, method, mlen);
    buf_str(&c->out, " ");
    buf_put(&c->out, path, plen);
    buf_str(&c->out, " HTTP/1.1");
    buf_put(&c->out, common.ptr, common.len);
    buf_str(&c->out, is_sse ? "Accept: text/event-stream\r\n" : "Accept: application/json\r\n");
    if (blen || (mlen == 4 && memcmp(method, "POST", 4) == 0)) {
        char h[96];
        snprintf(h, sizeof h, "Content-Type: application/json\r\nContent-Length: %zu\r\n", blen);
        buf_str(&c->out, h);
    }
    buf_str(&c->out, "\r\n");
    buf_put(&c->out, body, blen);
    return c->id;
}

int32_t rt_http_request(const uint8_t *method, size_t mlen, const uint8_t *path, size_t plen,
                        const uint8_t *body, size_t blen) {
    return start((const char *)method, mlen, (const char *)path, plen, body, blen, 0);
}

int32_t rt_sse_open(const uint8_t *path, size_t plen) {
    return start("GET", 3, (const char *)path, plen, NULL, 0, 1);
}

void rt_http_close_all(void) {
    for (int i = 0; i < RT_MAX_CONNS; i++)
        if (conns[i].used) conn_close(&conns[i]);
}

int http_pollfds(struct pollfd *fds, int *slots, int max) {
    int n = 0;
    for (int i = 0; i < RT_MAX_CONNS && n < max; i++) {
        Conn *c = &conns[i];
        if (!c->used) continue;
        fds[n].fd = c->fd;
        fds[n].events = c->connecting || c->sent < c->out.len ? POLLOUT | POLLIN : POLLIN;
        slots[n++] = i;
    }
    return n;
}

void http_ready(int slot, int revents) {
    Conn *c = &conns[slot];
    if (!c->used) return;
    if (c->connecting) {
        int err = 0;
        socklen_t len = sizeof err;
        if (!(revents & (POLLOUT | POLLERR | POLLHUP))) return;
        getsockopt(c->fd, SOL_SOCKET, SO_ERROR, &err, &len);
        if (err) {
            finish(c, -err);
            return;
        }
        c->connecting = 0;
    }
    while (c->sent < c->out.len) {
        ssize_t n = send(c->fd, c->out.ptr + c->sent, c->out.len - c->sent, MSG_NOSIGNAL);
        if (n > 0) c->sent += (size_t)n;
        else if (n < 0 && errno == EINTR) continue;
        else if (n < 0 && errno == EAGAIN) break;
        else break; /* the server may have answered early; let recv decide */
    }
    /* Bounded work for each wakeup, so a fast stream can't starve the keyboard. */
    static uint8_t chunk[32768];
    for (int round = 0; round < 4; round++) {
        ssize_t n = recv(c->fd, chunk, sizeof chunk, 0);
        if (n < 0) {
            if (errno == EINTR) continue;
            if (errno != EAGAIN) finish(c, -errno);
            return;
        }
        if (n == 0) {
            finish(c, http_eof(&c->p) == HTTP_DONE ? 0 : -ECONNRESET);
            return;
        }
        int r = http_feed(&c->p, chunk, (size_t)n);
        if (c->is_sse) c->deadline = rt_now_ms() + SSE_IDLE_MS;
        if (r != HTTP_MORE) {
            finish(c, r == HTTP_DONE ? 0 : -EPROTO);
            return;
        }
    }
}

int64_t http_next_deadline(void) {
    int64_t at = INT64_MAX;
    for (int i = 0; i < RT_MAX_CONNS; i++)
        if (conns[i].used && conns[i].deadline < at) at = conns[i].deadline;
    return at;
}

void http_check_deadlines(int64_t now) {
    for (int i = 0; i < RT_MAX_CONNS; i++)
        if (conns[i].used && now >= conns[i].deadline) finish(&conns[i], -ETIMEDOUT);
}
