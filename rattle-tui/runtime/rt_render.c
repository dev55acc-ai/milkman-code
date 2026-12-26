/* Double-buffered cell renderer.
 *
 * The frontend draws a whole frame into "back" every time. present() compares it
 * with "front", which mirrors the terminal, and writes only the cells that
 * differ. The screen is cleared once after a resize and never in a normal frame.
 *
 * Text from a model or a tool is untrusted. Control characters never reach the
 * terminal: put() replaces them, so an escape sequence shows as plain text. */
#include "rt.h"
#include "rt_width.h"
#include <errno.h>
#include <poll.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

#define MARKS 3 /* combining marks kept for each cell */

typedef struct {
    uint32_t cp;
    uint32_t mark[MARKS];
    uint32_t fg, bg;
    uint8_t width; /* 1, 2, or 0 for the right half of a wide character */
    uint8_t attrs;
    uint16_t pad;
} Cell;

static Cell *front, *back;
static int W, H;
static int stale = 1; /* terminal contents are unknown; clear before drawing */
static int cur_x = -1, cur_y = -1;
static Buf out;

static int in_table(const uint32_t (*t)[2], size_t n, uint32_t cp) {
    size_t lo = 0, hi = n;
    while (lo < hi) {
        size_t mid = (lo + hi) / 2;
        if (cp > t[mid][1]) lo = mid + 1;
        else if (cp < t[mid][0]) hi = mid;
        else return 1;
    }
    return 0;
}

/* Columns for one codepoint. The frontend wraps with this same function, so
 * wrapping and drawing can't disagree. A tab is four columns. */
int32_t rt_width(uint32_t cp) {
    if (cp == '\t') return 4;
    if (cp < 0x300) return cp == 0xad ? 0 : 1;
    if (in_table(ZERO_WIDTH, sizeof ZERO_WIDTH / sizeof *ZERO_WIDTH, cp)) return 0;
    if (cp >= 0x1100 && in_table(WIDE, sizeof WIDE / sizeof *WIDE, cp)) return 2;
    return 1;
}

static int is_control(uint32_t cp) { return cp < 0x20 || (cp >= 0x7f && cp < 0xa0); }

/* Decode one codepoint. Bad bytes become U+FFFD and consume one byte. */
static size_t decode(const uint8_t *s, size_t n, uint32_t *cp) {
    uint8_t b = s[0];
    size_t need = b < 0x80 ? 1 : b >= 0xc2 && b < 0xe0 ? 2 : b >= 0xe0 && b < 0xf0 ? 3
                : b >= 0xf0 && b < 0xf5 ? 4 : 0;
    *cp = 0xfffd;
    if (need == 0 || need > n) return 1;
    if (need == 1) {
        *cp = b;
        return 1;
    }
    uint32_t v = b & (0x7fu >> need);
    for (size_t i = 1; i < need; i++) {
        if ((s[i] & 0xc0) != 0x80) return 1;
        v = v << 6 | (s[i] & 0x3f);
    }
    static const uint32_t floor_of[5] = {0, 0, 0x80, 0x800, 0x10000};
    if (v < floor_of[need] || v > 0x10ffff || (v >= 0xd800 && v < 0xe000)) return 1;
    *cp = v;
    return need;
}

static void encode(Buf *b, uint32_t cp) {
    uint8_t s[4];
    size_t n;
    if (cp < 0x80) {
        s[0] = (uint8_t)cp;
        n = 1;
    } else if (cp < 0x800) {
        s[0] = (uint8_t)(0xc0 | cp >> 6);
        s[1] = (uint8_t)(0x80 | (cp & 0x3f));
        n = 2;
    } else if (cp < 0x10000) {
        s[0] = (uint8_t)(0xe0 | cp >> 12);
        s[1] = (uint8_t)(0x80 | (cp >> 6 & 0x3f));
        s[2] = (uint8_t)(0x80 | (cp & 0x3f));
        n = 3;
    } else {
        s[0] = (uint8_t)(0xf0 | cp >> 18);
        s[1] = (uint8_t)(0x80 | (cp >> 12 & 0x3f));
        s[2] = (uint8_t)(0x80 | (cp >> 6 & 0x3f));
        s[3] = (uint8_t)(0x80 | (cp & 0x3f));
        n = 4;
    }
    buf_put(b, s, n);
}

static Cell blank(uint32_t fg, uint32_t bg, int attrs) {
    Cell c;
    memset(&c, 0, sizeof c);
    c.cp = ' ';
    c.fg = fg;
    c.bg = bg;
    c.width = 1;
    c.attrs = (uint8_t)attrs;
    return c;
}

void rt_screen_resize(int32_t cols, int32_t rows) {
    if (cols < 1) cols = 1;
    if (rows < 1) rows = 1;
    size_t n = (size_t)cols * (size_t)rows;
    free(front);
    free(back);
    front = calloc(n, sizeof *front);
    back = calloc(n, sizeof *back);
    if (!front || !back) abort();
    W = cols;
    H = rows;
    stale = 1;
}

void rt_screen_clear(uint32_t bg) {
    Cell c = blank(0, bg, 0);
    for (int i = 0; i < W * H; i++) back[i] = c;
}

/* Store a cell, blanking the other half of any wide character it cuts. */
static void set_cell(int x, int y, Cell c) {
    Cell *row = back + (size_t)y * (size_t)W;
    if (row[x].width == 0 && x > 0) row[x - 1] = blank(row[x - 1].fg, row[x - 1].bg, 0);
    if (row[x].width == 2 && x + 1 < W) row[x + 1] = blank(row[x].fg, row[x].bg, 0);
    row[x] = c;
}

/* Draw text at x,y in at most max_w columns. Returns the columns used. */
int32_t rt_screen_put(int32_t x, int32_t y, const uint8_t *text, size_t len,
                      uint32_t fg, uint32_t bg, int32_t attrs, int32_t max_w) {
    if (!back || y < 0 || y >= H || x < 0 || x >= W || max_w <= 0) return 0;
    int start = x, end = max_w > W - x ? W : x + max_w, last = -1;
    size_t i = 0;
    while (i < len) {
        uint32_t cp;
        i += decode(text + i, len - i, &cp);
        if (cp == '\t') {
            for (int k = 0; k < 4 && x < end; k++) set_cell(x++, y, blank(fg, bg, attrs));
            last = -1;
            continue;
        }
        if (is_control(cp)) cp = 0xfffd;
        int w = rt_width(cp);
        if (w == 0) {
            /* Keep real combining marks. Drop joiners, variation selectors and
             * bidi controls, whose effect on layout differs by terminal. */
            if (last >= 0 && !in_table(FORMAT, sizeof FORMAT / sizeof *FORMAT, cp)) {
                Cell *c = back + (size_t)y * (size_t)W + last;
                for (int k = 0; k < MARKS; k++) {
                    if (!c->mark[k]) {
                        c->mark[k] = cp;
                        break;
                    }
                }
            }
            continue;
        }
        if (x + w > end) break;
        Cell c = blank(fg, bg, attrs);
        c.cp = cp;
        c.width = (uint8_t)w;
        set_cell(x, y, c);
        if (w == 2) {
            Cell half = blank(fg, bg, attrs);
            half.cp = 0;
            half.width = 0;
            /* Blank whatever wide character the right half lands on first. */
            Cell *row = back + (size_t)y * (size_t)W;
            if (row[x + 1].width == 2 && x + 2 < W)
                row[x + 2] = blank(row[x + 1].fg, row[x + 1].bg, 0);
            row[x + 1] = half;
        }
        last = x;
        x += w;
    }
    return x - start;
}

/* Switch from style p (NULL: unknown) to c, sending only what differs. */
static void put_style(const Cell *p, const Cell *c) {
    char s[96];
    int n = 0;
    if (!p || p->attrs != c->attrs) {
        n = snprintf(s, sizeof s, "[0%s%s%sm", c->attrs & 1 ? ";1" : "",
                     c->attrs & 2 ? ";3" : "", c->attrs & 4 ? ";7" : "");
        p = NULL;
    }
    if (!p || p->fg != c->fg)
        n += snprintf(s + n, sizeof s - (size_t)n, "[38;2;%u;%u;%um",
                      c->fg >> 16 & 255, c->fg >> 8 & 255, c->fg & 255);
    if (!p || p->bg != c->bg)
        n += snprintf(s + n, sizeof s - (size_t)n, "[48;2;%u;%u;%um",
                      c->bg >> 16 & 255, c->bg >> 8 & 255, c->bg & 255);
    buf_put(&out, s, (size_t)n);
}

static void put_goto(int x, int y) {
    char s[32];
    int n = snprintf(s, sizeof s, "\x1b[%d;%dH", y + 1, x + 1);
    buf_put(&out, s, (size_t)n);
}

/* Send the difference. A cursor that is off the screen is hidden. */
void rt_screen_present(int32_t cx, int32_t cy) {
    if (!back) return;
    if (cx < 0 || cy < 0 || cx >= W || cy >= H) cx = cy = -1;
    static const char begin[] = "\x1b[?2026h\x1b[?25l";
    out.len = 0;
    buf_put(&out, begin, sizeof begin - 1);
    size_t empty = out.len;
    if (stale) {
        Cell bg = blank(0, back[0].bg, 0);
        put_style(NULL, &bg);
        buf_str(&out, "\x1b[2J");
        for (int i = 0; i < W * H; i++) front[i] = bg;
        stale = 0;
    }
    const Cell *style = NULL;
    for (int y = 0; y < H; y++) {
        int pen = -1; /* column the terminal cursor is known to be at */
        for (int x = 0; x < W; x++) {
            size_t i = (size_t)y * (size_t)W + (size_t)x;
            Cell *b = back + i;
            if (memcmp(b, front + i, sizeof *b) == 0) continue;
            front[i] = *b;
            if (b->width == 0) continue; /* its left half draws it */
            if (pen != x) put_goto(x, y);
            put_style(style, b);
            style = b;
            encode(&out, b->cp);
            for (int k = 0; k < MARKS && b->mark[k]; k++) encode(&out, b->mark[k]);
            /* Terminals disagree on the width of wide and combined characters,
             * so move explicitly after one instead of trusting the pen. */
            pen = b->width == 1 && b->cp < 0x1100 && !b->mark[0] ? x + 1 : -1;
        }
    }
    if (out.len == empty && cx == cur_x && cy == cur_y) return;
    if (cx >= 0) {
        put_goto(cx, cy);
        buf_str(&out, "\x1b[?25h");
    }
    cur_x = cx;
    cur_y = cy;
    buf_str(&out, "\x1b[?2026l");
    rt_write_all(STDOUT_FILENO, out.ptr, out.len);
}

void rt_write_all(int fd, const void *data, size_t len) {
    const uint8_t *p = data;
    while (len > 0) {
        ssize_t n = write(fd, p, len);
        if (n > 0) {
            p += n;
            len -= (size_t)n;
        } else if (n < 0 && errno == EAGAIN) {
            struct pollfd pf = {fd, POLLOUT, 0};
            poll(&pf, 1, 100);
        } else if (n == 0 || errno != EINTR) {
            return;
        }
    }
}
