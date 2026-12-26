/* Unit tests for the parts of the runtime that parse bytes from a socket. Every
 * stream is fed at every split size, since partial reads are the usual case. */
#include "../runtime/rt.h"
#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

static int failed = 0, ran = 0;
#define CHECK(c)                                                  \
    do {                                                          \
        ran++;                                                    \
        if (!(c)) {                                               \
            failed++;                                             \
            printf("FAIL %s:%d %s\n", __FILE__, __LINE__, #c);    \
        }                                                         \
    } while (0)

static Buf got;
static Sse sse;

static void emit(void *ctx, const uint8_t *d, size_t n) {
    (void)ctx;
    buf_put(&got, "<", 1);
    buf_put(&got, d, n);
    buf_put(&got, ">", 1);
}
static int to_sse(void *ctx, const uint8_t *d, size_t n) {
    (void)ctx;
    return sse_feed(&sse, d, n);
}
static int to_buf(void *ctx, const uint8_t *d, size_t n) {
    (void)ctx;
    buf_put(&got, d, n);
    return 0;
}
static int is(const char *want) {
    return got.len == strlen(want) && memcmp(got.ptr, want, got.len) == 0;
}

static int run(const char *in, size_t step, int stream, int *status) {
    HttpParser p = {0};
    p.on_body = stream ? to_sse : to_buf;
    sse_free(&sse);
    sse.emit = emit;
    got.len = 0;
    int r = HTTP_MORE;
    size_t n = strlen(in);
    for (size_t i = 0; i < n && r == HTTP_MORE; i += step)
        r = http_feed(&p, (const uint8_t *)in + i, n - i < step ? n - i : step);
    if (r == HTTP_MORE) r = http_eof(&p);
    *status = p.status;
    http_parser_free(&p);
    return r;
}

static int64_t J(const char *s) { return rt_json_parse((const uint8_t *)s, strlen(s)); }
static int str_is(int64_t d, const char *path, const char *want) {
    uint8_t b[256];
    int64_t n = rt_json_str(d, (const uint8_t *)path, strlen(path), b, sizeof b);
    return n == (int64_t)strlen(want) && memcmp(b, want, (size_t)n) == 0;
}

static void touch(const char *path) {
    FILE *f = fopen(path, "w");
    CHECK(f != NULL);
    if (f) fclose(f);
}

/* The paths found under root, without root itself. */
static char *scan(const char *root) {
    static char out[1 << 20];
    size_t n = files_scan(root);
    CHECK(rt_files_take((uint8_t *)out, sizeof out - 1) == n);
    out[n] = 0;
    char *rest = strchr(out, '\n');
    CHECK(out[0] == '/');
    return rest ? rest + 1 : out + n;
}

static void test_files(void) {
    char root[] = "/tmp/rt_files_XXXXXX", path[256];
    CHECK(mkdtemp(root) != NULL);
    CHECK(chdir(root) == 0);
    CHECK(*scan(".") == 0);
    const char *dirs[] = {".git", "node_modules", "target", "src", "src/deep", ".github", "many"};
    for (size_t i = 0; i < sizeof dirs / sizeof *dirs; i++) CHECK(mkdir(dirs[i], 0755) == 0);
    const char *files[] = {".git/config", "node_modules/x.js", "target/out", "src/b.rs", "src/a b.rs", "src/deep/na\xc3\xafve.c",
                           "src/bad\nname", "zed.md", ".github/ci.yml"};
    for (size_t i = 0; i < sizeof files / sizeof *files; i++) touch(files[i]);
    CHECK(symlink("..", "src/loop") == 0);
    CHECK(symlink("b.rs", "src/link.rs") == 0);
    CHECK(symlink("nowhere", "src/broken") == 0);
    CHECK(mkfifo("src/pipe", 0600) == 0);
    CHECK(strcmp(scan("."), "zed.md\n.github/ci.yml\nsrc/a b.rs\nsrc/b.rs\nsrc/link.rs\nsrc/deep/na\xc3\xafve.c") == 0);
    CHECK(scan("src") && strncmp(scan("src"), "a b.rs\n", 7) == 0);
    for (int i = 0; i < 2500; i++) {
        snprintf(path, sizeof path, "many/f%04d", i);
        FILE *f = fopen(path, "w");
        if (f) fclose(f);
    }
    int64_t from = rt_now_ms();
    char *all = scan(".");
    CHECK(rt_now_ms() - from < 1000);
    size_t lines = 1;
    for (char *c = all; *c; c++) lines += *c == '\n';
    CHECK(lines == 2000);
    CHECK(files_scan("/no/such/folder") == 0 && rt_files_take(NULL, 0) == 0);
    CHECK(chdir("/") == 0);
    snprintf(path, sizeof path, "rm -rf %s", root);
    CHECK(system(path) == 0);
}

/* Without a server to answer. The terminal tests cover a good reply. */
static void test_account(void) {
    unsetenv("MILKMAN_API_KEY");
    CHECK(rt_account_fetch() == 0);
    setenv("MILKMAN_API_KEY", "mm_live_x\"\nurl = \"http://evil", 1);
    CHECK(rt_account_fetch() == -EINVAL);
    setenv("MILKMAN_API_KEY", "mm_live_x", 1);
    const char *bad[] = {"http://example.com/api/v1", "file:///etc", "https://a b", "http://127.0.0.1.evil.com/"};
    for (size_t i = 0; i < sizeof bad / sizeof *bad; i++) {
        setenv("MILKMAN_BASE_URL", bad[i], 1);
        CHECK(rt_account_fetch() == -EINVAL);
    }
    setenv("MILKMAN_BASE_URL", "http://127.0.0.1:1/", 1);
    int64_t from = rt_now_ms();
    CHECK(rt_account_fetch() == 1);
    CHECK(rt_now_ms() - from < 200);
    CHECK(rt_account_fetch() == -EBUSY);
    int found = 0;
    RtEvent ev;
    while (!found && rt_now_ms() - from < 10000) {
        rt_poll(50);
        while (rt_event_next(&ev))
            if (ev.kind == EV_ACCOUNT) found = 1 + ev.status;
    }
    CHECK(found == 1);
    CHECK(rt_account_fetch() == 1); /* free again */
    fetch_stop();
}

static void test_render(void) {
    FILE *output = tmpfile();
    int saved = dup(STDOUT_FILENO);
    CHECK(output && saved >= 0);
    if (!output || saved < 0) return;
    fflush(stdout);
    CHECK(dup2(fileno(output), STDOUT_FILENO) == STDOUT_FILENO);

    rt_screen_resize(1, 1);
    rt_screen_clear(0);
    rt_galaxy(3500, 500, 8500, 0, 1000, 0, 0, 1, 1);
    rt_screen_present(-1, -1);
    off_t first = lseek(STDOUT_FILENO, 0, SEEK_CUR);
    rt_screen_clear(0);
    /* The reflected screen sample after a half-turn is the very same source
       cell, including its character, so the renderer has nothing to transmit. */
    rt_galaxy(-2500, 500, 8500, 3142, 1000, 0, 0, 1, 1);
    rt_screen_present(-1, -1);
    off_t rotated = lseek(STDOUT_FILENO, 0, SEEK_CUR);
    rt_screen_clear(0);
    rt_galaxy(3500, 500, 8500, 0, 0, 0, 0, 1, 1);
    rt_screen_present(-1, -1);
    off_t clipped = lseek(STDOUT_FILENO, 0, SEEK_CUR);
    rt_screen_present(-1, -1);
    off_t idle = lseek(STDOUT_FILENO, 0, SEEK_CUR);
    rt_screen_resize(2, 1);
    rt_screen_clear(0);
    rt_wordmark(-3, 0, 1, 0, 0, 1000);
    rt_wordmark_shade(-3, 0, 1, 850);
    rt_emblem(1, 0, 8, 0);
    rt_screen_present(-1, -1);

    CHECK(dup2(saved, STDOUT_FILENO) == STDOUT_FILENO);
    close(saved);
    CHECK(first > 40 && rotated == first && clipped > rotated && idle == clipped);
    rewind(output);
    char bytes[1024] = {0};
    CHECK(fread(bytes, 1, sizeof bytes - 1, output) > 0);
    CHECK(strstr(bytes, "\x1b[38;2;108;91;122m\x1b[48;2;217;182;244m3") != NULL);
    const char *clear = strstr(bytes, "\x1b[2J");
    const char *second = clear ? strstr(clear + 4, "\x1b[2J") : NULL;
    CHECK(second && !strstr(second + 4, "\x1b[2J"));
    CHECK(clear && clipped > 0 && clipped < (off_t)sizeof bytes && memchr(bytes, 'J', (size_t)clipped) == clear + 3);
    fclose(output);
}

int main(void) {
    int st;
    const char *chunked =
        "HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\ntransfer-encoding: Chunked\r\n\r\n"
        "9\r\ndata: {\"a\r\n5;x=1\r\n\":1}\n\r\n1\r\n\n\r\n"
        "D\r\n: heartbeat\n\n\r\n12\r\ndata: x\r\ndata:y\r\r\r\n1\r\n\r\r\n0\r\nT: 1\r\n\r\n";
    const char *fixed = "HTTP/1.1 100 Continue\r\n\r\nHTTP/1.1 404 Not Found\r\nContent-Length:  5 \r\n\r\nhello";
    for (size_t step = 1; step <= strlen(chunked); step++) {
        CHECK(run(chunked, step, 1, &st) == HTTP_DONE && st == 200);
        CHECK(is("<{\"a\":1}><x\ny>"));
        CHECK(run(fixed, step, 0, &st) == HTTP_DONE && st == 404 && is("hello"));
    }
    CHECK(run("HTTP/1.1 204 No Content\r\n\r\n", 7, 0, &st) == HTTP_DONE && got.len == 0);
    CHECK(run("HTTP/1.1 200 OK\r\n\r\nto eof", 4, 0, &st) == HTTP_DONE && is("to eof"));
    CHECK(run("HTTP/1.1 200 OK\r\nContent-Length: 9\r\n\r\nshort", 4, 0, &st) == HTTP_BAD);
    CHECK(run("HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\nzz\r\n", 4, 0, &st) == HTTP_BAD);
    CHECK(run("HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n-5\r\n", 4, 0, &st) == HTTP_BAD);
    CHECK(run("SSH-2.0-OpenSSH\r\n\r\n", 4, 0, &st) == HTTP_BAD);

    Buf b = {0};
    const char *b64[][2] = {{"", ""}, {"f", "Zg=="}, {"fo", "Zm8="}, {"foo", "Zm9v"},
                            {"opencode:x1", "b3BlbmNvZGU6eDE="}};
    for (size_t i = 0; i < 5; i++) {
        b.len = 0;
        rt_base64(&b, (const uint8_t *)b64[i][0], strlen(b64[i][0]));
        CHECK(b.len == strlen(b64[i][1]) && (b.len == 0 || memcmp(b.ptr, b64[i][1], b.len) == 0));
    }

    int64_t d = J(" {\"type\":\"a\\\"b\\\\\",\"data\":{\"id\":\"nested\",\"list\":[{\"id\":\"zero\"},{\"id\":\"one\"}],"
                  "\"cost\":0.060134,\"n\":-12},\"id\":\"outer\",\"u\":\"\\u00e9\\ud83d\\ude00\\ud83d!\\n\",\"e\":[],\"z\":null} ");
    CHECK(d != 0);
    CHECK(str_is(d, "type", "a\"b\\"));
    CHECK(str_is(d, "id", "outer"));
    CHECK(str_is(d, "data.id", "nested"));
    CHECK(str_is(d, "data.list.1.id", "one"));
    CHECK(str_is(d, "u", "\xc3\xa9\xf0\x9f\x98\x80\xef\xbf\xbd!\n"));
    CHECK(rt_json_str(d, (const uint8_t *)"data.list.2.id", 14, NULL, 0) == -1);
    CHECK(rt_json_str(d, (const uint8_t *)"z", 1, NULL, 0) == -1);
    CHECK(rt_json_count(d, (const uint8_t *)"data.list", 9) == 2);
    CHECK(rt_json_count(d, (const uint8_t *)"e", 1) == 0);
    int64_t v = 0;
    CHECK(rt_json_num(d, (const uint8_t *)"data.cost", 9, 1000000, &v) && v == 60134);
    CHECK(rt_json_num(d, (const uint8_t *)"data.n", 6, 1, &v) && v == -12);
    /* Array lookups remember their place; any order must still give the right one. */
    CHECK(str_is(d, "data.list.0.id", "zero"));
    CHECK(str_is(d, "data.list.1.id", "one"));
    CHECK(str_is(d, "data.list.0.id", "zero"));
    rt_json_free(d);
    d = J("{\"a\":[[1,2,3],[4,5,6],[7,8,9]],\"b\":[\"x\",\"y\",\"z\"]}");
    const int order[] = {0, 1, 2, 2, 0, 1, 1, 0, 2};
    for (int i = 0; i < 9; i++)
        for (int k = 0; k < 9; k++) {
            char path[16];
            int n = snprintf(path, sizeof path, "a.%d.%d", order[i], order[k]);
            CHECK(rt_json_num(d, (const uint8_t *)path, (size_t)n, 1, &v) && v == order[i] * 3 + order[k] + 1);
            n = snprintf(path, sizeof path, "b.%d", order[k]);
            char want[2] = {(char)('x' + order[k]), 0};
            CHECK(str_is(d, path, want));
        }
    CHECK(rt_json_str(d, (const uint8_t *)"b.3", 3, NULL, 0) == -1);
    CHECK(str_is(d, "b.2", "z"));
    CHECK(rt_clock_ms() > 1700000000000);
    rt_json_free(d);
    /* Members by position, for names that hold dots, escapes or a leading #. */
    d = J("{\"lsp\":{\"rust\":{\"command\":[\"ra\"]},\"a.b\":{\"disabled\":true},\"\\u00e9\\\"\":{\"command\":[\"x\",\"y\"]},\"#0\":7},\"l\":[{\"k\":1}]}");
    const char *keys[] = {"rust", "a.b", "\xc3\xa9\"", "#0"};
    for (int i = 0; i < 4; i++) {
        char path[16];
        uint8_t key[16];
        int n = snprintf(path, sizeof path, "lsp.#%d", i);
        int64_t len = rt_json_key(d, (const uint8_t *)path, (size_t)n, key, sizeof key);
        CHECK(len == (int64_t)strlen(keys[i]) && memcmp(key, keys[i], (size_t)len) == 0);
    }
    CHECK(str_is(d, "lsp.#0.command.0", "ra"));
    CHECK(str_is(d, "lsp.#2.command.1", "y"));
    CHECK(rt_json_num(d, (const uint8_t *)"l.0.#0", 6, 1, &v) && v == 1);
    CHECK(rt_json_key(d, (const uint8_t *)"lsp.#4", 6, NULL, 0) == -1);
    CHECK(rt_json_key(d, (const uint8_t *)"lsp.#", 5, NULL, 0) == -1);
    CHECK(rt_json_key(d, (const uint8_t *)"lsp.#x", 6, NULL, 0) == -1);
    CHECK(rt_json_key(d, (const uint8_t *)"lsp.#99999999999999999999", 25, NULL, 0) == -1);
    CHECK(rt_json_key(d, (const uint8_t *)"l.0", 3, NULL, 0) == -1);
    CHECK(rt_json_key(d, (const uint8_t *)"", 0, NULL, 0) == -1);
    CHECK(rt_json_key(d, (const uint8_t *)"lsp.#0", 6, NULL, 0) == 4);
    rt_json_free(d);
    const char *bad[] = {"", "{", "{\"a\":1,}", "[1 2]", "\"\\x\"", "\"\\u12g4\"", "01", "tru", "{} {}", "\"a\nb\"", "{\"a\" 1}", "-"};
    for (size_t i = 0; i < sizeof bad / sizeof *bad; i++) CHECK(J(bad[i]) == 0);
    char deep[2001];
    memset(deep, '[', 2000);
    deep[2000] = 0;
    CHECK(J(deep) == 0);

    CHECK(rt_width('a') == 1 && rt_width(0x4e2d) == 2 && rt_width(0x1f600) == 2);
    CHECK(rt_width(0x301) == 0 && rt_width(0x200d) == 0 && rt_width(0x2500) == 1);
    CHECK(rt_http_target((const uint8_t *)"http://10.0.0.1:80", 18, (const uint8_t *)"p", 1) < 0);
    CHECK(rt_http_target((const uint8_t *)"http://127.0.0.1:80", 19, (const uint8_t *)"p", 1) == 0);

    test_files();
    test_account();
    test_render();
    printf("%d checks, %d failed\n", ran, failed);
    return failed != 0;
}
