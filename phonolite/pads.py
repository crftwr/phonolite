"""The touch pads of the bottom screen: the other view of the edit screens (PICK
and DRAW: the values of what the cursor is on, to set with a finger), the
instrument's sliders, and the LIVE screens (their half is in live.py).

Where a pad's zones are is worked out once, in zones(), for the drawing and for
the finger alike. A zone keeps the finger that came down on it, also when it
slides out.
"""

from __future__ import annotations

import math

from .live import DRUM_TYPES, QUIET, LivePads, drum_lanes
from .engine import CHAINS, FX, FX_ORDER, INST_TYPES, NOTE_NONE, NOTE_OFF, PHRASES, STEPS, TRACKS
from .model import Instrument, Step, hex2, inst_fields, note_name
from .ui import ACT_H, AMBER, BEATBG, BG, CAP, CYAN, DIM, EDGE, FAINT, GREEN, LIVE, PLAYBG, RED, TEXT, TOP_Y, WELL

PLAYABLE = 31               # the instruments but the last, the calibration click
WHITE = (0, 2, 4, 5, 7, 9, 11)
BLACK_AFTER = (0, 1, 3, 4, 5)       # the white keys of an octave with a black one to their right
WHITES, BLACK_H, BLACK_W = 15, 0.58, 0.32   # two octaves and a C; a black key's length, and half its width
ROLL_ROWS = 14              # an octave and a C, and a row for OFF
TIMES = (1, 2, 4)           # ATTACK, DECAY, RELEASE: finer towards 0
IVORY = (206, 211, 221)
EBONY = (30, 34, 43)


def key_at(u: float, v: float) -> tuple[int, float]:
    """The key under a place on the keyboard (0..1 each way): semitones from
    its left end, and how far down the key, 0..1."""
    pos = u * WHITES
    white = min(WHITES - 1, int(pos))
    part = pos - white
    if v < BLACK_H:
        if part > 1 - BLACK_W and white % 7 in BLACK_AFTER and white < WHITES - 1:
            return semitone(white) + 1, v / BLACK_H
        if part < BLACK_W and white and (white - 1) % 7 in BLACK_AFTER:
            return semitone(white) - 1, v / BLACK_H
    return semitone(white), v


def semitone(white: int) -> int:
    return white // 7 * 12 + WHITE[white % 7]


class Pads(LivePads):
    def __init__(self, tracker):
        self.t = tracker
        self.size = (64.0, 24.0)            # the bottom screen, as last drawn
        self.page = 0                       # which 128 phrases CHAIN's pad shows
        self.brush: str | None = None       # the effect FX's pad draws; None rubs out
        self._seen: dict = {}               # where each pad last came up
        self._grab: tuple | None = None     # (the pad, the zone) the finger is on
        self._last: tuple | None = None     # where it was: (column, value) or what it did
        self._erase = False
        self._init_live()

    def which(self) -> str | None:
        """The pad shown now, None for the plain screen."""
        t = self.t
        if t.screen in LIVE:
            if t.screen == "DRUMS":
                return "steps" if self.steps else "drums"
            return {"FX": "fxpad"}.get(t.screen, t.screen.lower())
        if t.screen == "INST":
            return "sliders"
        if t.view != "draw":
            return None
        if t.screen == "PHRASE":
            return ("roll", "vel", "insts", "fx", "fx", "fx", "fx")[t.phrase_col]
        if t.screen == "CHAIN":
            return ("phrases", "transpose")[t.chain_col]
        return "chains" if t.screen == "SONG" else None

    def zones(self, pad: str) -> dict[str, tuple[float, float, float, float]]:
        """Each zone's x, y, w, h."""
        w, h = self.size
        x, wide, top, end = 0.9, w - 1.8, TOP_Y + 1.4, h - ACT_H - 0.6
        low = top + 2.2
        strip = (x, top, wide, 1.9)
        rest = (x, low, wide, end - low)
        lane = (x + 4, low, wide - 4, end - low)
        return {
            **self.live_zones(x, top, wide, end),
            "roll": {"octave": strip, "roll": lane},
            "vel": {"bars": (x, top, wide, end - top)},
            "transpose": {"bars": (x, top, wide, end - top)},
            "fx": {"brush": strip, "bars": rest},
            "insts": {"steps": strip, "grid": rest},
            "phrases": {"page": (w - 13, TOP_Y + 0.1, 12, 1.05), "steps": strip, "grid": rest},
            "chains": {"steps": strip, "grid": rest},
            "sliders": {"type": strip, "sliders": rest},
        }[pad]

    # --- the finger -----------------------------------------------------------------

    def down(self, x: float, y: float, t_in: int) -> None:
        self.end(t_in)
        pad = self.which()
        for name, (zx, zy, zw, zh) in self.zones(pad).items():
            if zx <= x < zx + zw and zy <= y < zy + zh:
                self._grab, self._last = (pad, name), None
                self._own = None
                self.t.song.mark()          # one touch is one step to undo
                self._at(x, y, t_in, True)
                return

    def drag(self, x: float, y: float, t_in: int) -> bool:
        if self._grab is None:
            return False
        if self._grab[0] != self.which():
            self.end(t_in)                  # another pad came under the finger
        else:
            self._at(x, y, t_in, False)
        return True

    def end(self, t_in: int) -> bool:
        """The finger is up, or the pad gone from under it."""
        if self._grab is None:
            return False
        (_, name), self._grab = self._grab, None
        t = self.t
        if name == "keys":
            t.let_go(t_in)
        elif name == "hits":
            self._rolling = None
        elif name == "xy":
            self._end_xy()
        elif name == "sliders" and not t.sync.clock.playing:
            t.audition(Step(t.last_note, 0x7F, t.inst), t_in)      # hear what it became
        t.song.mark()
        return True

    def _at(self, x, y, t_in, first):
        pad, name = self._grab
        zx, zy, zw, zh = self.zones(pad)[name]
        u = max(0.0, min(0.9999, (x - zx) / zw))
        v = max(0.0, min(0.9999, (y - zy) / zh))
        getattr(self, "_touch_" + name)(pad, u, v, t_in, first)
        self.t.dirty = True

    def _once(self, what) -> bool:
        """Whether a sliding finger came to something new."""
        new, self._last = what != self._last, what
        return new

    # tracks, on KEYS and MIX

    def _touch_tracks(self, pad, u, v, t_in, first):
        t, track = self.t, int(u * TRACKS)
        if self._once(track):
            t.track = self._seen["keys"] = track
            self._take_inst()

    def _touch_mutes(self, pad, u, v, t_in, first):
        t, track = self.t, int(u * TRACKS)
        if first:
            self._erase = t.muted[track]        # sliding on does the same to the others
        if self._once(track):
            t.set_mutes([not self._erase if i == track else m for i, m in enumerate(t.muted)])

    def _touch_tune(self, pad, u, v, t_in, first):
        if first:
            t, part, d = self.t, int(u * 2), 1 if u * 2 % 1 > 0.5 else -1
            if part == 0:
                t.octave = max(0, min(7, min(7, t.octave) + d))
            else:
                self.change_inst(d)

    def _touch_keys(self, pad, u, v, t_in, first):
        key, deep = key_at(u, v)
        if self._once(key):
            self.t.play_note(self.low_note() + key, 0x30 + round(0x4F * min(1.0, deep / 0.85)), t_in, hold=True)

    def low_note(self) -> int:
        return (min(7, self.t.octave) + 1) * 12

    # phrase

    def _touch_octave(self, pad, u, v, t_in, first):
        if first:
            self.t.octave = max(0, min(8, self.t.octave + (1 if u > 0.5 else -1)))

    def _touch_roll(self, pad, u, v, t_in, first):
        t, step, row = self.t, int(u * STEPS), int(v * ROLL_ROWS)
        base = (t.octave + 1) * 12
        note = NOTE_OFF if row == ROLL_ROWS - 1 else min(127, base + ROLL_ROWS - 2 - row)
        old = t.song.phrases[t.phrase][step]
        if first:
            self._erase = old.note == note
        if not self._once((step, note)):
            return
        t.phrase_step = step
        fx = [list(f) if f else None for f in old.fx]
        if self._erase:
            if old.note != NOTE_NONE:
                t.song.set_step(t.phrase, step, Step(NOTE_NONE, None, None, fx))
        elif note == NOTE_OFF:
            t.song.set_step(t.phrase, step, Step(NOTE_OFF, None, None, fx))
        else:
            new = Step(note, old.vel, old.inst if old.inst is not None else t.last_inst, fx)
            t.song.set_step(t.phrase, step, new)
            t.last_note, t.last_inst = note, new.inst
            t.audition(new, t_in)

    def _touch_brush(self, pad, u, v, t_in, first):
        k = int(u * (len(FX_ORDER) + 1))
        self.brush = FX_ORDER[k - 1] if k else None
        if self.brush:
            self.t.last_fx = [self.brush, self.t.last_fx[1]]

    def _scale(self, pad) -> tuple[int, int]:
        return {"vel": (1, 0x7F), "fx": (0, 0xFF), "transpose": (-24, 24)}[pad]

    def _bar(self, pad, step) -> int | None:
        t = self.t
        if pad == "transpose":
            phrase, tsp = t.song.chains[t.chain][step]
            return None if phrase is None else tsp
        st = t.song.phrases[t.phrase][step]
        if pad == "vel":
            return None if st.note in (NOTE_NONE, NOTE_OFF) else st.vel if st.vel is not None else 0x7F
        f = st.fx[self._fx_col()]
        return f[1] if f else None

    def _fx_col(self) -> int:
        return 0 if self.t.phrase_col < 5 else 1

    def _touch_bars(self, pad, u, v, t_in, first):
        """Draw the values; a quick finger skips columns, which get what lies between."""
        lo, hi = self._scale(pad)
        self.arrive(pad)
        step, value = int(u * STEPS), round(hi - (hi - lo) * min(1.0, max(0.0, (v - 0.05) / 0.9)))
        was, at = self._last or (step, value)
        for s in range(min(was, step), max(was, step) + 1):
            k = 1.0 if step == was else (s - was) / (step - was)
            self._set_bar(pad, s, round(at + (value - at) * k))
        self._last = step, value
        if pad == "transpose":
            self.t.chain_step = step
        else:
            self.t.phrase_step = step

    def _set_bar(self, pad, step, value):
        t = self.t
        if pad == "transpose":
            phrase, _ = t.song.chains[t.chain][step]
            if phrase is not None:
                t.song.set_chain(t.chain, step, phrase, value)
            return
        st = t.song.phrases[t.phrase][step]
        fx = [list(f) if f else None for f in st.fx]
        if pad == "vel":
            if st.note not in (NOTE_NONE, NOTE_OFF):
                t.song.set_step(t.phrase, step, Step(st.note, value, st.inst, fx))
                t.last_vel = value
            return
        fx[self._fx_col()] = [self.brush, value] if self.brush else None
        t.song.set_step(t.phrase, step, Step(st.note, st.vel, st.inst, fx))
        if self.brush:
            t.last_fx = [self.brush, value]

    def arrive(self, pad) -> None:
        """Fit a pad to where it comes up, once for each place, so that what
        is chosen on it since stays."""
        t = self.t
        pad = "drums" if pad == "steps" else pad        # the same lanes
        where = {"keys": t.track, "drums": id(t.song), "roll": t.phrase, "fx": (t.phrase, self._fx_col())}.get(pad)
        if where is None or self._seen.get(pad) == where:
            return
        self._seen[pad] = where
        if pad == "keys":
            self._take_inst()
        elif pad == "drums":
            self.find_lanes()
        elif pad == "fx":
            f = t.song.phrases[t.phrase][t.phrase_step].fx[self._fx_col()]
            self.brush = f[0] if f else t.last_fx[0]
        else:                               # the octave most of the notes are in
            tones = [st.note for st in t.song.phrases[t.phrase] if st.note not in (NOTE_NONE, NOTE_OFF)]
            if tones:
                t.octave = max(range(9), key=lambda o: (sum(0 <= k - (o + 1) * 12 <= 12 for k in tones), o == t.octave))

    def find_lanes(self) -> None:
        """The rhythm machine's lanes, as the song is now."""
        self.lanes = drum_lanes(self.t.song)
        self.lane = next((i for i, x in enumerate(self.lanes) if x[0] == self.t.track), 0)
        self.came_with = self.t.track
        if self.lanes:
            self.t.track = self.lanes[self.lane][0]

    def change_inst(self, d: int) -> None:
        t = self.t
        t.last_inst = (min(t.last_inst, PLAYABLE - 1) + d) % PLAYABLE

    def _take_inst(self) -> None:
        """Play what the track plays."""
        t = self.t
        inst = t.now.tracks[t.track].inst
        t.last_inst = inst if inst is not None else first_inst(t.song, t.track, t.last_inst)

    # numbers to pick

    def _touch_steps(self, pad, u, v, t_in, first):
        t = self.t
        if pad == "chains":
            t.track = int(u * TRACKS)
        elif pad == "phrases":
            t.chain_step = int(u * STEPS)
        else:
            t.phrase_step = int(u * STEPS)

    def _grid(self, pad) -> tuple[int, int]:
        return (8, 4) if pad == "insts" else (16, 8)

    def _touch_grid(self, pad, u, v, t_in, first):
        t, (cols, rows) = self.t, self._grid(pad)
        n = int(v * rows) * cols + int(u * cols)
        if not self._once(n):
            return
        if pad == "chains":
            t.song.set_song(t.song_row, t.track, n)
            t.last_chain = n
        elif pad == "phrases":
            n += self.page * 128
            if n >= PHRASES:
                return
            t.song.set_chain(t.chain, t.chain_step, n)
            t.last_phrase = n
        elif n < PLAYABLE:
            old = t.song.phrases[t.phrase][t.phrase_step]
            new = Step(old.note, old.vel, n, [list(f) if f else None for f in old.fx])
            t.song.set_step(t.phrase, t.phrase_step, new)
            t.last_inst = n
            t.audition(new, t_in)

    def _touch_page(self, pad, u, v, t_in, first):
        if first:
            self.page = 1 - self.page

    # the instrument

    def _touch_type(self, pad, u, v, t_in, first):
        t, kind = self.t, int(u * len(INST_TYPES))
        inst = t.song.insts[t.inst]
        if self._once(kind) and kind != inst.type:
            t.song.set_inst(t.inst, Instrument(inst.name, kind, list(inst.params)))

    def _touch_sliders(self, pad, u, v, t_in, first):
        t = self.t
        inst = t.song.insts[t.inst]
        fields = inst_fields(inst.type)
        rows = math.ceil(len(fields) / 2)
        if first:
            i = int(u * 2) * rows + int(v * rows)
            self._last = i if i < len(fields) else None
        if self._last is None:
            return
        i = self._last
        idx, _, lo, hi, step = fields[i]
        k = max(0.0, min(1.0, ((u * 2 - i // rows) - 0.04) / 0.92))
        k = k * k if idx in TIMES else k
        value = lo + round((hi - lo) * k / step) * step
        params = list(inst.params)
        params[idx] = round(max(lo, min(hi, value)), 4)
        t.inst_row = i + 1
        t.song.set_inst(t.inst, Instrument(inst.name, inst.type, params))

    # --- drawing ---------------------------------------------------------------------

    def draw(self, view, p) -> None:
        pad = self.which()
        self.arrive(pad)
        t = self.t
        track = t.track_label()
        title, sub = {
            "keys": ("KEYS", f"{track} · lower on a key is louder"),
            "drums": ("DRUMS", "REC, and what you tap goes round" if not t.recording else
                      f"row {self.place(t.track)[0]:02X}, bar {self.place(t.track)[1] + 1} · tap: each round adds to it"),
            "steps": ("DRUMS · STEPS", f"row {self.place(t.track)[0]:02X} · touch a step to put a hit, again to take it out"),
            "fxpad": ("FX", "hold a finger on the pad"),
            "mix": ("MIX", "volume, mute, solo"),
            "roll": (f"NOTES · PHRASE {t.phrase:02X}", f"{track} · draw; touch a note to rub it out"),
            "vel": (f"VELOCITY · PHRASE {t.phrase:02X}", "draw over the notes"),
            "fx": (f"FX{self._fx_col() + 1} · PHRASE {t.phrase:02X}", "pick an effect, draw its values"),
            "insts": (f"INSTRUMENT · PHRASE {t.phrase:02X}", f"step {t.phrase_step:X}"),
            "phrases": (f"CHAIN {t.chain:02X}", f"pick the phrase for step {t.chain_step:X}"),
            "transpose": (f"TRANSPOSE · CHAIN {t.chain:02X}", "semitones"),
            "chains": (f"SONG · ROW {t.song_row:02X}", f"pick the chain for {track}"),
            "sliders": (f"INST {t.inst:02X}", f"{t.song.insts[t.inst].name} · the sound a step plays"),
        }[pad]
        view.window(p, t, title, sub)
        for name, zone in self.zones(pad).items():
            getattr(self, "_draw_" + name)(p, pad, *zone)

    def _button(self, p, x, y, w, h, text, on=False, fg=TEXT, fill=CAP):
        if on or fill:
            p.pill(x + 0.12, y + 0.06, w - 0.24, h - 0.12, AMBER if on else fill, 6.0)
        while text and p.label_width(text, bold=on) > w - 0.5:
            text = text[:-1]
        p.label(x + (w - p.label_width(text, bold=on)) / 2, y + h / 2 - 0.5, text, BG if on else fg, bold=on)

    def _playing_step(self) -> int | None:
        """The step heard now of what is edited."""
        t = self.t
        pos = t.sync.pos[t.track]
        if not t.sync.clock.playing:
            return None
        if t.screen == "CHAIN":
            return pos.chain_step if pos.chain == t.chain else None
        return pos.phrase_step if pos.phrase == t.phrase else None

    def _columns(self, p, x, y, w, h, cursor):
        """STEPS lanes: every fourth lighter, the cursor's and the heard one marked."""
        cw, heard = w / STEPS, self._playing_step()
        for s in range(STEPS):
            color = PLAYBG if s == heard else CAP if s == cursor else BEATBG if s % 4 == 0 else WELL
            p.rect(x + s * cw + 0.05, y, cw - 0.1, h, color)
        return cw

    def _draw_tracks(self, p, pad, x, y, w, h):
        t, cw = self.t, w / TRACKS
        for i, name in enumerate(t.song.track_names):
            self._button(p, x + i * cw, y, cw, h, f"{i + 1} {name}", on=i == t.track, fg=FAINT if t.muted[i] else TEXT)
            if pad == "keys" and self.loud[i] > QUIET:      # MIX has it in the faders
                p.rect(x + i * cw + 0.6, y + h - 0.4, (cw - 1.2) * min(1.0, self.loud[i] * 1.6), 0.2, BG if i == t.track else GREEN)

    def _draw_mutes(self, p, pad, x, y, w, h):
        cw = w / TRACKS
        for i, m in enumerate(self.t.muted):
            self._button(p, x + i * cw, y, cw, h, "MUTED" if m else "MUTE", fg=RED if m else DIM, fill=WELL)

    def _draw_tune(self, p, pad, x, y, w, h):
        t = self.t
        inst = t.song.insts[t.last_inst]
        for k, text in enumerate((f"OCTAVE {min(7, t.octave)}", f"INST {t.last_inst:02X} {inst.name}")):
            x0, half = x + k * w / 2, w / 2
            self._button(p, x0, y, half / 4, h, "−")
            self._button(p, x0 + half * 3 / 4, y, half / 4, h, "+")
            x1 = x0 + (half - p.label_width(text)) / 2
            p.label(x1, y + h / 2 - 0.5, text, CYAN)
            if k == 0:                      # the track plays beyond the keys
                low, notes = self.low_note(), self.sounding(t.track)
                if any(note < low for note in notes):
                    p.label(x1 - 2.4, y + h / 2 - 0.5, "▼", GREEN)
                if any(note > low + 24 for note in notes):
                    p.label(x1 + p.label_width(text) + 0.6, y + h / 2 - 0.5, "▲", GREEN)

    def _draw_keys(self, p, pad, x, y, w, h):
        """The keys: amber under the finger, green what the song plays on the
        track, and the numbers of the other tracks on theirs."""
        t = self.t
        cw, down = w / WHITES, self._last if self._grab == ("keys", "keys") else None
        low = self.low_note()
        heard = {note - low for note in self.sounding(t.track)} if down is None else ()
        others: dict[int, list[int]] = {}
        for k in range(TRACKS):
            now = t.now.tracks[k]
            if k != t.track and now.inst is not None and t.song.insts[now.inst].type not in DRUM_TYPES:
                for note in self.sounding(k):
                    others.setdefault(note - low, []).append(k)

        def color(key: int, plain: tuple) -> tuple:
            return AMBER if key == down else GREEN if key in heard else plain

        def numbers(key: int, middle: float, bottom: float) -> None:
            for n, k in enumerate(others.get(key, ())):
                y0 = bottom - 1.15 * (n + 1)
                p.pill(middle - 0.75, y0, 1.5, 1.05, CYAN, 4.0)
                p.label(middle - p.label_width(str(k + 1), bold=True) / 2, y0 + 0.02, str(k + 1), BG, bold=True)
        for i in range(WHITES):
            p.pill(x + i * cw + 0.08, y, cw - 0.16, h, color(semitone(i), IVORY), 5.0)
            numbers(semitone(i), x + (i + 0.5) * cw, y + h - 1.3)
            if i % 7 == 0:
                name = f"C{min(7, self.t.octave) + i // 7}"
                p.label(x + i * cw + (cw - p.label_width(name)) / 2, y + h - 1.2, name, EDGE)
        for i in range(WHITES - 1):
            if i % 7 in BLACK_AFTER:
                key = semitone(i) + 1
                p.pill(x + (i + 1 - BLACK_W) * cw, y, 2 * BLACK_W * cw, h * BLACK_H, color(key, EBONY), 4.0)
                numbers(key, x + (i + 1) * cw, y + h * BLACK_H - 0.2)

    def _draw_octave(self, p, pad, x, y, w, h):
        t = self.t
        self._button(p, x, y, w / 4, h, "OCTAVE −")
        self._button(p, x + w * 3 / 4, y, w / 4, h, "OCTAVE +")
        low = (t.octave + 1) * 12
        others = [s.note for s in t.song.phrases[t.phrase] if s.note not in (NOTE_NONE, NOTE_OFF)]
        text = (f"{'▼ ' if any(k < low for k in others) else ''}{note_name(low)} to "
                f"{note_name(min(127, low + 12))}{' ▲' if any(k > low + 12 for k in others) else ''}")
        p.label(x + (w - p.label_width(text)) / 2, y + h / 2 - 0.5, text, CYAN)

    def _draw_roll(self, p, pad, x, y, w, h):
        t = self.t
        cw, rh = self._columns(p, x, y, w, h, t.phrase_step), h / ROLL_ROWS
        base = (t.octave + 1) * 12
        for r in range(ROLL_ROWS):
            off = r == ROLL_ROWS - 1
            k = base + ROLL_ROWS - 2 - r
            sharp = k % 12 not in WHITE
            p.rect(x, y + r * rh, w, 0.04, EDGE)
            p.text(x - 3.8, y + r * rh + rh / 2 - 0.5, "OFF" if off else note_name(min(127, k)),
                   FAINT if sharp and not off else DIM)
        for s, st in enumerate(t.song.phrases[t.phrase]):
            if st.note == NOTE_NONE:
                continue
            r = ROLL_ROWS - 1 if st.note == NOTE_OFF else ROLL_ROWS - 2 - (st.note - base)
            if 0 <= r < ROLL_ROWS and (r < ROLL_ROWS - 1 or st.note == NOTE_OFF):
                p.pill(x + s * cw + 0.15, y + r * rh + 0.08, cw - 0.3, rh - 0.12,
                       DIM if st.note == NOTE_OFF else AMBER if s == t.phrase_step else CYAN, 4.0)

    def _draw_brush(self, p, pad, x, y, w, h):
        cw = w / (len(FX_ORDER) + 1)
        for i, f in enumerate((None, *FX_ORDER)):
            self._button(p, x + i * cw, y, cw, h, FX[f] if f else "ERASE", on=f == self.brush)

    def _draw_bars(self, p, pad, x, y, w, h):
        t, (lo, hi) = self.t, self._scale(pad)
        cursor = t.chain_step if pad == "transpose" else t.phrase_step
        cw = self._columns(p, x, y, w, h, cursor)
        top, tall = y + h * 0.05, h * 0.9
        zero = top + tall * (hi - max(lo, 0)) / (hi - lo)
        if lo < 0:
            p.rect(x, zero, w, 0.05, DIM)
        for s in range(STEPS):
            v = self._bar(pad, s)
            if v is None:
                continue
            at = top + tall * (hi - v) / (hi - lo)
            p.pill(x + s * cw + 0.4, min(at, zero) - 0.08, cw - 0.8, abs(at - zero) + 0.16,
                   AMBER if s == cursor else CYAN, 4.0)
            text = f"{v:+d}" if pad == "transpose" else f"{v:02X}"
            f = t.song.phrases[t.phrase][s].fx[self._fx_col()] if pad == "fx" else None
            ty = at - 1.2 if at - 1.2 > y + 0.1 else at + 0.3
            p.text(x + s * cw + (cw - len(text)) / 2, ty, text, TEXT if ty < at else BG)
            if f:                       # which effect it is, where a drawn line has several
                p.text(x + s * cw + (cw - 3) / 2, y + h - 1.05, FX[f[0]], BG if zero - at > 1.2 else DIM)

    def _draw_page(self, p, pad, x, y, w, h):
        self._button(p, x, y, w, h, "80-FE" if self.page == 0 else "00-7F", fg=CYAN)

    def _draw_steps(self, p, pad, x, y, w, h):
        t = self.t
        if pad == "chains":
            for i in range(TRACKS):
                self._button(p, x + i * w / TRACKS, y, w / TRACKS, h,
                             f"T{i + 1} {hex2(t.song.song[t.song_row][i])}", on=i == t.track)
            return
        heard = self._playing_step()
        for s in range(STEPS):
            text = hex2(t.song.chains[t.chain][s][0] if pad == "phrases" else t.song.phrases[t.phrase][s].inst)
            on = s == (t.chain_step if pad == "phrases" else t.phrase_step)
            self._button(p, x + s * w / STEPS, y, w / STEPS, h, text, on=on, fg=GREEN if s == heard else TEXT)

    def _draw_grid(self, p, pad, x, y, w, h):
        t, (cols, rows) = self.t, self._grid(pad)
        s = t.song
        if pad == "chains":
            now, used = s.song[t.song_row][t.track], {c for row in s.song for c in row}
        elif pad == "phrases":
            now, used = s.chains[t.chain][t.chain_step][0], {ph for ch in s.chains for ph, _ in ch}
        else:
            now, used = s.phrases[t.phrase][t.phrase_step].inst, {st.inst for ph in s.phrases for st in ph}
        cw, rh = w / cols, h / rows
        for i in range(cols * rows):
            n = i + (self.page * 128 if pad == "phrases" else 0)
            if n >= {"chains": CHAINS, "phrases": PHRASES, "insts": PLAYABLE}[pad]:
                break
            text = f"{n:02X} {s.insts[n].name}" if pad == "insts" else f"{n:02X}"
            self._button(p, x + i % cols * cw, y + i // cols * rh, cw, rh, text, on=n == now,
                         fg=TEXT if n in used else FAINT, fill=CAP if n in used else WELL)

    def _draw_type(self, p, pad, x, y, w, h):
        cw = w / len(INST_TYPES)
        for i, name in enumerate(INST_TYPES):
            self._button(p, x + i * cw, y, cw, h, name, on=i == self.t.song.insts[self.t.inst].type,
                         fill=EDGE if self.t.inst_row == 0 else CAP)

    def _draw_sliders(self, p, pad, x, y, w, h):
        t = self.t
        inst = t.song.insts[t.inst]
        fields = inst_fields(inst.type)
        rows = math.ceil(len(fields) / 2)
        cw, rh = w / 2, h / rows
        for i, (idx, label, lo, hi, _) in enumerate(fields):
            x0, y0, cur = x + i // rows * cw + cw * 0.04, y + i % rows * rh, i + 1 == t.inst_row
            v = inst.params[idx]
            k = max(0.0, min(1.0, (v - lo) / (hi - lo)))
            k, wide = math.sqrt(k) if idx in TIMES else k, cw * 0.92
            p.pill(x0, y0 + 0.15, wide, rh - 0.3, WELL, 6.0)
            p.pill(x0, y0 + 0.15, max(0.3, wide * k), rh - 0.3, (92, 74, 48) if cur else (38, 72, 94), 6.0)
            p.rect(x0 + max(0.3, wide * k) - 0.3, y0 + 0.25, 0.3, rh - 0.5, AMBER if cur else CYAN)
            p.label(x0 + 0.8, y0 + rh / 2 - 0.5, label, TEXT, bold=cur)
            p.text(x0 + wide - 7, y0 + rh / 2 - 0.5, f"{v:6.3f}", TEXT)


def first_inst(song, track: int, otherwise: int) -> int:
    """The first instrument a track's part names."""
    for row in song.song:
        if row[track] is None:
            continue
        for phrase, _ in song.chains[row[track]]:
            for st in song.phrases[phrase] if phrase is not None else ():
                if st.inst is not None:
                    return st.inst
    return otherwise
