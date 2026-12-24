// The Mac window the game draws into, and mouse clicks as touches.
#import <Cocoa/Cocoa.h>
#import <OpenGL/gl.h>
#import <WebKit/WebKit.h>
#include "window.h"
#include "stream.h"

static NSWindow *window; static NSOpenGLContext *context; static void (*on_touch)(int, float, float); static float scale; static int down; static void (*on_key)(const char *); static int browser, want_text; // browser: played there (see stream.m), so the window is never shown

@interface GameView : NSView @end
@implementation GameView
- (BOOL)acceptsFirstMouse:(NSEvent *)e { return YES; }
- (BOOL)isOpaque { return YES; }
- (void)send:(int)what event:(NSEvent *)e {
    NSPoint p = [self convertPoint:e.locationInWindow fromView:nil];
    if (what == 0) down = 1; else if (!down) return; if (what == 2) down = 0;
    if (on_touch) on_touch(what, p.x * scale, (self.bounds.size.height - p.y) * scale);
}
- (BOOL)acceptsFirstResponder { return YES; }
- (void)keyDown:(NSEvent *)e {
    if (!on_key) return; NSString *s = e.characters; if (!s.length) return; unichar c = [s characterAtIndex:0];
    if (c == 0x7f || c == 8) on_key(0); else if (c == '\r' || c == 3) on_key("\n"); else if (c >= 32 && (c < 0xf700 || c > 0xf8ff)) on_key(s.UTF8String); // f700-f8ff: arrows and function keys
}
- (void)mouseDown:(NSEvent *)e { [self send:0 event:e]; }
- (void)mouseDragged:(NSEvent *)e { [self send:1 event:e]; }
- (void)mouseUp:(NSEvent *)e { [self send:2 event:e]; }
@end

void window_open(int *w, int *h, void (*touch)(int, float, float)) {
    @autoreleasepool {
        browser = getenv("WEB") != 0; [NSApplication sharedApplication]; [NSApp setActivationPolicy:browser ? NSApplicationActivationPolicyProhibited : NSApplicationActivationPolicyRegular];
        static id awake __attribute__((unused)); awake = [NSProcessInfo.processInfo beginActivityWithOptions:NSActivityUserInitiatedAllowingIdleSystemSleep | NSActivityLatencyCritical reason:@"game running"]; // or macOS slows the game when its window is covered
        NSMenu *bar = [NSMenu new], *menu = [NSMenu new]; NSMenuItem *item = [bar addItemWithTitle:@"" action:nil keyEquivalent:@""];
        [menu addItemWithTitle:@"Quit" action:@selector(performClose:) keyEquivalent:@"q"]; item.submenu = menu; NSApp.mainMenu = bar;
        // The game's own shape is 640 x 1136; fit it to the screen.
        CGFloat high = browser ? 1136 : MIN(1136, floor(NSScreen.mainScreen.visibleFrame.size.height - 60)); NSRect r = NSMakeRect(0, 0, floor(high * 640 / 1136), high);
        window = [[NSWindow alloc] initWithContentRect:r styleMask:NSWindowStyleMaskTitled | NSWindowStyleMaskClosable | NSWindowStyleMaskMiniaturizable backing:NSBackingStoreBuffered defer:NO];
        window.title = @"Exvius"; window.releasedWhenClosed = NO; [window center];
        GameView *view = [[GameView alloc] initWithFrame:r]; view.wantsBestResolutionOpenGLSurface = !browser; window.contentView = view;
        NSOpenGLPixelFormatAttribute at[] = { NSOpenGLPFAAccelerated, NSOpenGLPFADoubleBuffer, NSOpenGLPFAColorSize, 24, NSOpenGLPFAAlphaSize, 8, NSOpenGLPFADepthSize, 24, NSOpenGLPFAStencilSize, 8, 0 };
        context = [[NSOpenGLContext alloc] initWithFormat:[[NSOpenGLPixelFormat alloc] initWithAttributes:at] shareContext:nil];
        if (!browser) [window makeKeyAndOrderFront:nil]; [NSApp finishLaunching]; if (!browser) [NSApp activateIgnoringOtherApps:YES];
        context.view = view; [context makeCurrentContext]; GLint one = !browser; [context setValues:&one forParameter:NSOpenGLContextParameterSwapInterval];
        scale = browser ? 1 : window.backingScaleFactor; *w = (int)(r.size.width * scale); *h = (int)(r.size.height * scale); on_touch = touch;
    }
}
int window_events(void) { // 0 once the window is closed
    if (browser) {
        if (want_text && on_key) { want_text = 0; char *t = stream_ask(0, "", 0); if (*t && on_key) on_key(t); if (on_key) on_key("\n"); free(t); }
        return stream_ready();
    }
    @autoreleasepool {
        for (NSEvent *e; (e = [NSApp nextEventMatchingMask:NSEventMaskAny untilDate:nil inMode:NSDefaultRunLoopMode dequeue:YES]);) [NSApp sendEvent:e];
        return window.visible || window.miniaturized;
    }
}
void window_awake(int on) { static id awake; if (awake) [NSProcessInfo.processInfo endActivity:awake]; awake = on ? [NSProcessInfo.processInfo beginActivityWithOptions:NSActivityUserInitiated reason:@"game played in a browser"] : nil; }
void window_show_frame(void) { @autoreleasepool { [context flushBuffer]; } }
void window_save(const char *path, int w, int h) { // picture of the frame just drawn, for checking
    @autoreleasepool {
        NSBitmapImageRep *b = [[NSBitmapImageRep alloc] initWithBitmapDataPlanes:0 pixelsWide:w pixelsHigh:h bitsPerSample:8 samplesPerPixel:3 hasAlpha:NO isPlanar:NO colorSpaceName:NSDeviceRGBColorSpace bytesPerRow:w * 3 bitsPerPixel:24];
        unsigned char *t = malloc(w * h * 3); glPixelStorei(GL_PACK_ALIGNMENT, 1); glReadPixels(0, 0, w, h, GL_RGB, GL_UNSIGNED_BYTE, t);
        for (int y = 0; y < h; y++) memcpy(b.bitmapData + y * w * 3, t + (h - 1 - y) * w * 3, w * 3);
        free(t); [[b representationUsingType:NSBitmapImageFileTypePNG properties:@{}] writeToFile:@(path) atomically:YES];
    }
}
void window_keys(void (*typed)(const char *)) { want_text = typed && !on_key; on_key = typed; if (browser) return; [window makeFirstResponder:window.contentView]; }
static NSString *to_type; // for testing: text entered as soon as something accepts it
void window_type(const char *text) { if (on_key) { on_key(text); on_key("\n"); } else to_type = @(text); }
void window_close(void) { [window performClose:nil]; } // for testing
char *window_ask(const char *title, const char *text, int max) {
    if (browser) return stream_ask(title, text, max);
    @autoreleasepool {
        NSAlert *a = [NSAlert new]; a.messageText = title && *title ? @(title) : @"Enter text"; NSTextField *f = [[NSTextField alloc] initWithFrame:NSMakeRect(0, 0, 280, 24)]; f.stringValue = @(text) ?: @"";
        a.accessoryView = f; [a addButtonWithTitle:@"OK"]; [a addButtonWithTitle:@"Cancel"]; a.window.initialFirstResponder = f;
        if (to_type) [[NSRunLoop currentRunLoop] addTimer:[NSTimer timerWithTimeInterval:0.5 repeats:NO block:^(NSTimer *t) { [(NSTextView *)a.window.firstResponder insertText:to_type replacementRange:NSMakeRange(NSNotFound, 0)]; to_type = nil; [a.buttons[0] performClick:nil]; }] forMode:NSModalPanelRunLoopMode];
        NSString *s = [a runModal] == NSAlertFirstButtonReturn ? f.stringValue : @(text); if (max > 0 && s.length > (NSUInteger)max) s = [s substringToIndex:[s rangeOfComposedCharacterSequenceAtIndex:max].location];
        return strdup(s.UTF8String);
    }
}
void window_copy(const char *text) { if (browser) { stream_copy(text); return; } [NSPasteboard.generalPasteboard clearContents]; [NSPasteboard.generalPasteboard setString:@(text) forType:NSPasteboardTypeString]; }

// Web pages shown inside the game. They live in a small window on top, load only from the game itself (game://) and cannot reach the internet.
static NSWindow *page; static WKWebView *web; static page_fetch_fn fetch_page; static int (*follow_link)(const char *);
@interface Pages : NSObject <WKURLSchemeHandler, WKNavigationDelegate> @end
@implementation Pages
- (void)webView:(WKWebView *)v startURLSchemeTask:(id<WKURLSchemeTask>)t {
    NSURL *u = t.request.URL; NSString *p = u.query ? [NSString stringWithFormat:@"%@?%@", u.path, u.query] : u.path; size_t n; char *type = 0; unsigned char *b = fetch_page(p.UTF8String, &n, &type);
    if (!b) fprintf(stderr, "[page] missing: %s\n", p.UTF8String);
    [t didReceiveResponse:[[NSHTTPURLResponse alloc] initWithURL:u statusCode:b ? 200 : 404 HTTPVersion:@"HTTP/1.1" headerFields:@{ @"Content-Type": type && *type ? @(type) : @"application/octet-stream" }]];
    [t didReceiveData:b ? [NSData dataWithBytesNoCopy:b length:n freeWhenDone:YES] : [NSData data]]; [t didFinish]; free(type);
}
- (void)webView:(WKWebView *)v stopURLSchemeTask:(id<WKURLSchemeTask>)t {}
- (void)webView:(WKWebView *)v decidePolicyForNavigationAction:(WKNavigationAction *)a decisionHandler:(void (^)(WKNavigationActionPolicy))done {
    NSString *u = a.request.URL.absoluteString; if (a.navigationType == WKNavigationTypeOther) { done(WKNavigationActionPolicyAllow); return; }
    fprintf(stderr, "[page] link %s\n", u.UTF8String); NSString *old = [u hasPrefix:@"game://"] ? [@"https" stringByAppendingString:[u substringFromIndex:4]] : u; // the game expects its original addresses
    done(follow_link(old.UTF8String) || ![u hasPrefix:@"game://"] ? WKNavigationActionPolicyCancel : WKNavigationActionPolicyAllow);
}
@end
static int page_open; // in the browser
int window_page_open(void) { return browser ? page_open : page.visible; }
void window_page_save(const char *path) { // for checking; the page is not part of the game's own picture
    if (page.visible) { NSString *p = @(path); [web takeSnapshotWithConfiguration:nil completionHandler:^(NSImage *i, NSError *e) { [[[NSBitmapImageRep imageRepWithData:i.TIFFRepresentation] representationUsingType:NSBitmapImageFileTypePNG properties:@{}] writeToFile:p atomically:YES]; }]; }
}
void window_page(const char *html, const char *path, double x, double y, double w, double h, page_fetch_fn fetch, int (*link)(const char *)) {
    if (browser) { page_open = html != 0; stream_page(html, path, x, y, w, h, fetch, link); return; }
    @autoreleasepool {
        if (!html) { if (page) { [window removeChildWindow:page]; [page orderOut:nil]; [web stopLoading]; [web loadHTMLString:@"" baseURL:nil]; } return; }
        static Pages *pages; fetch_page = fetch; follow_link = link;
        if (!page) {
            pages = [Pages new]; WKWebViewConfiguration *c = [WKWebViewConfiguration new]; [c setURLSchemeHandler:pages forURLScheme:@"game"]; c.websiteDataStore = [WKWebsiteDataStore nonPersistentDataStore];
            page = [[NSWindow alloc] initWithContentRect:NSMakeRect(0, 0, 100, 100) styleMask:NSWindowStyleMaskBorderless backing:NSBackingStoreBuffered defer:NO]; page.releasedWhenClosed = NO; page.opaque = NO; page.backgroundColor = NSColor.clearColor;
            web = [[WKWebView alloc] initWithFrame:NSMakeRect(0, 0, 100, 100) configuration:c]; web.navigationDelegate = pages; [web setValue:@NO forKey:@"drawsBackground"]; page.contentView = web;
        }
        NSRect in = NSMakeRect(x / scale, window.contentView.bounds.size.height - (y + h) / scale, w / scale, h / scale); [page setFrame:[window convertRectToScreen:in] display:YES];
        NSString *t = [[@(html) ?: @"" stringByReplacingOccurrencesOfString:@"https://" withString:@"game://"] stringByReplacingOccurrencesOfString:@"http://" withString:@"game://"];
        [web loadHTMLString:t baseURL:[NSURL URLWithString:[@"game://local" stringByAppendingString:@(path) ?: @"/"]]]; [window addChildWindow:page ordered:NSWindowAbove];
    }
}
