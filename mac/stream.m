// The game in a browser: sends pictures and sound over a WebSocket, takes touches and typing back. One device at a time.
// shortcut: JPEG pictures, raw sound and no encryption, fine at home; needs real video and https before it leaves the house.
#import <Cocoa/Cocoa.h>
#import <CoreImage/CoreImage.h>
#import <ImageIO/ImageIO.h>
#import <OpenGL/gl.h>
#import <OpenGL/glext.h>
#include <CommonCrypto/CommonDigest.h>
#include <netinet/in.h>
#include <netinet/tcp.h>
#include <pthread.h>
#include <signal.h>
#include <sys/socket.h>
#include "stream.h"
#include "window.h"

enum { W = 640, H = 1136, BW = 32, BH = 16, COLS = W / BW, BLOCKS = COLS * (H / BH), AHEAD = 3, QUEUE = 64, SOUNDS = 12, SOUND = 882 * 4, AWAY = 600 }; // AHEAD: pictures on their way at once, more would add delay; AWAY: seconds until a game nobody watches quits
typedef struct { int what; // 0 down, 1 move, 2 up, 3 up and down elsewhere: the next finger (see fingers in stream.html)
    float x, y; double sent; } Touch;
static pthread_mutex_t lock = PTHREAD_MUTEX_INITIALIZER; static pthread_cond_t ready = PTHREAD_COND_INITIALIZER;
static int viewer = -1, visit, ahead, full, queued, sounds; static Touch queue[QUEUE]; static double last_touch; static uint8_t sound[SOUNDS][SOUND]; static NSMutableArray<NSData *> *notes; static NSString *answer; // under lock
static int game_w, game_h, held; static double pixels_touch; static char key[64], cookie[80]; static void (*on_touch)(int, float, float);
static uint8_t pixels[W * H * 4], shown[W * H * 4], sheet[W * H * 4]; // the newest picture, what the browser has, and the parts to send

static int send_all(int s, const void *p, size_t n) { for (const char *c = p; n;) { ssize_t k = send(s, c, n, 0); if (k <= 0) return 0; c += k; n -= k; } return 1; }
static int recv_all(int s, void *p, size_t n) { for (char *c = p; n;) { ssize_t k = recv(s, c, n, 0); if (k <= 0) return 0; c += k; n -= k; } return 1; }
static int send_message(int s, NSData *a, NSData *b) {
    uint64_t n = a.length + b.length, big = CFSwapInt64HostToBig(n); int wide = n > 65535 ? 8 : n > 125 ? 2 : 0; uint8_t h[2] = { 0x82, wide == 8 ? 127 : wide ? 126 : n }; // browsers hang up unless the size uses the shortest form
    NSMutableData *d = [NSMutableData dataWithBytes:h length:2]; [d appendBytes:(char *)&big + 8 - wide length:wide]; [d appendData:a]; if (b) [d appendData:b]; return send_all(s, d.bytes, d.length);
}
static void tell(NSDictionary *what) { // a note for the page, kept in order with everything else
    NSMutableData *d = [NSMutableData dataWithBytes:"\2" length:1]; [d appendData:[NSJSONSerialization dataWithJSONObject:what options:0 error:0]];
    pthread_mutex_lock(&lock); [notes addObject:d]; pthread_cond_signal(&ready); pthread_mutex_unlock(&lock);
}
int stream_watched(void) { pthread_mutex_lock(&lock); int v = viewer >= 0; pthread_mutex_unlock(&lock); return v; }
static int host_gone(void) { const char *h = getenv("WEB_HOST"); return h && kill(atoi(h), 0); }

// ---------------------------------------------------------------- typing and pages
static NSDictionary *asking, *page; static NSString *page_html; static unsigned char *(*page_fetch)(const char *, unsigned long *, char **); static int (*page_link)(const char *); // main thread only
static void welcome(void) { // a new device needs to know what is open
    static int seen; pthread_mutex_lock(&lock); int v = visit; pthread_mutex_unlock(&lock); if (v == seen) return; seen = v;
    if (page) tell(@{ @"page": page }); if (asking) tell(asking);
}
static void run_main(void) { @autoreleasepool { while (CFRunLoopRunInMode(kCFRunLoopDefaultMode, 0, true) == kCFRunLoopRunHandledSource) {} } } // page requests wait here
int stream_ready(void) {
    static int calls; if (++calls % 300 == 0 && host_gone()) return 0;
    run_main(); if (stream_watched()) { welcome(); return 1; }
    stream_touches(); window_awake(0); fprintf(stderr, "[web] nobody is watching: paused\n"); time_t since = time(0);
    while (!stream_watched()) { run_main(); usleep(50000); if (time(0) - since > AWAY || host_gone()) { fprintf(stderr, "[web] closing\n"); return 0; } }
    window_awake(1); fprintf(stderr, "[web] going on\n"); welcome(); return 1;
}
char *stream_ask(const char *title, const char *text, int max) {
    pthread_mutex_lock(&lock); answer = nil; pthread_mutex_unlock(&lock); asking = @{ @"ask": title && *title ? @(title) ?: @"" : @"Enter text", @"text": @(text ?: "") ?: @"", @"max": @(max) }; tell(asking); NSString *a = nil;
    while (!a && stream_ready()) { usleep(20000); pthread_mutex_lock(&lock); a = answer; pthread_mutex_unlock(&lock); }
    asking = nil; if (!a) { fflush(0); _exit(0); } // it is time to quit; the main loop does the same
    if (max > 0 && a.length > (NSUInteger)max) a = [a substringToIndex:[a rangeOfComposedCharacterSequenceAtIndex:max].location];
    return strdup(a.UTF8String);
}
void stream_copy(const char *text) { tell(@{ @"copy": @(text) ?: @"" }); }
void stream_page(const char *html, const char *path, double x, double y, double w, double h, unsigned char *(*fetch)(const char *, unsigned long *, char **), int (*link)(const char *)) {
    if (!html) { if (page) tell(@{ @"page": @NO }); page = nil; return; }
    static int n; page_fetch = fetch; page_link = link; NSString *t = @(html) ?: @""; for (NSString *s in @[@"https://", @"http://"]) t = [t stringByReplacingOccurrencesOfString:s withString:@"/~/"]; // nothing may come from the internet
    page_html = [@"<script>addEventListener('click',e=>{const a=e.target.closest('a[href]');if(a&&a.getAttribute('href')[0]!='#'){e.preventDefault();parent.postMessage(a.getAttribute('href').replace(/^\\/~\\//,'https://'),'*')}})</script>" stringByAppendingString:t];
    NSString *base = [@(path) ?: @"/" componentsSeparatedByString:@"?"][0]; page = @{ @"n": @(++n), @"base": base, @"x": @(x / game_w), @"y": @(y / game_h), @"w": @(w / game_w), @"h": @(h / game_h) }; tell(@{ @"page": page });
}
static void follow(NSString *u) { // as the app did: the game sees every link first
    if (!page || !u.length) return; if ([u hasPrefix:@"/"]) u = [@"https://local" stringByAppendingString:u]; fprintf(stderr, "[page] link %s\n", u.UTF8String);
    if (page_link(u.UTF8String) || ![u hasPrefix:@"https://"]) return; NSURL *l = [NSURL URLWithString:u]; if (l) tell(@{ @"go": l.query ? [NSString stringWithFormat:@"%@?%@", l.path, l.query] : l.path });
}

// ---------------------------------------------------------------- touches and pictures
void stream_touches(void) {
    pthread_mutex_lock(&lock); int n = 0; Touch now[QUEUE];
    while (n < queued) { now[n] = queue[n]; if (now[n++].what != 1) break; } // a press and its release never share a frame, or the game could miss the tap
    memmove(queue, queue + n, (queued -= n) * sizeof *queue); if (n) last_touch = now[n - 1].sent;
    int gone = viewer < 0 && !queued; pthread_mutex_unlock(&lock);
    static float x, y;
    for (int i = 0; i < n; i++) { Touch t = now[i]; if (t.what == 3) { if (held) on_touch(2, x, y); held = 0; t.what = 0; } if (t.what == 0 ? held : !held) continue; held = t.what != 2; on_touch(t.what, x = t.x * game_w, y = t.y * game_h); }
    if (gone && held) { held = 0; on_touch(2, x, y); } // the connection dropped with a finger down
}
void stream_frame(void) {
    pthread_mutex_lock(&lock); int want = viewer >= 0 && ahead < AHEAD && !full; double t = last_touch; pthread_mutex_unlock(&lock);
    if (!want) return;
    static GLuint small, color; GLint from, to, pack, buffer, was; GLboolean cut = glIsEnabled(GL_SCISSOR_TEST);
    glGetIntegerv(GL_READ_FRAMEBUFFER_BINDING, &from); glGetIntegerv(GL_DRAW_FRAMEBUFFER_BINDING, &to); glGetIntegerv(GL_PACK_ALIGNMENT, &pack); glGetIntegerv(GL_PIXEL_PACK_BUFFER_BINDING, &buffer);
    if (!small) {
        glGetIntegerv(GL_RENDERBUFFER_BINDING, &was); glGenFramebuffers(1, &small); glGenRenderbuffers(1, &color); glBindRenderbuffer(GL_RENDERBUFFER, color); glRenderbufferStorage(GL_RENDERBUFFER, GL_RGBA8, W, H);
        glBindFramebuffer(GL_FRAMEBUFFER, small); glFramebufferRenderbuffer(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0, GL_RENDERBUFFER, color); glBindRenderbuffer(GL_RENDERBUFFER, was);
    }
    glDisable(GL_SCISSOR_TEST); glBindFramebuffer(GL_READ_FRAMEBUFFER, 0); glBindFramebuffer(GL_DRAW_FRAMEBUFFER, small);
    glBlitFramebuffer(0, 0, game_w, game_h, 0, H, W, 0, GL_COLOR_BUFFER_BIT, GL_LINEAR); // the right way up
    glBindFramebuffer(GL_READ_FRAMEBUFFER, small); glBindBuffer(GL_PIXEL_PACK_BUFFER, 0); glPixelStorei(GL_PACK_ALIGNMENT, 4); glReadPixels(0, 0, W, H, GL_BGRA, GL_UNSIGNED_INT_8_8_8_8_REV, pixels);
    glPixelStorei(GL_PACK_ALIGNMENT, pack); glBindBuffer(GL_PIXEL_PACK_BUFFER, buffer); glBindFramebuffer(GL_READ_FRAMEBUFFER, from); glBindFramebuffer(GL_DRAW_FRAMEBUFFER, to); if (cut) glEnable(GL_SCISSOR_TEST);
    pthread_mutex_lock(&lock); full = 1; pixels_touch = t; pthread_cond_signal(&ready); pthread_mutex_unlock(&lock);
}
void stream_sound(const short *stereo, int n) {
    pthread_mutex_lock(&lock); if (viewer >= 0 && n * 4 == SOUND) { if (sounds == SOUNDS) memmove(sound, sound + 1, --sounds * SOUND); memcpy(sound[sounds++], stereo, SOUND); pthread_cond_signal(&ready); } pthread_mutex_unlock(&lock);
}
static void copy_block(uint8_t *to, int a, const uint8_t *from, int b) { for (int y = 0; y < BH; y++) memcpy(to + ((a / COLS * BH + y) * W + a % COLS * BW) * 4, from + ((b / COLS * BH + y) * W + b % COLS * BW) * 4, BW * 4); }
static int same_block(int a) { for (int y = 0; y < BH; y++) { size_t o = ((a / COLS * BH + y) * W + a % COLS * BW) * 4; if (memcmp(pixels + o, shown + o, BW * 4)) return 0; } return 1; }

static void *sender(void *p) { // one for the whole run
    CGColorSpaceRef rgb = CGColorSpaceCreateWithName(kCGColorSpaceSRGB); int last = 0; static uint8_t noise[SOUNDS][SOUND];
    for (;;) @autoreleasepool {
        pthread_mutex_lock(&lock); while (!full && !(viewer >= 0 && (sounds || notes.count))) pthread_cond_wait(&ready, &lock);
        int s = viewer < 0 ? -1 : dup(viewer), v = visit, picture = full, k = sounds, ok = 1; double t = pixels_touch; if (s >= 0 && picture) ahead++;
        memcpy(noise, sound, k * SOUND); sounds = 0; NSArray *say = nil; if (s >= 0) { say = [notes copy]; [notes removeAllObjects]; } pthread_mutex_unlock(&lock);
        for (NSData *d in say) ok = ok && s >= 0 && send_message(s, d, nil);
        for (int i = 0; i < k && s >= 0 && ok; i++) ok = send_message(s, [NSData dataWithBytes:"\1" length:1], [NSData dataWithBytesNoCopy:noise[i] length:SOUND freeWhenDone:NO]);
        if (picture) { // only the blocks that changed, packed together into one smaller JPEG
            uint16_t which[BLOCKS]; int n = 0; if (s >= 0) for (int b = 0; b < BLOCKS; b++) if (v != last || !same_block(b)) { copy_block(sheet, n, pixels, b); copy_block(shown, b, pixels, b); which[n++] = b; }
            pthread_mutex_lock(&lock); full = 0; pthread_mutex_unlock(&lock); // copied out, the game may take the next
            if (s >= 0) {
                last = v; NSMutableData *d = [NSMutableData dataWithBytes:"\0" length:1], *jpg = nil; uint16_t count = n; [d appendBytes:&t length:8]; [d appendBytes:&count length:2]; [d appendBytes:which length:n * 2];
                if (n) {
                    CGContextRef c = CGBitmapContextCreate(sheet, n < COLS ? n * BW : W, (n + COLS - 1) / COLS * BH, 8, W * 4, rgb, kCGBitmapByteOrder32Little | kCGImageAlphaNoneSkipFirst); CGImageRef i = CGBitmapContextCreateImage(c); jpg = [NSMutableData data];
                    CGImageDestinationRef to = CGImageDestinationCreateWithData((__bridge CFMutableDataRef)jpg, CFSTR("public.jpeg"), 1, 0);
                    CGImageDestinationAddImage(to, i, (__bridge CFDictionaryRef)@{ (id)kCGImageDestinationLossyCompressionQuality: @0.55 }); CGImageDestinationFinalize(to); CFRelease(to); CGImageRelease(i); CGContextRelease(c);
                }
                ok = ok && send_message(s, d, jpg);
            }
        }
        if (s >= 0) { if (!ok) shutdown(s, SHUT_RDWR); close(s); }
    }
}

// ---------------------------------------------------------------- connections
static void play(int s) { // until the browser leaves or another one takes over
    pthread_mutex_lock(&lock); if (viewer >= 0) { send(viewer, "\x88\x02\x0f\xa0", 4, 0); shutdown(viewer, SHUT_RDWR); } viewer = s; visit++; ahead = queued = sounds = 0; last_touch = 0; [notes removeAllObjects]; pthread_mutex_unlock(&lock); // 0x0fa0: 4000, "opened elsewhere"
    for (uint8_t h[2], m[4], b[4097]; recv_all(s, h, 2);) @autoreleasepool { // browsers mask what they send
        int n = h[1] & 127; if (n == 126) { uint8_t w[2]; if (!recv_all(s, w, 2)) break; n = w[0] << 8 | w[1]; }
        if (!(h[1] & 128) || (h[1] & 127) == 127 || n > 4096 || !recv_all(s, m, 4) || !recv_all(s, b, n) || (h[0] & 15) == 8) break;
        for (int i = 0; i < n; i++) b[i] ^= m[i % 4]; b[n] = 0; Touch t; NSString *text = b[0] == 't' || b[0] == 'l' ? @((char *)b + 1) : nil;
        pthread_mutex_lock(&lock); int mine = viewer == s;
        if (!mine) {}
        else if (b[0] == 'a') { if (ahead > 0) ahead--; }
        else if (b[0] == 't') answer = text ?: @"";
        else if (b[0] != 'l' && sscanf((char *)b, "%d %f %f %lf", &t.what, &t.x, &t.y, &t.sent) == 4 && t.what >= 0 && t.what <= 3 && t.x >= 0 && t.x <= 1 && t.y >= 0 && t.y <= 1) {
            if (t.what == 1 && queued && queue[queued - 1].what == 1) queue[queued - 1] = t; else if (queued < QUEUE) queue[queued++] = t;
        }
        pthread_mutex_unlock(&lock); if (!mine) break;
        if (b[0] == 'l' && text) dispatch_async(dispatch_get_main_queue(), ^{ follow(text); });
    }
    pthread_mutex_lock(&lock); if (viewer == s) { viewer = -1; queued = sounds = 0; } pthread_mutex_unlock(&lock);
}
static void reply(int s, const char *status, const char *type, const char *more, NSData *d) {
    char h[500]; snprintf(h, sizeof h, "HTTP/1.1 %s\r\nContent-Type: %s\r\nContent-Length: %lu\r\nCache-Control: no-store\r\nX-Content-Type-Options: nosniff\r\nContent-Security-Policy: default-src 'self' 'unsafe-inline' data:\r\n%sConnection: close\r\n\r\n", status, type, (unsigned long)d.length, more);
    send_all(s, h, strlen(h)); send_all(s, d.bytes, d.length);
}
static void *serve(void *p) {
    int s = (int)(intptr_t)p, n = 0, k; char q[8192], live[100], open[100]; struct timeval t = { 5, 0 }; setsockopt(s, SOL_SOCKET, SO_RCVTIMEO, &t, sizeof t); setsockopt(s, SOL_SOCKET, SO_SNDTIMEO, &t, sizeof t);
    while (n < (int)sizeof q - 1 && (k = (int)recv(s, q + n, sizeof q - 1 - n, 0)) > 0) { q[n += k] = 0; if (strstr(q, "\r\n\r\n")) break; }
    q[n] = 0; snprintf(live, sizeof live, "GET /live?%s ", key); snprintf(open, sizeof open, "GET /page?%s&", key); char *w = strcasestr(q, "\r\nSec-WebSocket-Key:"), *c = strcasestr(q, "\r\nCookie:");
    @autoreleasepool {
        if (!strncmp(q, live, strlen(live)) && w) {
            w += 20; w += strspn(w, " "); NSString *a = [[NSString alloc] initWithBytes:w length:strcspn(w, "\r\n ") encoding:NSASCIIStringEncoding]; NSData *d = [[a stringByAppendingString:@"258EAFA5-E914-47DA-95CA-C5AB0DC85B11"] dataUsingEncoding:NSASCIIStringEncoding];
            uint8_t sum[20]; CC_SHA1(d.bytes, (CC_LONG)d.length, sum); char h[200]; snprintf(h, sizeof h, "HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Accept: %s\r\n\r\n", [[NSData dataWithBytes:sum length:20] base64EncodedStringWithOptions:0].UTF8String);
            t.tv_sec = 0; setsockopt(s, SOL_SOCKET, SO_RCVTIMEO, &t, sizeof t); if (send_all(s, h, strlen(h))) play(s);
        } else if (!strncmp(q, open, strlen(open))) { // the page itself; the cookie lets its pictures and styles through
            __block NSString *t; dispatch_sync(dispatch_get_main_queue(), ^{ t = page ? [NSString stringWithFormat:@"<base href='%@'>%@", [page[@"base"] stringByReplacingOccurrencesOfString:@"'" withString:@"%27"], page_html] : @""; });
            char more[200]; snprintf(more, sizeof more, "Set-Cookie: %s; HttpOnly; SameSite=Strict; Path=/\r\n", cookie); reply(s, "200 OK", "text/html; charset=utf-8", more, [t dataUsingEncoding:NSUTF8StringEncoding]);
        } else if (!strncmp(q, "GET /", 5) && c && ({ char *e = strstr(c + 2, "\r\n"), *f = strstr(c, cookie); f && f < e; })) {
            char *path = q + 4; path[strcspn(path, " \r\n")] = 0; if (!strncmp(path, "/~/", 3)) { path += 3; path += strcspn(path, "/"); } NSString *u = @(*path ? path : "/"); __block NSData *d = nil; __block char *type = 0;
            dispatch_sync(dispatch_get_main_queue(), ^{ unsigned long n; unsigned char *b = page_fetch && page ? page_fetch(u.UTF8String, &n, &type) : 0; if (b) d = [NSData dataWithBytesNoCopy:b length:n freeWhenDone:YES]; });
            if (!d) fprintf(stderr, "[page] missing: %s\n", u.UTF8String);
            reply(s, d ? "200 OK" : "404 Not Found", type && *type && !strpbrk(type, "\r\n") ? type : "application/octet-stream", "", d ?: [NSData data]); free(type);
        } else { sleep(1); reply(s, "403 Forbidden", "text/plain", "", [NSData data]); } // the wait makes guessing the key hopeless
    }
    close(s); return 0;
}
static void *listener(void *p) {
    for (int s = (int)(intptr_t)p;;) {
        int c = accept(s, 0, 0), on = 1; pthread_t t; if (c < 0) { usleep(100000); continue; }
        setsockopt(c, IPPROTO_TCP, TCP_NODELAY, &on, sizeof on); setsockopt(c, SOL_SOCKET, SO_NOSIGPIPE, &on, sizeof on);
        if (pthread_create(&t, 0, serve, (void *)(intptr_t)c)) close(c); else pthread_detach(t);
    }
}
void stream_open(int port, const char *k, void (*touch)(int, float, float), int w, int h) {
    on_touch = touch; game_w = w; game_h = h; notes = [NSMutableArray new]; if (!k || strlen(k) < 10 || strlcpy(key, k, sizeof key) >= sizeof key) { fprintf(stderr, "loader: no key for the browser\n"); exit(1); }
    snprintf(cookie, sizeof cookie, "game=%s", key); int s = socket(AF_INET, SOCK_STREAM, 0), on = 1; struct sockaddr_in a = { .sin_family = AF_INET, .sin_port = htons(port), .sin_addr.s_addr = htonl(INADDR_LOOPBACK) }; setsockopt(s, SOL_SOCKET, SO_REUSEADDR, &on, sizeof on);
    if (bind(s, (void *)&a, sizeof a) || listen(s, 8)) { fprintf(stderr, "loader: port %d is taken\n", port); exit(1); }
    pthread_t t; pthread_create(&t, 0, sender, 0); pthread_create(&t, 0, listener, (void *)(intptr_t)s);
}
void stream_code(const char *text) { // two rows of dots per line
    CIFilter *f = [CIFilter filterWithName:@"CIQRCodeGenerator"]; [f setValue:[NSData dataWithBytes:text length:strlen(text)] forKey:@"inputMessage"]; CIImage *i = f.outputImage; int n = (int)i.extent.size.width; if (!n || n > 100) return;
    uint8_t b[102][100]; memset(b, 255, sizeof b); [[CIContext context] render:i toBitmap:b rowBytes:100 bounds:i.extent format:kCIFormatR8 colorSpace:nil];
    for (int y = 0; y < n; y += 2) { printf("  \033[30;107m"); for (int x = 0; x < n; x++) { int up = b[y][x] < 128, low = y + 1 < n && b[y + 1][x] < 128; printf("%s", up ? low ? "█" : "▀" : low ? "▄" : " "); } printf("\033[0m\n"); }
}
