void window_open(int *w, int *h, void (*touch)(int what, float x, float y)); // what: 0 down, 1 move, 2 up
int window_events(void);
void window_show_frame(void);
void window_awake(int on); // keep the Mac from sleeping while someone plays in a browser
void window_save(const char *path, int w, int h);
void window_keys(void (*typed)(const char *)); // send typed text (0 = delete) to the game; 0 stops
char *window_ask(const char *title, const char *text, int max); // a box to type in; new string
void window_copy(const char *text);
typedef unsigned char *(*page_fetch_fn)(const char *path, unsigned long *n, char **type);
void window_page(const char *html, const char *path, double x, double y, double w, double h, page_fetch_fn fetch, int (*link)(const char *)); // position in pixels; html 0 closes
int window_page_open(void);
void window_page_save(const char *path);
void window_type(const char *text); // for testing
void window_close(void); // for testing
