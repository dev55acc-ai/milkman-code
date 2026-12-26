/* JSON parser and path lookup.
 *
 * A document is a private copy of the text plus a flat array of nodes linked by
 * child and sibling. Paths are dotted keys and array indexes, as "data.0.id".
 * In an object, "#2" is the third member, whatever its name. That reads names
 * the server doesn't choose, which may hold dots.
 * A handle is the document's address as an integer, and 0 means "not JSON". */
#include "rt.h"
#include <errno.h>
#include <math.h>
#include <stdlib.h>
#include <string.h>

#define MAX_DEPTH 256
#define SEEN 6

enum { T_NULL, T_BOOL, T_NUM, T_STR, T_ARR, T_OBJ };

typedef struct {
    int type;
    int child, next;           /* node indexes, -1 for none */
    size_t start, end;         /* raw text; strings exclude their quotes */
    size_t key_start, key_end; /* the member's name, when inside an object */
} Node;

typedef struct {
    char *text;
    size_t len, at;
    Node *nodes;
    int count, cap;
    /* Where the last lookup stood in an array at each depth, so reading one in
     * order doesn't start over for every element. */
    struct {
        int array, kid;
        size_t index;
    } seen[SEEN];
} Doc;

static void skip_ws(Doc *d) {
    while (d->at < d->len && strchr(" \t\r\n", d->text[d->at]) && d->text[d->at]) d->at++;
}

static int new_node(Doc *d) {
    if (d->count == d->cap) {
        int cap = d->cap ? d->cap * 2 : 32;
        Node *n = realloc(d->nodes, (size_t)cap * sizeof *n);
        if (!n) abort();
        d->nodes = n;
        d->cap = cap;
    }
    Node *n = &d->nodes[d->count];
    memset(n, 0, sizeof *n);
    n->child = n->next = -1;
    return d->count++;
}

static int is_hex(char c) {
    return (c >= '0' && c <= '9') || (c >= 'a' && c <= 'f') || (c >= 'A' && c <= 'F');
}

/* at is on the opening quote. Validates escapes so decoding can't fail. */
static int scan_string(Doc *d, size_t *start, size_t *end) {
    *start = ++d->at;
    while (d->at < d->len) {
        unsigned char c = (unsigned char)d->text[d->at];
        if (c == '"') {
            *end = d->at++;
            return 1;
        }
        if (c < 0x20) return 0;
        if (c == '\\') {
            if (++d->at >= d->len) return 0;
            char e = d->text[d->at];
            if (e == 'u') {
                for (int i = 1; i <= 4; i++)
                    if (d->at + (size_t)i >= d->len || !is_hex(d->text[d->at + (size_t)i])) return 0;
                d->at += 4;
            } else if (!e || !strchr("\"\\/bfnrt", e)) {
                return 0;
            }
        }
        d->at++;
    }
    return 0;
}

static int digits(Doc *d) {
    size_t from = d->at;
    while (d->at < d->len && d->text[d->at] >= '0' && d->text[d->at] <= '9') d->at++;
    return d->at > from;
}

static int scan_number(Doc *d) {
    if (d->text[d->at] == '-') d->at++;
    if (d->at < d->len && d->text[d->at] == '0') d->at++;
    else if (!digits(d)) return 0;
    if (d->at < d->len && d->text[d->at] == '.') {
        d->at++;
        if (!digits(d)) return 0;
    }
    if (d->at < d->len && (d->text[d->at] | 32) == 'e') {
        d->at++;
        if (d->at < d->len && (d->text[d->at] == '+' || d->text[d->at] == '-')) d->at++;
        if (!digits(d)) return 0;
    }
    return 1;
}

static int word(Doc *d, const char *w) {
    size_t n = strlen(w);
    if (d->len - d->at < n || memcmp(d->text + d->at, w, n) != 0) return 0;
    d->at += n;
    return 1;
}

static int parse_value(Doc *d, int depth) {
    skip_ws(d);
    if (depth > MAX_DEPTH || d->at >= d->len) return -1;
    int me = new_node(d);
    char c = d->text[d->at];
    size_t start = d->at;
    int type;
    if (c == '{' || c == '[') {
        char close = c == '{' ? '}' : ']';
        type = c == '{' ? T_OBJ : T_ARR;
        d->at++;
        int prev = -1;
        skip_ws(d);
        if (d->at < d->len && d->text[d->at] == close) {
            d->at++;
        } else {
            for (;;) {
                size_t ks = 0, ke = 0;
                if (type == T_OBJ) {
                    skip_ws(d);
                    if (d->at >= d->len || d->text[d->at] != '"' || !scan_string(d, &ks, &ke)) return -1;
                    skip_ws(d);
                    if (d->at >= d->len || d->text[d->at++] != ':') return -1;
                }
                int kid = parse_value(d, depth + 1);
                if (kid < 0) return -1;
                d->nodes[kid].key_start = ks;
                d->nodes[kid].key_end = ke;
                if (prev < 0) d->nodes[me].child = kid;
                else d->nodes[prev].next = kid;
                prev = kid;
                skip_ws(d);
                if (d->at >= d->len) return -1;
                char sep = d->text[d->at++];
                if (sep == close) break;
                if (sep != ',') return -1;
            }
        }
    } else if (c == '"') {
        type = T_STR;
        size_t end;
        if (!scan_string(d, &start, &end)) return -1;
        d->nodes[me].type = type;
        d->nodes[me].start = start;
        d->nodes[me].end = end;
        return me;
    } else if (c == '-' || (c >= '0' && c <= '9')) {
        type = T_NUM;
        if (!scan_number(d)) return -1;
    } else if (word(d, "true") || word(d, "false")) {
        type = T_BOOL;
    } else if (word(d, "null")) {
        type = T_NULL;
    } else {
        return -1;
    }
    d->nodes[me].type = type;
    d->nodes[me].start = start;
    d->nodes[me].end = d->at;
    return me;
}

static void doc_free(Doc *d) {
    free(d->text);
    free(d->nodes);
    free(d);
}

int64_t rt_json_parse(const uint8_t *text, size_t len) {
    Doc *d = calloc(1, sizeof *d);
    if (!d || !(d->text = malloc(len + 1))) abort();
    if (len) memcpy(d->text, text, len);
    d->text[len] = 0;
    d->len = len;
    int root = parse_value(d, 0);
    skip_ws(d);
    if (root != 0 || d->at != d->len) {
        doc_free(d);
        return 0;
    }
    return (int64_t)(intptr_t)d;
}

void rt_json_free(int64_t doc) {
    if (doc) doc_free((Doc *)(intptr_t)doc);
}

static uint32_t hex4(const char *s) {
    uint32_t v = 0;
    for (int i = 0; i < 4; i++) {
        char c = s[i];
        v = v << 4 | (uint32_t)(c <= '9' ? c - '0' : (c | 32) - 'a' + 10);
    }
    return v;
}

typedef struct {
    uint8_t *out;
    size_t cap, len;
} Sink;

static void sink(Sink *s, uint32_t b) {
    if (s->len < s->cap) s->out[s->len] = (uint8_t)b;
    s->len++;
}

/* Decode a validated string. Always counts the full length, even past cap. */
static size_t unescape(const char *s, size_t n, uint8_t *out, size_t cap) {
    Sink k = {out, cap, 0};
    for (size_t i = 0; i < n; i++) {
        if (s[i] != '\\') {
            sink(&k, (uint8_t)s[i]);
            continue;
        }
        char e = s[++i];
        static const char from[] = "bfnrt", to[] = "\b\f\n\r\t";
        const char *hit = strchr(from, e);
        if (hit) {
            sink(&k, (uint8_t)to[hit - from]);
        } else if (e != 'u') {
            sink(&k, (uint8_t)e);
        } else {
            uint32_t cp = hex4(s + i + 1);
            i += 4;
            if (cp >= 0xd800 && cp < 0xdc00 && i + 6 < n && s[i + 1] == '\\' && s[i + 2] == 'u') {
                uint32_t lo = hex4(s + i + 3);
                if (lo >= 0xdc00 && lo < 0xe000) {
                    cp = 0x10000 + ((cp - 0xd800) << 10) + (lo - 0xdc00);
                    i += 6;
                }
            }
            if (cp >= 0xd800 && cp < 0xe000) cp = 0xfffd; /* a lone surrogate */
            if (cp < 0x80) {
                sink(&k, cp);
            } else if (cp < 0x800) {
                sink(&k, 0xc0 | cp >> 6);
                sink(&k, 0x80 | (cp & 0x3f));
            } else if (cp < 0x10000) {
                sink(&k, 0xe0 | cp >> 12);
                sink(&k, 0x80 | (cp >> 6 & 0x3f));
                sink(&k, 0x80 | (cp & 0x3f));
            } else {
                sink(&k, 0xf0 | cp >> 18);
                sink(&k, 0x80 | (cp >> 12 & 0x3f));
                sink(&k, 0x80 | (cp >> 6 & 0x3f));
                sink(&k, 0x80 | (cp & 0x3f));
            }
        }
    }
    return k.len;
}

static const Node *find(int64_t doc, const uint8_t *path, size_t plen) {
    if (!doc) return NULL;
    Doc *d = (Doc *)(intptr_t)doc;
    int at = 0, depth = 0;
    size_t i = 0;
    while (i < plen) {
        size_t j = i;
        while (j < plen && path[j] != '.') j++;
        const Node *n = &d->nodes[at];
        int kid = n->child;
        if (n->type == T_ARR) {
            size_t want = 0;
            for (size_t k = i; k < j; k++) {
                if (path[k] < '0' || path[k] > '9') return NULL;
                want = want * 10 + (size_t)(path[k] - '0');
            }
            size_t k = 0;
            int hint = depth < SEEN && d->seen[depth].kid > 0 && d->seen[depth].array == at;
            if (hint && d->seen[depth].index <= want) {
                kid = d->seen[depth].kid;
                k = d->seen[depth].index;
            }
            for (; kid >= 0 && k < want; k++) kid = d->nodes[kid].next;
            if (kid >= 0 && depth < SEEN) {
                d->seen[depth].array = at;
                d->seen[depth].kid = kid;
                d->seen[depth].index = want;
            }
        } else if (n->type == T_OBJ && path[i] == '#' && j > i + 1) {
            size_t want = 0;
            for (size_t k = i + 1; k < j; k++) {
                if (path[k] < '0' || path[k] > '9' || want > INT32_MAX) return NULL;
                want = want * 10 + (size_t)(path[k] - '0');
            }
            for (; kid >= 0 && want > 0; want--) kid = d->nodes[kid].next;
        } else if (n->type == T_OBJ) {
            while (kid >= 0) {
                const Node *m = &d->nodes[kid];
                if (m->key_end - m->key_start == j - i &&
                    memcmp(d->text + m->key_start, path + i, j - i) == 0) break;
                kid = m->next;
            }
        } else {
            return NULL;
        }
        if (kid < 0) return NULL;
        at = kid;
        depth++;
        i = j + 1;
    }
    return &d->nodes[at];
}

/* Decoded length of the string at path, or -1. Copies at most cap bytes. */
int64_t rt_json_str(int64_t doc, const uint8_t *path, size_t plen, uint8_t *out, size_t cap) {
    const Node *n = find(doc, path, plen);
    if (!n || n->type != T_STR) return -1;
    const Doc *d = (const Doc *)(intptr_t)doc;
    return (int64_t)unescape(d->text + n->start, n->end - n->start, out, cap);
}

/* Decoded length of the name of the member at path, or -1 when it has none. */
int64_t rt_json_key(int64_t doc, const uint8_t *path, size_t plen, uint8_t *out, size_t cap) {
    const Node *n = find(doc, path, plen);
    if (!n || n->key_start == 0) return -1;
    const Doc *d = (const Doc *)(intptr_t)doc;
    return (int64_t)unescape(d->text + n->key_start, n->key_end - n->key_start, out, cap);
}

/* The source text of any value, for showing a tool's input. */
int64_t rt_json_raw(int64_t doc, const uint8_t *path, size_t plen, uint8_t *out, size_t cap) {
    const Node *n = find(doc, path, plen);
    if (!n) return -1;
    size_t len = n->end - n->start;
    memcpy(out, ((const Doc *)(intptr_t)doc)->text + n->start, len < cap ? len : cap);
    return (int64_t)len;
}

/* Number of elements or members, or -1 when path isn't an array or object. */
int64_t rt_json_count(int64_t doc, const uint8_t *path, size_t plen) {
    const Node *n = find(doc, path, plen);
    if (!n || (n->type != T_ARR && n->type != T_OBJ)) return -1;
    const Doc *d = (const Doc *)(intptr_t)doc;
    int64_t c = 0;
    for (int k = n->child; k >= 0; k = d->nodes[k].next) c++;
    return c;
}

/* Number times scale, rounded. Costs are read in micro-dollars this way, since
 * no float crosses the FFI. */
int32_t rt_json_num(int64_t doc, const uint8_t *path, size_t plen, int64_t scale, int64_t *out) {
    const Node *n = find(doc, path, plen);
    if (!n || n->type != T_NUM) return 0;
    double v = strtod(((const Doc *)(intptr_t)doc)->text + n->start, NULL) * (double)scale;
    if (!(v > -9e18 && v < 9e18)) return 0;
    *out = (int64_t)(v < 0 ? v - 0.5 : v + 0.5);
    return 1;
}
