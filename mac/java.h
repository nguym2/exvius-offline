// Stand-in for Android's Java side (JNI). Included by loader.c.
#include <ctype.h>
#include <CommonCrypto/CommonCrypto.h>
#include <uuid/uuid.h>
#include <sys/param.h>
#include <sys/mount.h>
// Java methods are answered in java_call(). One with no answer stops the program with its name.
typedef struct Obj { char kind; char *cls; size_t len; uint8_t *data; struct Obj *next; atomic_int held; } Obj; // c class, s string, b bytes, i ints, f floats, a objects, o other
typedef struct { char *cls, *name, *sig; } Method;
typedef union { int64_t i; double d; Obj *o; } Val;
static void **env_table[1], *jni_fn[240], **vm_table[1], *vm_fn[8];
#define ENV ((void *)env_table)

// As on Android, what a call into the game creates is freed when that call returns, unless the game still holds it (held > 0).
// shortcut: objects made on the game's other threads outside such a call are kept, free them if memory grows during long play
static __thread Obj *live; static __thread int calls;
static void objs_free(Obj *until) { // everything made since "until" was the newest
    for (Obj **p = &live, *o; (o = *p) != until;) {
        if (o->held > 0) { p = &o->next; continue; }
        *p = o->next; if (o->kind == 'a') for (size_t i = 0; i < o->len; i++) { Obj *x = ((Obj **)o->data)[i]; if (x) x->held--; }
        free(o->cls); free(o->data); free(o);
    }
}
static Obj *obj(char kind, const char *cls, const void *data, size_t len) {
    Obj *o = calloc(1, sizeof *o); o->kind = kind; o->cls = strdup(cls); o->len = len;
    o->data = calloc(1, len * (kind == 'a' ? 8 : kind == 'i' || kind == 'f' ? 4 : 1) + 1);
    if (data) memcpy(o->data, data, len * (kind == 'a' ? 8 : kind == 'i' || kind == 'f' ? 4 : 1));
    if (calls) { o->next = live; live = o; }
    return o;
}
static Obj *str(const char *s) { return obj('s', "java/lang/String", s, strlen(s)); }
static const char *cstr(Obj *o) { return o ? (char *)o->data : ""; }
static void slashes(char *s) { for (; *s; s++) if (*s == '.') *s = '/'; }

#include "web.h"
#include "text.h"
#include "window.h"
#include <removefile.h>
#include <mach-o/dyld.h>
#include <crt_externs.h>
#include <libgen.h>
#include <spawn.h>
#include <sys/wait.h>
static void *sym(const char *name);
static int java_log, screen_h; static double frame_seconds = 1.0 / 60;

// Saved settings: one file per key in data/prefs. Keys never saved here fall back to the game data's own table.
static void pref_path(char *out, size_t n, const char *key) {
    size_t l = snprintf(out, n, "%sprefs/", data_dir);
    for (; *key; key++) { if (l + 4 > n) { fprintf(stderr, "loader: setting name too long\n"); exit(1); } l += isalnum((uint8_t)*key) || *key == '_' ? snprintf(out + l, n - l, "%c", *key) : snprintf(out + l, n - l, "%%%02x", (uint8_t)*key); }
}
static char *read_file(const char *path) { // whole file with a closing zero, or 0
    FILE *f = fopen(path, "rb"); if (!f) return 0; fseeko(f, 0, SEEK_END); size_t n = ftello(f); rewind(f);
    char *b = malloc(n + 1); n = fread(b, 1, n, f); b[n] = 0; fclose(f); return b;
}
static char *pref_get(const char *key) {
    if (!strcmp(key, "keyearly_bird_flag")) return strdup("9999999999"); // when the Early Bird offer was last seen: a date far ahead, so that it never opens by itself. The shop still has it
    char p[2048]; pref_path(p, sizeof p, key); char *v = read_file(p); if (v) return v;
    static char *table; if (!table && !(table = read_file("../game/static/client/shared_prefs/gamedata.xml"))) table = "";
    snprintf(p, sizeof p, "<string name=\"%s\">", key); char *a = strstr(table, p), *e = a ? strstr(a, "</string>") : 0;
    return e ? strndup(a + strlen(p), e - a - strlen(p)) : 0;
}
static void pref_set(const char *key, const char *val) { // write beside, then swap, so a crash never leaves half a file
    char p[2048], t[2060]; snprintf(p, sizeof p, "%sprefs", data_dir); mkdir(p, 0755); pref_path(p, sizeof p, key); if (!val) { unlink(p); return; } snprintf(t, sizeof t, "%s.new", p);
    FILE *f = fopen(t, "wb"); int bad = !f || fputs(val, f) < 0; if (f && fclose(f)) bad = 1;
    if (bad || rename(t, p)) { fprintf(stderr, "loader: could not save setting %s\n", key); exit(1); }
}

// Services that only exist on a phone: ads, analytics, store, social sign-in, notifications.
// Their calls do nothing and report "not available" / "not signed in".
static const char *phone_only[] = { "AppsFlyerWrapper", "FirebaseWrapper", "FbWrap", "GoogleLogin", "PlayGamesLogin", "GooglePlayLapis", "SgIronSrcManager", "sgTapjoyAd", "HelpshiftBridge",
    "StoreController", "PblManager", "GooglePlayBilling", "Cocos2dxEngineDataManager", "HashMap", "LinkedHashMap", 0 } /* the maps only carry data for these services */;
static const char *phone_only_methods[] = { "cancelAllLocalNotifications", "cancelLocalNotifications", "cancelNotification", "saveNotificationIds", "requestNotificationPermission", "tjSetUserId",
    "checkAccessibility", "getMacroToolRunningStatus", "checkMacroToolRunning", "stopCheckMacroToolRunning", "hideNavigationBar", "setViewGestureState", "setViewScaleTransform", "setKeepScreenOn", "enableDim", "disableDim", "createLocalNotification", "isNotificationIdAlreadyAdded", "trackPurchase", "shareUrl", "shareImage", "SendInvite", "getAdTrackingEnabled", "CheckAppInstalled", "launchNewApplication",
    "dispApplicationDetailsSetting", "dispRequestPermissionPopup",
    // Exvius Offline's raid ranking uploads battles to its author's website and its save manager is an Android screen: neither is offered here.
    "raidRunLabel", "raidSubmitRun", "raidSubmitted", "raidGift", "raidClaimState", "raidClaimReward", "raidRefresh", "raidRefreshResult", "raidDeviceMetadata", "raidBattleReplay", "raidBoard", "raidUpload",
    "raidAcknowledged", "raidFinished", "openBugReport", "openBugReportForError", "enableAccelerometer", "disableAccelerometer", "setAccelerometerInterval", "vibrate",
    "sendBacktrace", "logBacktrace", "addBacktraceBreadcrumb", "isBacktraceEnabled", 0 };
static int in_list(const char **l, const char *s) { for (; *l; l++) if (!strcmp(*l, s)) return 1; return 0; }

static const char B64[] = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
static char *to_base64(const uint8_t *in, size_t n) {
    char *o = malloc(n * 4 / 3 + 5), *p = o;
    for (size_t i = 0; i < n; i += 3) { uint32_t v = in[i] << 16 | (i + 1 < n ? in[i + 1] << 8 : 0) | (i + 2 < n ? in[i + 2] : 0); *p++ = B64[v >> 18]; *p++ = B64[v >> 12 & 63]; *p++ = i + 1 < n ? B64[v >> 6 & 63] : '='; *p++ = i + 2 < n ? B64[v & 63] : '='; }
    *p = 0; return o;
}
static size_t from_base64(const char *in, size_t n, uint8_t *out) {
    size_t m = 0; uint32_t v = 0; int bits = 0;
    for (size_t i = 0; i < n; i++) { const char *c = in[i] ? strchr(B64, in[i]) : 0; if (!c) continue; v = v << 6 | (uint32_t)(c - B64); if ((bits += 6) >= 8) out[m++] = v >> (bits -= 8); }
    return m;
}
// The game's text scrambling: AES-128, base64 outside, key filled up with zeros.
static void aes(CCOperation op, const char *key, const char *iv, const uint8_t *in, size_t n, uint8_t *out, size_t room, size_t *got) {
    char k[16] = { 0 }, v[16] = { 0 }; memcpy(k, key, strnlen(key, 16)); if (iv) memcpy(v, iv, strnlen(iv, 16));
    if (CCCrypt(op, kCCAlgorithmAES, kCCOptionPKCS7Padding | (iv ? 0 : kCCOptionECBMode), k, 16, v, in, n, out, room, got)) *got = 0;
}
static Obj *scramble(const char *text, const char *key, const char *iv) { // with iv the text is padded twice, as the app does
    size_t n = strlen(text), pad = iv ? 16 - n % 16 : 0, got; uint8_t *b = malloc(n + 64), *c = malloc(n + 64);
    memcpy(b, text, n); memset(b + n, (int)pad, pad); aes(kCCEncrypt, key, iv, b, n + pad, c, n + 64, &got);
    char *o = to_base64(c, got); Obj *r = str(o); free(b); free(c); free(o); return r;
}
static size_t unscramble(const char *b64, size_t n, const char *key, const char *iv, uint8_t *out) { // out needs n + 16 bytes
    uint8_t *raw = malloc(n + 16); size_t m = from_base64(b64, n, raw), got; aes(kCCDecrypt, key, iv, raw, m, out, n + 16, &got); free(raw);
    if (!got) return 0;
    int pad = (int8_t)out[got - 1]; if (pad > 0 && (size_t)pad <= got && (size_t)pad == 16 - (got - pad) % 16) return got - pad;
    return pad > 0 ? 0 : got; // same rule as the app: a wrong second padding gives empty text
}
static Obj *unscramble_text(const char *b64, const char *key, const char *iv) { size_t n = strlen(b64); uint8_t *o = malloc(n + 16); n = unscramble(b64, n, key, iv, o); Obj *r = obj('s', "java/lang/String", o, n); free(o); return r; }
static Obj *unscramble_table(const char *path, const char *key, const char *iv) { // one scrambled row per line, or a file that is already plain
    char *t = read_file(path); if (!t) { fprintf(stderr, "loader: game table missing: %s\n", path); return str(""); }
    char *p = t + strspn(t, "\r\n"); size_t first = strcspn(p, "\r\n");
    if (strspn(p, "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/=") < first) { Obj *r = str(t); free(t); return r; }
    uint8_t *o = malloc(strlen(t) + 32); size_t n = 0;
    for (p = t; *p;) { size_t l = strcspn(p, "\r\n"); if (n || p != t) o[n++] = '\n'; n += unscramble(p, l, key, iv, o + n); p += l; if (*p == '\r') p++; if (*p == '\n') p++; }
    Obj *r = obj('s', "java/lang/String", o, n); free(o); free(t); return r;
}
// ---------------------------------------------------------------- text entry and web pages, started from the window's loop
static struct { int open; char *title, *text; int max; } edit;
static uint8_t *page_fetch(const char *path, size_t *n, char **type) { // what a page inside the game loads
    char u[8300]; snprintf(u, sizeof u, "game://local%s", path); Web *w = web_open(u); web_run(w); uint8_t *b = 0; *n = 0; *type = web_get(w, "Content-Type");
    if (w->status == 200) { b = w->body; *n = w->nbody; w->body = 0; } web_free(w); return b;
}
static int page_link(const char *url) { return ((unsigned (*)(void *, void *, Obj *))sym("Java_com_square_1enix_android_1googleplay_FFBEWW_LapisJNI_webViewOnReceivedParam"))(ENV, 0, str(url)) & 1; }
static void typed(const char *s) { // keys while the game's own text field is open
    if (s) ((void (*)(void *, void *, Obj *))sym("Java_org_cocos2dx_lib_Cocos2dxRenderer_nativeInsertText"))(ENV, 0, str(s));
    else ((void (*)(void *, void *))sym("Java_org_cocos2dx_lib_Cocos2dxRenderer_nativeDeleteBackward"))(ENV, 0);
}
static void java_pending(void) { // called once per frame
    if (!edit.open) return; edit.open = 0; char *t = window_ask(edit.title, edit.text, edit.max); size_t n = strlen(t);
    ((void (*)(void *, void *, Obj *))sym("Java_org_cocos2dx_lib_Cocos2dxHelper_nativeSetEditTextDialogResult"))(ENV, 0, obj('b', "[B", t, n)); free(t);
}
static int inside_data(const char *p) { size_t n = strlen(data_dir); return !strncmp(p, data_dir, n) && p[n] && strcmp(p + n, "/") && !strstr(p, ".."); }

static Val java_call(Obj *self, Method *m, Val *a) {
    const char *cls = strrchr(m->cls, '/'), *n = m->name; cls = cls ? cls + 1 : m->cls; Val v = { 0 };
    if (java_log) { fprintf(stderr, "[java] %s.%s%s", cls, n, m->sig); if (m->sig[1] == 'L' && a[0].o && a[0].o->kind == 's') fprintf(stderr, " \"%.120s\"", cstr(a[0].o)); fputc('\n', stderr); }
#define IS(x) (!strcmp(n, x))
    if (IS("getClassLoader")) { v.o = obj('o', "java/lang/ClassLoader", 0, 0); return v; }
    if (IS("loadClass")) { v.o = obj('c', cstr(a[0].o), 0, 0); slashes(v.o->cls); return v; }
    if (IS("getContext") || IS("getApplicationContext")) { v.o = obj('o', "android/content/Context", 0, 0); return v; }
    if (IS("getAssets")) { v.o = obj('o', "android/content/res/AssetManager", 0, 0); return v; }
    if (IS("getCocos2dxWritablePath")) { v.o = str(data_dir); return v; }
    if (IS("getCurrentLanguage")) { v.o = str("en"); return v; }
    if (IS("getCountryCode")) { v.o = str("US"); return v; }
    if (IS("getCocos2dxPackageName")) { v.o = str(APP_NAME); return v; }
    if (IS("setAnimationInterval")) { frame_seconds = a[0].d; return v; }
    if (IS("getDPI")) { v.i = 160; return v; }
    if (IS("getSharedPrefString")) { char *s = pref_get(cstr(a[0].o)); v.o = str(s ? s : ""); free(s); return v; }
    if (IS("setSharedPrefString")) { pref_set(cstr(a[0].o), cstr(a[1].o)); return v; }
    // The game's own account slot on the phone, and this install's identity. Kept with the saved settings.
    if (IS("getNameFromAccount") || IS("getPasswordFromAccount")) { char *s = pref_get(IS("getNameFromAccount") ? "mac_account_name" : "mac_account_password"); v.o = str(s ? s : ""); free(s); return v; }
    if (IS("saveToAccount")) { pref_set("mac_account_name", cstr(a[0].o)); pref_set("mac_account_password", cstr(a[1].o)); return v; }
    if (IS("setUUID")) { pref_set("mac_uuid", cstr(a[0].o)); return v; }
    if (IS("getDeviceID") || IS("getAndroidId") || IS("getUUID")) { // made up once, then kept
        const char *k = IS("getUUID") ? "mac_uuid" : "mac_device_id"; char *s = pref_get(k), b[37]; uuid_t u;
        if (!s) { uuid_generate_random(u); uuid_unparse_lower(u, b); if (!IS("getUUID")) snprintf(b, sizeof b, "%08x%08x", arc4random(), arc4random()); pref_set(k, b); s = strdup(b); }
        v.o = str(s); free(s); return v;
    }
    // shortcut: the older scramble's exact mode is not documented; ECB is assumed, check it if the server ever has to read one
    if (IS("encodeCStringForBase64")) { v.o = scramble(cstr(a[0].o), cstr(a[1].o), 0); return v; }
    if (IS("encodeCStringForBase64WithNewCrypto")) { v.o = scramble(cstr(a[0].o), cstr(a[1].o), cstr(a[2].o)); return v; }
    if (IS("decodeCStringForBase64WithNewCrypto")) { v.o = unscramble_text(cstr(a[0].o), cstr(a[1].o), cstr(a[2].o)); return v; }
    if (IS("decodeFileForBase64WithNewCrypto")) { v.o = unscramble_table(cstr(a[0].o), cstr(a[1].o), cstr(a[2].o)); return v; }
    // Helpers of the Exvius Offline app (com.exvius.local), after its own Java source.
    if (IS("titleInsets")) { char b[80]; snprintf(b, sizeof b, "{\"top\":0,\"bottom\":0,\"height\":%d}", screen_h); v.o = str(b); return v; } // no notch
    if (IS("titleProfiles")) { // shortcut: one save profile, add switching when it is wanted
        char p[1100], *c, *n, *b; snprintf(p, sizeof p, "%sexvius/state/campaign.json", data_dir); c = read_file(p); n = c ? strstr(c, "\"handle_name\"") : 0; n = n ? strchr(n + 13, '"') : 0; size_t l = 0;
        if (n) for (n++; n[l] && n[l] != '"'; l++) if (n[l] == '\\' && n[l + 1]) l++;
        if (!l) { n = "New save"; l = 8; }
        asprintf(&b, "{\"name\":\"%.*s\",\"rows\":[{\"action\":\"switch\",\"id\":1,\"label\":\"%.*s\",\"active\":true}],\"new_id\":0}", (int)l, n, (int)l, n); v.o = str(b); free(b); free(c); return v;
    }
    if (IS("profileAction")) return v;
    static int asked; // shortcut: saves are managed in Finder, add the app's export and import when they are wanted
    if (IS("managementAction") || IS("openSaveTransfer")) { asked = IS("openSaveTransfer") || !strcmp(cstr(a[0].o), "open"); v.i = 1; return v; }
    if (IS("managementPoll")) { v.o = str(asked ? "{\"kind\":\"message\",\"title\":\"Manage saves\",\"text\":\"Your save is in the game's folder, under data/exvius/state. To back it up, close the game and copy the data/exvius/state and data/prefs folders.\"}" : ""); asked = 0; return v; }
    if (IS("uiTestSurfaceBounds")) { v.o = str(""); return v; } // only for the author's tests
    if (IS("materializedPath") || IS("materializeFile")) { // a file the game lacks: the server makes it from the game data
        int two = IS("materializeFile"); const char *from = cstr(a[0].o); char *url, *to; if (strstr(from, "..")) { if (!two) v.o = str(""); return v; }
        if (two) { url = strdup(from); to = strdup(cstr(a[1].o)); } else { asprintf(&url, "http://local/%s", from); asprintf(&to, "%s%s", data_dir, from); }
        struct stat st; int have = !two && !stat(to, &st) && st.st_size > 0;
        if (!have && !strncmp(to, data_dir, strlen(data_dir)) && !strstr(to, "..")) {
            Web *w = web_open(url); web_run(w);
            if (w->status == 200 && w->nbody) {
                for (char *q = to + strlen(data_dir); (q = strchr(q, '/')); *q++ = '/') { *q = 0; mkdir(to, 0755); }
                char *t; asprintf(&t, "%s.local", to); FILE *f = fopen(t, "wb"); have = f && fwrite(w->body, 1, w->nbody, f) == w->nbody; if (f && fclose(f)) have = 0; have = have && !rename(t, to); free(t);
            }
            web_free(w);
        }
        if (two) v.i = have; else v.o = str(have ? to : "");
        free(url); free(to); return v;
    }
    if (IS("raidMatchId")) { char b[37]; uuid_t u; uuid_generate_random(u); uuid_unparse_lower(u, b); v.o = str(b); return v; }
    if (!strcmp(cls, "DirectRules")) { // method, address, body, "Name: value" headers -> status, message, headers, body
        Web *w = web_open(cstr(a[1].o)); strlcpy(w->method, cstr(a[0].o), sizeof w->method); if (a[2].o && a[2].o->len) { w->send = malloc(a[2].o->len); memcpy(w->send, a[2].o->data, w->nsend = a[2].o->len); }
        web_run(w); const char *msg = w->status ? "OK" : "the game rules failed"; size_t m = strlen(msg), h = w->reply ? strlen(w->reply) : 0, n = 12 + m + h + w->nbody; uint8_t *b = malloc(n), *p = b;
#define PUT(x) (p[0] = (x) >> 24, p[1] = (x) >> 16, p[2] = (x) >> 8, p[3] = (x), p += 4)
        uint32_t st = w->status ? w->status : -1; PUT(st); PUT(m); memcpy(p, msg, m); p += m; PUT(h); memcpy(p, w->reply, h); p += h; memcpy(p, w->body, w->nbody);
        v.o = obj('b', "[B", b, n); free(b); web_free(w); return v;
    }
    // Text entry
    if (IS("showEditTextDialog")) { free(edit.title); free(edit.text); edit.title = strdup(cstr(a[0].o)); edit.text = strdup(cstr(a[1].o)); edit.max = (int)a[5].i; edit.open = 1; return v; }
    if (IS("openIMEKeyboard")) { window_keys(typed); return v; }
    if (IS("closeIMEKeyboard")) { window_keys(0); return v; }
    // Web pages inside the game
    if (IS("showWebView")) {
        Web *w = web_open(cstr(a[1].o)); const char *post = cstr(a[2].o); if (*post) { strcpy(w->method, "POST"); web_header(w, "Content-Type", "application/x-www-form-urlencoded"); w->send = (uint8_t *)strdup(post); w->nsend = strlen(post); }
        web_run(w); fprintf(stderr, "[page] %s %s -> %d, %zu bytes, at %g,%g size %g x %g\n", w->method, w->path, w->status, w->nbody, a[3].d, a[4].d, a[5].d, a[6].d);
        window_page(w->status == 200 ? (char *)w->body : "<body style='background:#012;color:#fff;font:16px sans-serif'>This page is not available offline.</body>", w->path, a[3].d, a[4].d, a[5].d, a[6].d, page_fetch, page_link); web_free(w); return v;
    }
    if (IS("setWebViewVisible")) { if (!a[0].i) window_page(0, 0, 0, 0, 0, 0, 0, 0); return v; }
    if (IS("isWebViewVisible")) { v.i = window_page_open(); return v; }
    if (IS("isWebViewInvisible")) { v.i = !window_page_open(); return v; }
    if (IS("getNetworkState")) { v.i = 1; return v; } // connected: requests are always answered
    if (IS("copyToClipboard")) { window_copy(cstr(a[0].o)); return v; }
    if (IS("showToasts")) { fprintf(stderr, "[message] %s\n", cstr(a[0].o)); return v; }
    if (IS("launchNewBrowser")) { fprintf(stderr, "loader: link not opened, the game is offline: %s\n", cstr(a[0].o)); return v; }
    if (IS("makeDirectory")) { v.i = inside_data(cstr(a[0].o)) && (!mkdir(cstr(a[0].o), 0755) || errno == EEXIST); return v; }
    if (IS("deleteFileOrDirectory")) { const char *p = cstr(a[0].o); fprintf(stderr, "loader: the game deletes %s\n", p); if (inside_data(p)) removefile(p, 0, REMOVEFILE_RECURSIVE); else fprintf(stderr, "loader: refused, it is outside the game's folder\n"); return v; }
    if (IS("killProcess")) { fflush(0); _exit(0); }
    if (IS("terminateProcess")) { fflush(0); _exit(0); }
    if (IS("deleteValueForKey")) { pref_set(cstr(a[0].o), 0); return v; }
    if (IS("getSDKVersion") && !strcmp(cls, "Cocos2dxHelper")) { v.i = 30; return v; } // Android 11
    if (IS("getVersion")) { v.o = str("9.0.0"); return v; }
    if (IS("openURL")) { fprintf(stderr, "loader: link not opened, the game is offline: %s\n", cstr(a[0].o)); return v; }
    if (IS("showDialog")) { fprintf(stderr, "[message] %s: %s\n", cstr(a[0].o), cstr(a[1].o)); return v; }
    if (IS("getFontSizeAccordingHeight")) { // the largest size whose letters fit
        float w, h = 0; int z = 1; while (z < 512) { text_measure("SghMNy", "", asset_dir, z, 0, 0, &w, &h); if (a[0].i - h <= 2) break; z++; } v.i = z; return v;
    }
    if (IS("getStringWithEllipsis")) { char *t = text_shorten(cstr(a[0].o), a[1].d, a[2].d); v.o = str(t); free(t); return v; }
    if (IS("computeLabelSize")) {
        float w, h; text_measure(cstr(a[0].o), cstr(a[1].o), asset_dir, (int)a[2].i, a[3].d, a[4].d, &w, &h);
        ((void (*)(void *, void *, float, float))sym("Java_org_cocos2dx_lib_Cocos2dxBitmap_onComputeLabelSizeFinished"))(ENV, 0, w, h); return v;
    }
    if (IS("createTextBitmapShadowStroke")) {
        TextJob j = { .text = cstr(a[0].o), .font = cstr(a[1].o), .assets = asset_dir, .size = (int)a[2].i, .line = a[3].d, .color = { (int)a[4].i, (int)a[5].i, (int)a[6].i, (int)a[7].i }, .align = (int)a[8].i, .w = (int)a[9].i, .h = (int)a[10].i,
            .shadow = (int)a[11].i, .dx = a[12].d, .dy = a[13].d, .blur = a[14].d, .opacity = a[15].d, .stroke = (int)a[16].i, .stroke_color = { (int)a[17].i, (int)a[18].i, (int)a[19].i, (int)a[20].i }, .stroke_size = a[21].d, .wrap = (int)a[22].i, .overflow = (int)a[23].i };
        int w, h; uint8_t *px = text_draw(&j, &w, &h); if (!px) return v;
        Obj *b = obj('b', "[B", px, (size_t)w * h * 4); free(px); ((void (*)(void *, void *, int, int, Obj *))sym("Java_org_cocos2dx_lib_Cocos2dxBitmap_nativeInitBitmapDC"))(ENV, 0, w, h, b);
        free(b->data); b->data = calloc(1, 1); b->len = 0; v.i = 1; return v;
    }
    if (IS("getAppVersion")) { v.o = str("9.0.0"); return v; }
    if (!strcmp(cls, "Cocos2dxHttpURLConnection")) {
        if (IS("createHttpURLConnection")) { Web *w = web_open(cstr(a[0].o)); v.o = obj('o', "java/net/HttpURLConnection", 0, 0); free(v.o->data); v.o->data = (void *)w; v.o->held = 1; return v; }
        Web *w = (Web *)a[0].o->data; char *s = 0;
        if (IS("setRequestMethod")) strlcpy(w->method, cstr(a[1].o), sizeof w->method);
        else if (IS("addRequestHeader")) web_header(w, cstr(a[1].o), cstr(a[2].o));
        else if (IS("sendRequest")) { free(w->send); w->send = malloc(a[1].o->len + 1); memcpy(w->send, a[1].o->data, w->nsend = a[1].o->len); }
        else if (IS("getResponseCode")) { web_run(w); v.i = w->status; if (java_log || w->status != 200) fprintf(stderr, "[web] %s %s -> %d, %zu bytes\n", w->method, w->path, w->status, w->nbody); }
        else if (IS("getResponseMessage")) { web_run(w); v.o = str(w->status == 200 ? "OK" : w->status == 206 ? "Partial Content" : w->status ? "Local game error" : "Local game failure"); }
        else if (IS("getResponseHeaders")) { web_run(w); char *h = strdup(w->reply ? w->reply : ""), *o = h; for (char *p = h; *p; p++) if (*p != '\r') *o++ = *p; *o = 0; asprintf(&s, "%s\n", h); free(h); v.o = str(s); }
        else if (IS("getResponseHeaderByKey")) { s = web_get(w, cstr(a[1].o)); v.o = s ? str(s) : 0; }
        else if (IS("getResponseHeaderByKeyInt")) { s = web_get(w, cstr(a[1].o)); v.i = s ? atoi(s) : 0; }
        else if (IS("getResponseContent")) { web_run(w); v.o = w->body ? obj('b', "[B", w->body, w->nbody) : 0; }
        else if (IS("disconnect")) web_clear(w);
        else if (!IS("connect") && !IS("setReadAndConnectTimeout") && !IS("setVerifySSL")) goto unknown; // nothing to do for these on a local connection
        free(s); return v;
    }
    if (IS("getDeviceModel")) { v.o = str("Mac"); return v; }
    if (IS("getABI")) { v.o = str("arm64-v8a"); return v; }
    if (IS("getDeviceStorageFreeSize")) { struct statfs f; v.i = statfs(data_dir, &f) ? 0 : (int64_t)f.f_bavail * f.f_bsize; return v; }
    if (IS("isBatteryCharging")) { v.i = 1; return v; }
    if (IS("getBatteryLevel")) { v.d = 1; return v; }
    size_t l = strlen(n);
    if (l > 9 && !strcmp(n + l - 6, "ForKey") && !strcmp(cls, "Cocos2dxHelper")) { // getIntegerForKey, setStringForKey, ...
        char t = n[3], b[64]; const char *key = cstr(a[0].o);
        if (*n == 'g') { char *s = pref_get(key); if (!s) return a[1]; if (t == 'S') v.o = str(s); else if (t == 'F' || t == 'D') v.d = atof(s); else v.i = atoll(s); free(s); return v; }
        if (t == 'S') pref_set(key, cstr(a[1].o)); else { if (t == 'F' || t == 'D') snprintf(b, sizeof b, "%.17g", a[1].d); else snprintf(b, sizeof b, "%lld", a[1].i); pref_set(key, b); }
        return v;
    }
    if (in_list(phone_only, cls) || in_list(phone_only_methods, n)) { if (strstr(m->sig, ")Ljava/lang/String;")) v.o = str(""); return v; }
unknown:
    fprintf(stderr, "loader: game called Java method '%s.%s%s', which is not provided yet\n", m->cls, n, m->sig); fflush(0); _exit(3);
}

static void read_args(const char *sig, Args *a, uint64_t *jv, Val *out) { // from a call's arguments (a) or a jvalue array (jv)
    int n = 0;
    for (const char *s = sig + 1; *s && *s != ')'; s++, n++) {
        if (n == 32) { fprintf(stderr, "loader: too many Java arguments\n"); abort(); }
        int fp = *s == 'F' || *s == 'D';
        uint64_t raw = jv ? jv[n] : fp ? next_fp(a) : next_gp(a);
        if (jv && *s == 'F') { float f; memcpy(&f, &raw, 4); out[n].d = f; }
        else if (fp) memcpy(&out[n].d, &raw, 8);
        else out[n].i = *s == 'I' ? (int32_t)raw : *s == 'Z' ? (uint8_t)raw : (int64_t)raw;
        while (*s == '[') s++;
        if (*s == 'L') while (*s != ';') s++;
    }
}
static Val invoke(Obj *self, Method *m, Args *a, uint64_t *jv) { Val v[32] = { 0 }; read_args(m->sig, a, jv, v); return java_call(self, m, v); }
static int64_t j_callV(void *e, Obj *o, Method *m, AndroidVaList *v) { Args a = from_va(v); return invoke(o, m, &a, 0).i; }
static int64_t j_callA(void *e, Obj *o, Method *m, uint64_t *jv) { return invoke(o, m, 0, jv).i; }
static double j_callDV(void *e, Obj *o, Method *m, AndroidVaList *v) { Args a = from_va(v); return invoke(o, m, &a, 0).d; }
static float j_callFV(void *e, Obj *o, Method *m, AndroidVaList *v) { return (float)j_callDV(e, o, m, v); }
VARIADIC(jcall) { Args a = from_regs(r, 3); return invoke((Obj *)r->x[1], (Method *)r->x[2], &a, 0).i; }
// Constructors and Java's own collections: enough to exist, their contents are only used by phone services.
static Obj *j_newV(void *e, Obj *c, Method *m, AndroidVaList *v) { return obj('o', c->cls, 0, 0); }
VARIADIC(jnew) { return (long)obj('o', ((Obj *)r->x[1])->cls, 0, 0); }

static int64_t j_field(void *e, Obj *o, Method *f) {
    if (java_log) fprintf(stderr, "[java] field %s.%s %s\n", f->cls, f->name, f->sig);
    fprintf(stderr, "loader: game read Java field '%s.%s %s', which is not provided yet\n", f->cls, f->name, f->sig); fflush(0); _exit(3);
}
static int j_version(void *e) { return 0x10006; }
static Obj *j_find(void *e, const char *n) { return obj('c', n, 0, 0); }
static Obj *j_class_of(void *e, Obj *o) { return obj('c', o->cls, 0, 0); }
static Method *j_method(void *e, Obj *c, const char *n, const char *s) { // each one is stored once, for good
    static struct Known { Method m; struct Known *next; } *known; static pthread_mutex_t lock = PTHREAD_MUTEX_INITIALIZER; pthread_mutex_lock(&lock);
    struct Known *k = known; while (k && (strcmp(k->m.name, n) || strcmp(k->m.cls, c->cls) || strcmp(k->m.sig, s))) k = k->next;
    if (!k) { k = malloc(sizeof *k); *k = (struct Known){ { strdup(c->cls), strdup(n), strdup(s) }, known }; known = k; }
    pthread_mutex_unlock(&lock); return &k->m;
}
static void *j_same(void *e, void *o) { return o; }
static Obj *j_hold(void *e, Obj *o) { if (o) o->held++; return o; }
static void j_release(void *e, Obj *o) { if (o) o->held--; }
static int j_equal(void *e, void *a, void *b) { return a == b; }
static void *j_null(void) { return 0; }
static Obj *j_newstr(void *e, const char *s) { return s ? str(s) : 0; }
static int j_len(void *e, Obj *o) { return (int)o->len; }
static const char *j_chars(void *e, Obj *o, uint8_t *copy) { if (copy) *copy = 0; o->held++; return (char *)o->data; } // until released
static size_t to_utf16(const uint8_t *s, uint16_t *o) { // returns the length; o may be 0
    size_t n = 0;
    while (*s) {
        uint32_t c = *s++; int more = c >= 0xf0 ? 3 : c >= 0xe0 ? 2 : c >= 0xc0 ? 1 : 0;
        if (more) for (c &= 0x3f >> more; more && (*s & 0xc0) == 0x80; more--) c = c << 6 | (*s++ & 0x3f);
        if (c >= 0x10000) { if (o) { o[n] = 0xd800 + ((c - 0x10000) >> 10); o[n + 1] = 0xdc00 + (c & 0x3ff); } n += 2; } else { if (o) o[n] = c; n++; }
    }
    return n;
}
static Obj *j_newstr16(void *e, const uint16_t *u, int n) {
    char *b = malloc((size_t)n * 3 + 1), *p = b;
    for (int i = 0; i < n; i++) {
        uint32_t c = u[i]; if (c >> 10 == 0x36 && i + 1 < n && u[i + 1] >> 10 == 0x37) c = 0x10000 + ((c & 0x3ff) << 10 | (u[++i] & 0x3ff));
        if (c < 0x80) *p++ = c;
        else { int more = c < 0x800 ? 1 : c < 0x10000 ? 2 : 3; *p++ = (0xff00 >> (more + 1) & 0xff) | c >> 6 * more; while (more--) *p++ = 0x80 | (c >> 6 * more & 0x3f); }
    }
    *p = 0; Obj *o = str(b); free(b); return o;
}
static int j_len16(void *e, Obj *o) { return (int)to_utf16(o->data, 0); }
static uint16_t *j_chars16(void *e, Obj *o, uint8_t *copy) { uint16_t *b = calloc(to_utf16(o->data, 0) + 1, 2); to_utf16(o->data, b); if (copy) *copy = 1; return b; }
static void j_free16(void *e, Obj *o, uint16_t *b) { free(b); }
static Obj *j_newbytes(void *e, int n) { return obj('b', "[B", 0, n); }
static Obj *j_newints(void *e, int n) { return obj('i', "[I", 0, n); }
static Obj *j_newfloats(void *e, int n) { return obj('f', "[F", 0, n); }
static Obj *j_newobjs(void *e, int n, Obj *c, Obj *init) { Obj *o = obj('a', "[Ljava/lang/Object;", 0, n); for (int i = 0; i < n; i++) ((Obj **)o->data)[i] = j_hold(e, init); return o; }
static Obj *j_getobj(void *e, Obj *a, int i) { if ((unsigned)i >= a->len) abort(); return ((Obj **)a->data)[i]; }
static void j_setobj(void *e, Obj *a, int i, Obj *v) { if ((unsigned)i >= a->len) abort(); j_release(e, ((Obj **)a->data)[i]); ((Obj **)a->data)[i] = j_hold(e, v); }
static void j_region(Obj *a, int s, int n, void *p, int set) {
    int w = a->kind == 'i' || a->kind == 'f' ? 4 : 1; if (s < 0 || n < 0 || (size_t)s + n > a->len) abort();
    if (set) memcpy(a->data + s * w, p, n * w); else memcpy(p, a->data + s * w, n * w);
}
static void j_getregion(void *e, Obj *a, int s, int n, void *p) { j_region(a, s, n, p, 0); }
static void j_setregion(void *e, Obj *a, int s, int n, void *p) { j_region(a, s, n, p, 1); }
static int j_vm(void *e, void **vm) { *vm = vm_table; return 0; }

static struct { char *name; void *fn; } natives[64]; static int nnatives;
static int j_register(void *e, Obj *c, struct { const char *name, *sig; void *fn; } *m, int n) {
    for (int i = 0; i < n; i++) { char b[256]; snprintf(b, sizeof b, "%s.%s", c->cls, m[i].name); if (nnatives == 64) abort(); natives[nnatives].name = strdup(b); natives[nnatives++].fn = m[i].fn; }
    return 0;
}
#include "places.h"
static char *place(int i) { return (char *)base + places[i].at; }
static int have(int from, int to) { // were these found in this very game file?
    for (int i = from; i <= to; i++) if (!places[i].at || (places[i].first && *(uint32_t *)place(i) != places[i].first)) return 0;
    return 1;
}
// Friends can be edited while the game runs. The game keeps the parsed file for good but builds its friend list from it on
// every request, so when the companion screen opens, and while it is open, a changed file is parsed and checked by the game's own code and put in the
// old one's place. The client then asks for the whole list again, as it does at login.
static int friends_update(void) { // 1 if there are new friends to fetch
    static int known = -1; struct stat s; const char *p = friends_file(&s);
    if (!p || !memcmp(&s.st_mtimespec, &friends_seen, sizeof friends_seen)) return 0;
    friends_seen = s.st_mtimespec;
    if (known < 0) known = have(FRIENDS_FIND, FRIENDS_RULES);
    char *rules = known ? *(char **)place(FRIENDS_RULES) : 0, key[24] = "\x18" "friends.json", *text = rules ? read_file(p) : 0; size_t n = text ? strlen(text) : 0; int good = 0;
    void **node = text ? ((void **(*)(void *, void *))place(FRIENDS_FIND))(rules + 48, key) : 0;
    if (node && node != (void **)(rules + 56)) {
        void *now = calloc(1, 88), *old = node[7], *list[3] = { 0 }; uint64_t str[3] = { (n + 1) | 1, n, (uint64_t)text }, why[3] = { 0 }; // a C++ string in the game's layout
        good = ((int (*)(void *, void *))place(FRIENDS_PARSE))(str, now) & 1; // shortcut: the replaced copy is kept, about 100 KB per edit
        if (good) { node[7] = now; good = ((int (*)(void *, void *))place(FRIENDS_CHECK))(list, why) & 1; if (!good) node[7] = old; }
        fprintf(stderr, good ? "[friends] updated from %s\n" : "[friends] change ignored, %s is not valid: %s\n", p, why[0] & 1 ? (char *)why[2] : (char *)why + 1);
    } else fprintf(stderr, "[friends] restart the game to use the changed friends\n");
    free(text); return good;
}
static void friends_fetch(char *scene) {
    void *r = ((void *(*)(size_t))sym("_Znwm"))(0x58); ((void (*)(void *, int))sym("_ZN27GetReinforcementInfoRequestC1Eb"))(r, 1);
    char *user = ((char *(*)(void))sym("_ZN9UserState6sharedEv"))(); ((void (*)(void *, int))sym("_ZN27GetReinforcementInfoRequest8setTabNoEi"))(r, *(int *)(user + 0xbc));
    scene[0x38c] = 1; ((void (*)(void *, void *))sym("_ZN9GameScene9accessPhpEP11RequestData"))(scene, r); // 1: wait for the answer before showing the list
}
static void support_connect(char *scene) { // stands in for the companion screen's own step for fetching what it needs
    if (friends_update()) friends_fetch(scene); // what the original sets up is redone after the answer
    else ((void (*)(void *))sym("_ZThn16_N18SupportSelectScene11initConnectEv"))(scene);
}
static void support_update(char *scene) { // stands in for what the companion screen does for each picture
    static void (*update)(void *); static int n; if (!update) update = sym("_ZThn16_N18SupportSelectScene11updateEventEv");
    if (++n % 30 == 0 && !((*(int (***)(void *))scene)[0x828 / 8](scene) & 1) && friends_update()) { // twice a second, but not while the list slides in
        *(int *)(scene + 0x6c4) = 1; friends_fetch(scene); return; // 1: draw the list again after the answer, as its own refresh button did
    }
    update(scene);
}
// The rules put every friend on the first tab of the companion screen (Favorite). The ids of random friends (players.py) end in
// the number of their tab, 1 to 5. A friend and its vision card each carry the tab.
static const char *tab_of(const char *id) { return strlen(id) == 9 && !strncmp(id, "93", 2) ? id + 8 : 0; }
static int card_field(void *reply, const char *key, const char *value) { // stands in for ReinforcementVisionCardInfoResponse::readParamCommon
    static int (*read)(void *, const char *, const char *); if (!read) read = sym("_ZN35ReinforcementVisionCardInfoResponse15readParamCommonEPKcS1_");
    if (!strcmp(key, "m3Wghr1j") && tab_of(value)) read(reply, "Y58ENcB4", tab_of(value));
    return read(reply, key, value);
}
static void friend_add(void *list, void ***friend) { // stands in for FriendUnitInfoList::updateObject: random friends are companions, but not on the friend list
    uint8_t *id = ((uint8_t *(*)(void *))(*friend)[0x640 / 8])(friend); // ReinforcementInfo::getFriendID, a C++ string
    if (!tab_of(*id & 1 ? *(char **)(id + 16) : (char *)id + 1)) ((void (*)(void *, void *))sym("_ZN18FriendUnitInfoList12updateObjectEP14FriendUnitInfo"))(list, friend);
}
static void *run_players(void *id) { // other random friends, or the one with this id becomes a real friend; seen when the companion screen opens next
    char me[1024], file[1100]; uint32_t n = sizeof me; pid_t p; if (_NSGetExecutablePath(me, &n)) return 0;
    snprintf(file, sizeof file, "%s/players.py", dirname(me)); char *args[] = { "python3", "-IB", file, id, 0 };
    posix_spawnattr_t a; posix_spawnattr_init(&a); posix_spawnattr_setflags(&a, POSIX_SPAWN_CLOEXEC_DEFAULT); // it must not keep the save's lock or the stream
    if ((errno = posix_spawn(&p, "/usr/bin/python3", 0, &a, args, *_NSGetEnviron()))) fprintf(stderr, "[friends] the list was not changed: %s\n", strerror(errno)); else waitpid(p, 0, 0);
    free(id); return 0;
}
static void mission_end(void *request) { // stands in for MissionEndRequest::createBody: a quest was finished
    ((void (*)(void *))sym("_ZN17MissionEndRequest10createBodyEv"))(request);
    pthread_t t; if (!pthread_create(&t, 0, run_players, 0)) pthread_detach(t);
}
// A friend request to a random friend makes it a real one (players.py). The game's rules must not see it: from the first request
// on, the save has a fixed list of who is a friend, and whoever comes later never is. They get a request for the friend list instead.
static const char *asked(uint8_t *request) { const char *id = request[0x30] & 1 ? *(char **)(request + 0x40) : (char *)request + 0x31; return tab_of(id) ? id : 0; } // a C++ string at 0x30
static void friend_request(uint8_t *request) { // stands in for FriendRequest::createBody, and the next three for what names the request
    const char *id = asked(request); pthread_t t;
    ((void (*)(void *))sym(id ? "_ZN17FriendListRequest10createBodyEv" : "_ZN13FriendRequest10createBodyEv"))(request);
    if (id && !pthread_create(&t, 0, run_players, strdup(id))) pthread_detach(t);
}
static void *friend_request_id(uint8_t *request) { return ((void *(*)(void *))sym(asked(request) ? "_ZN17FriendListRequest12getRequestIDEv" : "_ZN13FriendRequest12getRequestIDEv"))(request); }
static void *friend_request_key(uint8_t *request) { return ((void *(*)(void *))sym(asked(request) ? "_ZN17FriendListRequest12getEncodeKeyEv" : "_ZN13FriendRequest12getEncodeKeyEv"))(request); }
static void *friend_request_url(uint8_t *request) { return ((void *(*)(void *))sym(asked(request) ? "_ZN17FriendListRequest6getUrlEv" : "_ZN13FriendRequest6getUrlEv"))(request); }
// The client can give a friend a second set of gear for the Brave Shift form and an EX awakening level, which shifting needs, but
// the game's rules have no place for them. friends.py puts the second set behind a | in the last gear and ability slot, where
// the client looks for it, and ";level,HP,MP,ATK,DEF,MAG,SPR" (what EX awakening adds) at the end of the gear.
// players.py adds weapons with Steel Castle abilities behind a ^ after that, "number:weapon:24@ability:...,...", and the awakened abilities behind a ~ at the end, as the client reads them: "1:ability:its awakened form,...". The fields of a friend come in alphabetical order.
static int friend_field(void *reply, const char *key, const char *value) { // stands in for ReinforcementResponse::readParamCommon
    static const char *stats[] = { "em5hx4FX", "L0MX7edB", "o7Ynu1XP", "6tyb58Kc", "Y9H6TWnv", "sa8Ewx3H" };
    static __thread int ex[7], def; static int (*read)(void *, const char *, const char *); char b[4096], *end;
    if (!read) read = sym("_ZN21ReinforcementResponse15readParamCommonEPKcS1_"); // looking it up takes a while
    if (!strcmp(key, "3HriTp6B")) memset(ex, 0, sizeof ex); // a new friend
    if (!strcmp(key, "m3Wghr1j") && tab_of(value)) read(reply, "Y58ENcB4", tab_of(value)); // the id comes after the tab
    if (!strcmp(key, "93Y6evuT") && strlen(value) < sizeof b && (end = strchr(strcpy(b, value), '~'))) { *end++ = 0; read(reply, "7prvxi90", end); char v[4096]; return friend_field(reply, key, strcpy(v, b)); }
    if (!strcmp(key, "93Y6evuT") && strlen(value) < sizeof b && (end = strchr(strcpy(b, value), '^'))) { *end++ = 0; read(reply, "7yPoWe4Z", end); char v[4096]; return friend_field(reply, key, strcpy(v, b)); }
    if (!strcmp(key, "93Y6evuT") && strlen(value) < sizeof b && (end = strchr(strcpy(b, value), ';'))) {
        *end++ = 0; if (sscanf(end, "%d,%d,%d,%d,%d,%d,%d", ex, ex + 1, ex + 2, ex + 3, ex + 4, ex + 5, ex + 6) != 7) memset(ex, 0, sizeof ex);
        char s[64]; snprintf(s, sizeof s, "%d", ex[0]); read(reply, "f8vk4JrD", s);
        snprintf(s, sizeof s, "%d-0-0-%d-0", def, ex[4]); read(reply, stats[3], s); return read(reply, key, b); // DEF came before the gear
    }
    for (int i = 0; i < 6; i++) if (!strcmp(key, stats[i])) {
        if (i == 3) def = atoi(value); else if (ex[0]) { snprintf(b, sizeof b, "%d-0-0-%d-0", atoi(value), ex[i + 1]); value = b; }
    }
    return read(reply, key, value);
}
// Mail does not keep what share a trust moogle gives: the rules then go by its kind, 5% or 10%. Make those the 50% and the 100% one.
static void moogles(size_t size) { // of the game file; while its code can still be written
    static const struct { int at; const char *was, *now; } share[] = { { 4, "50", "500" }, { 11, "100", "1000" } }; // in tenths of a percent
    if (!have(MOOGLES, MOOGLES)) return;
    for (int i = 0; i < 2; i++) {
        uint32_t *w = (uint32_t *)place(MOOGLES) + share[i].at; int64_t here = (int64_t)w >> 12; // adrp and add: the address of the text
        if ((w[0] & 0x9f000000) != 0x90000000 || (w[1] & 0xffc00000) != 0x91000000) continue;
        int64_t pages = (int64_t)((uint64_t)((w[0] >> 5 & 0x7ffff) << 2 | (w[0] >> 29 & 3)) << 43) >> 43; char *text = (char *)((here + pages) << 12) + (w[1] >> 10 & 0xfff);
        char *now = memmem(base, size, share[i].now, strlen(share[i].now) + 1); // the game has these texts too
        if (text < (char *)base || text > (char *)base + size - 8 || strcmp(text, share[i].was) || !now) continue;
        pages = ((int64_t)now >> 12) - here; w[0] = (w[0] & 0x9f00001f) | (pages & 3) << 29 | (pages >> 2 & 0x7ffff) << 5; w[1] = (w[1] & 0xffc003ff) | ((int64_t)now & 0xfff) << 10;
    }
}
static void mail_connect(char *scene) { // the mail screen asks for the mail each time it opens; presents waiting in data/gifts are put in first
    static int known = -1; char dir[1100], p[1400]; snprintf(dir, sizeof dir, "%sgifts", data_dir); DIR *d = opendir(dir);
    if (d && known < 0) known = have(MAIL_LOCK, MAIL_ADD);
    if (d && !known) fprintf(stderr, "[gifts] not possible with this version of the game\n");
    for (struct dirent *e; known > 0 && d && (e = readdir(d));) { // one file is one mail; each line: kind, item, how many
        size_t k = strlen(e->d_name); if (k < 6 || strcmp(e->d_name + k - 5, ".gift")) continue;
        snprintf(p, sizeof p, "%s/%s", dir, e->d_name); FILE *f = fopen(p, "r"); if (!f) continue;
        static int64_t item[64][14]; int n = 0; memset(item, 0, sizeof item);
        while (n < 64 && fscanf(f, "%lld %lld %lld", &item[n][0], &item[n][1], &item[n][2]) == 3) n++;
        fclose(f); if (!n) continue;
        void *list[3] = { item, item + n, item + n }; char title[24] = "\x0c" "Top-up"; int64_t how[15] = { [13] = -1 }; long ok = 0; // C++ strings in the game's layout; the empty ones let it choose the number and date
        ((int (*)(void))place(MAIL_LOCK))(); // the lock around the save
        if (((int (*)(void))place(MAIL_READY))() & 1) { void *save = ((void *(*)(void))place(MAIL_SAVE))(); ok = save ? ((long (*)(void *, void *, void *, void *))place(MAIL_ADD))(save, title, list, how) : 0; }
        ((int (*)(void))place(MAIL_UNLOCK))();
        if (ok) unlink(p); fprintf(stderr, ok ? "[gifts] %d kinds of item sent by mail\n" : "[gifts] the game did not accept %d items\n", n);
    }
    if (d) closedir(d);
    ((void (*)(void *))sym("_ZN12MailTopScene11initConnectEv"))(scene);
}
static uint8_t *rules_request(const char *method, const char *path, const uint8_t *body, size_t n, const char *headers, size_t *out) {
    static Obj *(*fn)(void *, void *, Obj *, Obj *, Obj *, Obj *); *out = 0;
    if (!fn) { for (int i = 0; i < nnatives; i++) if (strstr(natives[i].name, "NativeRules.request")) fn = natives[i].fn; if (!fn) { fprintf(stderr, "loader: the game's built-in rules were not found\n"); return 0; } }
    Obj *before = live; calls++; Obj *r = fn(ENV, 0, str(method), str(path), obj('b', "[B", body, n), str(headers)); uint8_t *b = 0;
    if (r) { b = malloc(r->len + 1); memcpy(b, r->data, *out = r->len); }
    calls--; objs_free(before); return b;
}
static int vm_env(void *vm, void **e, int version) { *e = ENV; return 0; }

static void *stub_for(const char *name);
static void java_init(void) {
    java_log = getenv("JAVA_LOG") != 0;
    for (int i = 0; i < 240; i++) { char b[32]; snprintf(b, sizeof b, "JNI function %d", i); jni_fn[i] = stub_for(strdup(b)); }
#define J(i, f) jni_fn[i] = (void *)(f)
    J(4, j_version); J(6, j_find); J(15, j_null); J(16, j_null); J(17, j_null); J(19, j_null); J(20, j_same); J(21, j_hold); J(22, j_release); J(23, j_null); J(24, j_equal); J(25, j_same); J(26, j_null);
    J(28, tramp_jnew); J(29, j_newV); J(30, j_newV); J(31, j_class_of); J(33, j_method); J(113, j_method);
    for (int b = 34; b <= 114; b += 80) for (int t = 0; t < 10; t++) { // Object Boolean Byte Char Short Int Long Float Double Void, for objects then classes
        if (t == 7) J(b + t * 3 + 1, j_callFV); else if (t == 8) J(b + t * 3 + 1, j_callDV); else { J(b + t * 3, tramp_jcall); J(b + t * 3 + 1, j_callV); J(b + t * 3 + 2, j_callA); }
    }
    J(163, j_newstr16); J(164, j_len16); J(165, j_chars16); J(166, j_free16); J(94, j_method); J(144, j_method); for (int t = 0; t < 7; t++) { J(95 + t, j_field); J(145 + t, j_field); } J(167, j_newstr); J(168, j_len); J(169, j_chars); J(170, j_release); J(171, j_len); J(172, j_newobjs); J(173, j_getobj); J(174, j_setobj); J(176, j_newbytes); J(179, j_newints);
    J(184, j_chars); J(187, j_chars); J(192, j_release); J(195, j_release); J(200, j_getregion); J(203, j_getregion); J(208, j_setregion); J(211, j_setregion); J(181, j_newfloats); J(189, j_chars); J(197, j_release); J(205, j_getregion); J(213, j_setregion); J(215, j_register); J(219, j_vm); J(228, j_null);
    env_table[0] = jni_fn; vm_fn[4] = vm_fn[6] = vm_fn[7] = vm_env; vm_fn[5] = ok; vm_table[0] = vm_fn;
}
