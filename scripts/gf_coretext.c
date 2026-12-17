// SPDX-License-Identifier: MIT
#include <CoreFoundation/CoreFoundation.h>
#include <CoreGraphics/CoreGraphics.h>
#include <CoreText/CoreText.h>
#include <limits.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

enum { GF_OK, GF_TEXT, GF_FONT, GF_LINE, GF_MEMORY, GF_BITMAP };

static CFStringRef utf8(const char *bytes, size_t length) {
    if (length > LONG_MAX) return NULL;
    return CFStringCreateWithBytes(NULL, (const UInt8 *)bytes, (CFIndex)length,
                                   kCFStringEncodingUTF8, false);
}

static CTLineRef shape(CFStringRef text, CTFontRef font) {
    CFMutableAttributedStringRef styled = CFAttributedStringCreateMutable(NULL, 0);
    if (!styled) return NULL;
    CFAttributedStringReplaceString(styled, CFRangeMake(0, 0), text);
    CFRange range = CFRangeMake(0, CFStringGetLength(text));
    CFAttributedStringSetAttribute(styled, range, kCTFontAttributeName, font);
    CFAttributedStringSetAttribute(styled, range,
                                   kCTForegroundColorFromContextAttributeName,
                                   kCFBooleanTrue);
    CTLineRef result = CTLineCreateWithAttributedString(styled);
    CFRelease(styled);
    return result;
}

static int positions(CTLineRef line, double x, double scale,
                     double **out, size_t *count) {
    CFIndex total = CTLineGetGlyphCount(line);
    if (total == 0) return GF_OK;
    if (total < 0 || (size_t)total > SIZE_MAX / sizeof(double)) return GF_MEMORY;
    double *xs = malloc((size_t)total * sizeof(*xs));
    if (!xs) return GF_MEMORY;

    // A shaped run can expand or combine input characters.
    CFArrayRef runs = CTLineGetGlyphRuns(line);
    CFIndex used = 0;
    for (CFIndex i = 0; i < CFArrayGetCount(runs); ++i) {
        CTRunRef run = (CTRunRef)CFArrayGetValueAtIndex(runs, i);
        CFIndex n = CTRunGetGlyphCount(run);
        if (n < 0 || n > total - used) {
            free(xs);
            return GF_LINE;
        }
        CGPoint batch[64];
        for (CFIndex start = 0; start < n;) {
            CFIndex size = n - start < 64 ? n - start : 64;
            CTRunGetPositions(run, CFRangeMake(start, size), batch);
            for (CFIndex j = 0; j < size; ++j)
                xs[used++] = x + scale * batch[j].x;
            start += size;
        }
    }
    *out = xs;
    *count = (size_t)used;
    return GF_OK;
}

static int paint(CTLineRef line, uint8_t *pixels, size_t width, size_t height,
                 double x, double baseline, double scale, unsigned flags) {
    if (!width || !height || width > SIZE_MAX / height) return GF_BITMAP;
    CGColorSpaceRef gray = CGColorSpaceCreateDeviceGray();
    if (!gray) return GF_BITMAP;
    memset(pixels, 255, width * height);
    CGContextRef ctx = CGBitmapContextCreate(pixels, width, height, 8, width,
                                            gray, kCGImageAlphaNone);
    CGColorSpaceRelease(gray);
    if (!ctx) return GF_BITMAP;

    bool smooth = (flags & 1) != 0;
    bool subpixel = (flags & 2) != 0;
    bool quantize = (flags & 4) != 0;
    CGContextSetAllowsAntialiasing(ctx, true);
    CGContextSetShouldAntialias(ctx, true);
    CGContextSetAllowsFontSmoothing(ctx, smooth);
    CGContextSetShouldSmoothFonts(ctx, smooth);
    CGContextSetAllowsFontSubpixelPositioning(ctx, subpixel);
    CGContextSetShouldSubpixelPositionFonts(ctx, subpixel);
    CGContextSetAllowsFontSubpixelQuantization(ctx, quantize);
    CGContextSetShouldSubpixelQuantizeFonts(ctx, quantize);
    CGContextSetGrayFillColor(ctx, 26.0 / 255.0, 1.0);
    CGContextSetTextDrawingMode(ctx, kCGTextFill);
    CGContextSetTextMatrix(ctx, CGAffineTransformIdentity);
    CGContextScaleCTM(ctx, scale, scale);
    CGContextSetTextPosition(ctx, x / scale, ((double)height - baseline) / scale);
    CTLineDraw(line, ctx);
    CGContextRelease(ctx);
    return GF_OK;
}

// A null pixel buffer requests only the typographic advance.
int gf_layout(const char *text, size_t text_len, const char *face, size_t face_len,
              double size, double scale, unsigned flags, double x, double baseline,
              uint8_t *pixels, size_t width, size_t height,
              double **xs, size_t *count, double *advance) {
    *xs = NULL;
    *count = 0;
    *advance = 0;
    CTFontRef font = NULL;
    if (face_len) {
        CFStringRef name = utf8(face, face_len);
        if (!name) return GF_FONT;
        font = CTFontCreateWithName(name, size, NULL);
        CFRelease(name);
    } else {
        font = CTFontCreateUIFontForLanguage(kCTFontUIFontSystem, size, NULL);
    }
    if (!font) return GF_FONT;
    CFStringRef value = utf8(text, text_len);
    CTLineRef line = value ? shape(value, font) : NULL;
    CFRelease(font);
    if (!value) return GF_TEXT;
    CFRelease(value);
    if (!line) return GF_LINE;

    *advance = scale * CTLineGetTypographicBounds(line, NULL, NULL, NULL);
    int status = GF_OK;
    if (pixels) {
        status = paint(line, pixels, width, height, x, baseline, scale, flags);
        if (status == GF_OK) status = positions(line, x, scale, xs, count);
    }
    CFRelease(line);
    return status;
}

void gf_free_positions(double *xs) {
    free(xs);
}
