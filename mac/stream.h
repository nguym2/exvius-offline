// The game in a browser instead of a window. Everything here is called from the game's main loop, except stream_sound.
void stream_open(int port, const char *key, void (*touch)(int what, float x, float y), int w, int h);
int stream_ready(void); // once per frame: waits while nobody is connected; 0 when it is time to quit
void stream_touches(void); // hand over what the browser sent
void stream_frame(void); // after drawing: take the picture, if the browser is ready for one
void stream_sound(const short *stereo, int n); // 44100 Hz
int stream_watched(void);
char *stream_ask(const char *title, const char *text, int max); // a box to type in; new string
void stream_copy(const char *text);
void stream_page(const char *html, const char *path, double x, double y, double w, double h, unsigned char *(*fetch)(const char *, unsigned long *, char **), int (*link)(const char *)); // html 0 closes
void stream_code(const char *text); // prints a QR code
