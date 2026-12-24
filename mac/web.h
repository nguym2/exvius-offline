// The game's web requests. Whatever address it asks for, they are answered inside the client by the game rules that
// Exvius Offline built into it ("NativeRules.request"). Nothing goes over the network. Included by java.h.
typedef struct { char path[8192], method[8], *headers, *reply; uint8_t *send, *body; size_t nsend, nbody; int status, sent; } Web;
static uint8_t *rules_request(const char *method, const char *path, const uint8_t *body, size_t n, const char *headers, size_t *out); // in java.h

static Web *web_open(const char *url) {
    const char *p = strstr(url, "://"); p = p ? strchr(p + 3, '/') : 0; Web *w = calloc(1, sizeof *w); strcpy(w->method, "GET"); w->headers = strdup("{}");
    if (strlcpy(w->path, p ? p : "/", sizeof w->path) >= sizeof w->path) { fprintf(stderr, "loader: web address too long\n"); w->sent = 1; }
    return w;
}
static char *json_text(const char *s) { // quoted and escaped
    char *o = malloc(strlen(s) * 6 + 3), *p = o; *p++ = '"';
    for (; *s; s++) if (*s == '"' || *s == '\\') { *p++ = '\\'; *p++ = *s; } else if ((uint8_t)*s < 32) p += sprintf(p, "\\u%04x", *s); else *p++ = *s;
    *p++ = '"'; *p = 0; return o;
}
static void web_header(Web *w, const char *k, const char *v) { // kept as one JSON object, the form the rules expect
    char *a = json_text(k), *b = json_text(v), *h; w->headers[strlen(w->headers) - 1] = 0;
    asprintf(&h, "%s%s%s:%s}", w->headers, w->headers[1] ? "," : "", a, b); free(a); free(b); free(w->headers); w->headers = h;
}
static uint32_t be32(const uint8_t *p) { return (uint32_t)p[0] << 24 | p[1] << 16 | p[2] << 8 | p[3]; }
static void web_run(Web *w) { // status stays 0 if the rules failed
    if (w->sent) return; w->sent = 1; size_t n; uint8_t *r = rules_request(w->method, w->path, w->send, w->nsend, w->headers, &n);
    uint32_t k = n >= 8 ? be32(r + 4) : 0; // reply: status, length of the content type, content type, body
    if (n < 8 || k > n - 8 || (int32_t)be32(r) <= 0) { fprintf(stderr, "loader: the game rules could not answer %s %s\n", w->method, w->path); free(r); return; }
    w->status = be32(r); w->nbody = n - 8 - k; w->body = malloc(w->nbody + 1); memcpy(w->body, r + 8 + k, w->nbody); w->body[w->nbody] = 0;
    asprintf(&w->reply, "HTTP/1.1 %d\r\nContent-Type: %.*s\r\nContent-Length: %zu", w->status, (int)k, r + 8, w->nbody); free(r);
}
static char *web_get(Web *w, const char *key) { // new string, or 0
    web_run(w); size_t k = strlen(key);
    for (char *l = w->reply ? strstr(w->reply, "\r\n") : 0; l; l = strstr(l, "\r\n")) { l += 2; if (!strncasecmp(l, key, k) && l[k] == ':') { l += k + 1; l += strspn(l, " "); return strndup(l, strcspn(l, "\r\n")); } }
    return 0;
}
static void web_clear(Web *w) { free(w->reply); free(w->body); free(w->send); w->reply = 0; w->body = w->send = 0; w->nbody = w->nsend = 0; }
static void web_free(Web *w) { web_clear(w); free(w->headers); free(w); }
