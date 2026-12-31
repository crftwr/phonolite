/* phono_engine - the audio half of Phonolite.
 *
 * Everything that has to be on time lives here: the synth voices, the
 * sequencer (it runs inside the audio callback, so a step lands on its exact
 * sample whatever Python is doing), and the clock the UI reads to show what is
 * being heard. Python only edits data and sends commands; it is never called
 * from the audio thread.
 *
 * Threads: one producer (the UI thread) calls the setters and phono_send(); the
 * audio thread is the only consumer. Readers (phono_clock, phono_poll_steps, ...)
 * may run on any thread.
 */
#ifndef PHONO_ENGINE_H
#define PHONO_ENGINE_H

#include <stdint.h>

#ifdef _WIN32
#define PHONO_API __declspec(dllexport)
#else
#define PHONO_API __attribute__((visibility("default")))
#endif

#define PHONO_TRACKS 8
#define PHONO_SONG_ROWS 256
#define PHONO_CHAINS 128
#define PHONO_PHRASES 255
#define PHONO_STEPS 16
#define PHONO_INSTS 32
#define PHONO_TICKS 6            /* ticks per step: arp / retrig / delay / kill */
#define PHONO_EMPTY 0xFF         /* an empty song cell, chain step or inst */
#define PHONO_NOTE_NONE 0
#define PHONO_NOTE_OFF 128

/* A phrase step packed in 64 bits, so one atomic store edits it:
 * note | vel<<8 | inst<<16 | fx1<<24 | fx1v<<32 | fx2<<40 | fx2v<<48 */

enum { INST_PULSE, INST_SAW, INST_FM, INST_KICK, INST_SNARE, INST_HAT, INST_SUPER, INST_VOX, INST_TYPES };
enum { IP_VOLUME, IP_ATTACK, IP_DECAY, IP_SUSTAIN, IP_RELEASE, IP_CUTOFF, IP_RESO,
       IP_P1, IP_P2, IP_PAN, IP_DETUNE, IP_REVERB, IP_VIBRATO, IP_COUNT };

enum {
    CMD_PLAY_SONG = 1,   /* a = song row */
    CMD_PLAY_PHRASE,     /* a = track, b = phrase (loops it) */
    CMD_STOP,
    CMD_TEMPO,           /* a = bpm * 100 */
    CMD_NOTE_ON,         /* a = track, b = note, c = vel | inst << 8 */
    CMD_NOTE_OFF,        /* a = track */
    CMD_MUTE,            /* a = track, b = 0/1 */
    CMD_FX,              /* a = effect (FXB_*) | on << 8, b, c = its x and y, 0..65535 */
    CMD_FX_MASK,         /* a = the tracks that go through the effects, a bit each */
    CMD_LOOP_ROW,        /* a = 0/1: stay on the song row, once its chain has ended */
};

/* The performance effects, on the sum of the tracks in the mask, in this order.
 * x and y: REPEAT which note length (REPEAT_STEPS) and how much each repeat
 * fades; FILTER low-pass left of the middle, high-pass right of it, and the
 * resonance; CRUSH fewer samples, fewer bits; GATE which length (GATE_STEPS)
 * and how short it opens; ECHO which length (ECHO_STEPS) and the feedback. */
enum { FXB_REPEAT, FXB_FILTER, FXB_CRUSH, FXB_GATE, FXB_ECHO, FXB_COUNT };

typedef struct {
    uint32_t type;
    int32_t a, b, c;
    int64_t t_ns;        /* when the input that caused it happened (phono_now_ns) */
    uint64_t at_frame;   /* 0: as soon as possible; else the frame to act on */
    uint32_t id;         /* echoed in the latency record of a NOTE_ON */
} PhonoCmd;

typedef struct {
    uint64_t frame;      /* first frame of the latest buffer */
    int64_t cb_ns;       /* when that callback ran (raw) */
    double map_frame;    /* smoothed frame <-> time mapping: */
    double map_ns;       /*   time(f) = map_ns + (f - map_frame) / sr * 1e9 */
    double sample_rate;
    uint32_t period;     /* frames per callback */
    uint32_t periods;
    int32_t playing;     /* 0 stopped, 1 song, 2 phrase loop */
    double bpm;
    double cpu;          /* share of the period spent rendering, smoothed */
    uint32_t xruns;      /* callbacks that took longer than their period, and
                          * the underruns the device counted (Android) */
    double out_ns;       /* measured: from map_ns to when map_frame is heard;
                          * 0 when the platform does not say (all but Android) */
} PhonoClock;

typedef struct {
    uint64_t frame;      /* the frame the step starts on */
    uint8_t track, chain_step, phrase_step, phrase;
    uint16_t song_row, chain;
} PhonoStep;

typedef struct {
    uint32_t id;
    int64_t t_ns;
    uint64_t frame;      /* the frame the note started on */
} PhonoLatency;

typedef struct PhonoEngine PhonoEngine;

/* sample_rate 0 takes the device's own rate. backend: NULL for the platform
 * default, "null" for a silent real-time clock (tests, CI). */
PHONO_API PhonoEngine *phono_create(uint32_t sample_rate, uint32_t period, uint32_t periods);
PHONO_API int phono_start(PhonoEngine *e, const char *backend);
PHONO_API void phono_stop_device(PhonoEngine *e);
PHONO_API void phono_destroy(PhonoEngine *e);
PHONO_API const char *phono_device_info(PhonoEngine *e);

/* Offline: render frames of stereo float into out, as the callback would.
 * Only when the device is not started. */
PHONO_API void phono_render(PhonoEngine *e, float *out, uint32_t frames);
/* The same as 16-bit samples, for a file. Returns the peak, 0..1. */
PHONO_API float phono_render_s16(PhonoEngine *e, int16_t *out, uint32_t frames);

PHONO_API int64_t phono_now_ns(void);
PHONO_API int phono_send(PhonoEngine *e, const PhonoCmd *cmd);
PHONO_API void phono_clock(PhonoEngine *e, PhonoClock *out);
PHONO_API uint32_t phono_poll_steps(PhonoEngine *e, uint64_t *cursor, PhonoStep *out, uint32_t max);
PHONO_API uint32_t phono_poll_latency(PhonoEngine *e, uint64_t *cursor, PhonoLatency *out, uint32_t max);
/* the newest n master samples (mono) up to and including frame `upto` */
PHONO_API uint32_t phono_scope(PhonoEngine *e, uint64_t upto, float *out, uint32_t n);
PHONO_API void phono_levels(PhonoEngine *e, float *out /* PHONO_TRACKS + 2 */);

PHONO_API void phono_set_song(PhonoEngine *e, int row, int track, int chain);
PHONO_API void phono_set_chain(PhonoEngine *e, int chain, int step, int phrase, int transpose);
PHONO_API void phono_set_step(PhonoEngine *e, int phrase, int step, uint64_t packed);
PHONO_API void phono_set_inst(PhonoEngine *e, int inst, int type, const float *params /* IP_COUNT */);
PHONO_API void phono_set_track(PhonoEngine *e, int track, float volume, float pan);

#endif
