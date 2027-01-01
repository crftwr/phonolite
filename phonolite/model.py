"""The song: what the user edits. Every edit is mirrored into the engine at once.

The layout is LSDj/M8's: a song is rows of chain numbers, one column per track;
a chain is 16 phrase numbers (each with a transpose); a phrase is 16 steps of
note, velocity, instrument and two effects.
"""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field
from pathlib import Path

from .engine import (CHAINS, EMPTY, FX, INST_PARAMS, INST_TYPES, INSTS, NOTE_NONE, NOTE_OFF, PHRASES,
                     SONG_ROWS, STEPS, TRACKS, pack_step)

UNDO_STEPS = 500
NAMES = ("C-", "C#", "D-", "D#", "E-", "F-", "F#", "G-", "G#", "A-", "A#", "B-")


def note_name(n: int) -> str:
    if n == NOTE_NONE:
        return "---"
    if n == NOTE_OFF:
        return "OFF"
    return f"{NAMES[n % 12]}{n // 12 - 1}"


def hex2(v: int | None) -> str:
    return "--" if v is None else f"{v:02X}"


@dataclass
class Step:
    note: int = NOTE_NONE
    vel: int | None = None
    inst: int | None = None
    fx: list = field(default_factory=lambda: [None, None])   # each None or [letter, value]

    def packed(self) -> int:
        fx = tuple((f[0], f[1]) if f else (0, 0) for f in self.fx)
        return pack_step(self.note, self.vel or 0, EMPTY if self.inst is None else self.inst, fx)

    def empty(self) -> bool:
        return self.note == NOTE_NONE and self.vel is None and self.inst is None and not any(self.fx)


@dataclass
class Instrument:
    name: str = "------"
    type: int = 0
    params: list = field(default_factory=lambda: [0.5, 0.002, 0.3, 0.4, 0.1, 1.0, 0.0, 0.5, 0.0, 0.0])

    def __post_init__(self):
        # DETUNE, REVERB and VIBRATO came later: a song from before has none, so 0
        self.params = [*self.params, *[0.0] * (len(INST_PARAMS) - len(self.params))]


#: The parameters an instrument screen shows for each type, with their range
#: and what p1 / p2 mean for it: (index, label, lo, hi, step).
def inst_fields(type_: int) -> list[tuple[int, str, float, float, float]]:
    p1, p2 = {
        0: (("WIDTH", 0.02, 0.98, 0.02), ("--", 0, 0, 0)),
        1: (("--", 0, 0, 0), ("FENV", 0.0, 1.0, 0.02)),
        2: (("RATIO", 0.5, 8.0, 0.5), ("INDEX", 0.0, 10.0, 0.25)),
        3: (("SWEEP", 0.0, 12.0, 0.25), ("STIME", 0.005, 0.2, 0.005)),
        4: (("NOISE", 0.0, 1.0, 0.05), ("--", 0, 0, 0)),
        5: (("--", 0, 0, 0), ("--", 0, 0, 0)),
        6: (("WIDTH", 0.0, 1.0, 0.02), ("FENV", 0.0, 1.0, 0.02)),
        7: (("BREATH", 0.0, 1.0, 0.02), ("MOVE", 0.0, 1.0, 0.02)),
    }[type_]
    out = [(0, "VOLUME", 0.0, 1.0, 0.02), (1, "ATTACK", 0.0005, 1.0, 0.005),
           (2, "DECAY", 0.005, 2.0, 0.01), (3, "SUSTAIN", 0.0, 1.0, 0.02),
           (4, "RELEASE", 0.005, 2.0, 0.01), (5, "VOWEL" if type_ == 7 else "CUTOFF", 0.0, 1.0, 0.01),
           (6, "RESO", 0.0, 0.95, 0.02)]
    if p1[0] != "--":
        out.append((7, p1[0], p1[1], p1[2], p1[3]))
    if p2[0] != "--":
        out.append((8, p2[0], p2[1], p2[2], p2[3]))
    out.append((9, "PAN", -1.0, 1.0, 0.05))
    tone = type_ not in (3, 4, 5)   # drums have one oscillator
    if tone:
        out.append((10, "DETUNE", 0.0, 1.0, 0.02))
    out.append((11, "REVERB", 0.0, 1.0, 0.02))
    if tone:
        out.append((12, "VIBRATO", 0.0, 1.0, 0.02))
    return out


#: What reading a file that is no song, or only part of one, can raise.
UNREADABLE = (OSError, ValueError, TypeError, KeyError, IndexError, AttributeError)


def write_whole(path: Path, data: bytes) -> None:
    """Put a file in place whole or not at all: Android may end the process at
    any moment, and the power may go. Without the fsync the new name can reach
    the disk before what is in the file, which then is empty."""
    part = path.with_name(path.name + ".part")
    with open(part, "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    part.replace(path)


class Song:
    def __init__(self, engine=None):
        self.engine = engine
        self.bpm = 128.0
        self.song: list[list[int | None]] = [[None] * TRACKS for _ in range(SONG_ROWS)]
        self.chains: list[list[list]] = [[[None, 0] for _ in range(STEPS)] for _ in range(CHAINS)]
        self.phrases: list[list[Step]] = [[Step() for _ in range(STEPS)] for _ in range(PHRASES)]
        self.insts: list[Instrument] = [Instrument() for _ in range(INSTS)]
        self.track_names = [f"T{i + 1}" for i in range(TRACKS)]
        self.forget()

    # --- undo: each edit keeps the call that puts the old value back ------------

    def forget(self) -> None:
        """Nothing to undo from here on."""
        self._undo: list[list[tuple]] = []      # steps, each the (setter, args) of its edits
        self._redo: list[list[tuple]] = []
        self._open = False                      # the last undo step still takes edits
        self._replay: list[tuple] | None = None # where edits go while undoing

    def mark(self) -> None:
        """The next edit starts a new undo step."""
        self._open = False

    def _keep(self, setter, *args) -> None:
        if self._replay is not None:
            self._replay.append((setter, args))
            return
        if not self._open:
            self._undo.append([])
            del self._undo[:-UNDO_STEPS]
            self._open = True
        self._undo[-1].append((setter, args))
        self._redo.clear()

    def undo(self) -> tuple | None:
        """Take the last step back: the (setter, args) it called last, None when
        there is nothing to undo."""
        return self._step_back(self._undo, self._redo)

    def redo(self) -> tuple | None:
        return self._step_back(self._redo, self._undo)

    def _step_back(self, source, other) -> tuple | None:
        self._open = False
        if not source:
            return None
        edits, self._replay = source.pop(), []
        for setter, args in reversed(edits):
            setter(*args)
        other.append(self._replay)
        self._replay = None
        return edits[0]

    # --- edits (each also reaches the engine) ---------------------------------

    def set_song(self, row: int, track: int, chain: int | None) -> None:
        if self.song[row][track] != chain:
            self._keep(self.set_song, row, track, self.song[row][track])
        self.song[row][track] = chain
        if self.engine:
            self.engine.set_song(row, track, chain)

    def set_chain(self, chain: int, step: int, phrase: int | None, transpose: int | None = None) -> None:
        c = self.chains[chain][step]
        if c[0] != phrase or transpose not in (None, c[1]):
            self._keep(self.set_chain, chain, step, c[0], c[1])
        c[0] = phrase
        if transpose is not None:
            c[1] = transpose
        if self.engine:
            self.engine.set_chain(chain, step, c[0], c[1])

    def set_step(self, phrase: int, step: int, s: Step) -> None:
        if self.phrases[phrase][step] != s:
            self._keep(self.set_step, phrase, step, self.phrases[phrase][step])
        self.phrases[phrase][step] = s
        if self.engine:
            self.engine.set_step(phrase, step, s.packed())

    def set_inst(self, i: int, inst: Instrument) -> None:
        if self.insts[i] != inst:
            self._keep(self.set_inst, i, self.insts[i])
        self.insts[i] = inst
        if self.engine:
            self.engine.set_inst(i, inst.type, inst.params)

    def set_track_name(self, track: int, name: str) -> None:
        """Only shown: the engine does not know it."""
        if self.track_names[track] != name:
            self._keep(self.set_track_name, track, self.track_names[track])
        self.track_names[track] = name

    def set_tempo(self, bpm: float) -> None:
        bpm = max(20.0, min(400.0, bpm))
        if bpm != self.bpm:
            self._keep(self.set_tempo, self.bpm)
        self.bpm = bpm
        if self.engine:
            self.engine.tempo(self.bpm)

    def push_all(self) -> None:
        """Send the whole song to the engine (after load, or a new engine)."""
        if not self.engine:
            return
        e = self.engine
        for r in range(SONG_ROWS):
            for t in range(TRACKS):
                e.set_song(r, t, self.song[r][t])
        for c in range(CHAINS):
            for s in range(STEPS):
                e.set_chain(c, s, *self.chains[c][s])
        for p in range(PHRASES):
            for s in range(STEPS):
                e.set_step(p, s, self.phrases[p][s].packed())
        for i, inst in enumerate(self.insts):
            e.set_inst(i, inst.type, inst.params)
        e.tempo(self.bpm)

    # --- queries --------------------------------------------------------------

    def free_chain(self) -> int | None:
        used = {c for row in self.song for c in row if c is not None}
        for c in range(CHAINS):
            if c not in used and all(p is None for p, _ in self.chains[c]):
                return c
        return None

    def free_phrase(self) -> int | None:
        used = {p for ch in self.chains for p, _ in ch if p is not None}
        for p in range(PHRASES):
            if p not in used and all(s.empty() for s in self.phrases[p]):
                return p
        return None

    def free_inst(self) -> int | None:
        """An instrument nobody made or uses (the last one is the calibration click)."""
        used = {s.inst for p in self.phrases for s in p if s.inst is not None}
        for i in range(INSTS - 1):
            if i not in used and self.insts[i] == Instrument():
                return i
        return None

    # --- files ----------------------------------------------------------------

    def to_json(self) -> dict:
        def trim(rows, empty):
            last = max((i for i, r in enumerate(rows) if r != empty), default=-1)
            return rows[:last + 1]
        return {
            "format": "phonolite/1", "bpm": self.bpm, "tracks": self.track_names,
            "song": trim(self.song, [None] * TRACKS),
            "chains": {str(i): c for i, c in enumerate(self.chains) if any(p is not None for p, _ in c)},
            "phrases": {str(i): [asdict(s) for s in p] for i, p in enumerate(self.phrases)
                        if not all(s.empty() for s in p)},
            "insts": [asdict(i) for i in self.insts],
        }

    def text(self) -> str:
        return json.dumps(self.to_json(), indent=1)

    def save(self, path: Path) -> None:
        write_whole(Path(path), self.text().encode())

    @classmethod
    def load(cls, path: Path, engine=None) -> "Song":
        d = json.loads(Path(path).read_text())
        if not isinstance(d, dict) or not str(d.get("format", "")).startswith("phonolite/"):
            raise ValueError(f"not a Phonolite song: {path}")
        return cls.from_json(d, engine)

    @classmethod
    def from_json(cls, d: dict, engine=None) -> "Song":
        s = cls(engine)
        s.bpm = d.get("bpm", 128.0)
        s.track_names = d.get("tracks", s.track_names)
        for r, row in enumerate(d.get("song", [])):
            s.song[r] = list(row)
        for k, c in d.get("chains", {}).items():
            s.chains[int(k)] = [list(x) for x in c]
        for k, p in d.get("phrases", {}).items():
            s.phrases[int(k)] = [Step(**x) for x in p]
        for i, x in enumerate(d.get("insts", [])):
            s.insts[i] = Instrument(**x)
        s.push_all()
        return s


# --- a demo song, so there is something to hear at once ------------------------

def _n(name: str) -> int:
    """'C-4' -> 60."""
    return NAMES.index(name[:2]) + (int(name[2:]) + 1) * 12


def demo_song(engine=None) -> Song:
    s = Song(engine)
    s.bpm = 124.0
    s.track_names = ["KICK", "SNARE", "HAT", "BASS", "LEAD", "BELL", "T7", "T8"]
    insts = [
        Instrument("KICK", 3, [1.0, 0.0005, 0.35, 0.0, 0.05, 1.0, 0.0, 6.0, 0.03, 0.0]),
        Instrument("SNARE", 4, [0.55, 0.0005, 0.16, 0.0, 0.05, 0.75, 0.1, 0.7, 0.0, 0.0, 0.0, 0.18]),
        Instrument("HAT", 5, [0.28, 0.0005, 0.05, 0.0, 0.03, 1.0, 0.0, 0.0, 0.0, 0.15, 0.0, 0.08]),
        Instrument("ACID", 1, [0.5, 0.001, 0.25, 0.0, 0.06, 0.22, 0.7, 0.0, 0.6, 0.0]),
        Instrument("SQLEAD", 0, [0.28, 0.004, 0.4, 0.5, 0.15, 0.6, 0.2, 0.25, 0.0, -0.25, 0.3, 0.3]),
        Instrument("FMBELL", 2, [0.26, 0.002, 1.8, 0.0, 1.0, 1.0, 0.0, 3.5, 0.9, 0.3, 0.12, 0.5]),
        Instrument("OHAT", 5, [0.25, 0.0005, 0.25, 0.0, 0.1, 1.0, 0.0, 0.0, 0.0, -0.15, 0.0, 0.12]),
    ]
    for i, inst in enumerate(insts):
        s.insts[i] = inst

    def phrase(p: int, cells: dict[int, tuple]) -> None:
        for st, cell in cells.items():
            note, vel, inst, *fx = cell
            fxs = [list(f) if f else None for f in (fx + [None, None])[:2]]
            s.phrases[p][st] = Step(_n(note) if isinstance(note, str) else note, vel, inst, fxs)

    phrase(0x00, {0: ("C-2", None, 0), 4: ("C-2", None, 0), 8: ("C-2", None, 0), 12: ("C-2", None, 0)})
    phrase(0x01, {0: ("C-2", None, 0), 4: ("C-2", None, 0), 8: ("C-2", None, 0), 11: ("C-2", 0x50, 0),
                  12: ("C-2", None, 0), 14: ("C-2", 0x60, 0, ("R", 3))})
    phrase(0x02, {4: ("D-3", None, 1), 12: ("D-3", None, 1)})
    phrase(0x03, {4: ("D-3", None, 1), 10: ("D-3", 0x40, 1, ("D", 3)), 12: ("D-3", None, 1),
                  15: ("D-3", 0x50, 1, ("R", 2))})
    phrase(0x04, {i: ("F#6", 0x70 if i % 4 == 2 else 0x40, 2 if i != 14 else 6) for i in range(0, 16, 2)})
    phrase(0x05, {0: ("C-2", 0x7F, 3), 2: ("C-3", 0x50, 3), 3: ("C-2", 0x60, 3, ("C", 0x60)),
                  6: ("D#2", 0x7F, 3), 8: ("C-2", 0x7F, 3, ("C", 0x30)), 10: ("C-3", 0x50, 3, ("S", 2)),
                  11: (NOTE_OFF, None, None), 12: ("G-2", 0x7F, 3, ("C", 0x90)), 14: ("A#2", 0x60, 3)})
    phrase(0x06, {0: ("C-2", 0x7F, 3), 2: ("C-3", 0x50, 3), 4: ("G-1", 0x7F, 3), 6: ("D#2", 0x7F, 3),
                  8: ("C-2", 0x7F, 3, ("C", 0x40)), 10: ("C-3", 0x50, 3, ("S", 2)),
                  12: ("F-2", 0x7F, 3, ("C", 0xA0)), 14: ("G-2", 0x60, 3, ("K", 3))})
    phrase(0x07, {0: ("C-5", 0x70, 4, ("A", 0x37)), 4: (NOTE_OFF, None, None), 6: ("D#5", 0x60, 4),
                  8: ("G-5", 0x70, 4, ("S", 3)), 12: ("F-5", 0x60, 4), 14: (NOTE_OFF, None, None)})
    phrase(0x08, {0: ("C-6", 0x60, 5), 3: ("G-5", 0x40, 5), 6: ("D#6", 0x50, 5), 10: ("A#5", 0x40, 5)})

    chains = {
        0x00: [(0x00, 0), (0x00, 0), (0x00, 0), (0x01, 0)],
        0x01: [(0x02, 0), (0x02, 0), (0x02, 0), (0x03, 0)],
        0x02: [(0x04, 0)] * 4,
        0x03: [(0x05, 0), (0x06, 0), (0x05, 0), (0x06, 5)],
        0x04: [(0x07, 0), (0x07, 0), (0x07, 5), (0x07, 3)],
        0x05: [(0x08, 0), (0x08, 0), (0x08, 5), (0x08, 3)],
    }
    for c, steps in chains.items():
        for i, (p, tr) in enumerate(steps):
            s.chains[c][i] = [p, tr]
    rows = [
        [0x00, None, 0x02, 0x03, None, None, None, None],
        [0x00, 0x01, 0x02, 0x03, None, 0x05, None, None],
        [0x00, 0x01, 0x02, 0x03, 0x04, 0x05, None, None],
        [0x00, 0x01, 0x02, 0x03, 0x04, 0x05, None, None],
    ]
    for r, row in enumerate(rows):
        s.song[r] = list(row)
    s.push_all()
    return s


def new_song(engine=None) -> Song:
    """Nothing written yet, with the demo's instruments to start from."""
    s = Song(engine)
    s.insts = demo_song().insts
    s.push_all()
    return s


__all__ = ["Song", "new_song", "Step", "Instrument", "demo_song", "note_name", "hex2", "inst_fields",
           "FX", "INST_TYPES", "INST_PARAMS", "NOTE_OFF", "NOTE_NONE"]
