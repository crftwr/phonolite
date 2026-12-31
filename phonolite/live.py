"""Playing live: the performance effects and faders as they are set, and the
four screens for it - KEYS, DRUMS, FX and MIX.

The screens are pads like those of the editor (pads.py): zones worked out once
for the drawing and the finger, a method for each. What the buttons do on them
is at the end.
"""

from __future__ import annotations

import math
from collections import Counter
from copy import deepcopy

from puikit import Style

from .engine import INST_TYPES, LIVE_FX, NOTE_NONE, NOTE_OFF, STEPS, TRACKS
from .model import Step
from .ui import AMBER, BG, CAP, CYAN, DIM, EDGE, FAINT, GREEN, PURPLE, RED, TEXT, WELL, scope_line

DRUM_TYPES = tuple(INST_TYPES.index(n) for n in ("KICK", "SNARE", "HAT"))
DRUM_NOTES = {DRUM_TYPES[0]: 36, DRUM_TYPES[1]: 50, DRUM_TYPES[2]: 90}     # where nothing tells
MAX_LANES = 6
LOUD = (0x7F, 0x60, 0x38)           # a cell's upper, middle and lower third
ROLLS = (("OFF", 0.0), ("1/8", 2.0), ("1/16", 1.0), ("1/32", 0.5))      # a pad held repeats; in steps
AHEAD, FLASH_NS = 0.06, 120e6       # how far a roll is booked, in seconds; how long a struck pad is lit
PAD_KEYS = (("A", "A"), ("B", "S"), ("X", "D"), ("Y", "F"), ("←", "G"), ("→", "H"))     # gamepad, keyboard
SOUNDS = (38, 72, 94)               # behind what makes a sound now
QUIET = 0.004                       # a track softer than this is not heard
VOLUME = 0.8                        # every fader, until it is moved

#: What the pad's two ways do for each effect, and the lengths it steps
#: through from left to right (*_STEPS in phono_engine.c, change both together).
FX_AXES = {
    "REPEAT": ("LENGTH", "FADES", ("1/4", "3/16", "1/8", "1/16", "1/32", "1/64")),
    "FILTER": ("LOW PASS ◂ ▸ HIGH PASS", "RESONANCE", None),
    "CRUSH": ("SAMPLE RATE", "BITS", None),
    "GATE": ("LENGTH", "SHORTER", ("1/4", "1/8", "1/8T", "1/16", "1/16T", "1/32")),
    "ECHO": ("TIME", "FEEDBACK", ("1/16", "1/8", "3/16", "1/4", "3/8")),
}


class Live:
    """What is set for playing. None of it belongs to the song."""

    def __init__(self, tracker):
        self.t = tracker
        self.reset()

    def reset(self) -> None:
        self.at = {"REPEAT": (0.4, 0.0), "FILTER": (0.5, 0.3), "CRUSH": (0.4, 0.4), "GATE": (0.6, 0.4),
                   "ECHO": (0.5, 0.5)}
        self.on: set[str] = set()
        self.chosen = "FILTER"              # the one the pad moves
        self.hold = False                   # an effect stays when the finger lifts
        self.through = [True] * TRACKS      # the tracks the effects are on
        self.volume = [VOLUME] * TRACKS
        self.loop = False                   # stay on the song row
        self.push()

    def push(self) -> None:
        """Tell the engine all of it."""
        e = self.t.engine
        for name in LIVE_FX:
            e.live_fx(name, name in self.on, *self.at[name])
        self.set_through(self.through)
        for t, v in enumerate(self.volume):
            e.set_track(t, v, 0.0)
        e.loop_row(self.loop)

    def set_fx(self, name: str, on: bool, x: float | None = None, y: float | None = None) -> None:
        was = self.at[name]
        self.at[name] = (was[0] if x is None else max(0.0, min(1.0, x)), was[1] if y is None else max(0.0, min(1.0, y)))
        (self.on.add if on else self.on.discard)(name)
        self.t.engine.live_fx(name, on, *self.at[name])

    def all_off(self) -> None:
        for name in list(self.on):
            self.set_fx(name, False)

    def set_through(self, through) -> None:
        self.through = list(through)
        self.t.engine.fx_mask(i for i, on in enumerate(self.through) if on)

    def set_volume(self, track: int, v: float) -> None:
        self.volume[track] = max(0.0, min(1.0, v))
        self.t.engine.set_track(track, self.volume[track], 0.0)

    def set_loop(self, on: bool) -> None:
        self.loop = on
        self.t.engine.loop_row(on)


# --- the phrases a performance writes to ------------------------------------------

def chain_length(song, chain: int | None) -> int:
    """How many phrases of a chain play: up to the first gap."""
    if chain is None:
        return 0
    return next((i for i, (ph, _) in enumerate(song.chains[chain]) if ph is None), STEPS)


def own_phrase(t, track: int, row: int, bar: int) -> int | None:
    """The phrase to write into for a track at a place in the song. Made when
    there is none; copied first when another track plays it too - many songs
    have one empty chain for every track that rests. None: no numbers left."""
    s = t.song
    others = {r[k] for r in s.song for k in range(TRACKS) if k != track} - {None}
    chain = s.song[row][track]
    if chain is None or chain in others or not chain_length(s, chain):
        new = s.free_chain()
        if new is None:
            t.say("NO FREE CHAIN")
            return None
        if chain is not None and chain_length(s, chain):
            for i, (ph, tsp) in enumerate(s.chains[chain]):
                s.set_chain(new, i, ph, tsp)
        else:                               # as long as the row's others, one phrase all through
            phrase = s.free_phrase()
            if phrase is None:
                t.say("NO FREE PHRASE")
                return None
            for i in range(max([chain_length(s, c) for c in s.song[row]]) or 4):
                s.set_chain(new, i, phrase, 0)
        s.set_song(row, track, new)
        chain = new
    phrase = s.chains[chain][bar % chain_length(s, chain)][0]
    if any(ph == phrase for c in others if c != chain for ph, _ in s.chains[c]):
        new = s.free_phrase()
        if new is None:
            t.say("NO FREE PHRASE")
            return None
        for i, st in enumerate(s.phrases[phrase]):
            s.set_step(new, i, deepcopy(st))
        for i, (ph, tsp) in enumerate(s.chains[chain]):
            if ph == phrase:
                s.set_chain(chain, i, new, tsp)
        phrase = new
    return phrase


def drum_lanes(song) -> list[tuple[int, int, int]]:
    """The rhythm machine's lanes: (track, instrument, note) for each drum the
    song plays, the most used ones, and one for each kind it does not have."""
    hits: Counter = Counter()
    notes: dict = {}
    used, names = set(), song.track_names
    for track, chain in {(k, c) for row in song.song for k, c in enumerate(row) if c is not None}:
        for phrase in {ph for ph, _ in song.chains[chain][:chain_length(song, chain)]}:
            for st in song.phrases[phrase]:
                if st.note in (NOTE_NONE, NOTE_OFF) or st.inst is None:
                    continue
                used.add(track)
                if song.insts[st.inst].type in DRUM_TYPES:
                    hits[track, st.inst] += 1
                    notes.setdefault((track, st.inst), Counter())[st.note] += 1
    lanes = [(k, i, notes[k, i].most_common(1)[0][0]) for (k, i), _ in hits.most_common(MAX_LANES)]
    for kind in DRUM_TYPES:
        if len(lanes) >= MAX_LANES or any(song.insts[i].type == kind for _, i, _ in lanes):
            continue
        inst = next((i for i, x in enumerate(song.insts) if x.type == kind), None)
        free = [k for k in range(TRACKS) if k not in used]
        if inst is None or not free:
            continue
        track = next((k for k in free if names[k][:3] == song.insts[inst].name[:3]), free[0])
        used.add(track)
        lanes.append((track, inst, DRUM_NOTES[kind]))
    # the song's other drums, waiting to be played, beside those of their kind
    for inst, x in enumerate(song.insts):
        beside = next((a for a in lanes if song.insts[a[1]].type == x.type), None)
        if x.type in DRUM_TYPES and beside and len(lanes) < MAX_LANES and all(i != inst for _, i, _ in lanes):
            lanes.append((beside[0], inst, beside[2]))
    return sorted(lanes, key=lambda x: (song.insts[x[1]].type, x[0], x[1]))


class LivePads:
    """The live half of Pads."""

    def _init_live(self) -> None:
        self.lanes: list[tuple[int, int, int]] = []
        self.lane = 0
        self.bar: int | None = None         # the bar DRUMS shows; None: the one that is heard
        self.step = 0                       # DRUMS' cursor
        self.came_with: int | None = None   # the track before DRUMS took its first lane's; None once one is chosen
        self._own: tuple | None = None      # what own_phrase gave for this touch
        self.steps = False                  # DRUMS shows the steps instead of the pads
        self.roll = 0                       # which of ROLLS
        self._rolling: list | None = None   # a pad held: [lane, velocity, the next hit's frame]
        self._struck: dict[int, int] = {}   # lane -> when it was last played by hand
        self.loud = [0.0] * TRACKS          # each track's level, falling slowly enough to be seen
        self._heard_notes: list[tuple] = [] # played with REC on, written once their step is past

    def live_zones(self, x, top, wide, end) -> dict:
        y = top + 2.4
        side = 17.0
        names = 9.5
        return {
            "keys": {"tracks": (x, top, wide, 2.2), "tune": (x, y, wide, 1.9),
                     "part": (x, y + 2.1, wide, 0.9), "keys": (x, y + 3.2, wide, end - y - 3.2)},
            "drums": {"rolls": (x, top, wide, 1.7), "hits": (x, top + 2.0, wide, end - top - 2.0)},
            "steps": {"bars_": (x, top, wide, 1.7), "names": (x, top + 2.0, names, end - top - 2.0),
                      "cells": (x + names + 0.3, top + 2.0, wide - names - 0.3, end - top - 2.0)},
            "fxpad": {"effects": (x, top, wide, 2.2), "xy": (x, y, wide - side - 0.5, end - y),
                      "through": (x + wide - side, y + 1.2, side, end - y - 1.2)},
            "mix": {"tracks": (x, top, wide, 1.9), "faders": (x, top + 2.1, wide, end - top - 6.3),
                    "mutes": (x, end - 4.0, wide, 1.9), "solos": (x, end - 1.9, wide, 1.9)},
        }

    # --- the rhythm machine -------------------------------------------------------

    def place(self, track: int) -> tuple[int, int]:
        """The song row and the bar (chain step) shown for a track. Only DRUMS
        can stay on a bar of its own."""
        t = self.t
        bar = self.bar if t.screen == "DRUMS" else None
        if bar is None and t.sync.clock.playing == 1:
            pos = t.sync.pos[track]
            if pos.phrase < 0:              # it rests: where the others are
                pos = next((p for p in t.sync.pos if p.phrase >= 0), pos)
            if pos.phrase >= 0:
                return pos.song_row, pos.chain_step
        return t.song_row, bar or 0

    def shown_phrase(self, track: int) -> int | None:
        """The phrase there, as it is; None when the track has nothing."""
        s = self.t.song
        row, bar = self.place(track)
        n = chain_length(s, s.song[row][track])
        return s.chains[s.song[row][track]][bar % n][0] if n else None

    def heard_step(self, track: int) -> int | None:
        """The step of shown_phrase that is heard now."""
        t = self.t
        phrase, pos = self.shown_phrase(track), t.sync.pos[track]
        return pos.phrase_step if t.sync.clock.playing and phrase is not None and pos.phrase == phrase else None

    def sounding(self, track: int) -> set[int]:
        """The notes the song sounds on a track now, those of CHD and ARP too."""
        now = self.t.now.tracks[track]
        if now.note is None or self.loud[track] < QUIET:
            return set()
        return {now.note + up for f in "HA" for up in (0, now.held.get(f, 0) >> 4, now.held.get(f, 0) & 15)}

    def _write(self, track: int, step: int, new: Step) -> None:
        self.write_at(track, *self.place(track), step, new)

    def write_at(self, track: int, row: int, bar: int, step: int, new: Step) -> None:
        """A step written where the track plays there. Its effects stay,
        unless the new one brings its own or takes the note away."""
        t = self.t
        if self._own is None or self._own[0] != (track, row, bar):
            self._own = (track, row, bar), own_phrase(t, track, row, bar)
        phrase = self._own[1]
        if phrase is not None:
            old = t.song.phrases[phrase][step]
            if new.note and not any(new.fx):
                new.fx = [list(f) if f else None for f in old.fx]
            t.song.set_step(phrase, step, new)

    # --- playing into the song ------------------------------------------------------

    def record(self, track: int, frame: float, new: Step, exact: bool = False) -> None:
        """Write a note played by hand to the step nearest to the frame it is
        heard on. Only once the engine is past that step: before, it would
        play the note a second time. exact: it was booked on the grid."""
        t, playing = self.t, [k for k in range(TRACKS) if self.t.sync.pos[k].phrase >= 0]
        if t.sync.clock.playing != 1 or not playing:
            return
        k = track if track in playing else playing[0]       # it rests: the time is the others'
        pos, s = t.sync.pos[k], t.song
        n = math.floor((frame - pos.frame) / t.step_frames() + (0.25 if exact else 0.5))
        row, bar, step = pos.song_row, pos.chain_step, max(0, pos.phrase_step + n)
        while step >= STEPS:                # it was meant for the next bar
            step, bar = step - STEPS, bar + 1
            if bar >= chain_length(s, s.song[row][k]):
                bar = 0
                if not t.live.loop and row + 1 < len(s.song) and s.song[row + 1][k] is not None:
                    row += 1
        chain = s.song[row][track]
        if chain is not None and chain_length(s, chain):
            transpose = s.chains[chain][bar % chain_length(s, chain)][1]
            new.note = max(1, min(127, new.note - transpose))
        self._heard_notes.append((pos.frame + n * t.step_frames(), track, row, bar, step, new))

    def frame(self) -> None:
        """Once a frame: the roll goes on, and what was played is written."""
        t = self.t
        clk, now = t.sync.clock, t.engine.now_ns()
        was, levels = self.loud, t.levels()
        self.loud = [max(new, old * 0.88 if old > QUIET / 2 else 0.0) for new, old in zip(levels, was)]
        if self.loud != was and t.screen in ("KEYS", "FX"):
            t.dirty = True
        if self._rolling:
            lane, vel, at = self._rolling
            track, inst, note = self.lanes[lane]
            length = ROLLS[self.roll][1] * t.step_frames()
            while length and at < clk.frame + t.sync.sr * AHEAD:
                if at > clk.frame + clk.period:             # not one that is late already
                    t.sync.ignore.add(t.engine.note_on(track, note, vel, inst, at_frame=int(at)))
                    if t.recording:
                        self.record(track, at, Step(note, vel, inst, [["R", 3] if ROLLS[self.roll][1] < 1 else None, None]),
                                    exact=True)
                at += length
            self._rolling[2] = at
        waiting, self._heard_notes = self._heard_notes, []
        for note in waiting:
            if clk.playing == 1 and clk.frame <= note[0]:
                self._heard_notes.append(note)
                continue
            t.song.mark()                   # each note is one step to undo
            self._own = None
            self.write_at(*note[1:])
            t.song.mark()
            t.dirty = True
        for lane, when in list(self._struck.items()):
            if now - when > FLASH_NS:
                del self._struck[lane]
                t.dirty = True

    def strike(self, lane: int, vel: int, t_in: int) -> None:
        """A pad hit, by a finger or a button."""
        if lane < len(self.lanes):
            self.choose_lane(lane)
            self.hit(lane, vel, t_in)

    def cell(self, lane: int, step: int) -> Step | None:
        """The lane's hit on a step."""
        track, inst, _ = self.lanes[lane]
        phrase = self.shown_phrase(track)
        st = self.t.song.phrases[phrase][step] if phrase is not None else None
        return st if st and st.note not in (NOTE_NONE, NOTE_OFF) and st.inst == inst else None

    def set_cell(self, lane: int, step: int, vel: int | None) -> None:
        """A hit put there, or with None the one there taken away."""
        track, inst, note = self.lanes[lane]
        if vel is not None:
            self._write(track, step, Step(note, vel, inst))
        elif self.cell(lane, step):
            self._write(track, step, Step())

    def hit(self, lane: int, vel: int, t_in: int) -> None:
        """Play a lane's drum by hand; recorded with REC on while the song plays."""
        t, (track, inst, note) = self.t, self.lanes[lane]
        # a drum that dies away by itself is not cut short: the part may go on there
        t.audition(Step(note, vel, inst), t_in, track=track, end=t.song.insts[inst].params[3] > 0)
        self._struck[lane] = t.engine.now_ns()
        if t.recording:
            self.record(track, t.sync.frame_at(t_in), Step(note, vel, inst))

    def pad_grid(self) -> tuple[int, int]:
        """Columns and rows of the pads."""
        n = len(self.lanes)
        cols = 2 if n <= 4 else 3
        return cols, max(1, math.ceil(n / cols))

    def _touch_hits(self, pad, u, v, t_in, first):
        cols, rows = self.pad_grid()
        lane = int(v * rows) * cols + int(u * cols)
        if lane >= len(self.lanes) or not (first or (self._rolling and lane != self._rolling[0])):
            return
        deep = v * rows % 1
        vel = 0x40 + round(0x3F * min(1.0, deep / 0.6))
        self.strike(lane, vel, t_in)
        self._rolling = None
        if self.roll:                       # from here on in time with the song
            t, length = self.t, ROLLS[self.roll][1] * self.t.step_frames()
            now = t.engine.clock().frame
            playing = next((p for p in t.sync.pos if p.phrase >= 0), None) if t.sync.clock.playing else None
            start = playing.frame - playing.phrase_step % 2 * t.step_frames() if playing else now
            self._rolling = [lane, vel, start + math.ceil((now + length / 2 - start) / length) * length]

    def _touch_rolls(self, pad, u, v, t_in, first):
        if first:
            self.roll = int(u * len(ROLLS))

    def clear_lane(self) -> None:
        for step in range(STEPS):
            self.set_cell(self.lane, step, None)

    def choose_lane(self, lane: int) -> None:
        self.lane, self.came_with = lane, None
        self.t.track = self.lanes[lane][0]

    def bars(self) -> int:
        s = self.t.song
        row = self.place(self.t.track)[0]
        return max(1, *(chain_length(s, c) for c in s.song[row]))

    def choose_bar(self, bar: int | None) -> None:
        if bar is not None:
            self.t.song_row = self.place(self.t.track)[0]
        self.bar = bar

    def _touch_bars_(self, pad, u, v, t_in, first):
        k = int(u * (self.bars() + 1))
        if self._once(k):
            self.choose_bar(k - 1 if k else None)

    def _touch_names(self, pad, u, v, t_in, first):
        lane = int(v * len(self.lanes)) if self.lanes else -1
        if lane >= 0 and self._once(lane):
            self.strike(lane, 0x7F, t_in)

    def _touch_cells(self, pad, u, v, t_in, first):
        if not self.lanes:
            return
        n = len(self.lanes)
        lane, step = int(v * n), int(u * STEPS)
        if first:
            self._erase = self.cell(lane, step) is not None
        else:
            lane = self.lane                # a stroke stays in its lane
        if not self._once(step):
            return
        self.choose_lane(lane)
        self.step = step
        if self._erase:
            return self.set_cell(lane, step, None)
        vel = LOUD[max(0, min(2, int((v * n - lane) * 3)))]
        self.set_cell(lane, step, vel)
        if not self.t.sync.clock.playing:
            track, inst, note = self.lanes[lane]
            self.t.audition(Step(note, vel, inst), t_in, track=track)

    # --- effects and faders ---------------------------------------------------------

    def _touch_effects(self, pad, u, v, t_in, first):
        live, name = self.t.live, LIVE_FX[int(u * len(LIVE_FX))]
        if not first:
            return
        if name in live.on:                 # one left on is let go
            live.set_fx(name, False)
        live.chosen = name

    def _touch_xy(self, pad, u, v, t_in, first):
        live = self.t.live
        # the edges give all there is, without the finger at the very edge
        live.set_fx(live.chosen, True, (u - 0.03) / 0.94, 1 - (v - 0.04) / 0.92)

    def _end_xy(self):
        live = self.t.live
        if not live.hold:
            live.set_fx(live.chosen, False)

    def _touch_through(self, pad, u, v, t_in, first):
        live, k = self.t.live, int(u * 2) + int(v * 4) * 2
        if first:
            self._erase = live.through[k]
        if self._once(k):
            live.set_through(not self._erase if i == k else on for i, on in enumerate(live.through))

    def _touch_faders(self, pad, u, v, t_in, first):
        if first:
            self.t.track = self._last = int(u * TRACKS)
        self.t.live.set_volume(self._last, 1 - (v - 0.04) / 0.92)

    def _touch_solos(self, pad, u, v, t_in, first):
        if first:
            self.t.track = int(u * TRACKS)
            self.t.on_solo(None)

    # --- drawing --------------------------------------------------------------------

    def _draw_bars_(self, p, pad, x, y, w, h):
        n = self.bars()
        cw, (_, now) = w / (n + 1), self.place(self.t.track)
        self._button(p, x, y, cw, h, "BAR: HEARD" if n < 6 else "HEARD", on=self.bar is None)
        for i in range(n):
            self._button(p, x + (i + 1) * cw, y, cw, h, str(i + 1), on=self.bar == i,
                         fg=GREEN if i == now and self.t.sync.clock.playing else TEXT)

    def _draw_rolls(self, p, pad, x, y, w, h):
        cw = w / len(ROLLS)
        for i, (name, _) in enumerate(ROLLS):
            self._button(p, x + i * cw, y, cw, h, "NO ROLL" if i == 0 else f"ROLL {name}", on=i == self.roll)

    def _draw_hits(self, p, pad, x, y, w, h):
        """The pads, each with what it plays in this bar along its bottom."""
        if not self.lanes:
            return p.label(x + 0.3, y + 1, "No drums, and no track free", DIM)
        t, (cols, rows) = self.t, self.pad_grid()
        cw, rh = w / cols, h / rows
        for i, (track, inst, _) in enumerate(self.lanes):
            x0, y0 = x + i % cols * cw, y + i // cols * rh
            heard = self.heard_step(track)
            struck = i in self._struck
            sounds = heard is not None and self.cell(i, heard) is not None and not t.muted[track]
            fill = AMBER if struck else SOUNDS if sounds else CAP
            p.pill(x0 + 0.2, y0 + 0.12, cw - 0.4, rh - 0.24, fill, 12.0, AMBER if i == self.lane else EDGE)
            name, fg = t.song.insts[inst].name, BG if struck else FAINT if t.muted[track] else TEXT
            p.label(x0 + (cw - p.label_width(name, bold=True)) / 2, y0 + rh / 2 - 1.3, name, fg, bold=True)
            sub = (t.shell.printed(PAD_KEYS[i][0]) if t.input_source == "pad" else PAD_KEYS[i][1]) + ("  MUTED" if t.muted[track] else "")
            p.label(x0 + (cw - p.label_width(sub)) / 2, y0 + rh / 2 - 0.3, sub, BG if struck else DIM)
            self._strip(p, x0 + 1.0, y0 + rh - 1.3, cw - 2.0, [self.cell(i, s) is not None for s in range(STEPS)], heard,
                        BG if struck else AMBER)

    def _strip(self, p, x, y, w, hits, heard, color) -> None:
        """A bar in one line: its steps, those with a note tall."""
        each = w / STEPS
        gap = min(0.08, each * 0.12)
        for s, on in enumerate(hits):
            c = GREEN if s == heard else color if on else DIM if s % 4 == 0 else WELL
            p.pill(x + s * each + gap, y if on else y + 0.3, each - 2 * gap, 0.8 if on else 0.3, c, 2.0)

    def _track_strip(self, p, track, x, y, w, color) -> None:
        """What a track plays in the bar that is heard."""
        phrase = self.shown_phrase(track)
        steps = self.t.song.phrases[phrase] if phrase is not None else [Step()] * STEPS
        self._strip(p, x, y, w, [st.note not in (NOTE_NONE, NOTE_OFF) for st in steps], self.heard_step(track), color)

    def _touch_part(self, pad, u, v, t_in, first):
        """Only looked at."""

    def _draw_part(self, p, pad, x, y, w, h):
        t = self.t
        self._track_strip(p, t.track, x, y, w, FAINT if t.muted[t.track] else AMBER)

    def _draw_names(self, p, pad, x, y, w, h):
        if not self.lanes:
            return p.label(x + 0.3, y + 1, "No drums, and no track free", DIM)
        t, rh = self.t, h / len(self.lanes)
        for i, (track, inst, _) in enumerate(self.lanes):
            on = i == self.lane
            y0 = y + i * rh
            p.pill(x, y0 + 0.08, w, rh - 0.16, AMBER if on else CAP, 7.0)
            p.label(x + 0.8, y0 + rh / 2 - 0.95, t.song.insts[inst].name, BG if on else TEXT, bold=True)
            p.label(x + 0.8, y0 + rh / 2 - 0.05, f"T{track + 1}" + (" MUTED" if t.muted[track] else ""),
                    BG if on else RED if t.muted[track] else DIM)

    def _draw_cells(self, p, pad, x, y, w, h):
        if not self.lanes:
            return
        t, n = self.t, len(self.lanes)
        cw, rh = w / STEPS, h / n
        for i, (track, inst, _) in enumerate(self.lanes):
            phrase, heard, y0 = self.shown_phrase(track), self.heard_step(track), y + i * rh
            for s in range(STEPS):
                x0 = x + s * cw
                back = (24, 58, 38) if s == heard else CAP if s % 4 == 0 else (28, 32, 41)
                p.pill(x0 + 0.1, y0 + 0.08, cw - 0.2, rh - 0.16, back, 5.0,
                       AMBER if i == self.lane and s == self.step else None)
                st = t.song.phrases[phrase][s] if phrase is not None else None
                if not st or st.note in (NOTE_NONE, NOTE_OFF):
                    continue
                if st.inst != inst:         # the track is busy with another sound
                    p.rect(x0 + cw / 2 - 0.3, y0 + rh / 2 - 0.05, 0.6, 0.12, FAINT)
                    continue
                k = max(0.25, (0x7F if st.vel is None else st.vel) / 0x7F)
                tall = (rh - 0.4) * k
                color = FAINT if t.muted[track] else GREEN if s == heard else AMBER if i == self.lane else CYAN
                p.pill(x0 + 0.35, y0 + rh - 0.2 - tall, cw - 0.7, tall, color, 4.0)

    def _draw_effects(self, p, pad, x, y, w, h):
        live, cw = self.t.live, w / len(LIVE_FX)
        for i, name in enumerate(LIVE_FX):
            on, x0 = name in live.on, x + i * cw
            self._button(p, x0, y, cw, h, name, on=on, fg=TEXT if name == live.chosen else DIM,
                         fill=CAP if name == live.chosen else WELL)
            if name == live.chosen:
                p.rect(x0 + 0.8, y + h - 0.12, cw - 1.6, 0.14, AMBER)

    def _draw_xy(self, p, pad, x, y, w, h):
        live = self.t.live
        name, on = live.chosen, live.chosen in live.on
        across, up, lengths = FX_AXES[name]
        p.pill(x, y, w, h, WELL, 9.0, AMBER if on else EDGE)
        # the pad's value range, inside its edges (see _touch_xy)
        ix, iw, iy, ih = x + w * 0.03, w * 0.94, y + h * 0.04, h * 0.92
        fx, fy = live.at[name]
        if lengths:
            cw, now = iw / len(lengths), min(len(lengths) - 1, int(fx * len(lengths)))
            for i, text in enumerate(lengths):
                if i == now:
                    p.rect(ix + i * cw, iy, cw, ih, (58, 46, 28) if on else (28, 32, 41))
                if i:
                    p.rect(ix + i * cw, iy, 0.05, ih, EDGE)
                p.label(ix + i * cw + (cw - p.label_width(text)) / 2, y + h - 2.4, text, TEXT if i == now else DIM)
        else:
            for k in (0.25, 0.5, 0.75):
                p.rect(ix + iw * k, iy, 0.05, ih, EDGE if k != 0.5 else FAINT)
        for k in (0.25, 0.5, 0.75):
            p.rect(ix, iy + ih * k, iw, 0.03, EDGE)
        # what is heard, the effects on it
        samples = self.t.scope_samples(1024)
        if max(map(abs, samples)) > QUIET / 2:
            p.ctx.draw_polyline(ix, iy, scope_line(samples, 128, iw, ih), Style(fg=SOUNDS), width=1.5)
        cx, cy, color = ix + iw * fx, iy + ih * (1 - fy), AMBER if on else CYAN
        p.rect(cx - 0.03, iy, 0.06, ih, color)
        p.rect(ix, cy - 0.02, iw, 0.04, color)
        p.pill(cx - 1.0, cy - 0.5, 2.0, 1.0, color, None)
        p.label(x + 0.8, y + 0.2, f"▴ {up}", DIM)
        p.label(x + (w - p.label_width(across)) / 2, y + h - 1.3, across, DIM)

    def _draw_through(self, p, pad, x, y, w, h):
        t = self.t
        p.label(x + 0.2, y - 1.15, "ON THESE TRACKS", DIM)
        cw, rh = w / 2, h / 4
        for i, on in enumerate(t.live.through):
            x0, y0, fill = x + i % 2 * cw, y + i // 2 * rh, CAP if on else WELL
            self._button(p, x0, y0, cw, rh, "", fill=fill)
            tall = (rh - 0.12) * min(1.0, self.loud[i] * 1.6)
            if self.loud[i] > QUIET:
                p.pill(x0 + 0.12, y0 + rh - 0.06 - tall, cw - 0.24, tall, SOUNDS, 6.0)
            self._button(p, x0, y0, cw, rh - 1.0, f"{i + 1} {t.song.track_names[i]}", fg=PURPLE if on else FAINT, fill=None)
            self._track_strip(p, i, x0 + 0.7, y0 + rh - 1.4, cw - 1.4, FAINT if t.muted[i] else PURPLE if on else DIM)

    def _draw_faders(self, p, pad, x, y, w, h):
        t, cw, levels = self.t, w / TRACKS, self.t.levels()
        for i, v in enumerate(t.live.volume):
            x0, wide = x + i * cw + 0.9, cw - 1.8
            iy, ih = y + h * 0.04, h * 0.92
            p.pill(x0, y, wide, h, WELL, 7.0, AMBER if i == t.track else EDGE)
            loud = min(1.0, levels[i] * 1.6)
            if loud > 0.01:
                p.pill(x0 + 0.25, iy + ih * (1 - loud), wide - 0.5, ih * loud, SOUNDS, 4.0)
            ky = iy + ih * (1 - v)
            p.pill(x0 - 0.5, ky - 0.6, wide + 1.0, 1.2, FAINT if t.muted[i] else AMBER if i == t.track else TEXT, 5.0)
            text = f"{round(v * 100)}"
            p.label(x0 + (wide - p.label_width(text, bold=True)) / 2, ky - 0.5, text, BG, bold=True)

    def _draw_solos(self, p, pad, x, y, w, h):
        t, cw = self.t, w / TRACKS
        for i in range(TRACKS):
            alone = not t.muted[i] and all(m for k, m in enumerate(t.muted) if k != i)
            self._button(p, x + i * cw, y, cw, h, "SOLO", on=alone, fg=DIM, fill=WELL)

    # --- the buttons on these screens -------------------------------------------------

    def move(self, dx: int, dy: int) -> None:
        t, live = self.t, self.t.live
        self._own = None
        if t.screen == "KEYS":
            if dx:
                t.track = (t.track + dx) % TRACKS
            if dy:
                t.on_octave(-dy)
        elif t.screen == "DRUMS" and self.lanes:
            if not self.steps:              # ← and → are pads, ↑ and ↓ the roll
                if dx:
                    self.strike(4 if dx < 0 else 5, 0x7F, t.engine.now_ns())
                self.roll = max(0, min(len(ROLLS) - 1, self.roll - dy))
                return
            self.choose_lane((self.lane + dy) % len(self.lanes))
            self.step = (self.step + dx) % STEPS
        elif t.screen == "FX":
            if dx:
                live.chosen = LIVE_FX[(LIVE_FX.index(live.chosen) + dx) % len(LIVE_FX)]
            else:
                self.edit(0, dy)
        elif t.screen == "MIX":
            t.track = (t.track + dx) % TRACKS
            if dy:
                live.set_volume(t.track, live.volume[t.track] - dy * 0.05)

    def edit(self, dx: int, dy: int) -> None:
        """R1 and the D-pad."""
        t, live = self.t, self.t.live
        if t.screen == "FX":
            x, y = live.at[live.chosen]
            wide = len(FX_AXES[live.chosen][2] or ()) or 20
            live.set_fx(live.chosen, live.chosen in live.on, x + dx / wide, y - dy * 0.1)
        elif t.screen == "DRUMS" and self.steps and self.lanes:
            st = self.cell(self.lane, self.step)
            if st:
                self._own = None
                vel = 0x7F if st.vel is None else st.vel
                self.set_cell(self.lane, self.step, max(1, min(0x7F, vel - dy + dx * 16)))
        elif t.screen == "MIX":
            live.set_volume(t.track, live.volume[t.track] - dy * 0.01 + dx * 0.1)
        elif t.screen == "KEYS":
            self.change_inst(dx or -dy)

    def confirm(self) -> None:
        t, live = self.t, self.t.live
        now = t.engine.now_ns()
        if t.screen == "DRUMS" and not self.steps:
            self.strike(0, 0x7F, now)
        elif t.screen == "KEYS":
            t.play_note(t.last_note, t.last_vel, now)
        elif t.screen == "DRUMS" and self.lanes:
            self._own = None
            there = self.cell(self.lane, self.step)
            self.set_cell(self.lane, self.step, None if there else 0x7F)
        elif t.screen == "FX":
            live.set_fx(live.chosen, live.chosen not in live.on)
        elif t.screen == "MIX":
            t.on_x(None)

    def cancel(self) -> None:
        t, live = self.t, self.t.live
        if t.screen == "DRUMS" and not self.steps:
            self.strike(1, 0x7F, t.engine.now_ns())
        elif t.screen == "DRUMS" and self.lanes:
            self._own = None
            self.set_cell(self.lane, self.step, None)
        elif t.screen == "FX":
            live.all_off()
        elif t.screen == "MIX":
            live.set_volume(t.track, VOLUME)

    def north(self) -> None:
        t = self.t
        if t.screen == "DRUMS" and self.lanes:
            self.strike(self.lane if self.steps else 3, 0x7F, t.engine.now_ns())
        elif t.screen == "FX":
            t.on_hold(None)
        elif t.screen == "MIX":
            t.on_solo(None)
