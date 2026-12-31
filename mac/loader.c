// Loads the Android libgame.so into a native macOS arm64 process and runs game code from it.
// Build and run: see README.md
#include <sys/file.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
#include <stdarg.h>
#include <stdatomic.h>
#include <errno.h>
#include <fcntl.h>
#include <unistd.h>
#include <dlfcn.h>
#include <signal.h>
#include <math.h>
#include <time.h>
#include <pthread.h>
#include <wchar.h>
#include <xlocale.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <sys/sysctl.h>
#include <libkern/OSCacheControl.h>
#include <dirent.h>
#define APP_NAME "com.square_enix.android_googleplay.FFBEWW"

typedef struct { uint8_t id[16]; uint16_t type, machine; uint32_t ver; uint64_t entry, phoff, shoff; uint32_t flags; uint16_t ehsize, phentsize, phnum, shentsize, shnum, shstrndx; } Ehdr;
typedef struct { uint32_t type, flags; uint64_t off, vaddr, paddr, filesz, memsz, align; } Phdr;
typedef struct { uint32_t name; uint8_t info, other; uint16_t shndx; uint64_t value, size; } Sym;
typedef struct { uint64_t off, info; int64_t addend; } Rela;

static uint8_t *base; static Sym *symtab; static char *strtab; static uint32_t nsyms;
static Phdr *phdrs; static int phnum;

// ---------------------------------------------------------------- variadic calls
// Android passes variable arguments in registers, macOS passes them on the stack, so the
// format string is read to rebuild the argument list the way macOS expects it.
typedef struct { uint64_t x[8]; struct { double d, pad; } q[8]; uint64_t *stack; uint64_t pad; } Regs;
typedef struct { uint64_t *stack; uint8_t *gr_top, *vr_top; int gr_offs, vr_offs; } AndroidVaList;
typedef struct { uint64_t *gp, *gp_end, *stack; uint8_t *fp, *fp_end; } Args;

static uint64_t next_gp(Args *a) { return a->gp < a->gp_end ? *a->gp++ : *a->stack++; }
static uint64_t next_fp(Args *a) { if (a->fp < a->fp_end) { uint64_t v = *(uint64_t *)a->fp; a->fp += 16; return v; } return *a->stack++; }
static Args from_regs(Regs *r, int fixed) { return (Args){ r->x + fixed, r->x + 8, r->stack, (uint8_t *)r->q, (uint8_t *)(r->q + 8) }; }
static Args from_va(AndroidVaList *v) { return (Args){ (uint64_t *)(v->gr_top + v->gr_offs), (uint64_t *)v->gr_top, v->stack, v->vr_top + v->vr_offs, v->vr_top }; }

#define MAXARGS 64
static va_list marshal(const char *f, Args a, int scan, uint64_t *out) {
    int n = 0;
    for (; *f; f++) {
        if (*f != '%') continue;
        if (*++f == '%') continue;
        int skip = 0, longd = 0;
        if (scan && *f == '*') { skip = 1; f++; }
        while (*f && strchr("-+ #0123456789.*hlqjztL'", *f)) {
            if (*f == '*' && n < MAXARGS) out[n++] = next_gp(&a);
            if (*f == 'L') longd = 1;
            f++;
        }
        if (!*f) break;
        if (scan && *f == '[') { f++; if (*f == '^') f++; if (*f == ']') f++; while (*f && *f != ']') f++; if (!*f) f--; }
        if (skip) continue;
        if (longd) { fprintf(stderr, "loader: long double format not supported\n"); abort(); }
        if (n == MAXARGS) { fprintf(stderr, "loader: too many format arguments\n"); abort(); }
        out[n++] = !scan && strchr("aAeEfFgG", *f) ? next_fp(&a) : next_gp(&a);
    }
    return (va_list)out;
}
// Each entry saves the argument registers and hands them to impl_<name>.
#define VARIADIC(name) \
    long impl_##name(Regs *r) __asm__("_impl_" #name); \
    __attribute__((naked)) static void tramp_##name(void) { __asm__( \
        "sub sp, sp, #0xe0\n stp x0, x1, [sp]\n stp x2, x3, [sp, #0x10]\n stp x4, x5, [sp, #0x20]\n stp x6, x7, [sp, #0x30]\n" \
        "stp q0, q1, [sp, #0x40]\n stp q2, q3, [sp, #0x60]\n stp q4, q5, [sp, #0x80]\n stp q6, q7, [sp, #0xa0]\n" \
        "add x9, sp, #0xe0\n str x9, [sp, #0xc0]\n stp x29, x30, [sp, #0xd0]\n mov x0, sp\n bl _impl_" #name "\n" \
        "ldp x29, x30, [sp, #0xd0]\n add sp, sp, #0xe0\n ret\n"); } \
    long impl_##name(Regs *r)
#define ARGS(fixed, fmt, scan) uint64_t buf[MAXARGS]; va_list ap = marshal((const char *)(fmt), from_regs(r, fixed), scan, buf)
#define VARGS(fmt, scan) uint64_t buf[MAXARGS]; va_list ap = marshal(fmt, from_va(v), scan, buf)

VARIADIC(printf)   { ARGS(1, r->x[0], 0); return vprintf((char *)r->x[0], ap); }
VARIADIC(fprintf)  { ARGS(2, r->x[1], 0); return vfprintf((FILE *)r->x[0], (char *)r->x[1], ap); }
VARIADIC(sprintf)  { ARGS(2, r->x[1], 0); return vsprintf((char *)r->x[0], (char *)r->x[1], ap); }
VARIADIC(snprintf) { ARGS(3, r->x[2], 0); return vsnprintf((char *)r->x[0], r->x[1], (char *)r->x[2], ap); }
VARIADIC(sscanf)   { ARGS(2, r->x[1], 1); return vsscanf((char *)r->x[0], (char *)r->x[1], ap); }
VARIADIC(alog)     { ARGS(3, r->x[2], 0); fprintf(stderr, "[%s] ", (char *)r->x[1]); vfprintf(stderr, (char *)r->x[2], ap); return fputc('\n', stderr); }
VARIADIC(aassert)  { ARGS(3, r->x[2], 0); fprintf(stderr, "assert %s [%s] ", (char *)r->x[0], (char *)r->x[1]); if (r->x[2]) vfprintf(stderr, (char *)r->x[2], ap); abort(); }
#define PATHMAX 4096
static char data_dir[1024];
static const char *mac_path(const char *p, char *b) { // the app's folder on the phone is data/ here
    static const char app[] = "/data/data/" APP_NAME "/files"; size_t n = sizeof app - 1;
    if (strncmp(p, app, n) || (p[n] && p[n] != '/') || snprintf(b, PATHMAX, "%s%s", data_dir, p + n + (p[n] == '/')) >= PATHMAX) return p;
    return b;
}
static int app_name_file(void) { int p[2]; if (pipe(p)) return -1; write(p[1], APP_NAME, sizeof APP_NAME); close(p[1]); return p[0]; }
#define AT(p) char b[PATHMAX]; p = mac_path(p, b)
static FILE *p_fopen(const char *p, const char *m) { AT(p); return fopen(p, m); }
static int p_access(const char *p, int m) { AT(p); return access(p, m); }
static int p_mkdir(const char *p, mode_t m) { AT(p); return mkdir(p, m); }
static int p_remove(const char *p) { AT(p); return remove(p); }
static int p_chmod(const char *p, mode_t m) { AT(p); return chmod(p, m); }
static void *p_opendir(const char *p) { AT(p); return opendir(p); }
static char *p_realpath(const char *p, char *o) { AT(p); return realpath(p, o); }
static int p_rename(const char *p, const char *q) { char c[PATHMAX]; q = mac_path(q, c); AT(p); return rename(p, q); }
static int open_flags(int f) { // Linux arm64 flag values -> macOS
    int o = f & 3;
    if (f & 0100) o |= O_CREAT; if (f & 0200) o |= O_EXCL; if (f & 01000) o |= O_TRUNC; if (f & 02000) o |= O_APPEND;
    if (f & 04000) o |= O_NONBLOCK; if (f & 040000) o |= O_DIRECTORY; if (f & 0100000) o |= O_NOFOLLOW; if (f & 02000000) o |= O_CLOEXEC;
    return o;
}
VARIADIC(open) { char b[PATHMAX]; if (!strcmp((char *)r->x[0], "/proc/self/cmdline")) return app_name_file(); return open(mac_path((char *)r->x[0], b), open_flags((int)r->x[1]), (int)r->x[2]); }
static int a_open2(const char *p, int f) { char b[PATHMAX]; if (!strcmp(p, "/proc/self/cmdline")) return app_name_file(); return open(mac_path(p, b), open_flags(f)); }
static int a_vsnprintf(char *d, size_t n, const char *f, AndroidVaList *v) { VARGS(f, 0); return vsnprintf(d, n, f, ap); }
static int a_vsprintf(char *d, const char *f, AndroidVaList *v) { VARGS(f, 0); return vsprintf(d, f, ap); }
static int a_vfprintf(FILE *d, const char *f, AndroidVaList *v) { VARGS(f, 0); return vfprintf(d, f, ap); }
static int a_vasprintf(char **d, const char *f, AndroidVaList *v) { VARGS(f, 0); return vasprintf(d, f, ap); }
static int a_vsscanf(const char *s, const char *f, AndroidVaList *v) { VARGS(f, 1); return vsscanf(s, f, ap); }
static int a_vsnprintf_chk(char *d, size_t n, int fl, size_t cap, const char *f, AndroidVaList *v) { if (n > cap) abort(); return a_vsnprintf(d, n, f, v); }
static int a_vsprintf_chk(char *d, int fl, size_t cap, const char *f, AndroidVaList *v) { int n = a_vsnprintf(d, cap, f, v); if (n >= 0 && (size_t)n >= cap) abort(); return n; }
static int a_vprint(int pri, const char *tag, const char *f, AndroidVaList *v) { VARGS(f, 0); fprintf(stderr, "[%s] ", tag); vfprintf(stderr, f, ap); return fputc('\n', stderr); }
static int a_log_write(int pri, const char *tag, const char *s) { return fprintf(stderr, "[%s] %s\n", tag, s); }

// ---------------------------------------------------------------- threads
// Android's lock types are smaller than macOS's, so theirs only stores a pointer to ours.
typedef struct { _Atomic int init; int room[5]; } Lock;
// Android only aligns locks to 4 bytes; the pointer needs 8.
#define REAL(h) ((_Atomic(void *) *)(((uint64_t)(h) + 11) & ~7ULL))
static pthread_mutex_t *mtx(Lock *h) {
    void *p = atomic_load(REAL(h));
    if (p) return p;
    pthread_mutex_t *m = malloc(sizeof *m); pthread_mutexattr_t a; pthread_mutexattr_init(&a);
    int t = atomic_load(&h->init) >> 14 & 3; // normal, recursive, errorcheck
    pthread_mutexattr_settype(&a, t == 1 ? PTHREAD_MUTEX_RECURSIVE : t == 2 ? PTHREAD_MUTEX_ERRORCHECK : PTHREAD_MUTEX_NORMAL);
    pthread_mutex_init(m, &a); pthread_mutexattr_destroy(&a);
    if (atomic_compare_exchange_strong(REAL(h), &p, m)) return m;
    pthread_mutex_destroy(m); free(m); return p;
}
static pthread_cond_t *cnd(Lock *h) {
    void *p = atomic_load(REAL(h)); if (p) return p;
    pthread_cond_t *c = malloc(sizeof *c); pthread_cond_init(c, 0);
    if (atomic_compare_exchange_strong(REAL(h), &p, c)) return c;
    pthread_cond_destroy(c); free(c); return p;
}
static pthread_rwlock_t *rwl(Lock *h) {
    void *p = atomic_load(REAL(h)); if (p) return p;
    pthread_rwlock_t *l = malloc(sizeof *l); pthread_rwlock_init(l, 0);
    if (atomic_compare_exchange_strong(REAL(h), &p, l)) return l;
    pthread_rwlock_destroy(l); free(l); return p;
}
static int linux_err(int e) { return e == ETIMEDOUT ? 110 : e == EDEADLK ? 35 : e; }
static int m_init(Lock *h, long *attr) { memset(h, 0, sizeof *h); atomic_store(&h->init, attr ? (int)(*attr & 3) << 14 : 0); return 0; }
static int m_destroy(Lock *h) { void *p = atomic_exchange(REAL(h), 0); if (p) { pthread_mutex_destroy(p); free(p); } return 0; }
static int m_lock(Lock *h) { return linux_err(pthread_mutex_lock(mtx(h))); }
static int m_trylock(Lock *h) { return pthread_mutex_trylock(mtx(h)); }
static int m_unlock(Lock *h) { return pthread_mutex_unlock(mtx(h)); }
static int ma_init(long *a) { *a = 0; return 0; }
static int ma_settype(long *a, int t) { *a = t; return 0; }
static int ok(void) { return 0; }
static int c_init(Lock *h, void *a) { memset(h, 0, sizeof *h); return 0; }
static int c_destroy(Lock *h) { void *p = atomic_exchange(REAL(h), 0); if (p) { pthread_cond_destroy(p); free(p); } return 0; }
static int c_signal(Lock *h) { return pthread_cond_signal(cnd(h)); }
static int c_broadcast(Lock *h) { return pthread_cond_broadcast(cnd(h)); }
static int c_wait(Lock *h, Lock *m) { return pthread_cond_wait(cnd(h), mtx(m)); }
static int c_timedwait(Lock *h, Lock *m, const struct timespec *t) { return linux_err(pthread_cond_timedwait(cnd(h), mtx(m), t)); }
static int r_init(Lock *h, void *a) { memset(h, 0, sizeof *h); return 0; }
static int r_destroy(Lock *h) { void *p = atomic_exchange(REAL(h), 0); if (p) { pthread_rwlock_destroy(p); free(p); } return 0; }
static int r_rd(Lock *h) { return pthread_rwlock_rdlock(rwl(h)); }
static int r_wr(Lock *h) { return pthread_rwlock_wrlock(rwl(h)); }
static int r_un(Lock *h) { return pthread_rwlock_unlock(rwl(h)); }
static int t_create(pthread_t *t, void *attr, void *(*fn)(void *), void *arg) {
    pthread_attr_t a; pthread_attr_init(&a); pthread_attr_setstacksize(&a, 1 << 20); // shortcut: Android's attributes are ignored, read them if a thread needs detaching or a bigger stack
    int e = pthread_create(t, &a, fn, arg); pthread_attr_destroy(&a); return e;
}
static int t_getsched(pthread_t t, int *policy, int *priority) { *policy = 0; *priority = 0; return 0; } // Linux default, matching attributes being ignored above
static int k_create(int *k, void (*d)(void *)) { pthread_key_t key; int e = pthread_key_create(&key, d); *k = (int)key; return e; }
static int k_delete(int k) { return pthread_key_delete(k); }
static void *k_get(int k) { return pthread_getspecific(k); }
static int k_set(int k, void *v) { return pthread_setspecific(k, v); }
static int once(_Atomic int *o, void (*fn)(void)) {
    int s = 0;
    if (atomic_compare_exchange_strong(o, &s, 1)) { fn(); atomic_store(o, 2); }
    else while (atomic_load(o) != 2) usleep(50);
    return 0;
}

// ---------------------------------------------------------------- small libc differences
typedef struct { uint64_t dev, ino; uint32_t mode, nlink, uid, gid; uint64_t rdev, p1; int64_t size; int32_t blksize, p2; int64_t blocks, at, atn, mt, mtn, ct, ctn; uint32_t u[2]; } AStat;
static void to_astat(const struct stat *s, AStat *a) {
    memset(a, 0, sizeof *a); a->dev = s->st_dev; a->ino = s->st_ino; a->mode = s->st_mode; a->nlink = s->st_nlink; a->uid = s->st_uid; a->gid = s->st_gid;
    a->size = s->st_size; a->blksize = s->st_blksize; a->blocks = s->st_blocks; a->at = s->st_atimespec.tv_sec; a->mt = s->st_mtimespec.tv_sec; a->ct = s->st_ctimespec.tv_sec;
}
static int a_stat(const char *p, AStat *a) { AT(p); struct stat s; int e = stat(p, &s); if (!e) to_astat(&s, a); return e; }
static int a_fstat(int f, AStat *a) { struct stat s; int e = fstat(f, &s); if (!e) to_astat(&s, a); return e; }
static int a_clock_gettime(int c, struct timespec *t) { return clock_gettime(c == 0 ? CLOCK_REALTIME : c == 2 ? CLOCK_PROCESS_CPUTIME_ID : c == 3 ? CLOCK_THREAD_CPUTIME_ID : CLOCK_MONOTONIC, t); }
static int a_gettimeofday(int64_t *t, void *zone) { struct timeval v; gettimeofday(&v, 0); t[0] = v.tv_sec; t[1] = v.tv_usec; return 0; } // Android's microseconds are 8 bytes wide
// macOS's conversion state is 128 bytes and Android's is 8, so the game's own is never passed on.
// shortcut: a character split over two calls is not joined, keep a state per caller if text from streams looks wrong
static size_t a_mbrlen(const char *s, size_t n, void *st) { mbstate_t m = {0}; return mbrlen(s, n, &m); }
static size_t a_mbrtowc(wchar_t *w, const char *s, size_t n, void *st) { mbstate_t m = {0}; return mbrtowc(w, s, n, &m); }
static size_t a_mbsrtowcs(wchar_t *w, const char **s, size_t n, void *st) { mbstate_t m = {0}; return mbsrtowcs(w, s, n, &m); }
static size_t a_mbsnrtowcs(wchar_t *w, const char **s, size_t k, size_t n, void *st) { mbstate_t m = {0}; return mbsnrtowcs(w, s, k, n, &m); }
static size_t a_wcrtomb(char *s, wchar_t w, void *st) { mbstate_t m = {0}; return wcrtomb(s, w, &m); }
static size_t a_wcsnrtombs(char *d, const wchar_t **s, size_t k, size_t n, void *st) { mbstate_t m = {0}; return wcsnrtombs(d, s, k, n, &m); }
static void *a_mmap(void *p, size_t n, int prot, int fl, int fd, off_t o) { return mmap(p, n, prot, (fl & 0x1f) | (fl & 0x20 ? MAP_ANON : 0), fd, o); }
static long a_sysconf(int n) {
    switch (n) { case 0x27: case 0x28: return getpagesize(); case 0x60: case 0x61: return sysconf(n == 0x60 ? _SC_NPROCESSORS_CONF : _SC_NPROCESSORS_ONLN); }
    fprintf(stderr, "loader: sysconf(%d) not handled\n", n); return -1;
}
static void *a_memalign(size_t al, size_t n) { void *p = 0; return posix_memalign(&p, al < 8 ? 8 : al, n) ? 0 : p; }
static void a_sincos(double x, double *s, double *c) { __sincos(x, s, c); }
static void a_sincosf(float x, float *s, float *c) { __sincosf(x, s, c); }
static void *a_memrchr(const void *s, int c, size_t n) { const uint8_t *p = s; while (n--) if (p[n] == (uint8_t)c) return (void *)(p + n); return 0; }
static unsigned long a_getauxval(unsigned long t) { return t == 16 ? 0xff : t == 6 ? (unsigned long)getpagesize() : 0; } // AT_HWCAP: fp, simd, aes, pmull, sha1, sha2, crc32
static int a_gettid(void) { uint64_t t; pthread_threadid_np(0, &t); return (int)t; }
static locale_t a_newlocale(int mask, const char *name, locale_t old) { return newlocale(LC_ALL_MASK, "C", 0); } // Android only has the C locale
static long a_syscall(long n) { if (n == 178) return a_gettid(); fprintf(stderr, "loader: syscall(%ld) not handled\n", n); errno = 78; return -1; }
static size_t a_strlen_chk(const char *s, size_t n) { return strlen(s); }
static char *a_strchr_chk(const char *s, int c, size_t n) { return strchr(s, c); }
static char *a_strrchr_chk(const char *s, int c, size_t n) { return strrchr(s, c); }
static ssize_t a_read_chk(int f, void *b, size_t n, size_t cap) { if (n > cap) abort(); return read(f, b, n); }
static char *a_strncpy_chk2(char *d, const char *s, size_t n, size_t dc, size_t sc) { if (n > dc) abort(); return strncpy(d, s, n); }
typedef struct { uint64_t addr; const char *name; const Phdr *ph; uint16_t n; uint64_t adds, subs, tls, tlsd; } DlInfo;
static int a_dl_iterate_phdr(int (*cb)(DlInfo *, size_t, void *), void *d) { // lets the game's own C++ exceptions unwind
    DlInfo i = { (uint64_t)base, "libgame.so", phdrs, (uint16_t)phnum, 1 }; return cb(&i, sizeof i, d);
}
static void *a_dlopen(const char *n, int f) { fprintf(stderr, "loader: dlopen(%s) refused\n", n ? n : "null"); return 0; }
static uint64_t stack_guard = 0x5a17c0de00c0ffee;
static FILE android_sF[3]; _Static_assert(sizeof(FILE) == 152, "the game steps through these in Android's size");

#include "android.h"
#include "java.h"
#include "sound.h"
#include "window.h"
#include "stream.h"
#include "registers.h"

static const struct { const char *name; void *fn; } shims[] = {
#define S(n, f) { n, (void *)(f) }
#define V(n) { #n, (void *)tramp_##n }
    V(printf), V(fprintf), V(sprintf), V(snprintf), V(sscanf), V(open), S("__open_2", a_open2),
    S("__android_log_print", tramp_alog), S("__android_log_assert", tramp_aassert), S("__android_log_vprint", a_vprint), S("__android_log_write", a_log_write),
    S("vsnprintf", a_vsnprintf), S("vsprintf", a_vsprintf), S("vfprintf", a_vfprintf), S("vasprintf", a_vasprintf), S("vsscanf", a_vsscanf),
    S("__vsnprintf_chk", a_vsnprintf_chk), S("__vsprintf_chk", a_vsprintf_chk),
    S("pthread_mutex_init", m_init), S("pthread_mutex_destroy", m_destroy), S("pthread_mutex_lock", m_lock), S("pthread_mutex_trylock", m_trylock), S("pthread_mutex_unlock", m_unlock),
    S("pthread_mutexattr_init", ma_init), S("pthread_mutexattr_settype", ma_settype), S("pthread_mutexattr_destroy", ok),
    S("pthread_cond_init", c_init), S("pthread_cond_destroy", c_destroy), S("pthread_cond_signal", c_signal), S("pthread_cond_broadcast", c_broadcast), S("pthread_cond_wait", c_wait), S("pthread_cond_timedwait", c_timedwait),
    S("pthread_rwlock_init", r_init), S("pthread_rwlock_destroy", r_destroy), S("pthread_rwlock_rdlock", r_rd), S("pthread_rwlock_wrlock", r_wr), S("pthread_rwlock_unlock", r_un),
    S("pthread_create", t_create), S("pthread_key_create", k_create), S("pthread_key_delete", k_delete), S("pthread_getspecific", k_get), S("pthread_setspecific", k_set), S("pthread_once", once),
    S("pthread_getschedparam", t_getsched), S("setpriority", ok), /* per-thread priority: macOS decides */ S("pthread_attr_init", ok), S("pthread_attr_setschedparam", ok), S("pthread_attr_setschedpolicy", ok),
    S("stat", a_stat), S("fstat", a_fstat), S("clock_gettime", a_clock_gettime), S("gettimeofday", a_gettimeofday),
    S("mbrlen", a_mbrlen), S("mbrtowc", a_mbrtowc), S("mbsrtowcs", a_mbsrtowcs), S("mbsnrtowcs", a_mbsnrtowcs), S("wcrtomb", a_wcrtomb), S("wcsnrtombs", a_wcsnrtombs),
    S("mmap", a_mmap), S("sysconf", a_sysconf), S("memalign", a_memalign),
    S("sincos", a_sincos), S("sincosf", a_sincosf), S("memrchr", a_memrchr), S("getauxval", a_getauxval), S("gettid", a_gettid), S("syscall", a_syscall),
    // shortcut: the game's signal handlers are ignored so ours can report crashes, bridge them if a feature needs one
    S("sigaction", ok), S("sigprocmask", ok), S("sigfillset", ok), S("sigdelset", ok), S("signal", ok), S("newlocale", a_newlocale), S("__errno", __error),
    S("__strlen_chk", a_strlen_chk), S("__strchr_chk", a_strchr_chk), S("__strrchr_chk", a_strrchr_chk), S("__read_chk", a_read_chk), S("__strncpy_chk2", a_strncpy_chk2),
    S("dl_iterate_phdr", a_dl_iterate_phdr), S("dlopen", a_dlopen), S("readdir", a_readdir), S("scandir", a_scandir), S("alphasort", a_alphasort),
    S("fopen", p_fopen), S("access", p_access), S("mkdir", p_mkdir), S("remove", p_remove), S("chmod", p_chmod), S("opendir", p_opendir), S("realpath", p_realpath), S("rename", p_rename), S("__stack_chk_guard", &stack_guard), S("__sF", android_sF), S("__cxa_atexit", ok), S("__cxa_finalize", ok),
    S("AAssetManager_fromJava", as_manager), S("AAssetManager_open", as_open), S("AAssetManager_openDir", as_opendir), S("AAssetDir_getNextFileName", as_next), S("AAssetDir_close", as_closedir),
    S("AAsset_read", as_read), S("AAsset_seek", as_seek), S("AAsset_getLength", as_len), S("AAsset_getLength64", as_len), S("AAsset_close", as_close), S("AAsset_openFileDescriptor", as_fd), S("AAsset_openFileDescriptor64", as_fd),
    S("glShaderSource", gl_shaderSource), S("glMapBufferOES", gl_map), S("glUnmapBufferOES", gl_unmap), S("eglGetProcAddress", gl_proc), S("slCreateEngine", sl_create),
#define I(n) S(#n, &n)
    I(SL_IID_ENGINE), I(SL_IID_PLAY), I(SL_IID_VOLUME), I(SL_IID_BUFFERQUEUE), I(SL_IID_ANDROIDSIMPLEBUFFERQUEUE), I(SL_IID_SEEK), I(SL_IID_PREFETCHSTATUS), I(SL_IID_METADATAEXTRACTION),
};
// Differ between Android and macOS and are not bridged yet: stop with a clear message instead of misbehaving.
static const char *unbridged[] = { "fcntl", "ioctl", "syslog", "swprintf", "execl", 
    "raise", "kill", "getsockopt", "setsockopt", "socket", "socketpair", "bind", "connect", "accept", "getaddrinfo", "freeaddrinfo", "getnameinfo", "getsockname", "getpeername", "recvfrom", "sendto",
    "tcgetattr", "tcsetattr", "strtold", "strtold_l", "wcstold", "localeconv", "sem_init", "sem_wait", "sem_post", "sem_destroy", "select", "poll", "clock_nanosleep", "madvise", "fork", "system",
    "setlocale", "getpwuid_r", "gethostbyname", "statfs", "inet_ntop", "inet_pton", 0 };

static const char **missing_names; static int nmissing;
__attribute__((used)) static void missing(uint64_t i) __asm__("_missing_import");
static void missing(uint64_t i) { fprintf(stderr, "loader: game called '%s', which is not provided yet\n", missing_names[i]); fflush(0); _exit(3); }
#define STUBS (1 << 16)
static uint32_t *page;
static void *stub_for(const char *name) { // a tiny function that reports its own name
    static int n;
    if (n * 4 >= STUBS) { fprintf(stderr, "loader: too many placeholders\n"); exit(1); }
    if (!page) page = mmap(0, STUBS, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANON, -1, 0);
    missing_names = realloc(missing_names, (nmissing + 1) * sizeof *missing_names); missing_names[nmissing] = name;
    uint32_t *s = page + n; uint64_t f = (uint64_t)missing;
    s[0] = 0xd2800000 | (uint32_t)nmissing << 5;                               // movz x0, #index
    for (int i = 0; i < 4; i++) s[1 + i] = (i ? 0xf2800010 : 0xd2800010) | i << 21 | (uint32_t)(f >> 16 * i & 0xffff) << 5; // x16 = missing
    s[5] = 0xd61f0200; s[6] = s[7] = 0; n += 8; nmissing++;                   // br x16
    return s;
}
static void *import(const char *name, int weak) {
    static struct { const char *n; void *p; } cache[1024]; static int nc;
    for (int i = 0; i < nc; i++) if (!strcmp(cache[i].n, name)) return cache[i].p;
    void *p = 0; int bad = 0;
    for (size_t i = 0; i < sizeof shims / sizeof *shims && !p; i++) if (!strcmp(shims[i].name, name)) p = shims[i].fn;
    for (const char **u = unbridged; *u; u++) if (!strcmp(*u, name)) bad = 1;
    if (!p && !bad) p = dlsym(RTLD_DEFAULT, name);
    if (!p && weak) return 0;
    if (!p) p = stub_for(name);
    cache[nc].n = name; cache[nc++].p = p; return p;
}

static void *sym(const char *name) {
    for (uint32_t i = 0; i < nsyms; i++) if (symtab[i].shndx && !strcmp(strtab + symtab[i].name, name)) return base + symtab[i].value;
    fprintf(stderr, "loader: %s not in the game file\n", name); exit(1);
}
static uint64_t resolve(uint32_t i) {
    Sym *s = symtab + i; if (!strcmp(strtab + s->name, "_ZThn16_N18SupportSelectScene11initConnectEv")) return (uint64_t)support_connect; // java.h
    if (!strcmp(strtab + s->name, "_ZThn16_N18SupportSelectScene11updateEventEv")) return (uint64_t)support_update;
    if (!strcmp(strtab + s->name, "_ZN12MailTopScene11initConnectEv")) return (uint64_t)mail_connect;
    if (!strcmp(strtab + s->name, "_ZN21ReinforcementResponse15readParamCommonEPKcS1_")) return (uint64_t)friend_field;
    if (!strcmp(strtab + s->name, "_ZN35ReinforcementVisionCardInfoResponse15readParamCommonEPKcS1_")) return (uint64_t)card_field;
    if (!strcmp(strtab + s->name, "_ZN18FriendUnitInfoList12updateObjectEP14FriendUnitInfo")) return (uint64_t)friend_add;
    if (!strcmp(strtab + s->name, "_ZN17MissionEndRequest10createBodyEv")) return (uint64_t)mission_end;
    if (!strcmp(strtab + s->name, "_ZN13FriendRequest10createBodyEv")) return (uint64_t)friend_request;
    if (!strcmp(strtab + s->name, "_ZN13FriendRequest12getRequestIDEv")) return (uint64_t)friend_request_id;
    if (!strcmp(strtab + s->name, "_ZN13FriendRequest12getEncodeKeyEv")) return (uint64_t)friend_request_key;
    if (!strcmp(strtab + s->name, "_ZN13FriendRequest6getUrlEv")) return (uint64_t)friend_request_url;
    return s->shndx ? (uint64_t)base + s->value : (uint64_t)import(strtab + s->name, s->info >> 4 == 2);
}

#define LINUX_TRAP 0xd4209800 // brk #0x4c0
// macOS clears register x18 at any time. Each instruction using it jumps to a detour that keeps it in thread memory.
#define DETOUR 14
static void fix_x18(uint32_t *out) {
    pthread_key_t key; if (pthread_key_create(&key, 0)) { fprintf(stderr, "loader: no thread slot left\n"); exit(1); }
    for (size_t i = 0; i < sizeof x18_uses / sizeof *x18_uses; i++, out += DETOUR) {
        uint32_t *at = (uint32_t *)(base + x18_uses[i].at), t = x18_uses[i].t, s = x18_uses[i].s, *p = out;
        if (*at != x18_uses[i].old) { fprintf(stderr, "loader: registers.h does not match this game file, run fix_registers.py\n"); exit(1); }
#define JUMP(to) (0x14000000 | ((uint32_t)((uint32_t *)(to) - p) & 0x3ffffff))
        uint32_t load = 0xf9400000 | (uint32_t)key << 10 | s << 5 | t, store = load & ~(1u << 22), save_t = 0xf81f83e0 | t, save_s = 0xf81f03e0 | s, get_t = save_t | 1 << 22, get_s = save_s | 1 << 22;
        *p++ = save_t; *p++ = save_s; *p++ = 0xd53bd060 | s; // s = thread memory
        if (x18_uses[i].kind == 2) { uint64_t v = (uint64_t)base + x18_uses[i].target; for (int k = 0; k < 3; k++) *p++ = (k ? 0xf2800000 : 0xd2800000) | k << 21 | (uint32_t)(v >> 16 * k & 0xffff) << 5 | t; *p++ = store; }
        else if (x18_uses[i].kind == 1) { *p++ = load; *p++ = x18_uses[i].now | 4 << 5; *p++ = get_t; *p++ = get_s; *p = JUMP(at + 1); p++; } // the test skips to the lines below
        else { *p++ = load; *p++ = x18_uses[i].now; *p++ = store; }
        *p++ = get_t; *p++ = get_s; *p = JUMP(x18_uses[i].kind == 1 ? (void *)(base + x18_uses[i].target) : (void *)(at + 1));
        p = at; *at = JUMP(out);
    }
}

static int init_index = -1;
static void crashed(int sig, siginfo_t *si, void *uc) {
    ucontext_t *u = uc;
    if (sig == SIGTRAP && *(uint32_t *)u->uc_mcontext->__ss.__pc == LINUX_TRAP) {
        int e = errno; u->uc_mcontext->__ss.__x[0] = linux_call((int)u->uc_mcontext->__ss.__x[8], u->uc_mcontext->__ss.__x); u->uc_mcontext->__ss.__pc += 4; errno = e; return;
    }
    uint64_t pc = u->uc_mcontext->__ss.__pc, lr = u->uc_mcontext->__ss.__lr;
    dprintf(2, "loader: signal %d at address %p, code 0x%llx (file 0x%llx), called from file 0x%llx, startup function %d\n", sig, si->si_addr, pc, pc - (uint64_t)base, lr - (uint64_t)base, init_index);
    _exit(4);
}

static void load(const char *path) {
    const size_t detours = (sizeof x18_uses / sizeof *x18_uses * DETOUR * 4 + 0x3fff) & ~0x3fffULL;
    int fd = open(path, O_RDONLY); struct stat st;
    if (fd < 0 || fstat(fd, &st)) { perror(path); exit(1); }
    uint8_t *f = mmap(0, st.st_size, PROT_READ, MAP_PRIVATE, fd, 0);
    if (f == MAP_FAILED) { perror("mmap"); exit(1); }
    Ehdr *e = (Ehdr *)f;
    if (memcmp(e->id, "\177ELF\2\1", 6) || e->machine != 183) { fprintf(stderr, "%s is not an arm64 Android library\n", path); exit(1); }
    Phdr *ph = (Phdr *)(f + e->phoff); uint64_t end = 0; Phdr *dyn = 0;
    for (int i = 0; i < e->phnum; i++) { if (ph[i].type == 1 && ph[i].vaddr + ph[i].memsz > end) end = ph[i].vaddr + ph[i].memsz; if (ph[i].type == 2) dyn = ph + i; }
    end = (end + 0x3fff) & ~0x3fffULL; base = mmap(0, end + detours, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANON, -1, 0);
    if (base == MAP_FAILED || !dyn) { fprintf(stderr, "could not reserve memory\n"); exit(1); }
    for (int i = 0; i < e->phnum; i++) if (ph[i].type == 1) memcpy(base + ph[i].vaddr, f + ph[i].off, ph[i].filesz);
    phdrs = (Phdr *)(base + e->phoff); phnum = e->phnum;

    uint64_t d[64] = {0};
    for (uint64_t *p = (uint64_t *)(base + dyn->vaddr); p[0]; p += 2) if (p[0] < 64) d[p[0]] = p[1];
    strtab = (char *)base + d[5]; symtab = (Sym *)(base + d[6]); nsyms = ((uint32_t *)(base + d[4]))[1];
    struct { uint64_t off, size; } tabs[2] = { { d[7], d[8] }, { d[23], d[2] } }; long nrel = 0;
    for (int t = 0; t < 2; t++) for (Rela *r = (Rela *)(base + tabs[t].off), *q = (Rela *)((uint8_t *)r + tabs[t].size); r < q; r++, nrel++) {
        uint64_t *w = (uint64_t *)(base + r->off);
        switch ((uint32_t)r->info) {
            case 1027: *w = (uint64_t)base + r->addend; break;
            case 257: case 1025: case 1026: *w = resolve(r->info >> 32) + r->addend; break;
            default: fprintf(stderr, "loader: relocation type %u not handled\n", (uint32_t)r->info); exit(1);
        }
    }
    // Android keeps thread data at tpidr_el0; macOS keeps it at tpidrro_el0. Point the game at the macOS one.
    moogles(end); long patched = 0; fix_x18((uint32_t *)(base + end));
    if (mprotect(base + end, detours, PROT_READ | PROT_EXEC)) { perror("mprotect"); exit(1); } sys_icache_invalidate(base + end, detours);
    for (int i = 0; i < e->phnum; i++) if (ph[i].type == 1 && ph[i].flags & 1) {
        for (uint32_t *w = (uint32_t *)(base + ph[i].vaddr), *q = (uint32_t *)((uint8_t *)w + ph[i].filesz); w < q; w++) if ((*w & 0xffffffe0) == 0xd53bd040) { *w |= 0x20; patched++; } else if (*w == 0xd4000001) *w = LINUX_TRAP;
        if (mprotect(base + ph[i].vaddr, (ph[i].filesz + 0x3fff) & ~0x3fffULL, PROT_READ | PROT_EXEC)) { perror("mprotect"); exit(1); }
        sys_icache_invalidate(base + ph[i].vaddr, ph[i].filesz);
    }
    if (page) { if (mprotect(page, STUBS, PROT_READ | PROT_EXEC)) { perror("mprotect"); exit(1); } sys_icache_invalidate(page, STUBS); }
    printf("loaded: %ld relocations, %ld thread reads patched, %d imports not provided yet\n", nrel, patched, nmissing);
    if (getenv("LIST_MISSING")) for (int i = 0; i < nmissing; i++) printf("  %s\n", missing_names[i]);
    void (**init)(int, char **, char **) = (void *)(base + d[25]); int n = (int)(d[27] / 8);
    char *none[] = { 0 };
    for (init_index = 0; init_index < n; init_index++) if ((uint64_t)init[init_index] > 1) init[init_index](0, none, none);
    init_index = -1; printf("startup: all %d startup functions ran\n", n);
    munmap(f, st.st_size); close(fd);
}

static Obj *app_class; static void *touch_fn[3];
static void touched(int what, float x, float y) {
    if (what != 1) { ((void (*)(void *, void *, int, float, float, float))touch_fn[what])(ENV, app_class, 0, x, y, 0); return; }
    static Obj *id, *xs, *ys; if (!id) { id = obj('i', "[I", 0, 1); xs = obj('f', "[F", 0, 1); ys = obj('f', "[F", 0, 1); id->held = xs->held = ys->held = 1; }
    memcpy(xs->data, &x, 4); memcpy(ys->data, &y, 4); ((void (*)(void *, void *, Obj *, Obj *, Obj *, float))touch_fn[1])(ENV, app_class, id, xs, ys, 0);
}

// For testing: follows a growing file of "tap x y", "drag x y x2 y2", "type text", "wait frames" and "shot name" lines, in the game's 640 x 1136 units.
static void follow_script(FILE *f, int w, int h) {
    static float x, y, dx, dy; static int left, pause; char l[256], name[128]; float a, b, c, d; float k = w / 640.0f;
    if (left) { x += dx; y += dy; touched(--left ? 1 : 2, x * k, y * k); if (!left) pause = 5; return; }
    if (pause) { pause--; return; }
    long at = ftell(f); clearerr(f); if (!fgets(l, sizeof l, f)) return; if (!strchr(l, '\n')) { fseek(f, at, SEEK_SET); return; }
    if (sscanf(l, "tap %f %f", &a, &b) == 2) { x = a; y = b; dx = dy = 0; left = 4; touched(0, x * k, y * k); }
    else if (sscanf(l, "drag %f %f %f %f", &a, &b, &c, &d) == 4) { x = a; y = b; left = 20; dx = (c - a) / left; dy = (d - b) / left; touched(0, x * k, y * k); }
    else if (sscanf(l, "type %127[^\n]", name) == 1) window_type(name);
    else if (!strncmp(l, "close", 5)) window_close();
    else if (sscanf(l, "wait %f", &a) == 1) pause = (int)a;
    else if (sscanf(l, "shot %127s", name) == 1) { window_save(name, w, h); window_page_save("page.png"); printf("[script] saved %s\n", name); }
}

int main(int argc, char **argv) {
    if (argc == 3 && !strcmp(argv[1], "qr")) { stream_code(argv[2]); return 0; }
    if (argc != 2) { fprintf(stderr, "usage: loader libgame.so\n"); return 1; }
    setvbuf(stdout, 0, _IONBF, 0);
    setvbuf(stdin, 0, _IONBF, 0); android_sF[0] = *stdin; android_sF[1] = *stdout; android_sF[2] = *stderr; // the PNG code, for one, prints warnings here
    struct sigaction sa = { .sa_sigaction = crashed, .sa_flags = SA_SIGINFO | SA_ONSTACK };
    static uint8_t alt[65536]; stack_t ss = { .ss_sp = alt, .ss_size = sizeof alt }; sigaltstack(&ss, 0);
    int sigs[] = { SIGSEGV, SIGBUS, SIGILL, SIGTRAP, SIGABRT, SIGALRM }; for (int i = 0; i < 6; i++) sigaction(sigs[i], &sa, 0);
    char here[900]; if (!getcwd(here, sizeof here)) { perror("getcwd"); return 1; }
    snprintf(asset_dir, sizeof asset_dir, "%s/assets", here); snprintf(data_dir, sizeof data_dir, "%s/data/", here); mkdir(data_dir, 0755);
    char lock[1100]; snprintf(lock, sizeof lock, "%s.lock", data_dir); int held = open(lock, O_CREAT | O_RDWR, 0644); // kept until exit
    if (held < 0 || flock(held, LOCK_EX | LOCK_NB)) { fprintf(stderr, "loader: the game is already open with this save\n"); return 1; }
    if (access(asset_dir, R_OK)) { fprintf(stderr, "no assets folder here, see README.md\n"); return 1; }
    java_init(); sound_init(); load(argv[1]);
    // Known answers, worked out by hand from the decompiled code.
    float lv = ((float (*)(int))sym("_ZN10BattleCalc21getLevelMagnificationEi"))(50);
    printf("BattleCalc::getLevelMagnification(50) = %g (expected 1.5)\n", lv);
    double pc = ((double (*)(double, float))sym("_ZN11CommonUtils11calcPercentEdf"))(200.0, 25.0f);
    printf("CommonUtils::calcPercent(200, 25) = %g (expected 50)\n", pc);
    if (lv != 1.5f || pc != 50.0) return 1;

    // The scrambling must match the server's: this value comes from its own cbc_encrypt(key16("4foXVwWd"), b"hello", double_pad=True).
    if (strcmp(cstr(scramble("hello", "4foXVwWd", "dZMjkk8gFDzKHlsx")), "Z7LUA1Nfl5Lks0uO0QXyMOMtX+Pkaa8EXoKznEL8EQM=") || strcmp(cstr(unscramble_text("Z7LUA1Nfl5Lks0uO0QXyMOMtX+Pkaa8EXoKznEL8EQM=", "4foXVwWd", "dZMjkk8gFDzKHlsx")), "hello")) { fprintf(stderr, "scrambling self-check failed\n"); return 1; }

    // The same steps the Android app takes when it opens.
    int w, h; window_open(&w, &h, touched); screen_h = h; printf("window: %d x %d pixels, %s, OpenGL %s\n", w, h, glGetString(GL_RENDERER), glGetString(GL_VERSION));
    Obj *cls = app_class = obj('c', "app", 0, 0); char apk[1100]; snprintf(apk, sizeof apk, "%s/app.apk", here);
    int ver = ((int (*)(void *, void *))sym("JNI_OnLoad"))(vm_table, 0); printf("JNI_OnLoad = 0x%x\n", ver);
    ((void *(*)(void *, void *))sym("Java_org_cocos2dx_lib_Cocos2dxActivity_getGLContextAttrs"))(ENV, cls);
    ((void (*)(void *, void *, void *))sym("Java_org_cocos2dx_lib_Cocos2dxHelper_nativeSetApkPath"))(ENV, cls, str(apk));
    ((void (*)(void *, void *, void *, void *))sym("Java_org_cocos2dx_lib_Cocos2dxHelper_nativeSetContext"))(ENV, cls, obj('o', "android/content/Context", 0, 0), asset_dir);
    printf("starting the client\n");
    ((void (*)(void *, void *, int, int))sym("Java_org_cocos2dx_lib_Cocos2dxRenderer_nativeInit"))(ENV, cls, w, h);
    printf("client started: its start function returned\n");
    void (*render)(void *, void *) = sym("Java_org_cocos2dx_lib_Cocos2dxRenderer_nativeRender");
    touch_fn[0] = sym("Java_org_cocos2dx_lib_Cocos2dxRenderer_nativeTouchesBegin"); touch_fn[1] = sym("Java_org_cocos2dx_lib_Cocos2dxRenderer_nativeTouchesMove"); touch_fn[2] = sym("Java_org_cocos2dx_lib_Cocos2dxRenderer_nativeTouchesEnd");
    const char *shots = getenv("SHOTS"); int every = shots ? atoi(shots) : 0; // save a picture every n frames
    const char *script = getenv("SCRIPT"); FILE *steps = script ? fopen(script, "r") : 0;
    const char *port = getenv("WEB"); if (port) { window_awake(1); stream_open(atoi(port), getenv("WEB_KEY"), touched, w, h); }
    pthread_set_qos_class_self_np(QOS_CLASS_USER_INTERACTIVE, 0); // or macOS lets sleeps run late
    int *speed = (int *)(base + 0x4710000); if (*speed == 1) *speed = 3; // battles: what the button in them switches between 1 and 3, kept until the game closes
    calls++; // from here on, each frame's Java objects are freed at its end
    for (int f = 1; window_events(); f++) {
        if (steps) follow_script(steps, w, h);
        if (port) stream_touches();
        java_pending(); double t = CFAbsoluteTimeGetCurrent(); render(ENV, cls);
        if (every && f % every == 0) { char p[64]; mkdir("shots", 0755); snprintf(p, sizeof p, "shots/%05d.png", f); window_save(p, w, h); }
        double took = CFAbsoluteTimeGetCurrent() - t; if (took > 1) printf("[slow] frame %d took %.1f s\n", f, took);
        if (port) stream_frame();
        window_show_frame(); static double due; double now = CFAbsoluteTimeGetCurrent(); // a sleep that ran over makes the next one shorter
        due = due + frame_seconds < now - 0.05 ? now : due + frame_seconds; if (due > now) usleep((useconds_t)((due - now) * 1e6));
        objs_free(0);
    }
    fflush(0); _exit(0); // the game's threads are still running
}
