/* Standard base64 with padding, for the Basic auth header. */
#include "rt.h"

void rt_base64(Buf *out, const uint8_t *in, size_t len) {
    static const char abc[] = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
    for (size_t i = 0; i < len; i += 3) {
        size_t left = len - i;
        uint32_t v = (uint32_t)in[i] << 16;
        if (left > 1) v |= (uint32_t)in[i + 1] << 8;
        if (left > 2) v |= in[i + 2];
        char q[4] = {abc[v >> 18 & 63], abc[v >> 12 & 63],
                     left > 1 ? abc[v >> 6 & 63] : '=', left > 2 ? abc[v & 63] : '='};
        buf_put(out, q, 4);
    }
}
