/* Double-buffered cell renderer.
 *
 * The frontend draws a whole frame into "back" every time. present() compares it
 * with "front", which mirrors the terminal, and writes only the cells that
 * differ. The screen is cleared once after a resize and never in a normal frame.
 *
 * Text from a model or a tool is untrusted. Control characters never reach the
 * terminal: put() replaces them, so an escape sequence shows as plain text. */
#define _POSIX_C_SOURCE 200809L
#include "rt.h"
#include "rt_art.h"
#include "rt_width.h"
#include <errno.h>
#include <math.h>
#include <poll.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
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

static void art_cell(int x, int y, uint32_t glyph, uint32_t bg, uint32_t fg) {
    if (x < 0 || x >= W || y < 0 || y >= H) return;
    Cell c = blank(fg, bg, 0);
    c.cp = glyph;
    set_cell(x, y, c);
}

static unsigned channel(uint32_t c, unsigned shift) { return c >> shift & 255; }

static uint32_t color(uint32_t c, unsigned mul, unsigned den, unsigned add) {
    uint32_t out = 0;
    for (unsigned shift = 0; shift < 24; shift += 8) {
        unsigned v = channel(c, shift) * mul / den + add;
        out |= (v < 255 ? v : 255) << shift;
    }
    return out;
}

static unsigned char lattice(int a, int b) {
    uint32_t n = (uint32_t)a * 73856093u ^ (uint32_t)b * 19349663u;
    n = (n ^ (n >> 13)) * 1274126177u;
    return ART_GLYPHS[(n ^ (n >> 16)) & 7];
}

static uint32_t source(int x, int y) {
    return x >= 0 && x < GALAXY_W && y >= 0 && y < GALAXY_H ? GALAXY[y * GALAXY_W + x] : 0;
}

static double luminance(double x, double y) {
    int i = (int)floor(x), j = (int)floor(y);
    double u = x - i, v = y - j;
    uint32_t a = source(i, j), b = source(i + 1, j), c = source(i, j + 1), d = source(i + 1, j + 1);
    double l = 0;
    for (unsigned s = 0; s < 24; s += 8) {
        double m = (channel(a, s) * (1 - u) + channel(b, s) * u) * (1 - v)
                 + (channel(c, s) * (1 - u) + channel(d, s) * u) * v;
        if (m > l) l = m;
    }
    return l;
}

/* Undo the fitted ellipse projection, rotate in the disc, then sample the
 * source colors and the disc-space glyph lattice at that same point. */
void rt_galaxy(int32_t x, int32_t y, int32_t scale, int32_t angle, int32_t dim,
               int32_t radius, int32_t top, int32_t bottom, int32_t right) {
    if (!back || scale <= 0 || dim <= 0) return;
    const double cx = GALAXY_FIT[0], cy = GALAXY_FIT[1];
    const double ax = GALAXY_FIT[2], ay = GALAXY_FIT[3], r = GALAXY_FIT[4];
    const double cw = 683.0 / GALAXY_W, ch = 1024.0 / GALAXY_H;
    double theta = angle * .001, ct = cos(theta), st = sin(theta);
    double step = scale * .001;
    double cell = 13.4 * fmax(.5, fmin(1, step / 9)) * fmin(1, step / 4.4);
    double dxp = (ax * ct - ay * st / r) * step, dxq = (-ax * st - ay * ct / r) * step;
    double dyp = (ay * ct + ax * st / r) * 2 * step, dyq = (-ay * st + ax * ct / r) * 2 * step;
    if (top < 0) top = 0;
    if (bottom > H) bottom = H;
    if (right > W) right = W;
    double r2 = (double)radius * radius;
    for (int sy = top; sy < bottom; sy++) {
        double dx = .5 - x * .001, dy = sy + .5 - y * .001;
        double p = dxp * dx + dyp * dy, q = dxq * dx + dyq * dy;
        double yy = 4 * dy * dy;
        if (radius > 0 && yy >= r2) continue;
        for (int sx = 0; sx < right; sx++, p += dxp, q += dxq) {
            int light = dim;
            if (radius > 0) {
                double xx = dx + sx;
                double d2 = xx * xx + yy;
                if (d2 >= r2) continue;
                if (d2 > .36 * r2) light = (int)(light * (r2 - d2) / (.64 * r2));
            }
            double u = (cx + p * ax - q * r * ay) / cw - .5;
            double v = (cy + p * ay + q * r * ax) / ch - .5;
            if (u <= -1 || u >= GALAXY_W || v <= -1 || v >= GALAXY_H) continue;
            double l = luminance(u, v);
            if (l < 47.369) continue; /* (34 + 221 * .03**.8), within 1/100 px intensity */
            double k = pow((l - 34) / 221, 1.25);
            int level = (int)lround(k * 28) * light / 1000;
            if (!level) continue;
            uint32_t bg = VIOLET_RAMP[level];
            uint32_t fg = level >= 12 ? color(bg, 1, 2, 0) : color(bg, 155, 100, 6);
            art_cell(sx, sy, lattice((int)floor(p / (cell * .8)), (int)floor(q / cell)), bg, fg);
        }
    }
}

static uint32_t violet_dim(uint32_t c, unsigned light, unsigned warm) {
    return (channel(c, 16) * warm / 1000 << 16) | (channel(c, 8) * warm / 1000 << 8) | channel(c, 0) * light / 1000;
}

static void dim_cell(int x, int y, unsigned light) {
    Cell *c = &back[(size_t)y * W + x];
    if (!c->bg) return;
    unsigned warm = (unsigned)(light * sqrt(light / 1000.0));
    c->bg = violet_dim(c->bg, light, warm);
    c->fg = violet_dim(c->fg, light, warm);
}

/* Fall off around the copy, rather than cropping the galaxy at a column. */
void rt_home_shade(int32_t x, int32_t y, int32_t w, int32_t h, int32_t strength) {
    for (int sy = y - 5; sy < y + h + 5; sy++) for (int sx = x - 12; sx < x + w + 12; sx++) {
        if (sx < 0 || sx >= W || sy < 0 || sy >= H) continue;
        int dx = sx < x ? x - sx : sx >= x + w ? sx - (x + w - 1) : 0;
        int dy = sy < y ? y - sy : sy >= y + h ? sy - (y + h - 1) : 0;
        double d = hypot(dx / 12.0, dy / 5.0);
        if (d < 1) dim_cell(sx, sy, 1000 - (unsigned)(strength * (1 - d) * (1 - d)));
    }
}

static int on(int large, int x, int y) {
    if (large) return (x >= 0 && x < LARGE_W && y >= 0 && y < LARGE_H && LARGE[y][x] == '#');
    return (x >= 0 && x < SMALL_W && y >= 0 && y < SMALL_H && SMALL[y][x] == '#');
}

void rt_wordmark_shade(int32_t x, int32_t y, int32_t large, int32_t strength) {
    int w = large ? LARGE_W : SMALL_W, h = large ? LARGE_H : SMALL_H;
    for (int j = -1; j <= h; j++) for (int i = -1; i <= w; i++) {
        int sx = x + i, sy = y + j;
        if (sx < 0 || sx >= W || sy < 0 || sy >= H) continue;
        if (on(large, i - 1, j) || on(large, i + 1, j) || on(large, i, j - 1) || on(large, i, j + 1))
            dim_cell(sx, sy, 1000 - strength);
    }
}

void rt_wordmark(int32_t x, int32_t y, int32_t large, int32_t from_x, int32_t from_y, int32_t flight) {
    int w = large ? LARGE_W : SMALL_W, h = large ? LARGE_H : SMALL_H;
    for (int j = 0; j < h; j++) for (int i = 0; i < w; i++) {
        if (!on(large, i, j)) continue;
        int sx = x + i, sy = y + j, level = 150 - j * 11;
        if (!on(large, i, j - 1) || !on(large, i - 1, j)) level += 35;
        if (!on(large, i, j + 1) || !on(large, i + 1, j)) level -= 50;
        if (flight < 1200) {
            double p = (flight - ((i * 17 + j * 61) % 300)) / 690.0;
            if (p <= 0) continue;
            if (p < 1) {
                double q = 1 - (1 - p) * (1 - p) * (1 - p);
                double arc = sin(p * 3.14159265);
                sx = lround(from_x + (sx - from_x) * q + arc * (j - h / 2) * 1.8);
                sy = lround(from_y + (sy - from_y) * q + arc * (8 - (i % 17)) * .6);
                level = 45 + (int)((level - 45) * q);
            }
            int beam = (flight - 758) * (w + 26) / 244 - 14;
            int d = abs(i + j - beam);
            if (d < 6) level += (7 - d) * 5;
        }
        level = level < 0 ? 0 : level > 200 ? 200 : level;
        int a = level / 50, t = level % 50, b = a < 4 ? a + 1 : a;
        uint32_t bg = 0;
        for (unsigned shift = 0; shift < 24; shift += 8)
            bg |= ((channel(GOLD_RAMP[a], shift) * (50 - t) + channel(GOLD_RAMP[b], shift) * t) / 50) << shift;
        art_cell(sx, sy, lattice(i, j), bg, color(bg, 62, 100, 0));
    }
}

void rt_emblem(int32_t x, int32_t y, int32_t n, int32_t trail) {
    static const uint8_t tail[] = {27, 21, 15, 9, 4};
    static const uint8_t edge[] = {12, 14, 15, 14, 13, 12, 11, 10, 8, 7, 6, 5, 3, 1};
    if (trail >= 2 && trail <= 6) {
        uint32_t bg = VIOLET_RAMP[tail[trail - 2]];
        art_cell(x, y, lattice(x, y), bg, color(bg, 1, 2, 0));
        return;
    }
    if (n > (trail ? 5 : 14)) n = trail ? 5 : 14;
    for (int i = 0; i < n; i++) {
        unsigned l = trail ? tail[n - i - 1] : edge[i];
        uint32_t bg = VIOLET_RAMP[l];
        if (!trail && i >= 12) art_cell(x + i, y, 0x2500, bg, 0x8e703e);
        else art_cell(x + i, y, lattice(x + i, y), bg,
                      !trail ? color(bg, 150, 100, 12) : l >= 12 ? color(bg, 1, 2, 0) : color(bg, 155, 100, 6));
    }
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
static int64_t mono_us(void) {
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return (int64_t)t.tv_sec * 1000000 + t.tv_nsec / 1000;
}

int64_t rt_screen_present(int32_t cx, int32_t cy) {
    if (!back) return 0;
    int64_t start = mono_us();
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
    if (out.len == empty && cx == cur_x && cy == cur_y) return 0;
    if (cx >= 0) {
        put_goto(cx, cy);
        buf_str(&out, "\x1b[?25h");
    }
    cur_x = cx;
    cur_y = cy;
    buf_str(&out, "\x1b[?2026l");
    rt_write_all(STDOUT_FILENO, out.ptr, out.len);
    int64_t elapsed = mono_us() - start;
    static int checked;
    static FILE *log;
    if (!checked) {
        const char *path = getenv("MILKMAN_FRAME_LOG");
        if (path && *path) log = fopen(path, "w");
        checked = 1;
    }
    if (log) {
        fprintf(log, "%lld %zu %lld\n", (long long)start, out.len, (long long)elapsed);
        fflush(log);
    }
    return elapsed;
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
