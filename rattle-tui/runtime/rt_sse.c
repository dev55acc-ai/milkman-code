/* Server-sent events framer. It accepts bytes split anywhere and calls emit once
 * for each complete event. Comments such as ": heartbeat" produce nothing. The
 * OpenCode server puts the event type inside the JSON, so only data is kept. */
#include "rt.h"
#include <string.h>

#define MAX_FRAME (16u << 20)

static void end_line(Sse *s) {
    const uint8_t *l = s->line.ptr;
    size_t n = s->line.len;
    if (n == 0) {
        if (s->has_data) s->emit(s->ctx, s->data.ptr, s->data.len);
        s->data.len = 0;
        s->has_data = 0;
    } else if (n >= 5 && memcmp(l, "data:", 5) == 0) {
        size_t skip = n > 5 && l[5] == ' ' ? 6 : 5;
        if (s->has_data) buf_put(&s->data, "\n", 1);
        buf_put(&s->data, l + skip, n - skip);
        s->has_data = 1;
    }
    s->line.len = 0;
}

/* Returns 0, or -1 when one event is larger than MAX_FRAME. */
int sse_feed(Sse *s, const uint8_t *data, size_t len) {
    size_t i = 0;
    while (i < len) {
        if (s->last_cr) {
            s->last_cr = 0;
            if (data[i] == '\n') {
                i++;
                continue;
            }
        }
        size_t j = i;
        while (j < len && data[j] != '\n' && data[j] != '\r') j++;
        buf_put(&s->line, data + i, j - i);
        if (s->line.len + s->data.len > MAX_FRAME) return -1;
        if (j < len) {
            s->last_cr = data[j] == '\r';
            end_line(s);
            j++;
        }
        i = j;
    }
    return 0;
}

void sse_free(Sse *s) {
    buf_free(&s->line);
    buf_free(&s->data);
    s->has_data = s->last_cr = 0;
}
