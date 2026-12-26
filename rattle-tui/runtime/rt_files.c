/* The files under the working directory, for @ mentions.
 *
 * Nearest folders come first. The walk stops at a number of files, of entries and at a
 * time limit, so a huge tree costs one short pause at most. Links to folders are not
 * followed, so it can't loop. */
#include "rt.h"
#include <dirent.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

#define MAX_FILES 2000
#define MAX_ENTRIES 40000
#define MAX_MS 60

typedef struct {
    char **at;
    size_t len, cap;
} List;

static Buf found; /* the folder itself, then one path a line */

static void add(List *l, char *s) {
    if (l->len == l->cap) {
        l->cap = l->cap ? l->cap * 2 : 64;
        l->at = realloc(l->at, l->cap * sizeof *l->at);
        if (!l->at) abort();
    }
    l->at[l->len++] = s;
}

static int by_name(const void *a, const void *b) { return strcmp(*(char *const *)a, *(char *const *)b); }

static int skipped(const char *name) {
    static const char *const names[] = {".", "..", ".git", "node_modules", "target", ".hg", ".svn", ".venv", "__pycache__"};
    for (size_t i = 0; i < sizeof names / sizeof *names; i++)
        if (strcmp(name, names[i]) == 0) return 1;
    for (const char *c = name; *c; c++)
        if ((unsigned char)*c < 32 || *c == 127) return 1; /* it can't be shown or typed */
    return 0;
}

static char *join(const char *dir, const char *name) {
    size_t a = strlen(dir), b = strlen(name);
    char *s = malloc(a + b + 2);
    if (!s) abort();
    memcpy(s, dir, a);
    if (a) s[a++] = '/';
    memcpy(s + a, name, b + 1);
    return s;
}

size_t files_scan(const char *root) {
    found.len = 0;
    char *full = realpath(root, NULL);
    if (!full) return 0;
    buf_str(&found, full);
    int64_t until = rt_now_ms() + MAX_MS;
    size_t files = 0, entries = 0;
    List dirs = {0};
    add(&dirs, join("", ""));
    for (size_t d = 0; d < dirs.len && files < MAX_FILES && entries < MAX_ENTRIES && rt_now_ms() < until; d++) {
        char *path = join(full, dirs.at[d]);
        DIR *dir = opendir(path);
        free(path);
        if (!dir) continue;
        List names = {0};
        size_t subdirs = dirs.len;
        struct dirent *e;
        while (entries < MAX_ENTRIES && (e = readdir(dir))) {
            entries++;
            if (skipped(e->d_name)) continue;
            int type = e->d_type;
            struct stat st;
            if (type == DT_UNKNOWN || type == DT_LNK) {
                if (fstatat(dirfd(dir), e->d_name, &st, 0) != 0) continue;
                type = S_ISREG(st.st_mode) ? DT_REG : S_ISDIR(st.st_mode) && type == DT_UNKNOWN ? DT_DIR : DT_LNK;
            }
            if (type == DT_REG) add(&names, join(dirs.at[d], e->d_name));
            else if (type == DT_DIR) add(&dirs, join(dirs.at[d], e->d_name));
        }
        closedir(dir);
        if (names.len) qsort(names.at, names.len, sizeof *names.at, by_name);
        if (dirs.len > subdirs) qsort(dirs.at + subdirs, dirs.len - subdirs, sizeof *dirs.at, by_name);
        for (size_t i = 0; i < names.len; i++) {
            if (files < MAX_FILES) {
                buf_put(&found, "\n", 1);
                buf_str(&found, names.at[i]);
                files++;
            }
            free(names.at[i]);
        }
        free(names.at);
    }
    for (size_t i = 0; i < dirs.len; i++) free(dirs.at[i]);
    free(dirs.at);
    free(full);
    return found.len;
}

/* Look again, and return how many bytes rt_files_take has. */
size_t rt_files_scan(void) { return files_scan("."); }

size_t rt_files_take(uint8_t *out, size_t cap) {
    size_t n = found.len < cap ? found.len : cap;
    if (n) memcpy(out, found.ptr, n);
    return n;
}
