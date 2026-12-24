// Android's packaged files, direct Linux system calls, and OpenGL ES on macOS OpenGL. Included by loader.c.
#include <dirent.h>
#include <OpenGL/OpenGL.h>
#include <OpenGL/gl.h>

// ---------------------------------------------------------------- packaged files (the assets folder)
static char asset_dir[1024];
typedef struct { FILE *f; int64_t len; char path[1200]; } Asset;
static int asset_path(char *out, size_t n, const char *name) { return !strstr(name, "..") && snprintf(out, n, "%s/%s", asset_dir, name) < (int)n; }
static void *as_manager(void *e, void *o) { return asset_dir; }
// The player's own friends file, or the one that came with the game. A changed file is picked up by friends_update (java.h).
static struct timespec friends_seen;
static const char *friends_file(struct stat *s) {
    static __thread char p[1200]; snprintf(p, sizeof p, "%sfriends.json", data_dir); if (!stat(p, s)) return p;
    snprintf(p, sizeof p, "%s/rules/friends.json", asset_dir); return stat(p, s) ? 0 : p;
}
static Asset *as_open(void *m, const char *name, int mode) {
    Asset *a = calloc(1, sizeof *a); struct stat s;
    if (!strcmp(name, "rules/friends.json") && friends_file(&s) && (a->f = fopen(friends_file(&s), "rb"))) { strlcpy(a->path, friends_file(&s), sizeof a->path); a->len = s.st_size; friends_seen = s.st_mtimespec; return a; }
    if (asset_path(a->path, sizeof a->path, name) && !stat(a->path, &s) && S_ISREG(s.st_mode) && (a->f = fopen(a->path, "rb"))) { a->len = s.st_size; return a; }
    free(a); return 0;
}
static int as_read(Asset *a, void *b, size_t n) { size_t r = fread(b, 1, n, a->f); return !r && ferror(a->f) ? -1 : (int)r; }
static int64_t as_seek(Asset *a, int64_t o, int w) { return fseeko(a->f, o, w) ? -1 : ftello(a->f); }
static int64_t as_len(Asset *a) { return a->len; }
static void as_close(Asset *a) { fclose(a->f); free(a); }
static int as_fd(Asset *a, int64_t *start, int64_t *len) { *start = 0; *len = a->len; return open(a->path, O_RDONLY); }
typedef struct { DIR *d; char path[1200], name[256]; } AssetDir;
static AssetDir *as_opendir(void *m, const char *name) { AssetDir *d = calloc(1, sizeof *d); if (asset_path(d->path, sizeof d->path, name)) d->d = opendir(d->path); return d; }
static const char *as_next(AssetDir *d) { // files only, as on Android
    struct dirent *e; while (d->d && (e = readdir(d->d))) if (e->d_type == DT_REG) { strlcpy(d->name, e->d_name, sizeof d->name); return d->name; }
    return 0;
}
static void as_closedir(AssetDir *d) { if (d->d) closedir(d->d); free(d); }

typedef struct { uint64_t ino; int64_t off; uint16_t len; uint8_t type; char name[256]; } ADirent; // Android's folder entry
static ADirent *a_readdir(DIR *d) {
    static _Thread_local ADirent a; struct dirent *e = readdir(d); if (!e) return 0;
    a = (ADirent){ .ino = e->d_ino, .len = sizeof a, .type = e->d_type }; strlcpy(a.name, e->d_name, sizeof a.name); return &a;
}
static int a_scandir(const char *p, ADirent ***out, int (*keep)(const ADirent *), int (*cmp)(const void *, const void *)) {
    AT(p); DIR *d = opendir(p); if (!d) return -1; ADirent **l = 0, *e; int n = 0;
    while ((e = a_readdir(d))) if (!keep || keep(e)) { l = realloc(l, (n + 1) * sizeof *l); l[n] = malloc(sizeof **l); *l[n++] = *e; }
    closedir(d); if (cmp && n) qsort(l, n, sizeof *l, cmp); *out = l; return n;
}
static int a_alphasort(const ADirent **a, const ADirent **b) { return strcmp((*a)->name, (*b)->name); }

// ---------------------------------------------------------------- direct Linux system calls (patched to a trap by load())
int __ulock_wait(uint32_t op, void *addr, uint64_t value, uint32_t timeout_us);
int __ulock_wake(uint32_t op, void *addr, uint64_t value);
static int64_t linux_call(int nr, uint64_t *x) {
    if (nr == 98) { // futex
        int op = x[1] & 0x7f;
        if (op == 0 || op == 9) {
            const struct timespec *t = (void *)x[3]; uint64_t us = 0;
            if (t) { us = t->tv_sec * 1000000ULL + t->tv_nsec / 1000; if (op == 9) { struct timespec now; clock_gettime(x[1] & 256 ? CLOCK_REALTIME : CLOCK_MONOTONIC, &now); uint64_t c = now.tv_sec * 1000000ULL + now.tv_nsec / 1000; us = us > c ? us - c : 0; } if (!us) us = 1; }
            if (*(_Atomic uint32_t *)x[0] != (uint32_t)x[2]) return -11;
            if (__ulock_wait(1, (void *)x[0], (uint32_t)x[2], us > 0xffffffff ? 0xffffffff : (uint32_t)us) >= 0) return 0;
            return errno == ETIMEDOUT ? -110 : errno == EINTR ? -4 : -11;
        }
        if (op == 1 || op == 10) return __ulock_wake(1 | (x[2] > 1 ? 0x100 : 0), (void *)x[0], 0) < 0 ? 0 : 1;
    }
    if (nr == 178) return a_gettid();
    if (nr == 82) return fsync((int)x[0]) ? -errno : 0;
    if (nr == 278) { arc4random_buf((void *)x[0], x[1]); return (int64_t)x[1]; }
    if (nr == 113) return a_clock_gettime((int)x[0], (void *)x[1]) ? -errno : 0;
    dprintf(2, "loader: game made Linux system call %d, which is not provided yet\n", nr); _exit(3);
}

// ---------------------------------------------------------------- graphics
static void gl_shaderSource(GLuint sh, GLsizei n, const char *const *src, const GLint *len) { // phone shader text -> desktop shader text
    size_t total = 128; for (int i = 0; i < n; i++) total += len && len[i] >= 0 ? (size_t)len[i] : strlen(src[i]);
    static const char head[] = "#version 120\n#define lowp\n#define mediump\n#define highp\n#define samplerExternalOES sampler2D\n";
    char *t = malloc(total + sizeof head); strcpy(t, head); char *body = t + sizeof head - 1, *p = body;
    for (int i = 0; i < n; i++) { size_t l = len && len[i] >= 0 ? (size_t)len[i] : strlen(src[i]); memcpy(p, src[i], l); p += l; } *p = 0;
    while ((p = strstr(body, "#version")) || (p = strstr(body, "#extension GL_OES_EGL_image_external"))) p[0] = p[1] = '/';
    for (p = body; (p = strstr(p, "precision ")); ) { char *e = strchr(p, ';'); if (!e) break; memset(p, ' ', e - p + 1); p = e; }
    glShaderSource(sh, 1, (const GLchar *const *)&t, 0); free(t);
}
static void *gl_map(GLenum t, GLenum access) { return glMapBuffer(t, access); }
static GLboolean gl_unmap(GLenum t) { return glUnmapBuffer(t); }
static void *gl_proc(const char *name) {
    char b[128]; strlcpy(b, name, sizeof b); void *p = dlsym(RTLD_DEFAULT, b);
    if (!p) { size_t l = strlen(b); if (l > 3 && !strcmp(b + l - 3, "OES")) { b[l - 3] = 0; p = dlsym(RTLD_DEFAULT, strstr(b, "VertexArray") ? strcat(b, "APPLE") : b); } }
    return p;
}
