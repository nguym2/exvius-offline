// Draws the game's text labels, a job Android's Java side did.
#import <Cocoa/Cocoa.h>
#include "text.h"

static NSFont *font_for(const char *name, const char *assets, CGFloat size) {
    static NSMutableDictionary *descriptors, *fonts; static dispatch_once_t once; dispatch_once(&once, ^{ descriptors = [NSMutableDictionary new]; fonts = [NSMutableDictionary new]; });
    NSString *n = @(name) ?: @"", *key = [NSString stringWithFormat:@"%g %@", size, n];
    @synchronized(fonts) { // the game draws text on several threads, and making the same font on two at once sometimes gave none
        NSFont *f = fonts[key]; if (f) return f;
        id d = descriptors[n];
        if (!d) { // a font file shipped with the game, else a font installed on the Mac, else the system font
            NSData *file = n.length ? [NSData dataWithContentsOfFile:[n hasPrefix:@"/"] ? n : [@(assets) stringByAppendingPathComponent:n]] : nil;
            d = file ? CFBridgingRelease(CTFontManagerCreateFontDescriptorFromData((__bridge CFDataRef)file)) : nil;
            descriptors[n] = d = d ?: [NSFont fontWithName:n size:12].fontDescriptor ?: [NSFont systemFontOfSize:12].fontDescriptor;
        }
        f = [NSFont fontWithDescriptor:d size:size];
        if (!f) { fprintf(stderr, "loader: no font for \"%s\", size %g\n", name, size); return [NSFont systemFontOfSize:size]; }
        return fonts[key] = f;
    }
}
static NSMutableDictionary *style(const char *font, const char *assets, CGFloat size, float line, int align, int wrap) {
    NSMutableParagraphStyle *p = [NSMutableParagraphStyle new]; p.alignment = (align & 15) == 2 ? NSTextAlignmentRight : (align & 15) == 3 ? NSTextAlignmentCenter : NSTextAlignmentLeft;
    p.lineBreakMode = wrap ? NSLineBreakByWordWrapping : NSLineBreakByClipping; if (line > 0) p.lineHeightMultiple = line;
    return [@{ NSFontAttributeName: font_for(font, assets, MAX(size, 1)), NSParagraphStyleAttributeName: p } mutableCopy];
}
static NSSize measure(NSString *s, NSDictionary *a, CGFloat w) {
    NSRect r = [s.length ? s : @" " boundingRectWithSize:NSMakeSize(w > 0 ? w : 1e6, 1e6) options:NSStringDrawingUsesLineFragmentOrigin attributes:a]; return NSMakeSize(ceil(r.size.width), ceil(r.size.height));
}
void text_measure(const char *text, const char *font, const char *assets, int size, float w, float h, float *ow, float *oh) {
    @autoreleasepool { NSSize z = measure(@(text) ?: @"", style(font, assets, size, 0, 1, 1), w); *ow = w > 0 ? MIN(z.width, w) : z.width; *oh = h > 0 ? MIN(z.height, h) : z.height; }
}
unsigned char *text_draw(const TextJob *j, int *ow, int *oh) {
    @autoreleasepool {
        NSString *s = @(j->text) ?: @""; int wrap = j->wrap && j->w > 0; CGFloat size = j->size;
        NSMutableDictionary *a = style(j->font, j->assets, size, j->line, j->align, wrap); NSSize z = measure(s, a, wrap ? j->w : 0);
        while (j->overflow == 2 && size > 4 && ((j->w > 0 && z.width > j->w) || (j->h > 0 && z.height > j->h))) { a = style(j->font, j->assets, --size, j->line, j->align, wrap); z = measure(s, a, wrap ? j->w : 0); }
        int w = j->w > 0 ? j->w : z.width, h = j->h > 0 && j->overflow != 3 ? j->h : z.height; w = MAX(w, 1); h = MAX(h, 1);
        if ((long)w * h > 64L << 20) return 0;
        unsigned char *px = calloc((size_t)w * h, 4); CGColorSpaceRef cs = CGColorSpaceCreateDeviceRGB();
        CGContextRef c = CGBitmapContextCreate(px, w, h, 8, w * 4, cs, (CGBitmapInfo)kCGImageAlphaPremultipliedLast); CGColorSpaceRelease(cs); if (!c) { free(px); return 0; }
        CGContextTranslateCTM(c, 0, h); CGContextScaleCTM(c, 1, -1);
        [NSGraphicsContext saveGraphicsState]; NSGraphicsContext.currentContext = [NSGraphicsContext graphicsContextWithCGContext:c flipped:YES];
        int v = j->align >> 4; NSRect r = NSMakeRect(0, v == 2 ? h - z.height : v == 3 ? floor((h - z.height) / 2) : 0, w, MAX(z.height, h));
#define COLOR(q, o) [NSColor colorWithDeviceRed:(q)[0] / 255.0 green:(q)[1] / 255.0 blue:(q)[2] / 255.0 alpha:(q)[3] / 255.0 * (o)]
        NSShadow *sh = nil; if (j->shadow) { sh = [NSShadow new]; sh.shadowOffset = NSMakeSize(j->dx, -j->dy); sh.shadowBlurRadius = j->blur; sh.shadowColor = [NSColor colorWithDeviceWhite:0 alpha:j->opacity]; }
        if (j->stroke) { NSMutableDictionary *b = [a mutableCopy]; b[NSStrokeWidthAttributeName] = @(j->stroke_size * 100 / size); b[NSStrokeColorAttributeName] = COLOR(j->stroke_color, 1); if (sh) b[NSShadowAttributeName] = sh; sh = nil; [s drawWithRect:r options:NSStringDrawingUsesLineFragmentOrigin attributes:b]; }
        a[NSForegroundColorAttributeName] = COLOR(j->color, 1); if (sh) a[NSShadowAttributeName] = sh; [s drawWithRect:r options:NSStringDrawingUsesLineFragmentOrigin attributes:a];
        [NSGraphicsContext restoreGraphicsState]; CGContextRelease(c); *ow = w; *oh = h; return px;
    }
}
char *text_shorten(const char *text, float w, float size) { // cut with "..." to fit the width; new string
    @autoreleasepool {
        NSString *s = @(text) ?: @"", *t = s; NSDictionary *a = @{ NSFontAttributeName: [NSFont systemFontOfSize:MAX(size, 1)] };
        for (NSUInteger n = s.length; n && [t sizeWithAttributes:a].width > w;) { n = [s rangeOfComposedCharacterSequenceAtIndex:n - 1].location; t = [[s substringToIndex:n] stringByAppendingString:@"..."]; }
        return strdup(t.UTF8String);
    }
}
