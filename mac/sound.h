// Android's sound system (OpenSL ES) played through macOS Audio Queues. Included by loader.c.
#include <AudioToolbox/AudioToolbox.h>
#include <pthread.h>
#include "stream.h"
static void *SL_IID_ENGINE = &SL_IID_ENGINE, *SL_IID_PLAY = &SL_IID_PLAY, *SL_IID_VOLUME = &SL_IID_VOLUME, *SL_IID_BUFFERQUEUE = &SL_IID_BUFFERQUEUE, *SL_IID_ANDROIDSIMPLEBUFFERQUEUE = &SL_IID_ANDROIDSIMPLEBUFFERQUEUE,
    *SL_IID_SEEK = &SL_IID_SEEK, *SL_IID_PREFETCHSTATUS = &SL_IID_PREFETCHSTATUS, *SL_IID_METADATAEXTRACTION = &SL_IID_METADATAEXTRACTION;
typedef struct Chunk { struct Chunk *next; uint32_t frames; int16_t data[]; } Chunk;
typedef struct Sound { // each itf points at a function table; OpenSL passes its address back as "self"
    void **object, **engine, **play, **volume, **queue;
    AudioQueueRef aq; void (*done)(void *q, void *ctx); void *ctx; _Atomic int queued, quiet; uint32_t index, state; int16_t level; int muted;
    uint32_t channels, rate, bits; int peak; uint64_t bytes, next;
    struct Sound *other; Chunk *first, *last; double at, played; float gain; int dead; // only when played in a browser
} Sound;
static void *sl_object[10], *sl_engine[15], *sl_play[12], *sl_volume[9], *sl_queue[4];
#define OWNER(self, field) ((Sound *)((uint8_t *)(self) - offsetof(Sound, field)))
static int sound_log, sound_web; static Sound *all_sounds; static pthread_mutex_t sound_lock = PTHREAD_MUTEX_INITIALIZER;
enum { SL_OK = 0, SL_BAD_PARAM = 2, SL_UNSUPPORTED = 12 };

static uint32_t sl_ok(void) { return SL_OK; }
static Sound *sound_new(void) { Sound *s = calloc(1, sizeof *s); s->object = sl_object; s->state = 1; return s; }
static uint32_t sl_state(void *self, uint32_t *st) { *st = 2; return SL_OK; } // realized
static uint32_t sl_interface(void *self, void *iid, void **out) {
    Sound *s = OWNER(self, object); *out = 0;
    if (iid == SL_IID_ENGINE && s->engine) *out = &s->engine;
    else if (iid == SL_IID_PLAY && s->play) *out = &s->play;
    else if (iid == SL_IID_VOLUME && s->volume) *out = &s->volume;
    else if ((iid == SL_IID_BUFFERQUEUE || iid == SL_IID_ANDROIDSIMPLEBUFFERQUEUE) && s->queue) *out = &s->queue;
    return *out ? SL_OK : SL_UNSUPPORTED;
}
static void drop_chunks(Sound *s) { for (Chunk *c; (c = s->first);) { s->first = c->next; free(c); s->queued--; } s->last = 0; s->at = 0; }
static void sl_destroy(void *self) { Sound *s = OWNER(self, object); if (sound_web && s->queue) { pthread_mutex_lock(&sound_lock); s->dead = 1; pthread_mutex_unlock(&sound_lock); return; } if (s->aq) { s->quiet++; AudioQueueDispose(s->aq, 1); } free(s); }
static uint32_t sl_mix(void *self, void **out, int n, void *ids, void *req) { *out = &sound_new()->object; return SL_OK; }

static void played(void *p, AudioQueueRef q, AudioQueueBufferRef b) {
    Sound *s = p; AudioQueueFreeBuffer(q, b); s->queued--;
    if (!s->quiet && s->done) { s->index++; s->done(&s->queue, s->ctx); }
}
static uint32_t sl_player(void *self, void **out, void **src, void *sink, int n, void *ids, void *req) {
    uint32_t *loc = src[0], *f = src[1]; // f: type, channels, rate in millihertz, bits, container bits, speaker mask, byte order
    if ((loc[0] != 0x800007bd && loc[0] != 6) || f[0] != 2) { fprintf(stderr, "loader: sound source type 0x%x not supported\n", loc[0]); *out = 0; return SL_UNSUPPORTED; }
    AudioStreamBasicDescription d = { f[2] / 1000.0, kAudioFormatLinearPCM, kAudioFormatFlagIsPacked | (f[3] > 8 ? kAudioFormatFlagIsSignedInteger : 0), f[1] * f[3] / 8, 1, f[1] * f[3] / 8, f[1], f[3], 0 };
    Sound *s = sound_new(); s->play = sl_play; s->volume = sl_volume; s->queue = sl_queue; s->channels = f[1]; s->rate = f[2] / 1000; s->bits = f[3];
    if (sound_log) fprintf(stderr, "[sound] %p: new player, %u channels %u Hz %u bits, room for %u\n", (void *)s, f[1], f[2] / 1000, f[3], loc[1]);
    if (sound_web) { if (f[3] != 16 || f[1] > 2 || !f[1]) { fprintf(stderr, "loader: %u-bit sound with %u channels not supported in the browser\n", f[3], f[1]); free(s); *out = 0; return SL_UNSUPPORTED; } s->gain = 1; pthread_mutex_lock(&sound_lock); s->other = all_sounds; all_sounds = s; pthread_mutex_unlock(&sound_lock); *out = &s->object; return SL_OK; }
    OSStatus e = AudioQueueNewOutput(&d, played, s, 0, 0, 0, &s->aq);
    if (e) { fprintf(stderr, "loader: macOS refused a sound player (%d)\n", (int)e); free(s); *out = 0; return SL_BAD_PARAM; }
    *out = &s->object; return SL_OK;
}
static uint32_t sl_set_play(void *self, uint32_t st) {
    Sound *s = OWNER(self, play); s->state = st;
    if (sound_web) return SL_OK; if (st == 3) AudioQueueStart(s->aq, 0); else AudioQueuePause(s->aq);
    return SL_OK;
}
static uint32_t sl_get_play(void *self, uint32_t *st) { *st = OWNER(self, play)->state; return SL_OK; }
static uint32_t sl_position(void *self, uint32_t *ms) { AudioTimeStamp t; Sound *s = OWNER(self, play); AudioStreamBasicDescription d; UInt32 n = sizeof d; *ms = 0; if (sound_web) { *ms = (uint32_t)(s->played * 1000 / s->rate); return SL_OK; }
    if (!AudioQueueGetProperty(s->aq, kAudioQueueProperty_StreamDescription, &d, &n) && !AudioQueueGetCurrentTime(s->aq, 0, &t, 0) && t.mSampleTime > 0) *ms = (uint32_t)(t.mSampleTime * 1000 / d.mSampleRate); return SL_OK; }
static void set_gain(Sound *s) { s->gain = s->muted || s->level <= -9600 ? 0 : s->level >= 0 ? 1 : powf(10, s->level / 2000.0f); if (!sound_web) AudioQueueSetParameter(s->aq, kAudioQueueParam_Volume, s->gain); }
static uint32_t sl_set_volume(void *self, int16_t mb) { Sound *s = OWNER(self, volume); s->level = mb; set_gain(s); return SL_OK; }
static uint32_t sl_get_volume(void *self, int16_t *mb) { *mb = OWNER(self, volume)->level; return SL_OK; }
static uint32_t sl_max_volume(void *self, int16_t *mb) { *mb = 0; return SL_OK; }
static uint32_t sl_mute(void *self, uint32_t on) { Sound *s = OWNER(self, volume); s->muted = on != 0; set_gain(s); return SL_OK; }
static uint32_t sl_enqueue(void *self, const void *data, uint32_t n) {
    Sound *s = OWNER(self, queue); AudioQueueBufferRef b;
    if (sound_web) { Chunk *c = n ? malloc(sizeof *c + n) : 0; if (!c) return SL_BAD_PARAM; c->next = 0; c->frames = n / 2 / s->channels; memcpy(c->data, data, n); pthread_mutex_lock(&sound_lock); if (s->last) s->last->next = c; else s->first = c; s->last = c; s->queued++; pthread_mutex_unlock(&sound_lock); return SL_OK; }
    if (!n || AudioQueueAllocateBuffer(s->aq, n, &b)) return SL_BAD_PARAM;
    if (sound_log && s->bits == 16) { // for checking: how much was played and how loud it was
        const int16_t *v = data; for (uint32_t i = 0; i < n / 2; i++) { int a = abs(v[i]); if (a > s->peak) s->peak = a; }
        static FILE *record; const char *to = getenv("SOUND_FILE"); if (to && !record) record = fopen(to, "wb"); if (record) fwrite(data, 1, n, record); // raw 16-bit samples
        if ((s->bytes += n) >= s->next) { fprintf(stderr, "[sound] %p: %u channels %u Hz, %.1f s sent, loudest %d of 32767, volume %d%s\n", (void *)s, s->channels, s->rate, s->bytes / 2.0 / s->channels / s->rate, s->peak, s->level, s->muted ? " muted" : ""); s->next += s->channels * s->rate * 4; s->peak = 0; }
    }
    memcpy(b->mAudioData, data, n); b->mAudioDataByteSize = n; s->queued++;
    if (AudioQueueEnqueueBuffer(s->aq, b, 0, 0)) { s->queued--; AudioQueueFreeBuffer(s->aq, b); return SL_BAD_PARAM; }
    return SL_OK;
}
static uint32_t sl_clear(void *self) { Sound *s = OWNER(self, queue); if (sound_web) { pthread_mutex_lock(&sound_lock); drop_chunks(s); pthread_mutex_unlock(&sound_lock); return SL_OK; } s->quiet++; AudioQueueReset(s->aq); s->quiet--; return SL_OK; }
static uint32_t sl_queue_state(void *self, uint32_t *st) { Sound *s = OWNER(self, queue); st[0] = s->queued; st[1] = s->index; return SL_OK; }
static uint32_t sl_on_done(void *self, void *fn, void *ctx) { Sound *s = OWNER(self, queue); s->ctx = ctx; s->done = fn; return SL_OK; }

static void *mixer(void *p) { // every 20 ms: add up what all players have and send it; stands still while nobody listens, like the game
    enum { N = 882 }; double due = 0;
    for (;;) {
        double now = CFAbsoluteTimeGetCurrent(); if (!stream_watched()) { due = 0; usleep(50000); continue; }
        if (now > due + 0.2) due = now; else if (now < due) usleep((useconds_t)((due - now) * 1e6)); due += N / 44100.0;
        float mix[N * 2] = { 0 }; int16_t out[N * 2]; int loud = 0; struct { Sound *s; int n; } done[32]; int nd = 0; pthread_mutex_lock(&sound_lock);
        for (Sound **q = &all_sounds, *s; (s = *q);) {
            if (s->dead) { *q = s->other; drop_chunks(s); free(s); continue; }
            q = &s->other; if (s->state != 3) continue; int finished = 0; double step = s->rate / 44100.0;
            for (int i = 0; i < N && s->first; i++) {
                Chunk *c = s->first; uint32_t k = (uint32_t)s->at, r = s->channels - 1; mix[2 * i] += c->data[k * (r + 1)] * s->gain; mix[2 * i + 1] += c->data[k * (r + 1) + r] * s->gain; s->at += step; s->played += step; // shortcut: nearest sample, exact at 44100 Hz, the only rate the game uses
                while (s->first && s->at >= s->first->frames) { c = s->first; s->at -= c->frames; s->first = c->next; if (!s->first) s->last = 0; free(c); s->queued--; finished++; }
            }
            if (finished && s->done && nd < 32) { s->index += finished; done[nd].s = s; done[nd++].n = finished; }
        }
        pthread_mutex_unlock(&sound_lock); // the game is called without the lock: it may hold its own while adding sound
        for (int i = 0; i < nd; i++) for (int k = 0; k < done[i].n && !done[i].s->dead; k++) done[i].s->done(&done[i].s->queue, done[i].s->ctx);
        for (int i = 0; i < N * 2; i++) { float v = mix[i]; out[i] = v > 32767 ? 32767 : v < -32768 ? -32768 : (int16_t)v; loud |= out[i]; }
        if (loud) stream_sound(out, N);
    }
}
static uint32_t sl_create(void **out, int n, void *opt, int ni, void *ids, void *req) { Sound *s = sound_new(); s->engine = sl_engine; *out = &s->object; return SL_OK; }
static void *stub_for(const char *name);
static void sound_init(void) {
    sound_log = getenv("SOUND_LOG") != 0; sound_web = getenv("WEB") != 0; pthread_t t; if (sound_web) pthread_create(&t, 0, mixer, 0);
    struct { void **t; int n; const char *name; } all[] = { { sl_object, 10, "object" }, { sl_engine, 15, "engine" }, { sl_play, 12, "play" }, { sl_volume, 9, "volume" }, { sl_queue, 4, "queue" } };
    for (int k = 0; k < 5; k++) for (int i = 0; i < all[k].n; i++) { char b[48]; snprintf(b, sizeof b, "OpenSL %s function %d", all[k].name, i); all[k].t[i] = stub_for(strdup(b)); }
    sl_object[0] = sl_ok; sl_object[2] = sl_state; sl_object[3] = sl_interface; sl_object[6] = sl_destroy; sl_object[7] = sl_ok;
    sl_engine[2] = sl_player; sl_engine[7] = sl_mix;
    sl_play[0] = sl_set_play; sl_play[1] = sl_get_play; sl_play[3] = sl_position;
    sl_volume[0] = sl_set_volume; sl_volume[1] = sl_get_volume; sl_volume[2] = sl_max_volume; sl_volume[3] = sl_mute;
    sl_queue[0] = sl_enqueue; sl_queue[1] = sl_clear; sl_queue[2] = sl_queue_state; sl_queue[3] = sl_on_done;
}
