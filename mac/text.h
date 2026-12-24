typedef struct { const char *text, *font, *assets; int size, color[4], align, w, h, shadow, stroke, stroke_color[4], wrap, overflow; float line, dx, dy, blur, opacity, stroke_size; } TextJob;
unsigned char *text_draw(const TextJob *j, int *w, int *h); // new RGBA picture, or 0
void text_measure(const char *text, const char *font, const char *assets, int size, float w, float h, float *ow, float *oh); // w, h: limits, 0 for none
char *text_shorten(const char *text, float w, float size);
