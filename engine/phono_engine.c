/* phono_engine.c - see phono_engine.h. */
#define MA_NO_DECODING
#define MA_NO_ENCODING
#define MA_NO_GENERATION
#define MA_NO_RESOURCE_MANAGER
#define MA_NO_NODE_GRAPH
#define MA_NO_ENGINE
#define MINIAUDIO_IMPLEMENTATION
#include "miniaudio.h"

#include "phono_engine.h"

#include <math.h>
#include <stdatomic.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#ifdef __ANDROID__
#include <aaudio/AAudio.h>
#endif

#define CMD_RING 256        /* power of two */
#define STEP_RING 2048
#define LAT_RING 256
#define SCOPE_RING 8192
#define PENDING_MAX 64
#define TWO_PI 6.283185307179586
#define RV_LINES 4
#define RV_MAX 16384        /* the longest line, 45 ms, up to 192 kHz */
#define RV_PRE 4096         /* before the first echo: 15 ms, the same */
#define FXB_MAX 131072      /* the echo's and the repeat's memory, a power of two: 2.7 s at 48 kHz */

/* --- data the UI edits ------------------------------------------------------ */

typedef struct {
    _Atomic int type;
    _Atomic float p[IP_COUNT];
} Inst;

/* --- per-track voice --------------------------------------------------------- */

typedef struct {
    /* sequencer position */
    int active;
    int song_row, chain_step, phrase_step;
    /* what is sounding */
    int inst;
    int note;           /* midi note incl. transpose */
    float vel;
    double freq, target_freq, slide_per_sample;
    double ph1;                     /* drums */
    double ph[3][2], phm[3];        /* tones: chord note, detuned pair; FM's modulators */
    double ph7[3][7];               /* SUPER's saws */
    double lfo;                     /* VIBRATO: turns since the note began */
    float bp[3][2], bp_g[3], bp_k[3], bp_v[3];      /* VOX: its formants, and what they are set to */
    int bp_wait;                    /* samples until they are set again */
    int chord_n;                    /* CHD: how many notes, and their pitch over the first */
    double chord_mul[3];
    double metal[6];                /* the hat's six squares */
    float hp1, hp1_in, hp2, hp2_in;
    float last, click;              /* what the last note left off at, faded out under the next */
    float env;
    int stage;          /* 0 off, 1 attack, 2 decay, 3 sustain, 4 release */
    float sweep;        /* kick pitch / filter env, 1 -> 0 */
    /* filter (TPT state-variable) */
    float ic1, ic2;
    float cutoff_override;  /* <0: use the instrument's */
    float room_override;    /* RVB; <0: the instrument's reverb */
    float room;             /* on its way there, once an RVB has been */
    int room_moves;
    float echo_to, echo;    /* ECH: how much goes to the song's echo, and on the way there */
    /* fx within the step */
    int arp_x, arp_y;
    int retrig, kill_tick, delay_tick;
    uint64_t delayed;   /* the step to start at delay_tick */
    int delayed_transpose;
    uint32_t rng;
    float peak;
    int muted;
    float gain;         /* the fader and the mute, on their way to where they are set */
} Track;

/* One room for all tracks: a feedback delay network, its lines a few prime-ish
 * lengths that share few echoes, each losing its highs as it goes round. */
typedef struct {
    float line[RV_LINES][RV_MAX], pre[2][RV_PRE];
    float damp[RV_LINES], low[2];
    int len[RV_LINES], at[RV_LINES], pre_len, pre_at;
    float gain[RV_LINES], soft;
} Reverb;

/* The echo a song sends its tracks to (ECH): a dotted eighth, going from side
 * to side. */
typedef struct {
    float line[2][FXB_MAX], high[2], low[2];
    uint32_t w, quiet;
    double d;
    int on;             /* also while it rings on */
} SongEcho;

/* The performance effects (FXB_*). */
typedef struct {
    int on;
    float tx, ty;       /* where the finger is */
    float x, y, wet;    /* on the way there */
} FxCtl;

typedef struct {
    FxCtl c[FXB_COUNT];
    int mask;
    float send[PHONO_TRACKS];
    double beat;        /* in steps; whole on each step */
    float follow, ramp;         /* per frame: x and y towards tx, ty; wet */
    /* repeat: always recording, so that a slice can start on the step just past */
    float rep[2][FXB_MAX], rep_last[2], rep_click[2], rep_gain;
    uint32_t rep_w, rep_start, rep_n, since_step;
    int rep_state, rep_p, rep_turn;     /* state: 0 off, 1 waits for the step, 2 on */
    /* filter */
    float ic1[2], ic2[2], g, k;
    int coef_in;
    /* crush */
    float held[2], held_for;
    /* gate */
    float open;
    /* echo */
    float echo[2][FXB_MAX], echo_low[2];
    uint32_t echo_w, echo_quiet;
    double echo_d;
    int echo_on;        /* also while it rings on */
} FxBus;

struct PhonoEngine {
    ma_device device;
    int device_started;
    char info[256];

    double sr;
    uint32_t period, periods;

    /* edited data: song cells, chain steps, phrase steps */
    _Atomic uint8_t song[PHONO_SONG_ROWS][PHONO_TRACKS];
    _Atomic uint32_t chain[PHONO_CHAINS][PHONO_STEPS];     /* phrase | (transpose & 0xff) << 8 */
    _Atomic uint64_t phrase[PHONO_PHRASES][PHONO_STEPS];
    Inst inst[PHONO_INSTS];
    _Atomic float track_vol[PHONO_TRACKS], track_pan[PHONO_TRACKS];

    /* audio-thread state */
    Track tr[PHONO_TRACKS];
    Reverb rv;
    SongEcho ec;
    FxBus fx;
    int loop_row;
    int playing;        /* 0, 1 song, 2 phrase */
    int loop_track, loop_phrase;
    int entered_row;    /* a track moved to this song row during the step, or -1 */
    double bpm;
    double tick_len, tick_acc;
    int tick;
    uint64_t frame;     /* frames rendered so far */
    PhonoCmd pending[PENDING_MAX];
    int npending;

    /* command ring: UI -> audio */
    PhonoCmd cmds[CMD_RING];
    _Atomic uint64_t cmd_head, cmd_tail;

    /* rings: audio -> UI */
    PhonoStep steps[STEP_RING];
    _Atomic uint64_t step_head;
    PhonoLatency lats[LAT_RING];
    _Atomic uint64_t lat_head;
    float scope[SCOPE_RING];
    _Atomic uint64_t scope_head;     /* frames written */
    _Atomic float levels[PHONO_TRACKS + 2];

    /* clock (seqlock) */
    _Atomic uint32_t clk_seq;
    PhonoClock clk;
    double map_frame, map_ns;
    int map_init;
    uint32_t late;      /* callbacks that took longer than their period */

#ifdef __ANDROID__
    /* the AAudio stream (audio thread; see aaudio_tick) */
    AAudioStream *aa;   /* the one these are about: a new route opens another */
    int64_t aa_written;
    int32_t aa_xruns;
    uint32_t aa_periods;        /* bursts of buffer to start with */
    int64_t aa_next_ns;         /* when to read the timestamp again */
    double out_ns;
#endif
};

/* --- small helpers ---------------------------------------------------------- */

int64_t phono_now_ns(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (int64_t)ts.tv_sec * 1000000000LL + ts.tv_nsec;
}

static inline float rndf(uint32_t *s) {
    *s ^= *s << 13; *s ^= *s >> 17; *s ^= *s << 5;
    return (float)((int32_t)*s) * (1.0f / 2147483648.0f);
}

static inline double note_hz(double n) { return 440.0 * pow(2.0, (n - 69.0) / 12.0); }

static inline double polyblep(double t, double dt) {
    if (t < dt) { t /= dt; return t + t - t * t - 1.0; }
    if (t > 1.0 - dt) { t = (t - 1.0) / dt; return t * t + t + t + 1.0; }
    return 0.0;
}

static float ip(PhonoEngine *e, int inst, int p) {
    return atomic_load_explicit(&e->inst[inst & (PHONO_INSTS - 1)].p[p], memory_order_relaxed);
}

/* --- sequencer -------------------------------------------------------------- */

static void note_start(PhonoEngine *e, Track *t, int note, float vel, int inst) {
    if (inst >= 0 && inst < PHONO_INSTS) t->inst = inst;
    double hz = note_hz(note);
    if (t->slide_per_sample != 0.0 && t->stage != 0) {
        t->target_freq = hz;        /* slide from where it is */
    } else {
        t->freq = t->target_freq = hz;
        t->slide_per_sample = 0.0;
        t->ph1 = 0.0;
        /* saws and pulses a third of a turn apart, or a pair would start as one */
        double apart = atomic_load_explicit(&e->inst[t->inst].type, memory_order_relaxed) == INST_FM ? 0.0 : 0.37;
        for (int k = 0; k < 3; k++) { t->ph[k][0] = t->phm[k] = 0.0; t->ph[k][1] = apart; }
        /* spread out evenly, each time the same, so that no note starts as one loud saw */
        for (int k = 0; k < 3; k++)
            for (int j = 0; j < 7; j++) { double a = 0.618034 * (j + 1) + 0.29 * k; t->ph7[k][j] = a - floor(a); }
        memset(t->bp, 0, sizeof t->bp);
        t->bp_wait = 0;
        t->lfo = 0.0;
        t->click = t->last;
        t->ic1 = t->ic2 = 0.0f;
    }
    t->note = note;
    t->vel = vel;
    t->stage = 1;
    if (ip(e, t->inst, IP_ATTACK) <= 0.0005f) { t->env = 1.0f; t->stage = 2; }
    t->sweep = 1.0f;
}

static void note_release(Track *t) { if (t->stage) t->stage = 4; }

/* A new hit has its RVB and ECH from its start; only what sounds already, a
 * slide too, gets there smoothly. */
static void settle_levels(PhonoEngine *e, Track *t) {
    if (t->slide_per_sample != 0.0) return;
    if (t->room_moves) t->room = t->room_override >= 0.0f ? t->room_override : ip(e, t->inst, IP_REVERB);
    t->echo = t->echo_to;
}

static void apply_fx(PhonoEngine *e, Track *t, int cmd, int val) {
    switch (cmd) {
    case 'A': t->arp_x = (val >> 4) & 15; t->arp_y = val & 15; break;
    case 'H':
        t->chord_n = 1;
        if (val >> 4) t->chord_mul[t->chord_n++] = pow(2.0, (val >> 4) / 12.0);
        if (val & 15) t->chord_mul[t->chord_n++] = pow(2.0, (val & 15) / 12.0);
        break;
    case 'R': t->retrig = val > 0 ? (val > PHONO_TICKS ? PHONO_TICKS : val) : 0; break;
    case 'C': t->cutoff_override = val / 255.0f; break;
    case 'V':
        if (!t->room_moves) { t->room = ip(e, t->inst, IP_REVERB); t->room_moves = 1; }
        t->room_override = val / 255.0f;
        break;
    case 'E': t->echo_to = val / 255.0f; break;
    case 'K': t->kill_tick = val > 0 ? val : 1; break;
    case 'S': t->slide_per_sample = val > 0 ? 1.0 / (val * e->tick_len) : 0.0; break;
    default: break;
    }
}

static void trigger_step(PhonoEngine *e, Track *t, uint64_t s, int transpose) {
    int note = s & 0xff, vel = (s >> 8) & 0xff, inst = (s >> 16) & 0xff;
    int f1 = (s >> 24) & 0xff, f1v = (s >> 32) & 0xff, f2 = (s >> 40) & 0xff, f2v = (s >> 48) & 0xff;
    /* RET and KIL last one step; ARP, CHD and SLD stay with the note until the
     * next one, so a held chord keeps arpeggiating. */
    t->retrig = 0; t->kill_tick = 0;
    if (note == PHONO_NOTE_NONE && !f1 && !f2) return;
    if (note != PHONO_NOTE_NONE) {
        t->arp_x = t->arp_y = 0;
        t->chord_n = 1;
        if (f1 != 'S' && f2 != 'S') t->slide_per_sample = 0.0;
    }
    if (f1) apply_fx(e, t, f1, f1v);
    if (f2) apply_fx(e, t, f2, f2v);
    if (note == PHONO_NOTE_OFF) { note_release(t); return; }
    if (note == PHONO_NOTE_NONE) return;
    float v = vel ? vel / 127.0f : (t->vel > 0 ? t->vel : 1.0f);
    note_start(e, t, note + transpose, v, inst == PHONO_EMPTY ? -1 : inst);
    settle_levels(e, t);
}

static void publish_step(PhonoEngine *e, int track, int row, int chain, int cs, int ph, int ps) {
    uint64_t h = atomic_load_explicit(&e->step_head, memory_order_relaxed);
    PhonoStep *d = &e->steps[h & (STEP_RING - 1)];
    d->frame = e->frame; d->track = (uint8_t)track; d->song_row = (uint16_t)row;
    d->chain = (uint16_t)chain; d->chain_step = (uint8_t)cs; d->phrase = (uint8_t)ph; d->phrase_step = (uint8_t)ps;
    atomic_store_explicit(&e->step_head, h + 1, memory_order_release);
}

static int block_start(PhonoEngine *e, int t, int row) {
    while (row > 0 && atomic_load_explicit(&e->song[row - 1][t], memory_order_relaxed) != PHONO_EMPTY) row--;
    return row;
}

static int first_chain_step(PhonoEngine *e, int ch) {
    for (int i = 0; i < PHONO_STEPS; i++)
        if ((atomic_load_explicit(&e->chain[ch][i], memory_order_relaxed) & 0xff) != PHONO_EMPTY) return i;
    return -1;
}

/* Moves track t to the next phrase step; returns 0 when it has nothing to play. */
static void advance(PhonoEngine *e, Track *t, int ti) {
    if (e->playing == 2) { t->phrase_step = (t->phrase_step + 1) % PHONO_STEPS; return; }
    if (++t->phrase_step < PHONO_STEPS) return;
    t->phrase_step = 0;
    int ch = atomic_load_explicit(&e->song[t->song_row][ti], memory_order_relaxed);
    int next = t->chain_step + 1;
    if (ch != PHONO_EMPTY && next < PHONO_STEPS &&
        (atomic_load_explicit(&e->chain[ch][next], memory_order_relaxed) & 0xff) != PHONO_EMPTY) {
        t->chain_step = next;
        return;
    }
    int row = t->song_row + 1;
    if (e->loop_row)
        row = t->song_row;
    else if (row >= PHONO_SONG_ROWS || atomic_load_explicit(&e->song[row][ti], memory_order_relaxed) == PHONO_EMPTY)
        row = block_start(e, ti, t->song_row);
    t->song_row = row;
    e->entered_row = row;
    ch = atomic_load_explicit(&e->song[row][ti], memory_order_relaxed);
    t->chain_step = ch == PHONO_EMPTY ? 0 : (first_chain_step(e, ch) < 0 ? 0 : first_chain_step(e, ch));
}

static void join_tracks(PhonoEngine *e, int row) {
    /* A track with nothing to play joins when another track reaches a song
     * row it has a chain on - after the step, so both start on the next one. */
    for (int ti = 0; ti < PHONO_TRACKS; ti++) {
        Track *t = &e->tr[ti];
        int ch = atomic_load_explicit(&e->song[row][ti], memory_order_relaxed);
        if (t->active || ch == PHONO_EMPTY) continue;
        t->active = 1; t->song_row = row; t->phrase_step = 0; t->delay_tick = 0;
        int f = first_chain_step(e, ch);
        t->chain_step = f < 0 ? 0 : f;
    }
}

static void step_tracks(PhonoEngine *e) {
    e->entered_row = -1;
    for (int ti = 0; ti < PHONO_TRACKS; ti++) {
        Track *t = &e->tr[ti];
        if (!t->active) continue;
        int ph, transpose = 0, ch = -1;
        if (e->playing == 2) {
            ph = e->loop_phrase;
        } else {
            ch = atomic_load_explicit(&e->song[t->song_row][ti], memory_order_relaxed);
            if (ch == PHONO_EMPTY) { advance(e, t, ti); continue; }
            uint32_t c = atomic_load_explicit(&e->chain[ch][t->chain_step], memory_order_relaxed);
            ph = c & 0xff;
            transpose = (int8_t)((c >> 8) & 0xff);
            if (ph == PHONO_EMPTY) { advance(e, t, ti); continue; }
        }
        uint64_t s = atomic_load_explicit(&e->phrase[ph][t->phrase_step], memory_order_relaxed);
        publish_step(e, ti, t->song_row, ch < 0 ? 0xffff : ch, t->chain_step, ph, t->phrase_step);
        int f1 = (s >> 24) & 0xff, f2 = (s >> 40) & 0xff;
        int dly = f1 == 'D' ? (int)((s >> 32) & 0xff) : f2 == 'D' ? (int)((s >> 48) & 0xff) : 0;
        if (dly > 0 && dly < PHONO_TICKS) {
            t->delay_tick = dly; t->delayed = s; t->delayed_transpose = transpose;
        } else {
            t->delay_tick = 0;
            trigger_step(e, t, s, transpose);
        }
        advance(e, t, ti);
    }
    if (e->entered_row >= 0 && e->playing == 1) join_tracks(e, e->entered_row);
}

static void tick_tracks(PhonoEngine *e) {
    for (int ti = 0; ti < PHONO_TRACKS; ti++) {
        Track *t = &e->tr[ti];
        if (t->delay_tick && t->delay_tick == e->tick) {
            t->delay_tick = 0;
            trigger_step(e, t, t->delayed, t->delayed_transpose);
        }
        if (t->kill_tick && e->tick == t->kill_tick) { note_release(t); t->kill_tick = 0; }
        if (t->retrig && e->tick % t->retrig == 0 && e->tick && t->stage) {
            t->env = 1.0f; t->stage = 2; t->sweep = 1.0f;
        }
        if ((t->arp_x || t->arp_y) && t->stage) {
            int k = e->tick % 3, off = k == 0 ? 0 : k == 1 ? t->arp_x : t->arp_y;
            t->freq = t->target_freq = note_hz(t->note + off);
        }
    }
}

static void play_song(PhonoEngine *e, int row) {
    e->playing = 1;
    for (int ti = 0; ti < PHONO_TRACKS; ti++) {
        Track *t = &e->tr[ti];
        int ch = atomic_load_explicit(&e->song[row][ti], memory_order_relaxed);
        t->active = ch != PHONO_EMPTY;
        t->song_row = row; t->phrase_step = 0; t->delay_tick = 0;
        t->chain_step = t->active && first_chain_step(e, ch) > 0 ? first_chain_step(e, ch) : 0;
    }
    e->tick = 0; e->tick_acc = 0.0;
    e->fx.beat = 0.0; e->fx.since_step = 0;
    step_tracks(e);
}

static void play_phrase(PhonoEngine *e, int track, int ph) {
    e->playing = 2; e->loop_track = track; e->loop_phrase = ph;
    for (int ti = 0; ti < PHONO_TRACKS; ti++) {
        e->tr[ti].active = ti == track;
        e->tr[ti].phrase_step = 0; e->tr[ti].delay_tick = 0;
    }
    e->tick = 0; e->tick_acc = 0.0;
    e->fx.beat = 0.0; e->fx.since_step = 0;
    step_tracks(e);
}

static void stop_all(PhonoEngine *e) {
    e->playing = 0;
    for (int ti = 0; ti < PHONO_TRACKS; ti++) { e->tr[ti].active = 0; note_release(&e->tr[ti]); }
}

static void set_tempo(PhonoEngine *e, double bpm) {
    if (bpm < 20) bpm = 20;
    if (bpm > 400) bpm = 400;
    e->bpm = bpm;
    e->tick_len = e->sr * 60.0 / (bpm * 4.0) / PHONO_TICKS;
}

/* CUT, RVB and ECH hold until the next one, but not into what is played next. */
static void forget_levels(Track *t) {
    t->cutoff_override = t->room_override = -1.0f;
    t->echo_to = 0.0f;
}

static void forget_all_levels(PhonoEngine *e) {
    for (int ti = 0; ti < PHONO_TRACKS; ti++) forget_levels(&e->tr[ti]);
}

static void fx_set(PhonoEngine *e, int which, int on, float x, float y) {
    if (which < 0 || which >= FXB_COUNT) return;
    FxBus *b = &e->fx;
    FxCtl *c = &b->c[which];
    c->tx = x < 0.0f ? 0.0f : x > 1.0f ? 1.0f : x;
    c->ty = y < 0.0f ? 0.0f : y > 1.0f ? 1.0f : y;
    if (on && !c->on) {
        if (c->wet <= 0.0f) { c->x = c->tx; c->y = c->ty; }
        if (which == FXB_REPEAT) {
            /* From the step just past, when the finger was a little late for
             * it, or else from the next one. */
            double step = e->tick_len * PHONO_TICKS;
            int late = !e->playing ? 0 : b->since_step < 0.4 * step ? (int)b->since_step : -1;
            b->rep_state = late < 0 ? 1 : 2;
            if (late < 0) late = 0;
            b->rep_start = b->rep_w - (uint32_t)late;
            b->rep_n = (uint32_t)late; b->rep_p = late; b->rep_turn = 0; b->rep_gain = 1.0f;
        }
    }
    c->on = on;
}

static void run_cmd(PhonoEngine *e, const PhonoCmd *c) {
    switch (c->type) {
    case CMD_PLAY_SONG: forget_all_levels(e); play_song(e, c->a < 0 ? 0 : c->a % PHONO_SONG_ROWS); break;
    case CMD_PLAY_PHRASE: forget_all_levels(e); play_phrase(e, c->a & 7, c->b % PHONO_PHRASES); break;
    case CMD_STOP: stop_all(e); break;
    case CMD_TEMPO: set_tempo(e, c->a / 100.0); break;
    case CMD_NOTE_ON: {
        Track *t = &e->tr[c->a & 7];
        t->arp_x = t->arp_y = 0; t->retrig = 0; t->kill_tick = 0; t->slide_per_sample = 0.0;
        t->chord_n = 1;
        if (!e->playing) forget_levels(t);
        int vel = c->c & 0xff, inst = (c->c >> 8) & 0xff;
        note_start(e, t, c->b, vel ? vel / 127.0f : 1.0f, inst == PHONO_EMPTY ? -1 : inst);
        settle_levels(e, t);
        uint64_t h = atomic_load_explicit(&e->lat_head, memory_order_relaxed);
        PhonoLatency *l = &e->lats[h & (LAT_RING - 1)];
        l->id = c->id; l->t_ns = c->t_ns; l->frame = e->frame;
        atomic_store_explicit(&e->lat_head, h + 1, memory_order_release);
        break;
    }
    case CMD_NOTE_OFF: note_release(&e->tr[c->a & 7]); break;
    case CMD_MUTE: e->tr[c->a & 7].muted = c->b != 0; break;
    case CMD_FX: fx_set(e, c->a & 0xff, (c->a >> 8) & 1, c->b / 65535.0f, c->c / 65535.0f); break;
    case CMD_FX_MASK: e->fx.mask = c->a & 0xff; break;
    case CMD_LOOP_ROW: e->loop_row = c->a != 0; break;
    default: break;
    }
}

/* --- synthesis -------------------------------------------------------------- */

static inline float env_step(PhonoEngine *e, Track *t) {
    int i = t->inst;
    switch (t->stage) {
    case 1: {
        float a = ip(e, i, IP_ATTACK);
        t->env += (float)(1.0 / (a * e->sr));
        if (t->env >= 1.0f) { t->env = 1.0f; t->stage = 2; }
        break;
    }
    case 2: {
        float d = ip(e, i, IP_DECAY), s = ip(e, i, IP_SUSTAIN);
        float k = (float)exp(-4.6 / ((d > 0.001f ? d : 0.001f) * e->sr));
        t->env = s + (t->env - s) * k;
        if (s <= 0.0001f && t->env < 0.0005f) { t->env = 0.0f; t->stage = 0; }
        break;
    }
    case 3: break;
    case 4: {
        float r = ip(e, i, IP_RELEASE);
        t->env *= (float)exp(-4.6 / ((r > 0.001f ? r : 0.001f) * e->sr));
        if (t->env < 0.0005f) { t->env = 0.0f; t->stage = 0; }
        break;
    }
    default: return 0.0f;
    }
    return t->env;
}

static inline float svf_lp(Track *t, float x, float fc01, float reso, double sr) {
    double fc = 20.0 * pow(1000.0, fc01);           /* 20 Hz .. 20 kHz */
    if (fc > sr * 0.45) fc = sr * 0.45;
    float g = (float)tan(3.14159265358979323846 * fc / sr);
    float k = 2.0f - 1.95f * reso;
    float a1 = 1.0f / (1.0f + g * (g + k)), a2 = g * a1, a3 = g * a2;
    float v3 = x - t->ic2;
    float v1 = a1 * t->ic1 + a2 * v3;
    float v2 = t->ic2 + a2 * t->ic1 + a3 * v3;
    t->ic1 = 2.0f * v1 - t->ic1;
    t->ic2 = 2.0f * v2 - t->ic2;
    return v2;
}

/* The vowels a VOX goes through, dark to bright: U O A E I. Three formants
 * each, in Hz, and how loud they are. */
static const float vowels[5][6] = {
    {325, 700, 2530, 1.0f, 0.5f, 0.3f}, {500, 900, 2540, 1.0f, 0.9f, 0.5f}, {800, 1250, 2600, 1.1f, 1.3f, 1.0f},
    {480, 1900, 2600, 1.0f, 2.2f, 1.8f}, {300, 2250, 3000, 1.0f, 2.6f, 2.4f}};

static inline float formants(PhonoEngine *e, Track *t, float x, float vowel, float reso) {
    if (t->bp_wait-- <= 0) {
        t->bp_wait = 15;
        float at = (vowel < 0.0f ? 0.0f : vowel > 1.0f ? 1.0f : vowel) * 4.0f;
        int a = at >= 4.0f ? 3 : (int)at;
        /* high notes put more into the formants: even that out */
        float even = t->freq > 200.0 ? (float)pow(200.0 / t->freq, 0.4) : 1.0f;
        for (int k = 0; k < 3; k++) {
            double hz = vowels[a][k] + (at - a) * (vowels[a + 1][k] - vowels[a][k]);
            if (k == 0 && hz < t->freq) hz = t->freq;       /* as a singer opens up for the high notes */
            if (k == 1 && hz < t->freq * 1.6) hz = t->freq * 1.6;
            if (hz > e->sr * 0.4) hz = e->sr * 0.4;
            t->bp_g[k] = (float)tan(3.14159265358979323846 * hz / e->sr);
            t->bp_k[k] = (k == 0 ? 0.42f : 0.2f) * (1.2f - reso);
            t->bp_v[k] = vowels[a][k + 3] + (at - a) * (vowels[a + 1][k + 3] - vowels[a][k + 3]);
            t->bp_v[k] *= even;
        }
    }
    float y = x * 0.06f;
    for (int k = 0; k < 3; k++) {
        float g = t->bp_g[k], q = t->bp_k[k], *z = t->bp[k];
        float a1 = 1.0f / (1.0f + g * (g + q)), v3 = x - z[1];
        float v1 = a1 * (z[0] + g * v3), v2 = z[1] + g * v1;
        z[0] = 2.0f * v1 - z[0]; z[1] = 2.0f * v2 - z[1];
        y += v1 * q * t->bp_v[k];
    }
    return y * 1.15f;
}

static inline float voice(PhonoEngine *e, Track *t) {
    if (!t->stage) return 0.0f;
    int i = t->inst, type = atomic_load_explicit(&e->inst[i].type, memory_order_relaxed);
    float env = env_step(e, t);
    if (t->slide_per_sample != 0.0 && t->freq != t->target_freq) {
        double r = pow(t->target_freq / t->freq, t->slide_per_sample);
        double nf = t->freq * r;
        if ((r > 1.0 && nf > t->target_freq) || (r < 1.0 && nf < t->target_freq)) nf = t->target_freq;
        t->freq = nf;
    }
    float p1 = ip(e, i, IP_P1), p2 = ip(e, i, IP_P2);
    double dt = t->freq / e->sr;
    float vib = ip(e, i, IP_VIBRATO);
    if (vib > 0.001f) {
        /* it comes in once the note is held: up to half a semitone, 5.6 a second */
        double since = t->lfo / 5.6, depth = since < 0.15 ? 0.0 : since < 0.5 ? (since - 0.15) / 0.35 : 1.0;
        dt *= 1.0 + vib * depth * 0.0293 * sin(TWO_PI * t->lfo);
        t->lfo += 5.6 / e->sr;
    }
    float x = 0.0f;
    switch (type) {
    case INST_PULSE: case INST_SAW: case INST_FM: {
        /* One oscillator for each note of the chord, or two, up to 25 cents
         * apart either way, with DETUNE. */
        float det = ip(e, i, IP_DETUNE);
        int pair = det > 0.001f ? 2 : 1;
        double spread = det * 25.0 * 0.00057779, sum = 0.0;
        double pw = p1 < 0.02f ? 0.02 : p1 > 0.98f ? 0.98 : p1;
        double index = 0.0;
        if (type == INST_FM) {
            /* The overtones die away with the note, down to almost a sine, as
             * a struck bar's do; and high notes get fewer of them. */
            index = p2 * (0.06 + 0.94 * env);
            if (t->freq > 523.25) index *= sqrt(523.25 / t->freq);
        }
        for (int k = 0; k < t->chord_n; k++) {
            double dk = dt * t->chord_mul[k], m = 0.0;
            if (type == INST_FM) {
                m = sin(TWO_PI * t->phm[k]) * index;
                t->phm[k] += dk * (p1 > 0.0f ? p1 : 1.0f); t->phm[k] -= floor(t->phm[k]);
            }
            for (int j = 0; j < pair; j++) {
                double d = pair == 1 ? dk : dk * (j ? 1.0 + spread : 1.0 - spread);
                double *ph = &t->ph[k][j];
                if (type == INST_FM) {
                    sum += sin(TWO_PI * *ph + m) * 0.6;
                } else if (type == INST_SAW) {
                    sum += (2.0 * *ph - 1.0 - polyblep(*ph, d)) * 0.5;
                } else {
                    double t2 = *ph - pw + (*ph < pw ? 1.0 : 0.0);
                    sum += ((*ph < pw ? 1.0 : -1.0) + polyblep(*ph, d) - polyblep(t2, d)) * 0.5;
                }
                *ph += d; *ph -= floor(*ph);
            }
        }
        x = (float)(sum * (pair == 2 ? 0.65 : 1.0) * (t->chord_n > 1 ? 0.6 : 1.0));
        break;
    }
    case INST_SUPER: {
        /* seven saws, up to 40 cents apart; WIDTH is how loud the outer six are */
        static const double off[7] = {0.0, -0.21, 0.23, -0.61, 0.65, -1.0, 1.0};
        double spread = ip(e, i, IP_DETUNE) * 40.0 * 0.00057779, mid = 0.0, side = 0.0;
        for (int k = 0; k < t->chord_n; k++)
            for (int j = 0; j < 7; j++) {
                double d = dt * t->chord_mul[k] * (1.0 + off[j] * spread), *ph = &t->ph7[k][j];
                double s = 2.0 * *ph - 1.0 - polyblep(*ph, d);
                if (j) side += s; else mid += s;
                *ph += d; *ph -= floor(*ph);
            }
        x = (float)((mid * 0.5 + side * 0.3 * p1) / (1.0 + p1) * (t->chord_n > 1 ? 0.6 : 1.0));
        break;
    }
    case INST_VOX: {
        /* a buzz and some breath, to be sung by formants() */
        double sum = 0.0, spread = ip(e, i, IP_DETUNE) * 25.0 * 0.00057779;
        int pair = spread > 0.00001 ? 2 : 1;
        for (int k = 0; k < t->chord_n; k++)
            for (int j = 0; j < pair; j++) {
                double d = dt * t->chord_mul[k] * (j ? 1.0 + spread : 1.0 - spread), *ph = &t->ph[k][j];
                sum += (2.0 * *ph - 1.0 - polyblep(*ph, d)) * (pair == 2 ? 0.35 : 0.5);
                *ph += d; *ph -= floor(*ph);
            }
        x = (float)(sum * (t->chord_n > 1 ? 0.6 : 1.0)) + rndf(&t->rng) * 0.35f * p1;
        break;
    }
    case INST_KICK: {
        double f = t->freq * (1.0 + p1 * t->sweep * t->sweep);
        t->sweep *= (float)exp(-1.0 / ((p2 > 0.001f ? p2 : 0.001f) * e->sr));
        x = (float)sin(TWO_PI * t->ph1);
        t->ph1 += f / e->sr; if (t->ph1 >= 1.0) t->ph1 -= 1.0;
        break;
    }
    case INST_SNARE: {
        float tone = (float)sin(TWO_PI * t->ph1);
        t->ph1 += dt; if (t->ph1 >= 1.0) t->ph1 -= 1.0;
        float n = rndf(&t->rng);
        x = (tone * (1.0f - p1) + n * p1) * 0.7f;
        break;
    }
    case INST_HAT: {
        /* Six squares that fit no scale (an analogue drum machine's) and some
         * noise; two high-passes leave the shimmer on top. */
        static const double hz[6] = {205.3, 304.4, 369.6, 522.7, 540.0, 800.0};
        float n = rndf(&t->rng) * 0.55f;
        for (int k = 0; k < 6; k++) {
            t->metal[k] += hz[k] * 1.6 / e->sr; if (t->metal[k] >= 1.0) t->metal[k] -= 1.0;
            n += t->metal[k] < 0.5 ? 0.16f : -0.16f;
        }
        float a = (float)(1.0 / (1.0 + TWO_PI * 5000.0 / e->sr));
        t->hp1 = a * (t->hp1 + n - t->hp1_in); t->hp1_in = n;
        t->hp2 = a * (t->hp2 + t->hp1 - t->hp2_in); t->hp2_in = t->hp1;
        x = t->hp2 * 1.5f;
        break;
    }
    default: break;
    }
    float fc = t->cutoff_override >= 0.0f ? t->cutoff_override : ip(e, i, IP_CUTOFF);
    if (type == INST_VOX) {
        /* CUTOFF is the vowel; each note starts darker by MOVE and opens to it: "wa" */
        t->sweep *= (float)exp(-1.0 / (0.06 * e->sr));
        return formants(e, t, x, fc - p2 * t->sweep, ip(e, i, IP_RESO)) * env * t->vel * ip(e, i, IP_VOLUME);
    }
    if (type == INST_SAW || type == INST_SUPER) fc += p2 * t->sweep * (1.0f - fc);
    if (type == INST_SAW || type == INST_SUPER || type == INST_SNARE)
        t->sweep *= (float)exp(-1.0 / (0.15 * e->sr));
    if (fc < 0.999f) x = svf_lp(t, x, fc, ip(e, i, IP_RESO), e->sr);
    return x * env * t->vel * ip(e, i, IP_VOLUME);
}

/* --- reverb ----------------------------------------------------------------- */

static void reverb_init(PhonoEngine *e) {
    static const double ms[RV_LINES] = {29.7, 34.1, 38.9, 43.7};
    Reverb *r = &e->rv;
    memset(r, 0, sizeof *r);
    for (int k = 0; k < RV_LINES; k++) {
        r->len[k] = (int)(ms[k] * e->sr / 1000.0) | 1;
        if (r->len[k] > RV_MAX) r->len[k] = RV_MAX;
        r->gain[k] = (float)pow(10.0, -3.0 * ms[k] / 1700.0);      /* -60 dB in 1.7 s */
    }
    r->pre_len = (int)(0.015 * e->sr);
    if (r->pre_len > RV_PRE) r->pre_len = RV_PRE;
    r->soft = (float)exp(-TWO_PI * 5200.0 / e->sr);
}

/* l, r: what is sent; replaced by what comes back. */
static inline void reverb(Reverb *r, float *l, float *rt) {
    float in[2] = {r->pre[0][r->pre_at], r->pre[1][r->pre_at]};
    /* no lows into the room (they only blur the bass), and a floor under the
     * tail, so that it never gets to the slow, tiniest floats */
    r->low[0] += 0.03f * (*l - r->low[0]); r->low[1] += 0.03f * (*rt - r->low[1]);
    r->pre[0][r->pre_at] = *l - r->low[0] + 1e-15f;
    r->pre[1][r->pre_at] = *rt - r->low[1] + 1e-15f;
    if (++r->pre_at >= r->pre_len) r->pre_at = 0;
    float o[RV_LINES], sum = 0.0f;
    for (int k = 0; k < RV_LINES; k++) {
        r->damp[k] = r->line[k][r->at[k]] + r->soft * (r->damp[k] - r->line[k][r->at[k]]);
        o[k] = r->damp[k] * r->gain[k];
        sum += o[k];
    }
    for (int k = 0; k < RV_LINES; k++) {
        r->line[k][r->at[k]] = in[k & 1] + o[k] - 0.5f * sum;      /* a Householder mix: loses nothing */
        if (++r->at[k] >= r->len[k]) r->at[k] = 0;
    }
    *l = 0.6f * (o[0] + o[2]); *rt = 0.6f * (o[1] + o[3]);
}

/* --- the song's echo ---------------------------------------------------------- */

#define SONG_ECHO_STEPS 3.0
#define SONG_ECHO_BACK 0.55f
#define SONG_ECHO_LOUD 1.4f

/* v: what is sent; replaced by what comes back. */
static inline void song_echo(PhonoEngine *e, float *v) {
    SongEcho *c = &e->ec;
    if (!c->on && v[0] == 0.0f && v[1] == 0.0f) return;
    double want = SONG_ECHO_STEPS * e->tick_len * PHONO_TICKS;
    if (want > FXB_MAX - 4) want = FXB_MAX - 4;
    if (!c->on) { c->on = 1; c->d = want; }
    c->d += (want - c->d) * 0.0004;
    uint32_t whole = (uint32_t)c->d;
    float part = (float)(c->d - whole), loud = 0.0f, o[2];
    for (int k = 0; k < 2; k++) {
        const float *m = c->line[k];
        o[k] = m[(c->w - whole) & (FXB_MAX - 1)] * (1.0f - part) + m[(c->w - whole - 1) & (FXB_MAX - 1)] * part;
        c->high[k] += 0.4f * (o[k] - c->high[k]);       /* each turn a little duller */
    }
    for (int k = 0; k < 2; k++) {
        /* no lows, which would only blur the bass; back in on the other side */
        c->low[k] += 0.025f * (v[k] - c->low[k]);
        float in = v[k] - c->low[k] + c->high[1 - k] * SONG_ECHO_BACK;
        c->line[k][c->w & (FXB_MAX - 1)] = tanhf(in);
        loud += fabsf(o[k]) + fabsf(in);
        v[k] = SONG_ECHO_LOUD * o[k];
    }
    c->w++;
    c->quiet = loud > 1e-4f ? 0 : c->quiet + 1;
    if (c->quiet > whole + 1) {         /* nothing left in what it still reads */
        c->high[0] = c->high[1] = c->low[0] = c->low[1] = 0.0f;
        c->on = 0;
        c->quiet = 0;
    }
}

/* --- the performance effects -------------------------------------------------- */

/* Lengths in steps, from the left of the pad to its right. phonolite/live.py
 * names them: change both together. */
static const float REPEAT_STEPS[6] = {4.0f, 3.0f, 2.0f, 1.0f, 0.5f, 0.25f};
static const float GATE_STEPS[6] = {4.0f, 2.0f, 4.0f / 3.0f, 1.0f, 2.0f / 3.0f, 0.5f};
static const float ECHO_STEPS[5] = {1.0f, 2.0f, 3.0f, 4.0f, 6.0f};

static void fx_init(PhonoEngine *e) {
    FxBus *b = &e->fx;
    memset(&e->ec, 0, sizeof e->ec);
    memset(b, 0, sizeof *b);            /* also has the pages there before the callback needs them */
    b->mask = 0xff;
    for (int ti = 0; ti < PHONO_TRACKS; ti++) b->send[ti] = 1.0f;
    b->follow = (float)(1.0 - exp(-1.0 / (0.012 * e->sr)));
    b->ramp = (float)(1.0 / (0.005 * e->sr));
    b->open = 1.0f;
}

static inline float pick(const float *of, int n, float x) {
    int i = (int)(x * n);
    return of[i < 0 ? 0 : i >= n ? n - 1 : i];
}

/* v: left and right, changed in place. */
static inline void bus_fx(PhonoEngine *e, float *v) {
    FxBus *b = &e->fx;
    double step = e->tick_len * PHONO_TICKS;        /* in frames */
    for (int i = 0; i < FXB_COUNT; i++) {
        FxCtl *c = &b->c[i];
        c->wet += c->on ? b->ramp : -b->ramp;
        if (c->wet < 0.0f) c->wet = 0.0f;
        if (c->wet > 1.0f) c->wet = 1.0f;
        if (c->wet > 0.0f) {
            c->x += (c->tx - c->x) * b->follow;
            c->y += (c->ty - c->y) * b->follow;
        }
    }

    /* repeat */
    FxCtl *c = &b->c[FXB_REPEAT];
    if (b->rep_state == 1 && b->since_step == 0) {
        b->rep_state = 2; b->rep_start = b->rep_w; b->rep_n = 0; b->rep_p = 0;
    }
    if (b->rep_state == 2 && c->wet <= 0.0f && !c->on) b->rep_state = 0;
    if (b->rep_state != 2 || b->rep_n < FXB_MAX) {
        for (int k = 0; k < 2; k++) b->rep[k][b->rep_w & (FXB_MAX - 1)] = v[k];
        b->rep_w++; b->rep_n++;
    }
    if (b->rep_state == 2) {
        int len = (int)(pick(REPEAT_STEPS, 6, c->tx) * step), jump = 0;
        if (len > FXB_MAX) len = FXB_MAX;
        if (b->rep_p >= len) {
            b->rep_p = 0; b->rep_turn = 1; jump = 1;
            b->rep_gain *= 1.0f - 0.5f * c->ty;
        }
        for (int k = 0; k < 2; k++) {
            float r = b->rep_turn ? b->rep[k][(b->rep_start + (uint32_t)b->rep_p) & (FXB_MAX - 1)] * b->rep_gain : v[k];
            if (jump) b->rep_click[k] = b->rep_last[k] - r;     /* no click where it starts over */
            r += b->rep_click[k];
            b->rep_click[k] = fabsf(b->rep_click[k]) < 1e-6f ? 0.0f : b->rep_click[k] * 0.985f;
            b->rep_last[k] = r;
            v[k] += c->wet * (r - v[k]);
        }
        b->rep_p++;
    }

    /* filter: the left half closes a low-pass, the right half a high-pass */
    c = &b->c[FXB_FILTER];
    if (c->wet > 0.0f) {
        float side = 2.0f * c->x - 1.0f, t = (fabsf(side) - 0.03f) / 0.97f;
        if (t < 0.0f) t = 0.0f;
        if (--b->coef_in < 0) {
            b->coef_in = 7;
            double fc = side < 0.0f ? 18000.0 * pow(90.0 / 18000.0, t) : 25.0 * pow(7000.0 / 25.0, t);
            if (fc > e->sr * 0.45) fc = e->sr * 0.45;
            b->g = (float)tan(3.14159265358979323846 * fc / e->sr);
            b->k = 1.4f - 1.22f * c->y;
        }
        float g = b->g, q = b->k, a1 = 1.0f / (1.0f + g * (g + q)), a2 = g * a1, a3 = g * a2;
        for (int k = 0; k < 2; k++) {
            float v3 = v[k] - b->ic2[k];
            float v1 = a1 * b->ic1[k] + a2 * v3, v2 = b->ic2[k] + a2 * b->ic1[k] + a3 * v3;
            b->ic1[k] = 2.0f * v1 - b->ic1[k] + 1e-15f;
            b->ic2[k] = 2.0f * v2 - b->ic2[k] + 1e-15f;
            float o = side < 0.0f ? v2 : v[k] - q * v1 - v2;
            v[k] += c->wet * (o - v[k]);
        }
    } else {
        b->ic1[0] = b->ic1[1] = b->ic2[0] = b->ic2[1] = 0.0f;
        b->coef_in = 0;
    }

    /* crush: every sample held for a while, in coarser and coarser steps */
    c = &b->c[FXB_CRUSH];
    if (c->wet > 0.0f) {
        b->held_for -= 1.0f;
        if (b->held_for <= 0.0f) {
            b->held_for += 1.0f + c->x * c->x * 40.0f * (float)(e->sr / 48000.0);
            float levels = exp2f(11.0f - 9.0f * c->y);
            for (int k = 0; k < 2; k++) b->held[k] = floorf(v[k] * levels + 0.5f) / levels;
        }
        for (int k = 0; k < 2; k++) v[k] += c->wet * (b->held[k] - v[k]);
    } else {
        b->held_for = 0.0f;
    }

    /* gate: chopped in time */
    c = &b->c[FXB_GATE];
    if (c->wet > 0.0f) {
        double len = pick(GATE_STEPS, 6, c->tx);
        float want = fmod(b->beat, len) / len < 0.85 - 0.7 * c->y ? 1.0f : 0.0f;
        b->open += (want - b->open) * 0.015f;
        float g = 1.0f - c->wet * (1.0f - b->open);
        v[0] *= g; v[1] *= g;
    } else {
        b->open = 1.0f;
    }

    /* echo: let go, it rings on */
    c = &b->c[FXB_ECHO];
    if (c->on || b->echo_on) {
        double want = pick(ECHO_STEPS, 5, c->tx) * step;
        if (want > FXB_MAX - 4) want = FXB_MAX - 4;
        if (!b->echo_on) { b->echo_on = 1; b->echo_d = want; }
        b->echo_d += (want - b->echo_d) * 0.0004;
        float back = (0.25f + 0.62f * c->y) * (c->on ? 1.0f : 0.85f);
        uint32_t whole = (uint32_t)b->echo_d;
        float part = (float)(b->echo_d - whole), loud = 0.0f;
        for (int k = 0; k < 2; k++) {
            float *m = b->echo[k];
            float o = m[(b->echo_w - whole) & (FXB_MAX - 1)] * (1.0f - part)
                    + m[(b->echo_w - whole - 1) & (FXB_MAX - 1)] * part;
            b->echo_low[k] += 0.45f * (o - b->echo_low[k]);     /* each turn a little duller */
            float in = v[k] * c->wet + b->echo_low[k] * back;
            m[b->echo_w & (FXB_MAX - 1)] = tanhf(in);
            v[k] += 0.65f * o;
            loud += fabsf(o) + fabsf(in);
        }
        b->echo_w++;
        b->echo_quiet = loud > 1e-4f || c->on ? 0 : b->echo_quiet + 1;
        if (b->echo_quiet > whole + 1) {        /* nothing left in what it still reads */
            memset(b->echo_low, 0, sizeof b->echo_low);
            b->echo_on = 0;
            b->echo_quiet = 0;
        }
    }
    b->beat += 1.0 / step;
    b->since_step++;
}

/* --- the callback ----------------------------------------------------------- */

static void drain_commands(PhonoEngine *e, uint64_t buf_end) {
    uint64_t tail = atomic_load_explicit(&e->cmd_tail, memory_order_relaxed);
    uint64_t head = atomic_load_explicit(&e->cmd_head, memory_order_acquire);
    while (tail != head) {
        PhonoCmd *c = &e->cmds[tail & (CMD_RING - 1)];
        if (c->at_frame && c->at_frame >= e->frame && e->npending < PENDING_MAX) {
            e->pending[e->npending++] = *c;
        } else {
            run_cmd(e, c);
        }
        tail++;
    }
    atomic_store_explicit(&e->cmd_tail, tail, memory_order_release);
    (void)buf_end;
}

static void process(PhonoEngine *e, float *out, uint32_t frames) {
    drain_commands(e, e->frame + frames);
    float peak[PHONO_TRACKS] = {0}, mpk[2] = {0};
    uint64_t sh = atomic_load_explicit(&e->scope_head, memory_order_relaxed);
    for (uint32_t n = 0; n < frames; n++) {
        /* commands booked for this exact frame */
        for (int k = 0; k < e->npending;) {
            if (e->pending[k].at_frame <= e->frame) {
                run_cmd(e, &e->pending[k]);
                e->pending[k] = e->pending[--e->npending];
            } else k++;
        }
        if (e->playing) {
            if (e->tick_acc >= e->tick_len) {
                e->tick_acc -= e->tick_len;
                if (++e->tick >= PHONO_TICKS) {
                    e->tick = 0;
                    step_tracks(e);
                    e->fx.beat = floor(e->fx.beat + 0.5);
                    e->fx.since_step = 0;
                }
                else tick_tracks(e);
            }
            e->tick_acc += 1.0;
        }
        float l = 0.0f, r = 0.0f, wl = 0.0f, wr = 0.0f;
        float bus[2] = {0.0f, 0.0f}, ec[2] = {0.0f, 0.0f}, all = 1.0f;        /* what the effects get; how much of the room */
        for (int ti = 0; ti < PHONO_TRACKS; ti++) {
            Track *t = &e->tr[ti];
            float v = voice(e, t) + t->click;
            t->last = v;
            t->click *= 0.985f;
            if (fabsf(t->click) < 1e-6f) t->click = 0.0f;
            float want = t->muted ? 0.0f : atomic_load_explicit(&e->track_vol[ti], memory_order_relaxed);
            t->gain += (want - t->gain) * 0.004f;       /* 5 ms: faders and mutes do not click */
            if (e->frame == 0 || fabsf(want - t->gain) < 1e-5f) t->gain = want;
            v *= t->gain;
            float through = e->fx.mask >> ti & 1 ? 1.0f : 0.0f;
            e->fx.send[ti] += (through - e->fx.send[ti]) * 0.004f;
            if (fabsf(through - e->fx.send[ti]) < 1e-5f) e->fx.send[ti] = through;
            through = e->fx.send[ti];
            if (through < all) all = through;
            float pan = atomic_load_explicit(&e->track_pan[ti], memory_order_relaxed)
                      + ip(e, t->inst, IP_PAN);
            if (pan < -1.0f) pan = -1.0f;
            if (pan > 1.0f) pan = 1.0f;
            float vl = v * (0.5f - 0.5f * pan) * 1.414f, vr = v * (0.5f + 0.5f * pan) * 1.414f;
            float send = t->room_override >= 0.0f ? t->room_override : ip(e, t->inst, IP_REVERB);
            if (t->room_moves) {
                t->room += (send - t->room) * 0.004f;
                if (fabsf(send - t->room) < 1e-5f) { t->room = send; t->room_moves = t->room_override >= 0.0f; }
                send = t->room;
            }
            t->echo += (t->echo_to - t->echo) * 0.004f;
            if (fabsf(t->echo_to - t->echo) < 1e-5f) t->echo = t->echo_to;
            ec[0] += vl * t->echo; ec[1] += vr * t->echo;
            bus[0] += vl * through; bus[1] += vr * through;
            l += vl * (1.0f - through); r += vr * (1.0f - through);
            wl += vl * send; wr += vr * send;
            float a = fabsf(v);
            if (a > peak[ti]) peak[ti] = a;
        }
        reverb(&e->rv, &wl, &wr);
        song_echo(e, ec);
        wl += ec[0]; wr += ec[1];
        bus[0] += wl * all; bus[1] += wr * all;
        bus_fx(e, bus);
        l += bus[0] + wl * (1.0f - all); r += bus[1] + wr * (1.0f - all);
        l = tanhf(l * 0.8f); r = tanhf(r * 0.8f);
        out[2 * n] = l; out[2 * n + 1] = r;
        if (fabsf(l) > mpk[0]) mpk[0] = fabsf(l);
        if (fabsf(r) > mpk[1]) mpk[1] = fabsf(r);
        e->scope[(sh + n) & (SCOPE_RING - 1)] = 0.5f * (l + r);
        e->frame++;
    }
    atomic_store_explicit(&e->scope_head, sh + frames, memory_order_release);
    for (int ti = 0; ti < PHONO_TRACKS; ti++) atomic_store(&e->levels[ti], peak[ti]);
    atomic_store(&e->levels[PHONO_TRACKS], mpk[0]);
    atomic_store(&e->levels[PHONO_TRACKS + 1], mpk[1]);
}

#ifdef __ANDROID__
/* Once a callback, before rendering. AAudio's get* and setBufferSizeInFrames
 * are the calls it allows there.
 *
 * Buffer: it opens at its full capacity, which can be 90 ms. Start with a few
 * bursts, and add one each time the device underruns.
 * Latency: AAudio says which frame is presented when; from that, when this
 * callback's first frame will be heard. Returns that time, 0 when not known. */
static double aaudio_tick(PhonoEngine *e, int64_t now) {
    if (e->device.pContext->backend != ma_backend_aaudio) return 0.0;
    AAudioStream *s = (AAudioStream *)e->device.aaudio.pStreamPlayback;
    if (!s) return 0.0;
    int64_t written = AAudioStream_getFramesWritten(s);
    int32_t burst = AAudioStream_getFramesPerBurst(s);
    int32_t xruns = AAudioStream_getXRunCount(s);
    if (s != e->aa || written < e->aa_written) {
        e->aa = s;
        e->aa_xruns = xruns;
        e->aa_next_ns = 0;
        e->out_ns = 0.0;
        AAudioStream_setBufferSizeInFrames(s, burst * (int32_t)e->aa_periods);
    } else if (xruns > e->aa_xruns) {
        e->aa_xruns = xruns;
        AAudioStream_setBufferSizeInFrames(s, AAudioStream_getBufferSizeInFrames(s) + burst);
    }
    e->aa_written = written;
    if (now < e->aa_next_ns) return 0.0;
    int64_t frame, at;
    if (AAudioStream_getTimestamp(s, CLOCK_MONOTONIC, &frame, &at) != AAUDIO_OK) return 0.0;
    e->aa_next_ns = now + 50000000;
    return (double)at + (double)(written - frame) / e->sr * 1e9;
}
#endif

/* heard: when frame0 will be heard, 0 when not known. */
static void publish_clock(PhonoEngine *e, uint64_t frame0, int64_t now, uint32_t frames, double cpu, double heard) {
    /* Smooth the frame<->time mapping (a delay-locked loop): the callback's
     * own start time jitters by scheduling, the frames do not. */
    double predicted = e->map_ns + (frame0 - e->map_frame) / e->sr * 1e9;
    double err = (double)now - predicted;
    if (!e->map_init || fabs(err) > 50e6) {
        e->map_frame = (double)frame0; e->map_ns = (double)now; e->map_init = 1;
    } else {
        e->map_ns = predicted + err * 0.02;
        e->map_frame = (double)frame0;
    }
    if (cpu > 1.0) e->late++;
#ifdef __ANDROID__
    if (heard > 0.0) {
        /* against the smoothed map, so their jitters cancel out */
        double out = heard - e->map_ns;
        if (e->out_ns == 0.0 || fabs(out - e->out_ns) > 20e6) e->out_ns = out;
        else e->out_ns += (out - e->out_ns) * 0.1;
    }
#else
    (void)heard;
#endif
    uint32_t s = atomic_load_explicit(&e->clk_seq, memory_order_relaxed);
    atomic_store_explicit(&e->clk_seq, s + 1, memory_order_release);
    atomic_thread_fence(memory_order_release);
    e->clk.frame = frame0; e->clk.cb_ns = now;
    e->clk.map_frame = e->map_frame; e->clk.map_ns = e->map_ns;
    e->clk.sample_rate = e->sr; e->clk.period = frames; e->clk.periods = e->periods;
    e->clk.playing = e->playing; e->clk.bpm = e->bpm;
    e->clk.cpu = e->clk.cpu * 0.9 + cpu * 0.1;
    e->clk.xruns = e->late;
#ifdef __ANDROID__
    e->clk.xruns += (uint32_t)e->aa_xruns;
    e->clk.out_ns = e->out_ns;
#endif
    atomic_thread_fence(memory_order_release);
    atomic_store_explicit(&e->clk_seq, s + 2, memory_order_release);
}

static void data_cb(ma_device *dev, void *out, const void *in, ma_uint32 frames) {
    (void)in;
    PhonoEngine *e = (PhonoEngine *)dev->pUserData;
    int64_t t0 = phono_now_ns();
    double heard = 0.0;
#ifdef __ANDROID__
    heard = aaudio_tick(e, t0);
#endif
    uint64_t f0 = e->frame;
    process(e, (float *)out, frames);
    int64_t t1 = phono_now_ns();
    publish_clock(e, f0, t0, frames, (double)(t1 - t0) / (frames / e->sr * 1e9), heard);
}

/* --- API -------------------------------------------------------------------- */

PhonoEngine *phono_create(uint32_t sample_rate, uint32_t period, uint32_t periods) {
    PhonoEngine *e = (PhonoEngine *)calloc(1, sizeof(PhonoEngine));
    if (!e) return NULL;
    e->sr = sample_rate ? sample_rate : 48000;
    e->period = period ? period : 128;
    e->periods = periods ? periods : 2;
    memset((void *)e->song, PHONO_EMPTY, sizeof e->song);
    for (int c = 0; c < PHONO_CHAINS; c++)
        for (int s = 0; s < PHONO_STEPS; s++) atomic_init(&e->chain[c][s], PHONO_EMPTY);
    for (int t = 0; t < PHONO_TRACKS; t++) {
        atomic_init(&e->track_vol[t], 0.8f);
        atomic_init(&e->track_pan[t], 0.0f);
        forget_levels(&e->tr[t]);
        e->tr[t].rng = 0x9E3779B9u * (t + 1);
        e->tr[t].vel = 1.0f;
        e->tr[t].chord_n = 1;
        e->tr[t].chord_mul[0] = 1.0;
    }
    for (int i = 0; i < PHONO_INSTS; i++) {
        atomic_init(&e->inst[i].type, INST_PULSE);
        float d[IP_COUNT] = {0.5f, 0.002f, 0.3f, 0.4f, 0.1f, 1.0f, 0.0f, 0.5f, 0.0f, 0.0f, 0.0f, 0.0f, 0.0f};
        for (int p = 0; p < IP_COUNT; p++) atomic_init(&e->inst[i].p[p], d[p]);
    }
    set_tempo(e, 128.0);
    reverb_init(e);
    fx_init(e);
    snprintf(e->info, sizeof e->info, "offline %.0f Hz", e->sr);
    return e;
}

int phono_start(PhonoEngine *e, const char *backend) {
    ma_device_config cfg = ma_device_config_init(ma_device_type_playback);
    cfg.playback.format = ma_format_f32;
    cfg.playback.channels = 2;
    cfg.sampleRate = 0;                       /* the device's own: no resampler */
    cfg.periodSizeInFrames = e->period;
    cfg.periods = e->periods;
    cfg.performanceProfile = ma_performance_profile_low_latency;
    cfg.noPreSilencedOutputBuffer = MA_TRUE;
    cfg.noClip = MA_TRUE;
    cfg.dataCallback = data_cb;
    cfg.pUserData = e;
#ifdef __ANDROID__
    e->aa = NULL;
    if (!e->aa_periods) e->aa_periods = e->periods;     /* as asked: e->periods becomes the device's */
#endif
    ma_result r;
    if (backend && strcmp(backend, "null") == 0) {
        ma_backend b[] = {ma_backend_null};
        ma_context_config cc = ma_context_config_init();
        static ma_context ctx;
        if (ma_context_init(b, 1, &cc, &ctx) != MA_SUCCESS) return -1;
        cfg.sampleRate = 48000;
        r = ma_device_init(&ctx, &cfg, &e->device);
    } else {
        r = ma_device_init(NULL, &cfg, &e->device);
    }
    if (r != MA_SUCCESS) return -2;
    e->sr = e->device.sampleRate;
    e->period = e->device.playback.internalPeriodSizeInFrames;
    e->periods = e->device.playback.internalPeriods;
#ifdef __ANDROID__
    if (e->device.pContext->backend == ma_backend_aaudio) {
        /* miniaudio reports the whole capacity as one period */
        e->period = (uint32_t)AAudioStream_getFramesPerBurst((AAudioStream *)e->device.aaudio.pStreamPlayback);
        e->periods = e->aa_periods;
    }
#endif
    set_tempo(e, e->bpm);
    reverb_init(e);
    fx_init(e);
    snprintf(e->info, sizeof e->info, "%.40s · %.120s · %.0f Hz · %u×%u frames",
             ma_get_backend_name(e->device.pContext->backend), e->device.playback.name,
             e->sr, e->period, e->periods);
    if (ma_device_start(&e->device) != MA_SUCCESS) { ma_device_uninit(&e->device); return -3; }
    e->device_started = 1;
    return 0;
}

void phono_stop_device(PhonoEngine *e) {
    if (e->device_started) { ma_device_uninit(&e->device); e->device_started = 0; }
}

void phono_destroy(PhonoEngine *e) { if (e) { phono_stop_device(e); free(e); } }

const char *phono_device_info(PhonoEngine *e) { return e->info; }

void phono_render(PhonoEngine *e, float *out, uint32_t frames) {
    uint64_t f0 = e->frame;
    process(e, out, frames);
    /* offline: time follows the frames exactly */
    publish_clock(e, f0, (int64_t)(f0 / e->sr * 1e9), frames, 0.0, 0.0);
}

float phono_render_s16(PhonoEngine *e, int16_t *out, uint32_t frames) {
    float buf[2 * 256], peak = 0.0f;
    while (frames) {
        uint32_t n = frames < 256 ? frames : 256;
        phono_render(e, buf, n);
        for (uint32_t i = 0; i < 2 * n; i++) {
            if (fabsf(buf[i]) > peak) peak = fabsf(buf[i]);
            *out++ = (int16_t)lrintf(buf[i] * 32767.0f);        /* tanh keeps it within 1 */
        }
        frames -= n;
    }
    return peak;
}

int phono_send(PhonoEngine *e, const PhonoCmd *cmd) {
    uint64_t head = atomic_load_explicit(&e->cmd_head, memory_order_relaxed);
    uint64_t tail = atomic_load_explicit(&e->cmd_tail, memory_order_acquire);
    if (head - tail >= CMD_RING) return -1;
    e->cmds[head & (CMD_RING - 1)] = *cmd;
    atomic_store_explicit(&e->cmd_head, head + 1, memory_order_release);
    return 0;
}

void phono_clock(PhonoEngine *e, PhonoClock *out) {
    for (;;) {
        uint32_t s0 = atomic_load_explicit(&e->clk_seq, memory_order_acquire);
        if (s0 & 1) continue;
        atomic_thread_fence(memory_order_acquire);
        *out = e->clk;
        atomic_thread_fence(memory_order_acquire);
        if (atomic_load_explicit(&e->clk_seq, memory_order_acquire) == s0) return;
    }
}

uint32_t phono_poll_steps(PhonoEngine *e, uint64_t *cursor, PhonoStep *out, uint32_t max) {
    uint64_t h = atomic_load_explicit(&e->step_head, memory_order_acquire);
    if (h - *cursor > STEP_RING) *cursor = h - STEP_RING;
    uint32_t n = 0;
    while (*cursor < h && n < max) out[n++] = e->steps[(*cursor)++ & (STEP_RING - 1)];
    return n;
}

uint32_t phono_poll_latency(PhonoEngine *e, uint64_t *cursor, PhonoLatency *out, uint32_t max) {
    uint64_t h = atomic_load_explicit(&e->lat_head, memory_order_acquire);
    if (h - *cursor > LAT_RING) *cursor = h - LAT_RING;
    uint32_t n = 0;
    while (*cursor < h && n < max) out[n++] = e->lats[(*cursor)++ & (LAT_RING - 1)];
    return n;
}

uint32_t phono_scope(PhonoEngine *e, uint64_t upto, float *out, uint32_t n) {
    uint64_t h = atomic_load_explicit(&e->scope_head, memory_order_acquire);
    if (upto > h) upto = h;
    if (n > SCOPE_RING / 2) n = SCOPE_RING / 2;
    if (upto < n) { memset(out, 0, n * sizeof(float)); return 0; }
    for (uint32_t i = 0; i < n; i++) out[i] = e->scope[(upto - n + i) & (SCOPE_RING - 1)];
    return n;
}

void phono_levels(PhonoEngine *e, float *out) {
    for (int i = 0; i < PHONO_TRACKS + 2; i++) out[i] = atomic_load(&e->levels[i]);
}

void phono_set_song(PhonoEngine *e, int row, int track, int chain) {
    if (row < 0 || row >= PHONO_SONG_ROWS || track < 0 || track >= PHONO_TRACKS) return;
    atomic_store_explicit(&e->song[row][track], (uint8_t)(chain < 0 ? PHONO_EMPTY : chain), memory_order_relaxed);
}

void phono_set_chain(PhonoEngine *e, int chain, int step, int phrase, int transpose) {
    if (chain < 0 || chain >= PHONO_CHAINS || step < 0 || step >= PHONO_STEPS) return;
    uint32_t v = (uint32_t)(phrase < 0 ? PHONO_EMPTY : phrase) | ((uint32_t)(transpose & 0xff) << 8);
    atomic_store_explicit(&e->chain[chain][step], v, memory_order_relaxed);
}

void phono_set_step(PhonoEngine *e, int phrase, int step, uint64_t packed) {
    if (phrase < 0 || phrase >= PHONO_PHRASES || step < 0 || step >= PHONO_STEPS) return;
    atomic_store_explicit(&e->phrase[phrase][step], packed, memory_order_relaxed);
}

void phono_set_inst(PhonoEngine *e, int inst, int type, const float *params) {
    if (inst < 0 || inst >= PHONO_INSTS) return;
    atomic_store_explicit(&e->inst[inst].type, type, memory_order_relaxed);
    for (int p = 0; p < IP_COUNT; p++)
        atomic_store_explicit(&e->inst[inst].p[p], params[p], memory_order_relaxed);
}

void phono_set_track(PhonoEngine *e, int track, float volume, float pan) {
    if (track < 0 || track >= PHONO_TRACKS) return;
    atomic_store_explicit(&e->track_vol[track], volume, memory_order_relaxed);
    atomic_store_explicit(&e->track_pan[track], pan, memory_order_relaxed);
}
