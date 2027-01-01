"""Builds the sample songs in this folder (songs/*.json).

    python songs/make_songs.py

Each song row is one chain per track, and every chain is four phrases long
(4 bars), so all tracks turn the row together. A track that should be silent
in a section plays a rest chain rather than an empty cell: an empty cell would
send it back to the start of its block (LSDj's rule) instead of keeping quiet.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from phonolite.engine import INST_PARAMS  # noqa: E402
from phonolite.model import NAMES, NOTE_NONE, NOTE_OFF, Instrument, Song, Step  # noqa: E402

HERE = Path(__file__).resolve().parent
# The vowels of a tune, for sing(): dark ones for a verse, open ones for a chorus.
DARK, OPEN = (0x50, 0x80, 0xA0, 0x68, 0x88), (0x90, 0x60, 0x88, 0xB8, 0x78)
VEL = {"X": 0x7F, "x": 0x60, "o": 0x40, "g": 0x22}   # accent, normal, soft, ghost
# How much of an instrument goes to the reverb if it does not say: by type,
# pulse, saw, FM, kick, snare, hat, super, vox. Basses say 0.02 or so, bells 0.4 and more.
ROOM = (0.2, 0.2, 0.25, 0.02, 0.18, 0.08, 0.3, 0.35)


def n(name: str) -> int:
    """'C-4' -> 60, 'A#2' -> 46."""
    return NAMES.index(name[:2]) + (int(name[2:]) + 1) * 12


class Builder:
    def __init__(self, title: str, bpm: float, tracks: list[str]):
        self.title = title
        self.s = Song()
        self.s.bpm = bpm
        self.s.track_names = tracks + [f"T{i + 1}" for i in range(len(tracks), 8)]
        self._phrases: dict[tuple, int] = {}
        self._chains: dict[tuple, int] = {}
        self.rest = self.phrase({0: (NOTE_OFF, None, None)})
        self.rest_chain = self.chain([self.rest] * 4)

    def inst(self, i: int, name: str, type_: int, **p) -> int:
        """The values are ones the INST screen's steps lead to (model.inst_fields):
        REVERB 0.34 or 0.36, not 0.35. tests/test_ui.py checks it."""
        d = dict(volume=0.5, attack=0.002, decay=0.3, sustain=0.0, release=0.1,
                 cutoff=1.0, reso=0.0, p1=0.5, p2=0.0, pan=0.0, detune=0.0, reverb=ROOM[type_], vibrato=0.0)
        assert not p.keys() - d.keys(), f"{name}: {p.keys() - d.keys()}"
        d.update(p)
        self.s.insts[i] = Instrument(name, type_, [d[k] for k in INST_PARAMS])
        return i

    # --- phrases ----------------------------------------------------------------

    def phrase(self, cells: dict[int, tuple]) -> int:
        """cells: step -> (note, vel, inst, fx1?, fx2?); note a name, an int or OFF."""
        steps = [Step() for _ in range(16)]
        for st, cell in cells.items():
            note, vel, inst, *fx = cell
            note = n(note) if isinstance(note, str) else note
            fxs = [list(f) if f else None for f in (list(fx) + [None, None])[:2]]
            steps[st] = Step(note, vel, inst, fxs)
        key = tuple((s.note, s.vel, s.inst, tuple(tuple(f) if f else None for f in s.fx)) for s in steps)
        if key in self._phrases:
            return self._phrases[key]
        pid = len(self._phrases)
        self._phrases[key] = pid
        self.s.phrases[pid] = steps
        return pid

    def drums(self, pattern: str, note: str, inst: int, fx: dict | None = None) -> int:
        """'X...x...o.g.' : one character per step, see VEL; fx: step -> (cmd, val)."""
        cells = {}
        for i, ch in enumerate(pattern.replace(" ", "")[:16]):
            if ch in VEL:
                f = (fx or {}).get(i)
                cells[i] = (note, VEL[ch], inst, f) if f else (note, VEL[ch], inst)
        return self.phrase(cells)

    def line(self, notes: list, inst: int, vel: int | None = None) -> int:
        """notes: [(step, note[, vel][, fx...])]; note OFF ends one."""
        cells = {}
        for item in notes:
            st, note, *rest = item
            v = rest[0] if rest and isinstance(rest[0], int) else vel
            fx = [r for r in rest if isinstance(r, tuple)]
            if note == NOTE_OFF:
                cells[st] = (NOTE_OFF, None, None)
            else:
                cells[st] = (note, v, inst, *fx)
        return self.phrase(cells)

    # --- chains and the song ----------------------------------------------------

    def chain(self, phrases: list) -> int:
        """Four phrases, each an id or (id, transpose)."""
        items = [(p, 0) if isinstance(p, int) else tuple(p) for p in phrases]
        assert len(items) == 4, "every chain is four phrases, so the tracks stay together"
        key = tuple(items)
        if key in self._chains:
            return self._chains[key]
        cid = len(self._chains)
        self._chains[key] = cid
        self.s.chains[cid] = [list(x) for x in items] + [[None, 0] for _ in range(12)]
        return cid

    def section(self, rows: int, **by_track) -> None:
        """Append `rows` song rows; by_track: track name -> chain id (or a list
        of chain ids, one per row, cycled). Tracks not named rest."""
        names = [t.lower() for t in self.s.track_names]
        for r in range(rows):
            row = [self.rest_chain] * 8
            for name, ch in by_track.items():
                t = names.index(name.lower())
                row[t] = ch[r % len(ch)] if isinstance(ch, list) else ch
            self.s.song[self._row] = row
            self._row += 1

    _row = 0

    def _drop_unused(self) -> None:
        """Number the chains the rows name and their phrases afresh, without the
        ones that were only a step on the way."""
        blank, rows = Song(), self.s.song[:self._row]
        chains = sorted({c for row in rows for c in row if c is not None})
        phrases = sorted({p for c in chains for p, _ in self.s.chains[c] if p is not None})
        chain_at, phrase_at = {c: i for i, c in enumerate(chains)}, {p: i for i, p in enumerate(phrases)}
        new_chains = [[[None if p is None else phrase_at[p], up] for p, up in self.s.chains[c]] for c in chains]
        new_phrases = [self.s.phrases[p] for p in phrases]
        for row in rows:
            row[:] = [None if c is None else chain_at[c] for c in row]
        self.s.chains = new_chains + blank.chains[len(chains):]
        self.s.phrases = new_phrases + blank.phrases[len(phrases):]
        self._chains, self._phrases = dict.fromkeys(chains), dict.fromkeys(phrases)

    def save(self, filename: str) -> Path:
        self._drop_unused()
        assert len(self._phrases) <= 255 and len(self._chains) <= 128
        path = HERE / filename
        self.s.save(path)
        step = 60.0 / (self.s.bpm * 4)
        secs = self._row * 64 * step
        print(f"{filename:<22} {self.title:<14} {self.s.bpm:5.0f} BPM  {self._row:2d} rows  "
              f"{int(secs // 60)}:{int(secs % 60):02d}  {len(self._phrases)} phrases  {len(self._chains)} chains")
        return path


# --- 1. Night Drive: synthwave, A minor ------------------------------------------

def night_drive() -> Path:
    b = Builder("Night Drive", 100, ["KICK", "SNARE", "HAT", "BASS", "ARP", "LEAD", "PAD", "HARM"])
    K = b.inst(0, "KICK", 3, volume=1.0, decay=0.4, p1=5.0, p2=0.035)
    S = b.inst(1, "SNARE", 4, volume=0.54, decay=0.22, cutoff=0.8, p1=0.75)
    H = b.inst(2, "HAT", 5, volume=0.22, decay=0.04, pan=0.2)
    B = b.inst(3, "SAWBASS", 1, volume=0.5, decay=0.25, sustain=0.5, release=0.08, cutoff=0.3, reso=0.4, p2=0.35, detune=0.12, reverb=0.02)
    A = b.inst(4, "ARP", 0, volume=0.32, decay=0.15, sustain=0.24, cutoff=0.6, reso=0.2, p1=0.3, pan=-0.35, detune=0.2, reverb=0.3)
    L = b.inst(5, "VOX", 7, volume=0.62, attack=0.009, decay=0.5, sustain=0.74, release=0.12, cutoff=0.5, reso=0.35, p1=0.12, p2=0.35, detune=0.3, vibrato=0.4, pan=0.05, reverb=0.34)
    P = b.inst(6, "SUPERPAD", 6, volume=0.34, attack=0.03, decay=0.8, sustain=0.74, release=0.25, cutoff=0.58, p1=0.9, pan=-0.1, detune=0.54, reverb=0.44)
    O = b.inst(7, "OHAT", 5, volume=0.22, decay=0.18, pan=-0.2)
    M = b.inst(8, "SUPERLD", 6, volume=0.4, attack=0.004, decay=0.35, sustain=0.44, release=0.15, cutoff=0.6, reso=0.1, p1=0.8, p2=0.3, pan=0.35, detune=0.5, reverb=0.4, vibrato=0.2)

    four = "X...X...X...X..."
    kick = steps(b, hits(f"{four}|{four}|{four}|X...X...X...X.x.", "C2", K))
    heart = b.chain([b.drums("X.....x.........", "C-2", K)] * 4)
    back = "....X.......X..."
    snare = ride(b, hits(back, "D3", S), rvb={0: 0x30, 60: 0xB0}, ech=0)
    fill = ride(b, hits(f"{back}|{back}|{back}|x.x.X.x.XxXxrrRR", "D3", S), rvb=(0x30, 0x30, 0x90), ech={58: 0xB0})
    build = ride(b, hits("............X...|............X...|....X.......X...|X...X...X.X.XXrR", "D3", S), rvb=(0xD0, 0x40), ech=(0x80, 0))
    hat = b.chain([b.drums("x.o.x.o.x.o.x.oo", "F#6", H)] * 4)
    wide = steps(b, hits("x.g.x.g.x.g.x.gg", "F#6", H) | {i: ("A#6", 0x60, O) for i in range(2, 64, 4)})

    # each part: the bass, the pad's chords and the arpeggio's notes
    parts = {"verse": ("A1 F1 C2 G1", "A3 C4 E4 | A3 C4 F4 | G3 C4 E4 | G3 B3 D4",
                       "A4 E5 A5 C6 | F4 C5 A5 C6 | G4 E5 G5 C6 | G4 D5 G5 B5"),
             "chorus": ("F1 G1 A1 D2", "A3 C4 F4 | B3 D4 G4 | C4 E4 A4 | A3 D4 F#4",
                        "F4 C5 A5 C6 | G4 D5 B5 D6 | A4 E5 A5 C6 | F#4 D5 A5 D6"),
             "turn": ("F1 G1 E1 A1", "A3 C4 F4 | B3 D4 G4 | B3 E4 G#4 | C4 E4 A4",
                      "F4 C5 A5 C6 | G4 D5 B5 D6 | E4 B4 G#5 B5 | A4 E5 A5 C6"),
             "bridge": ("D2 E2 F2 E2", "A3 D4 F4 | B3 E4 G4 | C4 F4 A4 | B3 E4 G#4",
                        "D4 A4 F5 A5 | E4 B4 G5 B5 | F4 C5 A5 C6 | E4 B4 G#5 B5")}

    def band(name: str, cut: tuple, bright: tuple, held: bool = False) -> dict:
        low, chords, high = parts[name]
        line = "0! . . . . . . . . . . . = . . ." if held else "0! . . 12 0 . 0 . 0! . 12~ 0 0! . 7 ."
        return {"bass": ride(b, riff(low, line, B), cut=cut),
                "arp": ride(b, picked(high, "0.1.2.3.21.2.1.2", A), cut=bright, ech=0x48),
                "pad": steps(b, stacked(chords, "x..............=" if held else "=.X.=.X.=.X.=.X.", P))}

    # The chorus hammers one note, then lets go of it; its fourth bar is D major,
    # which the key does not have. The verse talks: late, in short words.
    a1 = ("r:3 E4':1 A4:1 B4:1 C5:4 B4:1 A4:1 r:4 | r:3 C5':1 C5:1 B4:1 A4:3 G4:1 E4*:4 r:2 |"
          "r:3 E4':1 G4:1 A4:1 C5:2 D5:1 E5:5 r:2 | D5:1 B4:3 r:2 D5':1 D5':1 B4:2 G4*:4 r:2")
    a2 = ("r:3 E4':1 A4:1 B4:1 C5:4 D5:1 E5:1 r:4 | r:3 E5':1 F5:1 E5:1 C5:3 A4:1 G4*:4 r:2 |"
          "r:3 E4':1 G4:1 C5:1 E5:2 G5!:4 E5:2 r:2 | D5^:3 r:1 B4:1 D5:1 G5!:2 E5~:2 D5*:4 r:2")
    b1 = ("A4':1 A4':1 r:1 A4:2 C5:5 A4:1 G4:1 E4:4 | G4':1 G4':1 r:1 G4:2 B4:3 D5!:6 r:2 |"
          "E5!:3 D5:1 C5:2 A4':2 r:2 C5:1 D5:1 E5~:4 | F#5!:3 E5:1 D5:2 A4*:7 r:3")
    b2 = ("A4':1 A4':1 r:1 A4:2 C5:5 A4:1 G4:1 E4:4 | G4':1 G4':1 r:1 G4:2 B4:3 D5:3 E5:1 F5~:4 |"
          "E5!:6 r:2 G#4:1 B4:1 D5:1 F5:3 E5~:2 | E5:1 C5:2 A4*:9 r:4")
    low = "F4:7 E4:1 D4:2 A4*:6 | G4:5 r:1 E4':1 G4:1 B4*:8 | A4:3 C5:3 F5!:6 E5:1 C5:1 A4:2 | G#4:3 B4:1 E5*:10 r:2"
    minor = "A B C D E F G"
    said, sung_out = (0x50, 0x80, 0xA0, 0x68, 0x88), (0x90, 0x60, 0x88, 0xB8, 0x78)
    verse = [sing(b, x, L, words=said) for x in (a1, a2)]
    hook = [sing(b, x, L, throw=0xC0, words=sung_out) for x in (b1, b2)]
    harm = [second(b, b1, M, [("F A C", 1), ("G B D", 1), ("A C E", 1), ("D F# A", 1)]),
            second(b, b2, M, [("F A C", 1), ("G B D", 1), ("E G# B D", 1), ("A C E", 1)])]
    # where the tune waits, the second voice answers
    answer = [sing(b, "r:16 | r:12 A4,:2 C5,:2 | r:10 E5:2 G5:2 C6*:2 | r:16", M, 0x48, 0x40),
              sing(b, "r:16 | r:16 | r:10 G4:2 C5:2 E5:2 | r:10 G5:2 B5:2 D6*:2", M, 0x48, 0x40)]
    far = sing(b, "A4':1 A4':1 r:1 A4*:5 r:8 | r:16 | G4':1 G4':1 r:1 G4:2 E5*:6 r:5 | r:16", L, 0x40, 0x80, 0xE0, words=(0x40, 0x80, 0xA0))

    chorus = [band("chorus", (0x48, 0x60), (0x90, 0xB0)), band("turn", (0x60, 0x80), (0xB0, 0xD0))]
    road = [band("verse", (0x38, 0x48), (0x40, 0x60), True), band("verse", (0x48, 0x60), (0x60, 0x90), True)]
    drive = [band("verse", (0x38, 0x58), (0x58, 0x80)), band("verse", (0x58, 0x48), (0x80, 0x60))]
    bridge = [band("bridge", (0x40, 0x40), (0x30, 0x58), True), band("bridge", (0x30, 0x90), (0x58, 0xD0))]

    def both(x: list) -> dict:
        return {k: [part[k] for part in x] for k in x[0]}

    # the hook at once, and only then the empty road
    b.section(2, kick=kick, snare=[snare, fill], hat=wide, lead=hook, harm=harm, **both(chorus))
    b.section(2, kick=heart, lead=[b.rest_chain, far], **both(road))
    b.section(4, kick=kick, snare=[snare, snare, snare, fill], hat=[hat, hat, wide, wide], lead=verse, harm=[b.rest_chain] * 2 + answer, **both(drive))
    b.section(4, kick=kick, snare=[snare, fill], hat=wide, lead=hook, harm=[b.rest_chain] * 2 + harm, **both(chorus))
    b.section(2, kick=[b.rest_chain, heart], snare=[b.rest_chain, build], hat=[b.rest_chain, hat], lead=[b.rest_chain, sing(b, low, L)],
              harm=[sing(b, low, M, 0x60, 0x50), second(b, low, M, [(minor, 2)] * 3 + [("E G# B D", 1)])], **both(bridge))
    b.section(4, kick=kick, snare=[snare, fill], hat=wide, lead=hook, harm=harm, **both(chorus))
    b.section(2, hat=[hat, b.rest_chain], kick=[heart, b.rest_chain], lead=[far, b.rest_chain], **both(road[::-1]))
    return b.save("01_night_drive.json")


# --- 2. Pixel Quest: chiptune, C major -------------------------------------------

def pixel_quest() -> Path:
    b = Builder("Pixel Quest", 150, ["NOISE", "SNARE", "BASS", "LEAD", "HARM", "ARP", "KICK"])
    NZ = b.inst(0, "NOISE", 5, volume=0.24, decay=0.03)
    SN = b.inst(1, "NSNARE", 4, volume=0.44, decay=0.12, p1=0.95)
    BS = b.inst(2, "TRIBASS", 0, volume=0.34, decay=0.12, sustain=0.6, release=0.03, p1=0.5, cutoff=0.45, reverb=0.02)
    LD = b.inst(3, "PULSE12", 0, volume=0.24, decay=0.2, sustain=0.6, release=0.05, p1=0.12, pan=0.1, detune=0.12, reverb=0.12, vibrato=0.6)
    HM = b.inst(4, "PULSE25", 0, volume=0.14, decay=0.2, sustain=0.5, release=0.05, p1=0.25, pan=-0.3, reverb=0.14, vibrato=0.4)
    AR = b.inst(5, "ARP50", 0, volume=0.16, decay=0.08, sustain=0.4, release=0.02, p1=0.5, pan=0.35, reverb=0.12)
    KK = b.inst(6, "CHIPKICK", 3, volume=0.8, decay=0.18, p1=8.0, p2=0.015)

    noise = b.chain([b.drums("x.o.x.o.x.o.x.oo", "C-7", NZ)] * 4)
    noise_r = steps(b, hits("x.o.x.o.x.o.x.oo|x.o.x.o.x.o.x.oo|x.o.x.o.x.o.x.oo|xxxxxxxxXxXxrrRR", "C7", NZ))
    back = "....X.......X..."
    snare = ride(b, hits(f"{back}|{back}|{back}|....X..x....X.X.", "G4", SN), rvb=0x20, ech=0)
    fill = ride(b, hits(f"{back}|{back}|{back}|X..X..X.x.xxrrRR", "G4", SN), rvb=(0x20, 0x20, 0x80), ech={59: 0x80})
    kick = b.chain([b.drums("X.....X...X.....", "C-3", KK), b.drums("X.....X...X..x..", "C-3", KK)] * 2)

    # each part: the bass, and the chords for the arpeggio
    parts = {"theme": ("C2 A1 F2 G2", "C5 E5 G5 | C5 E5 A5 | C5 F5 A5 | B4 D5 G5"),
             "answer": ("C2 E2 F2 F2", "C5 E5 G5 | B4 E5 G#5 | C5 F5 A5 | C5 F5 Ab5"),
             "bridge": ("A1 F1 G1 E1", "A4 C5 E5 | A4 C5 F5 | B4 D5 G5 | B4 E5 G#5"),
             "climb": ("A1 F1 D2 G1", "C5 E5 A5 | C5 F5 A5 | D5 F5 A5 | D5 F5 B5")}

    def band(name: str, cut) -> dict:
        low, chords = parts[name]
        return {"bass": steps(b, riff(low, "0! . 12 . 0 . 12 0 0! . 12 . 7 . 12 .", BS)),
                "arp": ride(b, stacked(chords, "x.xxx.x.x.xxx.xx", AR, "A"), cut=cut)}

    # quick steps into notes that stay; E major and F minor are not in the key
    t1 = ("E5:1 G5:1 C6:2 r:1 C6':1 B5:1 C6:1 G5:4 E5:2 r:2 | A5:3 G5:1 E5:2 C5:1 D5:1 E5*:6 r:2 |"
          "F5:1 A5:1 C6:2 r:1 C6':1 D6:1 C6:1 A5:2 F5:2 A5:2 C6:2 | D6!:3 B5:3 G5^:4 r:2 G5':1 A5':1 B5':1 r:1")
    t2 = ("E5:1 G5:1 C6:2 r:1 C6':1 B5:1 C6:1 E6!:4 D6:1 C6:1 r:2 | B5:3 G#5:1 B5:2 E6:1 D6~:1 B5*:6 r:2 |"
          "C6':1 C6':1 r:1 A5:1 C6:2 F6!:5 E6:1 D6:1 C6:3 | Ab5:3 C6:3 F6:1 Eb6~:1 C6:2 Ab5:1 G5*:3 r:2")
    b1 = ("A5:6 r:1 E5':1 A5:1 B5:1 C6:1 D6:1 E6:4 | F6!:3 E6:1 C6:4 r:2 A5:1 C6:1 F5:4 |"
          "G5':1 G5':1 r:1 G5:1 B5:2 D6:2 G6!:5 F6:1 D6:2 | E6:3 D6:1 B5:2 G#5*:8 r:2")
    b2 = ("A5:6 r:1 E5':1 A5:1 B5:1 C6:1 D6:1 E6:4 | F6!:3 E6:1 C6:4 r:2 A5:1 C6:1 F6:4 |"
          "A6!:3 F6:1 D6:2 r:2 F6':1 E6':1 D6':1 C6':1 A5:4 | B5^:3 D6^:3 G6!*:6 r:4")
    theme, bridge = [sing(b, x, LD) for x in (t1, t2)], [sing(b, x, LD, dry=0x40) for x in (b1, b2)]
    c, e, am, f, g, dm, fm = (("C E G", 1), ("E G# B D", 1), ("A C E", 1), ("F A C", 1), ("G B D", 1), ("D F A", 1), ("F Ab C", 1))
    harm = [second(b, t1, HM, [c, am, f, g]), second(b, t2, HM, [c, e, f, fm])]
    harm_b = [second(b, b1, HM, [am, f, g, e]), second(b, b2, HM, [am, f, dm, g])]
    # what the second pulse plays while the tune is new: short calls into its gaps
    calls = [sing(b, "r:16 | r:10 A4:1 C5:1 E5:1 A5*:3 | r:16 | r:12 G4:1 B4:1 D5:1 G5*:1", HM, 0x58, 0x30),
             sing(b, "r:16 | r:10 G#4:1 B4:1 E5:1 G#5*:3 | r:16 | r:13 C5:1 F5:1 Ab5*:1", HM, 0x58, 0x30)]

    def both(one: str, two: str, cut: tuple) -> dict:
        x, y = band(one, cut), band(two, cut[::-1])
        return {k: [x[k], y[k]] for k in x}

    drums = dict(kick=kick, snare=[snare, fill])
    # in through the bridge, everybody playing
    b.section(2, noise=[noise, noise_r], lead=bridge, **drums, **both("bridge", "climb", (0x80, 0xFF)))
    b.section(4, noise=noise, lead=theme, harm=[b.rest_chain] * 2 + calls, **drums, **both("theme", "answer", (0x60, 0xA0)))
    b.section(4, noise=[noise, noise_r], lead=theme, harm=harm, **drums, **both("theme", "answer", (0xA0, 0xE0)))
    b.section(2, noise=noise, snare=[b.rest_chain, fill], lead=bridge, **both("bridge", "climb", (0x40, 0x60)))
    b.section(2, noise=[noise, noise_r], lead=bridge, harm=harm_b, **drums, **both("bridge", "climb", (0x60, 0xFF)))
    b.section(4, noise=[noise, noise_r], lead=theme, harm=harm, **drums, **both("theme", "answer", (0xC0, 0xFF)))
    b.section(2, lead=theme, harm=calls, arp=[band("theme", (0xC0, 0x60))["arp"], band("answer", (0x60, 0x30))["arp"]])
    return b.save("02_pixel_quest.json")


# --- 3. Warehouse: techno, acid line ------------------------------------------------

def warehouse() -> Path:
    b = Builder("Warehouse", 130, ["KICK", "CLAP", "HAT", "ACID", "STAB", "RIDE", "PERC", "CHOP"])
    K = b.inst(0, "KICK909", 3, volume=1.0, decay=0.45, p1=7.0, p2=0.025)
    C = b.inst(1, "CLAP", 4, volume=0.44, decay=0.18, cutoff=0.7, reso=0.2, p1=0.9)
    H = b.inst(2, "HAT", 5, volume=0.22, decay=0.035, pan=0.25)
    A = b.inst(3, "303", 1, volume=0.44, decay=0.18, sustain=0.0, release=0.05, cutoff=0.25, reso=0.85, p2=0.55, reverb=0.08)
    S = b.inst(4, "STAB", 6, volume=0.5, attack=0.002, decay=0.22, release=0.12, cutoff=0.5, reso=0.2, p1=0.8, p2=0.45, pan=-0.2, detune=0.5, reverb=0.44)
    R = b.inst(5, "RIDE", 5, volume=0.14, decay=0.3, pan=-0.3)
    P = b.inst(6, "CONGA", 3, volume=0.2, decay=0.12, p1=1.4, p2=0.015, pan=0.4, reverb=0.2)
    V = b.inst(7, "CHOP", 7, volume=0.75, attack=0.005, decay=0.25, sustain=0.5, release=0.05, cutoff=0.5, reso=0.5, p1=0.2, p2=0.4, pan=0.1, detune=0.3, reverb=0.3)

    four, back = "X...X...X...X...", "....X.......X..."
    kick, kick_end = ride(b, hits(four, "C2", K), rvb=5), ride(b, hits(f"{four}|{four}|{four}|X...X...X.......", "C2", K), rvb=5)
    boom = ride(b, hits("X...............|................|X...............|..........x.....", "C2", K), rvb=(0x50, 0xB0))
    clap = ride(b, hits(back, "D3", C), rvb=0x2C, ech=0)
    clap_throw = ride(b, hits(back, "D3", C), rvb=0x2C, ech={28: 0x90, 36: 0, 60: 0xC0})
    roll = ride(b, hits("....X.......X...|....X...X...X...|X...X...X...X...|X.X.X.X.XxXxrrRR", "D3", C), rvb=(0x2C, 0x40, 0xC0), ech=(0, 0, 0x80))
    hat = b.chain([b.drums("..x...x...x...x.", "F#6", H)] * 4)
    hat16 = b.chain([b.drums("o.x.o.x.o.x.o.xo", "F#6", H)] * 4)
    cym = b.chain([b.drums("x.o.x.o.x.o.x.o.", "D#6", R)] * 4)
    knock = hits("...x..x....x.x..|...x..x....x.x.o", "A3", P)
    perc, perc_far = ride(b, knock, rvb=0x40, ech=0x20), ride(b, knock, rvb=(0x40, 0xC0), ech=(0x20, 0xB0))

    # the acid line, and its answer an octave about
    one, two = "0! . 12 0 . 3!~ 0 . 0! . 7 10!~ . 0 12 .", "0! . 0 12 . 0 15!~ 12 . 0 10 . 7!~ . 3 0"
    def acid(cut, ech=0, line: str = one, roots: str = "A1 A1 A1 A1") -> int:
        return ride(b, riff(roots, line, A), cut=cut, ech=ech)
    turn = "A1 A1 C2 G1"
    minor = "A4 C5 E5 | A4 C5 E5 | C5 Eb5 G5 | G4 Bb4 D5"
    def stab(pattern: str, ech, rvb=0x70) -> int:
        return ride(b, stacked(minor, pattern, S), rvb=rvb, ech=ech)
    chords, dub = stab("..x..o....x.....", (0x30, 0x90)), stab("...x............", (0x90, 0xE0), (0x70, 0xE0))

    # a voice cut to pieces: two words, and the second falls into the echo
    chop = sing(b, "r:3 A4':1 r:2 A4:1 C5':1 r:8 | r:16 | r:3 A4':1 r:2 A4:1 C5':1 r:2 G4*:4 r:2 | r:16", V, 0x68, 0x20, 0xD0, words=(0x48, 0x98, 0x70))
    chop2 = sing(b, "r:3 A4':1 r:2 A4^:2 r:2 C5':1 r:1 A4:2 r:2 | r:6 A4':1 A4':1 r:8 | r:3 C5':1 r:2 C5^:2 r:2 Eb5!*:4 r:2 | r:16", V, 0x68, 0x20, 0xD0, words=(0x48, 0x98, 0x70, 0xB0))

    # the doors open on a full floor, and then it is stripped
    b.section(2, kick=[kick, kick_end], clap=[clap, clap_throw], hat=hat16, ride=cym, acid=[acid((0x38, 0x78)), acid((0x80, 0xB0, 0x70), (0, 0x70))], stab=chords)
    b.section(2, kick=kick, hat=hat, perc=[perc, perc_far], acid=[acid((0x18, 0x28)), acid((0x28, 0x38), (0, 0x50))])
    b.section(4, kick=[kick, kick, kick, kick_end], clap=[clap, clap_throw, clap, roll], hat=hat16, perc=perc, stab=[b.rest_chain, b.rest_chain, dub, dub],
              acid=[acid((0x20, 0x40)), acid((0x40, 0x68), line=two), acid((0x50, 0x80), roots=turn), acid((0x70, 0xA8), (0, 0xA0), two, turn)])
    b.section(4, kick=[kick, kick, kick, kick_end], clap=[clap, clap_throw], hat=hat16, ride=cym, stab=chords, perc=[b.rest_chain, perc_far], chop=[chop, chop2],
              acid=[acid((0x60, 0x98), roots=turn), acid((0x98, 0xC0, 0x80), (0, 0x60), two, turn)])
    # the floor drops out: the chords in the echo, the acid going under
    b.section(2, kick=boom, stab=dub, chop=[chop, b.rest_chain], perc=[b.rest_chain, perc_far], acid=[acid((0x90, 0x30), (0, 0xC0)), acid((0x18, 0x40), 0xA0, two)])
    b.section(2, clap=[clap, roll], hat=hat16, kick=[kick, b.rest_chain], acid=[acid((0x30, 0x68), (0xA0, 0)), acid((0x68, 0xD0), roots=turn)])
    b.section(4, kick=[kick, kick, kick, kick_end], clap=[clap, clap_throw], hat=hat16, ride=cym, perc=perc, stab=chords, chop=[chop2, chop],
              acid=[acid((0xB0, 0x80, 0xC0), roots=turn), acid((0xC0, 0x70), (0, 0x90), two, turn)])
    b.section(2, kick=[kick, kick_end], hat=hat, perc=perc_far, stab=[dub, b.rest_chain], acid=[acid((0x60, 0x30)), acid((0x30, 0x18), (0, 0x70))])
    return b.save("03_warehouse.json")


# --- 4. Amen Rush: drum & bass, 172 BPM -----------------------------------------------

def amen_rush() -> Path:
    b = Builder("Amen Rush", 172, ["KICK", "SNARE", "HAT", "REESE", "PLUCK", "PAD", "RIDE", "LEAD"])
    K = b.inst(0, "KICK", 3, volume=0.94, decay=0.25, p1=6.0, p2=0.02)
    S = b.inst(1, "SNARE", 4, volume=0.54, decay=0.15, cutoff=0.85, p1=0.65)
    H = b.inst(2, "HAT", 5, volume=0.2, decay=0.03, pan=0.3)
    R = b.inst(3, "REESE", 1, volume=0.45, attack=0.01, decay=0.6, sustain=0.8, release=0.1, cutoff=0.18, reso=0.35, p2=0.15, detune=0.7, reverb=0.04)
    B = b.inst(4, "PLUCK", 6, volume=0.62, attack=0.002, decay=0.16, release=0.1, cutoff=0.42, reso=0.2, p1=0.7, p2=0.5, pan=0.3, detune=0.44, reverb=0.4)
    P = b.inst(5, "SUPERPAD", 6, volume=0.36, attack=0.12, decay=1.5, sustain=0.8, release=0.5, cutoff=0.52, p1=0.9, pan=-0.2, detune=0.6, reverb=0.5)
    RD = b.inst(6, "RIDE", 5, volume=0.12, decay=0.35, pan=-0.35)
    L = b.inst(7, "VOX", 7, volume=0.62, attack=0.009, decay=0.5, sustain=0.74, release=0.12, cutoff=0.5, reso=0.35, p1=0.12, p2=0.35, detune=0.3, vibrato=0.4, reverb=0.44)

    kicks = hits("X.........X.....|X.........X..x..|X.x.......X.....|X.....X...X..x..", "C2", K)
    one = hits("....X..g.g..X...|....X..g.gX.X..g|....X..g.g..X..g|.g..X..g.g..X.xr", "D3", S)
    two = hits("....X..g.g..X..x|..g.X..g.gX...X.|....X..g.g..X..g|..X.X.gX.gX.rrRR", "D3", S)
    tops = hits("x.x.x.x.x.x.x.xo", "F#6", H)

    def kit(cut, other: bool = False) -> dict:
        """The break through one filter; the other one is the busier, and rings out."""
        open_, cut = cut or 0xFF, cut or 0xE0
        return {"kick": ride(b, kicks, cut=cut), "hat": ride(b, tops, cut=open_),
                "snare": ride(b, two if other else one, cut=cut, rvb={0: 0x2E, 58: 0xA0} if other else 0x2E, ech={28: 0x70, 32: 0, 60: 0xB0} if other else 0)}
    def breaks(*kits: dict) -> dict:
        return {k: [x[k] for x in kits] for k in kits[0]}
    dive, plain, busy = kit((0x40, 0x58, 0xF0)), kit(None), kit(None, True)
    cym = b.chain([b.drums("x.o.x.o.x.o.x.o.", "D#6", RD)] * 4)

    # D minor falls to B flat and pushes back up through A; the second half opens to F and C
    low = ("D1 Bb0 G1 A1", "D1 Bb0 F1 C1")
    chords = ("F4 A4 E5 | F4 A4 D5 | F4 Bb4 D5 | E4 G4 C#5", "F4 A4 D5 | F4 Bb4 D5 | F4 A4 C5 | E4 G4 C5")
    high = ("D5 F5 A5 E6 | D5 F5 Bb5 D6 | D5 G5 Bb5 D6 | C#5 E5 A5 C#6", "D5 F5 A5 D6 | D5 F5 Bb5 D6 | C5 F5 A5 C6 | C5 E5 G5 C6")
    def reese(half: int, cut, line: str = "0! . . . . . 0 . . . 3!~ . 0~ . = .") -> int:
        return ride(b, riff(low[half], line, R), cut=cut)
    still = "0! . . . . . . . . . . . . . . ."
    wobble = {i: (0x30, 0x70, 0x48, 0x98)[i // 4 % 4] for i in range(0, 64, 4)}
    pads = [ride(b, stacked(x, "x..............=", P), rvb=(0x60, 0xB0)) for x in chords]
    def bells(half: int, ech, rvb=0x90) -> int:
        return ride(b, picked(high[half], "0.1.23.1.2.31.2.", B), ech=ech, rvb=rvb)

    # chopped words, then one long one: the voice goes at the drums' speed and at half of it
    l1 = ("r:2 D5':1 D5':1 r:1 D5:2 F5:5 E5:1 D5:1 r:2 | C5:3 D5:9 r:4 |"
          "r:2 Bb4':1 Bb4':1 r:1 Bb4:2 D5:3 G5!:6 | E5:2 F5:1 E5:3 C#5*:8 r:2")
    l2 = ("r:2 A4':1 D5':1 r:1 F5:2 A5!:5 G5:1 F5:1 r:2 | D5:3 F5:3 Bb5!:4 A5:1 F5:1 D5*:4 |"
          "C5':1 C5':1 r:1 C5:2 F5:3 A5:3 C6!:5 | Bb5:1 G5:3 E5:2 C5^:4 E5*:4 r:2")
    tune_ = [sing(b, x, L, dry=0x38, throw=0xC0, words=(0x58, 0x90, 0x78, 0xB0, 0x68)) for x in (l1, l2)]
    far = sing(b, "r:2 D5':1 D5':1 r:1 D5*:4 r:7 | r:16 | r:2 Bb4':1 Bb4':1 r:1 D5*:4 r:7 | r:8 C#5*:6 r:2", L, 0x40, 0x80, 0xE0, words=(0x40, 0x80))

    # the break alone, coming up from under water, then the drop
    b.section(2, ride=[b.rest_chain, cym], pluck=[b.rest_chain, bells(1, (0, 0x90))], **breaks(dive, busy))
    b.section(4, ride=cym, pluck=[bells(0, 0x50), bells(1, (0x50, 0xA0))], reese=[reese(0, (0x30, 0x50)), reese(1, (0x50, 0x78))],
              lead=[b.rest_chain] * 2 + tune_, **breaks(plain, busy))
    b.section(2, pad=pads, pluck=[bells(0, 0x90, (0x90, 0xF0)), bells(1, 0x60)], lead=[far, b.rest_chain])
    b.section(4, pad=pads, reese=[reese(0, wobble), reese(1, wobble)], lead=tune_, **breaks(plain, busy))
    b.section(2, pad=pads, pluck=[bells(0, 0x70), bells(1, 0xA0, (0x90, 0xE0))], reese=[reese(0, (0x20, 0x50), still), reese(1, (0x50, 0xA0), still)],
              snare=[b.rest_chain, ride(b, hits("............X...|............X...|....X.......X...|X.X.X.X.XxXxrrRR", "D3", S), cut=0xE0, rvb=(0xE0, 0x50), ech=(0x80, 0))])
    b.section(4, ride=cym, pad=pads, pluck=[bells(0, 0x40), bells(1, (0x40, 0x90))], lead=tune_,
              reese=[reese(0, (0x50, 0x80)), reese(1, wobble)], **breaks(plain, busy))
    b.section(2, pad=pads, lead=[far, b.rest_chain], reese=[reese(0, (0x60, 0x28), still), reese(1, (0x28, 0x18), still)],
              **breaks(kit((0xE0, 0x48)), {k: b.rest_chain for k in plain}))
    return b.save("04_amen_rush.json")


# --- 5. Tidepool: downtempo, E minor -----------------------------------------------------

def tidepool() -> Path:
    b = Builder("Tidepool", 84, ["KICK", "RIM", "SHAKER", "BASS", "KEYS", "PLUCK", "PAD", "LEAD"])
    K = b.inst(0, "SOFTKICK", 3, volume=0.8, decay=0.5, p1=3.0, p2=0.04)
    RM = b.inst(1, "RIM", 4, volume=0.3, decay=0.06, cutoff=0.9, p1=0.4)
    SH = b.inst(2, "SHAKER", 5, volume=0.12, attack=0.01, decay=0.06, pan=0.3)
    BS = b.inst(3, "SUB", 2, volume=0.5, decay=0.6, sustain=0.6, release=0.2, p1=1.0, p2=0.3, reverb=0.02)
    KY = b.inst(4, "WARMKEYS", 2, volume=0.24, decay=1.1, release=0.3, cutoff=0.62, p1=1.0, p2=0.7, pan=-0.2, detune=0.14, reverb=0.32)
    BL = b.inst(5, "PLUCK", 6, volume=0.8, attack=0.004, decay=0.3, release=0.2, cutoff=0.45, reso=0.25, p1=0.6, p2=0.35, pan=0.35, detune=0.4, reverb=0.5)
    PD = b.inst(6, "SUPERPAD", 6, volume=0.42, attack=0.5, decay=2.0, sustain=0.84, release=0.9, cutoff=0.46, p1=0.9, detune=0.6, reverb=0.54)
    LD = b.inst(7, "SOFTVOX", 7, volume=0.62, attack=0.03, decay=0.6, sustain=0.74, release=0.25, cutoff=0.4, reso=0.2, p1=0.3, p2=0.3, pan=-0.05, detune=0.24, reverb=0.44, vibrato=0.5)

    # a lazy swing: the off-beats are pushed late by two ticks (DLY)
    late = ("D", 2)
    kick = b.chain([b.phrase({0: ("C-2", 0x7F, K), 7: ("C-2", 0x50, K, late), 10: ("C-2", 0x60, K)}),
                    b.phrase({0: ("C-2", 0x7F, K), 6: ("C-2", 0x40, K, late), 10: ("C-2", 0x60, K), 15: ("C-2", 0x38, K, late)})] * 2)
    taps = {bar * 16 + i: ("A-4", v, RM, *fx) for bar in range(4) for i, v, fx in ((4, 0x60, ()), (12, 0x60, ()), (15, 0x30, (("D", 3),)))}
    rim = ride(b, {i: (n(c[0]), *c[1:]) for i, c in taps.items()}, rvb=0x40, ech={28: 0x90, 32: 0, 60: 0xB0})
    shaker = b.chain([b.phrase({i: ("C-7", 0x60 if i % 4 == 0 else 0x38, SH, late if i % 4 == 2 else None)
                                for i in range(0, 16, 2)})] * 4)

    # each part: the bass, the keys (without the root), the pluck's notes
    parts = {"pool": ("E1 C2 A1 B1", "G4 B4 D5 | G4 B4 E5 | G4 C5 E5 | F#4 A4 D#5",
                      "E5 B5 D6 G6 | E5 B5 D6 G6 | E5 A5 C6 G6 | D#5 A5 B5 F#6"),
             "tide": ("C2 D2 B1 E2", "G4 B4 E5 | F#4 A4 E5 | F#4 A4 D5 | G4 B4 D5",
                      "E5 G5 B5 D6 | F#5 A5 D6 E6 | F#5 A5 B5 D6 | E5 G5 B5 F#6")}
    line = [(0, 0, 0x7F), (6, 0, 0x50, late), (8, None), (10, 7, 0x60, ("S", 4)), (13, 12, 0x48), (14, None)]

    def band(name: str, ech, rvb=0x80) -> dict:
        low, keys, high = parts[name]
        comp = {i: (*c, late) if i % 16 in (7, 15) and c[1] else c for i, c in stacked(keys, "x......o..o=...g", KY).items()}
        return {"bass": bars(b, low.split(), line, BS), "keys": steps(b, comp),
                "pluck": ride(b, picked(high, "..0..2...3....1.", BL), ech=ech, rvb=rvb),
                "pad": ride(b, stacked(keys, "x..............=", PD), rvb=(0x60, 0xC0))}

    # behind the beat, in short breaths; the B seventh gets its flat ninth, a C
    f1 = ("r:3 B4:1 D5:1 E5:3 G5~:5 E5:1 D5:2 | B4*:7 r:3 G4':1 A4':1 B4:1 D5:3 |"
          "C5:1 E5:4 r:2 G5:1 F#5~:1 E5:1 C5:2 A4:4 | B4:3 D#5:3 A5!~:4 F#5:1 D#5:1 B4*:4")
    f2 = ("r:3 B4:1 D5:1 E5:3 B5!~:5 A5:1 G5:2 | E5:3 D5:1 E5*:8 r:4 |"
          "r:1 C5':1 E5':1 G5:3 A5:1 G5:1 E5:2 C5':1 D5':1 E5:4 | D#5:5 r:1 F#5:1 A5:1 C6!~:4 B5*:2 r:2")
    f3 = ("G5!:4 E5:1 D5:1 B4:2 r:2 E5:1 G5:1 B5:4 | A5:3 F#5:1 D5:4 r:2 F#5':1 A5':1 D6~:4 |"
          "B5:2 A5:1 F#5:5 r:2 D5:1 F#5:1 A5:4 | G5:6 F#5:1 E5:1 B4*:6 r:2")
    hum, open_ = (0x30, 0x58, 0x78, 0x48), (0x80, 0x58, 0x98, 0x68)
    voice = [sing(b, x, LD, 0x50, 0x30, 0xB0, words=hum) for x in (f1, f2)]
    high_tide = sing(b, f3, LD, 0x54, 0x38, 0xC0, words=open_)
    pool, pool2, tide = band("pool", 0x48), band("pool", (0x48, 0xA0), (0x80, 0xD0)), band("tide", 0x60)
    beat = dict(kick=kick, rim=rim, shaker=shaker)

    def of(part: dict, *names: str) -> dict:
        return {k: part[k] for k in names}

    # the voice sings first, over the keys; the band comes in together
    b.section(1, lead=voice[0], **of(pool, "keys", "pad"))
    b.section(1, lead=voice[0], **beat, **of(pool, "bass", "keys", "pluck"))
    b.section(1, lead=voice[1], **beat, **of(pool, "bass", "keys", "pluck"))
    b.section(2, lead=high_tide, **beat, **tide)
    b.section(2, pluck=[pool2["pluck"], tide["pluck"]], pad=[pool["pad"], tide["pad"]], kick=[b.rest_chain, kick])
    b.section(2, **beat, **of(pool, "bass", "keys", "pad"), pluck=[b.rest_chain, pool2["pluck"]])
    b.section(1, lead=voice[0], **beat, **of(pool, "bass", "keys", "pad"))
    b.section(1, lead=voice[1], **beat, **pool)
    b.section(1, bass=tide["bass"], pad=tide["pad"], lead=high_tide)
    b.section(1, pluck=pool2["pluck"], pad=pool["pad"], shaker=shaker)
    b.section(1, lead=voice[0], **beat, **pool)
    b.section(1, lead=voice[1], **beat, **pool)
    b.section(2, lead=high_tide, **beat, **tide)
    b.section(1, rim=rim, shaker=shaker, **of(pool, "bass", "keys", "pluck"))
    b.section(1, shaker=shaker, **of(pool2, "keys", "pluck"))
    return b.save("05_tidepool.json")


# --- writing by the bar -------------------------------------------------------------
# The songs below are four-bar tunes and chord changes, so they are written that
# way and cut into phrases here.

def note(name: str) -> int:
    """'C5' -> 72, 'Bb4' -> 70, 'F#3' -> 54."""
    pitch = "C D EF G A B".index(name[0]) + {"#": 1, "b": -1}.get(name[1], 0)
    return pitch + (int(name[-1]) + 1) * 12


def notes(tune: str) -> list[tuple[int, int | None, int]]:
    """'C5:4 r:4 G5:8 | ...', four bars of 16 steps, as (step, note or None, length)."""
    out, at = [], 0
    for k, bar in enumerate(tune.split("|")):
        assert at == 16 * k, f"bar {k} is not 16 steps: {tune}"
        for item in bar.split():
            name, length = item.split(":")
            out.append((at, None if name == "r" else note(name), int(length)))
            at += int(length)
    assert at == 64, f"not four bars: {tune}"
    return out


def steps(b: Builder, cells: dict[int, tuple]) -> int:
    """64 steps of cells as a chain."""
    return b.chain([b.phrase({s % 16: c for s, c in cells.items() if s // 16 == bar}) for bar in range(4)])


def tune(b: Builder, text: str, inst: int, vel: int = 0x60, slide: int = 0) -> int:
    """A melody; a beat's first note is accented, a leap of a third or less may slide."""
    cells, last = {}, None
    for at, pitch, _ in notes(text):
        if pitch is None:
            cells[at] = (NOTE_OFF, None, None)
        else:
            near = slide and last is not None and 0 < abs(pitch - last) <= 3
            cells[at] = (pitch, min(0x7F, vel + 0x14) if at % 8 == 0 else vel, inst, *([("S", slide)] if near else []))
        last = pitch
    return steps(b, cells)


def below(text: str, scale: str, degrees: int = 2) -> str:
    """The tune some degrees of the scale lower (2: thirds); a note outside the
    scale, a leading tone, goes a major third down."""
    pcs = [note(s + "0") % 12 for s in scale.split()]
    ladder = [k for k in range(24, 108) if k % 12 in pcs]
    bars = []
    for bar in text.split("|"):
        items = []
        for item in bar.split():
            name, length = item.split(":")
            if name not in ("r", "-"):
                k = note(name)
                k = ladder[ladder.index(k) - degrees] if k in ladder else k - 4
                name = NAMES[k % 12].replace("-", "") + str(k // 12 - 1)
            items.append(f"{name}:{length}")
        bars.append(" ".join(items))
    return " | ".join(bars)


def bars(b: Builder, pitches: list[str], hits: list[tuple], inst: int) -> int:
    """The same figure on each bar's pitch; hits: (step, semitones up or None for OFF[, vel][, fx])."""
    cells = {}
    for bar, name in enumerate(pitches):
        for step, up, *rest in hits:
            cells[bar * 16 + step] = ((NOTE_OFF, None, None) if up is None else
                                      (note(name) + up, rest[0] if rest else 0x60, inst, *rest[1:]))
    return steps(b, cells)


def rhythm(b: Builder, pitches: list[str], pattern: str, inst: int) -> int:
    """Each bar's pitch in a drum pattern; '=' ends the note."""
    return bars(b, pitches, [(i, None) if ch == "=" else (i, 0, VEL[ch])
                             for i, ch in enumerate(pattern) if ch in VEL or ch == "="], inst)


def voices(chords: str) -> list[list[str]]:
    """'C4 E4 G4 | ...' as each voice's four pitches."""
    return [list(v) for v in zip(*(bar.split() for bar in chords.split("|")), strict=True)]


# --- 6 to 10: game music of many styles ------------------------------------------------
# Club music on an FM chip, the FM rock of an 8-bit home computer, a small
# sampled orchestra, a Japanese scale over funk.

# --- 6. Neon Avenue: house for a street fight, F minor -----------------------------------

def neon_avenue() -> Path:
    b = Builder("Neon Avenue", 118, ["KICK", "CLAP", "HAT", "BASS", "KEY1", "KEY2", "KEY3", "LEAD"])
    K = b.inst(0, "HOUSEKIK", 3, volume=0.94, decay=0.32, p1=6.0, p2=0.02)
    C = b.inst(1, "CLAP", 4, volume=0.5, decay=0.16, cutoff=0.8, reso=0.15, p1=0.88)
    H = b.inst(2, "HAT", 5, volume=0.2, decay=0.035, pan=0.2)
    O = b.inst(3, "OPENHAT", 5, volume=0.2, decay=0.16, pan=0.2)
    B = b.inst(4, "FMBASS", 2, volume=0.5, decay=0.22, sustain=0.34, release=0.05, p1=1.0, p2=2.4, reverb=0.02)
    P = [b.inst(5 + i, f"PIANO{i + 1}", 2, volume=0.2, decay=0.8, sustain=0.1, release=0.18, p1=1.0, p2=1.5, pan=pan, detune=0.12, reverb=0.28)
         for i, pan in enumerate((-0.4, 0.0, 0.4))]
    L = b.inst(8, "VOX", 7, volume=0.62, attack=0.009, decay=0.5, sustain=0.74, release=0.12, cutoff=0.5, reso=0.35, p1=0.12, p2=0.35, pan=0.05, detune=0.3, reverb=0.34, vibrato=0.4)

    kick = b.chain([b.drums("X...X...X...X...", "C-2", K)] * 4)
    kick_end = b.chain([b.drums("X...X...X...X...", "C-2", K)] * 3 + [b.drums("X...X...X..X..X.", "C-2", K)])
    clap = b.chain([b.drums("....X.......X...", "D-3", C)] * 3 + [b.drums("....X.......X..o", "D-3", C)])
    clap_end = b.chain([b.drums("....X.......X...", "D-3", C)] * 3 + [b.drums("....X..x..x.XxXX", "D-3", C, {15: ("R", 2)})])
    hat_bar = b.phrase({i: ("F#6", v, inst) for i, v, inst in
                        [(0, 0x40, H), (2, 0x70, O), (4, 0x40, H), (6, 0x70, O), (7, 0x28, H), (8, 0x40, H),
                         (10, 0x70, O), (11, 0x28, H), (12, 0x40, H), (14, 0x70, O), (15, 0x38, H)]})
    hat = b.chain([hat_bar] * 4)

    root_a, root_b = ["F1", "Db1", "Eb1", "C1"], ["Bb1", "C2", "F1", "F1"]
    walk = [(0, 0, 0x7F), (3, 0, 0x60), (5, None), (6, 12, 0x60), (7, None), (8, 0, 0x70), (10, 12, 0x50), (11, 0, 0x68),
            (13, None), (14, 7, 0x60), (15, 12, 0x58)]
    bass_a, bass_b = bars(b, root_a, walk, B), bars(b, root_b, walk, B)
    chords_a = voices("Ab3 C4 Eb4 | Ab3 C4 F4 | Bb3 Eb4 G4 | Bb3 Eb4 G4")
    chords_b = voices("Ab3 Db4 F4 | Bb3 E4 G4 | Ab3 C4 F4 | Ab3 Eb4 F4")
    house = "X=.x=.x=..X=.x=."
    keys = {f"KEY{i + 1}": rhythm(b, chords_a[i], house, P[i]) for i in range(3)}
    keys_b = {f"KEY{i + 1}": rhythm(b, chords_b[i], house, P[i]) for i in range(3)}
    held = {f"KEY{i + 1}": rhythm(b, chords_a[i], "x..............=", P[i]) for i in range(3)}

    a1 = sing(b, "r:2 C5':1 C5':1 Eb5:3 C5:1 F5!:4 r:2 Eb5:1 C5:1 | Db5:3 C5:1 Ab4:6 r:2 Ab4':1 Ab4':1 C5:2 |"
                 "r:2 Bb4':1 Bb4':1 Eb5:3 G5:1 Bb5!:4 G5:1 F5:1 Eb5:2 | G5^:4 F5:1 Eb5:1 C5*:6 r:4", L, words=DARK)
    a2 = sing(b, "r:2 C5':1 C5':1 Eb5:3 C5:1 Ab5!:5 G5:1 F5:2 | F5:1 Ab5:3 Db6:2 C6:1 Ab5:1 F5*:6 r:2 |"
                 "Bb5':1 Bb5':1 r:1 Bb5:2 G5:3 Eb5:2 G5:1 Bb5:1 Eb6!:4 | D6~:2 C6:1 Bb5:1 G5:4 C5*:6 r:2", L, words=DARK)
    b1 = sing(b, "Db6!:5 C6:1 Bb5:2 F5:4 r:2 Ab5:1 Bb5:1 | C6:3 Bb5:1 G5:2 E5*:6 r:2 G5:1 Bb5:1 |"
                 "C6^:4 Ab5:2 F5:1 Ab5:1 C6:3 Eb6!:5 | B5:1 C6:1 Ab5:2 F5*:8 r:4", L, throw=0xC0, words=OPEN)

    # every fourth bar rings out; where the drums stop, the piano goes into the echo
    clap = wet(b, clap, rvb=0x2E, ech={28: 0x80, 32: 0, 60: 0xA0})
    clap_end = wet(b, clap_end, rvb=(0x2E, 0x2E, 0xA0), ech=0)
    keys, keys_b, held = wet(b, keys, ech=0x18), wet(b, keys_b, ech=(0x18, 0x50)), wet(b, held, ech=0xA0)
    rising = wet(b, bass_a, cut=(0x48, 0xC0))
    bass_a, bass_b = wet(b, bass_a, cut=0xC0), wet(b, bass_b, cut=(0xC0, 0xE0))

    # the chorus first
    b.section(2, kick=[kick, kick_end], clap=[clap, clap_end], hat=hat, bass=bass_b, lead=b1, **keys_b)
    b.section(2, kick=kick, clap=clap, hat=hat, bass=bass_a, **keys)
    b.section(4, kick=kick, clap=[clap, clap, clap, clap_end], hat=hat, bass=bass_a, lead=[a1, a2], **keys)
    b.section(2, kick=[kick, kick_end], clap=[clap, clap_end], hat=hat, bass=bass_b, lead=b1, **keys_b)
    b.section(2, bass=[b.rest_chain, rising], hat=[b.rest_chain, hat], **held)
    b.section(4, kick=kick, clap=[clap, clap, clap, clap_end], hat=hat, bass=bass_a, lead=[a1, a2], **keys)
    b.section(2, kick=[kick, kick_end], clap=[clap, clap_end], hat=hat, bass=bass_b, lead=b1, **keys_b)
    b.section(2, kick=kick, hat=hat, bass=bass_a, **keys)
    return b.save("06_neon_avenue.json")


# --- 7. Riot Grid: breakbeat and acid, C sharp minor ---------------------------------------

def riot_grid() -> Path:
    b = Builder("Riot Grid", 140, ["KICK", "SNARE", "HAT", "ACID", "RAVE", "SIREN", "TOM", "LEAD"])
    K = b.inst(0, "HARDKICK", 3, volume=1.0, decay=0.28, p1=9.0, p2=0.02)
    S = b.inst(1, "BREAK", 4, volume=0.54, decay=0.14, cutoff=0.88, p1=0.7)
    H = b.inst(2, "HAT", 5, volume=0.2, decay=0.03, pan=-0.25)
    A = b.inst(3, "ACID", 1, volume=0.44, decay=0.16, release=0.04, cutoff=0.3, reso=0.88, p2=0.5, reverb=0.06)
    R = b.inst(4, "RAVE", 6, volume=0.42, attack=0.002, decay=0.2, sustain=0.4, release=0.06, cutoff=0.62, reso=0.2, p1=0.9, p2=0.35, pan=-0.2, detune=0.7, reverb=0.3)
    N = b.inst(5, "SIREN", 0, volume=0.14, attack=0.03, decay=0.5, sustain=0.8, release=0.2, cutoff=0.6, reso=0.4, p1=0.3, pan=0.35, detune=0.3, reverb=0.4)
    M = b.inst(6, "FIVETOM", 3, volume=0.26, decay=0.12, p1=1.6, p2=0.02, pan=0.45, reverb=0.24)
    L = b.inst(7, "SUPERLD", 6, volume=0.85, attack=0.005, decay=0.4, sustain=0.6, release=0.1, cutoff=0.66, reso=0.15, p1=0.7, p2=0.3, detune=0.44, reverb=0.34, vibrato=0.4)

    k1, k2 = b.drums("X..X......X..x..", "C-2", K), b.drums("X.X.......XX....", "C-2", K)
    s1, s2 = b.drums("....X..g.g..X..g", "D-3", S), b.drums("....X..g.gX...X.", "D-3", S)
    roll = b.drums("X.xxX.xxXxXxXXXX", "D-3", S, {12: ("R", 3), 13: ("R", 3), 14: ("R", 2), 15: ("R", 2)})
    kick, kick4 = b.chain([k1, k2, k1, k2]), b.chain([b.drums("X...X...X...X...", "C-2", K)] * 4)
    snare, snare_end = b.chain([s1, s2, s1, s2]), b.chain([s1, s2, s1, roll])
    hat = b.chain([b.drums("x.oox.oox.oox.oo", "F#6", H)] * 4)
    # five against four: the hits come round to the bar only after the chain
    metal = steps(b, {i: ("E-3" if i % 15 else "B-3", 0x60 if i % 15 else 0x7F, M) for i in range(0, 64, 5)})

    def acid(first: int, last: int) -> int:
        line = [(0, 0), (2, 12), (3, 0), (4, 3), (6, 0), (7, 6), (9, 0), (10, 12), (12, 1), (14, 0), (15, 10)]
        cells = {}
        for bar, root in enumerate((0, 0, 3, -1)):
            for k, (step, up) in enumerate(line):
                at = bar * 16 + step
                cells[at] = (note("C#2") + root + up, 0x7F if step % 4 == 0 else 0x58, A,
                             ("C", first + (last - first) * at // 63), *([("S", 1)] if k % 4 == 3 else []))
        return steps(b, cells)

    acid_up, acid_open, acid_down = acid(0x30, 0x68), acid(0x68, 0xB0), acid(0xB0, 0x40)
    minor = ("A", 0x37)
    rave = bars(b, ["C#4", "C#4", "E4", "C4"], [(0, 0, 0x7F, minor), (2, None), (3, 0, 0x68, minor), (5, None),
                                                (6, 0, 0x70, minor), (8, None), (11, 0, 0x7F, minor), (13, None)], R)
    siren = bars(b, ["G#4", "G#4", "B4", "G4"], [(0, 0, 0x50), (4, 6, 0x60, ("S", 20)), (8, 0, 0x60, ("S", 20)), (14, None)], N)
    l1 = sing(b, "C#5':1 C#5':1 r:1 E5:2 G#5:3 F#5:1 E5:1 C#5:4 r:2 | r:2 C#5':1 C#5':1 B4:1 C#5:3 G#5^:4 G5:1 E5:3 |"
                 "B5!:3 G5:1 E5:2 r:2 B5':1 B5':1 r:1 D6:5 | Eb6!:4 C6:1 G5:1 Eb5:2 C5*:6 r:2", L)
    l2 = sing(b, "G#5':1 G#5':1 r:1 G#5:2 C#6!:5 B5:1 G#5:1 E5:4 | r:2 E5':1 G#5':1 C#6:3 B5:1 G#5^:4 r:4 |"
                 "E6!:6 D6:1 B5:1 G5:4 B5:1 D6:1 E6:2 | Eb6^:4 C6^:4 G5*:6 r:2", L, throw=0xC0)

    snare = wet(b, snare, rvb=0x2E, ech={28: 0x90, 32: 0, 60: 0xA0})
    snare_end = wet(b, snare_end, rvb=(0x2E, 0x2E, 0xA0), ech=0)
    rave, siren = wet(b, rave, ech=(0x10, 0x70)), wet(b, siren, ech=0x70)
    metal = wet(b, metal, rvb=(0x30, 0xA0), ech=(0, 0x80))

    # a siren, a snare roll, and the whole riot
    b.section(1, siren=siren, rave=rave, kick=kick4, hat=hat, snare=b.chain([b.rest] * 2 + [s1, roll]))
    b.section(4, kick=kick, snare=[snare, snare, snare, snare_end], hat=hat, acid=[acid_open, acid_down], tom=metal, lead=[l1, l2])
    b.section(2, siren=siren, acid=acid_down, tom=metal)
    b.section(4, kick=kick, snare=[snare, snare, snare, snare_end], hat=hat, acid=[acid_up, acid_open], rave=rave)
    b.section(2, kick=kick, snare=[snare, snare_end], hat=hat, tom=metal)
    b.section(4, kick=kick, snare=[snare, snare, snare, snare_end], hat=hat, acid=[acid_open, acid_down], rave=rave, lead=[l1, l2])
    b.section(2, kick=kick, snare=[snare, snare_end], hat=hat, acid=acid_open, rave=rave, siren=siren, tom=metal)
    b.section(2, kick=kick4, acid=acid_down, tom=metal)
    return b.save("07_riot_grid.json")


# --- 8. Crimson Wind: FM rock at a gallop, A minor --------------------------------------------

def crimson_wind() -> Path:
    b = Builder("Crimson Wind", 166, ["KICK", "SNARE", "CYMBAL", "BASS", "GTR1", "GTR2", "LEAD", "HARM"])
    K = b.inst(0, "KICK", 3, volume=0.94, decay=0.2, p1=6.0, p2=0.02)
    S = b.inst(1, "SNARE", 4, volume=0.6, decay=0.16, cutoff=0.9, p1=0.68)
    H = b.inst(2, "HAT", 5, volume=0.16, decay=0.035, pan=0.25)
    CR = b.inst(3, "CRASH", 5, volume=0.26, decay=0.9, pan=0.15)
    B = b.inst(4, "PICKBASS", 2, volume=0.46, decay=0.18, sustain=0.44, release=0.04, p1=1.0, p2=2.6, reverb=0.02)
    G1 = b.inst(5, "FMGTR1", 1, volume=0.24, decay=0.25, sustain=0.44, release=0.05, cutoff=0.62, reso=0.25, p2=0.2, pan=-0.45, detune=0.3, reverb=0.2)
    G2 = b.inst(6, "FMGTR2", 1, volume=0.22, decay=0.25, sustain=0.44, release=0.05, cutoff=0.62, reso=0.25, p2=0.2, pan=0.45, detune=0.36, reverb=0.2)
    L = b.inst(7, "LEADGTR", 1, volume=0.46, attack=0.006, decay=0.4, sustain=0.74, release=0.1, cutoff=0.64, reso=0.35, p2=0.3, pan=-0.05, detune=0.34, reverb=0.32, vibrato=0.6)
    M = b.inst(8, "HARMGTR", 1, volume=0.3, attack=0.009, decay=0.4, sustain=0.7, release=0.1, cutoff=0.6, reso=0.3, p2=0.25, pan=0.25, detune=0.4, reverb=0.34, vibrato=0.5)

    kick = b.chain([b.drums("X.....X.X.X.....", "C-2", K)] * 4)
    kick2 = b.chain([b.drums("X.xxX.xxX.xxX.xx", "C-2", K)] * 4)
    snare = b.chain([b.drums("....X.......X...", "D-3", S)] * 4)
    fill = b.chain([b.drums("....X.......X...", "D-3", S)] * 3 + [b.drums("X.xxX.xxXxXxXXXX", "D-3", S)])
    beat = "o.x.o.x.o.x.o.x."
    ride = b.drums("x.o.x.o.x.o.x.o.", "F#6", H)
    crash = b.phrase({i: ("C-6", 0x7F, CR) if i == 0 else ("F#6", VEL[beat[i]], H) for i in (0, *range(6, 16, 2))})
    cym, cym_crash = b.chain([ride] * 4), b.chain([crash, ride, ride, ride])

    gallop = "X.xxX.xxX.xxX.xx"
    chug, ring = "X.xxX.xx=.X..X=.", "X..............="
    # (roots, and where the guitars play them)
    prog = {"a": ("A1 F1 G1 A1", "A2 F2 G2 A2"), "a2": ("A1 F1 G1 E1", "A2 F2 G2 E2"),
            "b": ("F1 G1 E1 A1", "F2 G2 E2 A2"), "b2": ("F1 G1 A1 A1", "F2 G2 A2 A2")}
    fifth = {"A2": "E3", "F2": "C3", "G2": "D3", "E2": "B2"}

    def band(name: str, pattern: str = chug) -> dict:
        low, gtr = (x.split() for x in prog[name])
        return {"bass": rhythm(b, low, gallop, B), "gtr1": rhythm(b, gtr, pattern, G1),
                "gtr2": rhythm(b, [fifth[g] for g in gtr], pattern, G2)}

    theme = ["r:2 E5':1 E5':1 A5:5 G5:1 E5:2 C5:2 D5:2 | E5:1 F5:3 C5:4 r:2 A4:1 C5:1 F5:4 |"
             "G5!:3 A5:1 B5:4 A5:1 G5:1 D5:4 B4:2 | C5:1 D5:1 E5*:10 r:4",
             "r:2 E5':1 E5':1 A5:5 B5:1 C6:2 E6:4 | F6!:3 E6:1 C6:4 A5:2 F5:2 A5:1 C6:3 |"
             "D6:3 B5:1 G5:2 r:2 B5':1 C6':1 D6:6 | E6^:4 D6:1 B5:1 G#5:2 B5:2 E5*:4 r:2"]
    chorus = ["C6!:7 A5:1 F5:2 r:2 A5:1 C6:1 F6:2 | E6:1 D6:5 r:2 B5':1 B5':1 G5:2 B5:2 D6:2 |"
              "E6!:3 D6:1 B5:2 G5:4 r:2 B5:1 D6:1 E6:2 | C6:1 B5:1 A5*:10 r:4",
              "C6!:7 A5:1 F5:2 r:2 A5:1 C6:1 F6:2 | G6!:3 F6:1 D6:2 B5:6 r:1 D6:1 E6:1 F6:1 |"
              "C#6:3 E6:5 r:2 C#6:1 E6:1 A6!:4 | -:4 E6^:4 C#6:2 A5*:4 r:2"]
    f, g, am = ("F A C", 1), ("G B D", 1), ("A C E", 1)
    solo = ("A5:1 C6:1 E6:1 C6:1 A5:1 C6:1 E6:1 C6:1 A5:1 C6:1 E6:1 C6:1 B5:1 C6:1 D6:1 E6:1 |"
            "F6:4 E6:2 C6:2 A5:1 C6:1 F5:1 A5:1 C6:4 | D6:1 B5:1 G5:1 B5:1 D6:1 B5:1 G5:1 B5:1 G6:4 F6:2 D6:2 |"
            "E6:2 D6:2 B5:2 G#5:2 B5:2 G#5:2 E5:4")
    lead = [sing(b, x, L) for x in theme]
    harm = [second(b, theme[0], M, [am, f, g, am]), second(b, theme[1], M, [am, f, g, ("E G# B D", 1)])]
    high = [sing(b, x, L, throw=0xC0) for x in chorus]
    low = [second(b, chorus[0], M, [f, g, ("E G B", 1), am]), second(b, chorus[1], M, [f, g, ("A C# E", 1), ("A C# E", 1)])]
    snare, fill = wet(b, snare, rvb={0: 0x30, 60: 0x90}, ech=0), wet(b, fill, rvb=(0x30, 0x30, 0xA0), ech=0)

    # the guitar hero cannot wait
    b.section(1, cymbal=cym_crash, lead=wet(b, tune(b, solo, L), ech=(0x20, 0x70)), snare=b.chain([b.rest] * 3 + [b.drums("X.xxX.xxXxXxXXXX", "D-3", S)]), **band("a2", ring))
    for again in range(2):
        for i, name in enumerate(("a", "a2", "a", "a2")):
            b.section(1, kick=kick, snare=fill if i == 3 else snare, cymbal=cym if i % 2 else cym_crash,
                      lead=lead[i % 2], **({"harm": harm[i % 2]} if i > 1 or again else {}), **band(name))
        for i, name in enumerate(("b", "b2")):
            b.section(1, kick=kick2, snare=fill if i else snare, cymbal=cym_crash, lead=high[i], harm=low[i], **band(name, ring))
        if not again:
            b.section(2, kick=kick, snare=[snare, fill], cymbal=[cym_crash, cym], lead=wet(b, tune(b, solo, L), ech=(0x20, 0x70)), **band("a2"))
    b.section(2, kick=kick2, snare=[snare, fill], cymbal=cym_crash, lead=high, harm=low,
              **{k: [x, y] for (k, x), y in zip(band("b", ring).items(), band("b2", ring).values())})
    b.section(2, kick=kick, snare=[snare, fill], cymbal=[cym_crash, cym], **band("a2"))
    return b.save("08_crimson_wind.json")


# --- 9. Sky Citadel: a small orchestra, D minor ----------------------------------------------------

def sky_citadel() -> Path:
    b = Builder("Sky Citadel", 124, ["TIMPANI", "SNARE", "CELLO", "VIOLA", "VIOLIN", "CEMBALO", "BRASS", "FLUTE"])
    T = b.inst(0, "TIMPANI", 3, volume=0.8, decay=0.7, p1=0.6, p2=0.03, reverb=0.3)
    S = b.inst(1, "FIELDDRM", 4, volume=0.28, decay=0.1, cutoff=0.85, p1=0.8, pan=0.1, reverb=0.4)
    C = b.inst(2, "CELLO", 1, volume=0.4, attack=0.03, decay=0.5, sustain=0.7, release=0.12, cutoff=0.42, reso=0.1, p2=0.08, pan=0.2, detune=0.24, reverb=0.4)
    V = b.inst(3, "VIOLA", 6, volume=0.34, attack=0.09, decay=0.8, sustain=0.8, release=0.3, cutoff=0.52, reso=0.1, p1=0.8, pan=0.35, detune=0.5, reverb=0.5)
    W = b.inst(4, "VIOLIN", 6, volume=0.34, attack=0.09, decay=0.8, sustain=0.8, release=0.3, cutoff=0.56, reso=0.1, p1=0.8, pan=-0.35, detune=0.5, reverb=0.5)
    H = b.inst(5, "CEMBALO", 0, volume=0.14, decay=0.28, release=0.1, cutoff=0.85, p1=0.12, pan=-0.2, detune=0.12, reverb=0.4)
    R = b.inst(6, "BRASS", 1, volume=0.5, attack=0.03, decay=0.4, sustain=0.74, release=0.15, cutoff=0.5, reso=0.1, p2=0.28, detune=0.3, reverb=0.44, vibrato=0.34)
    F = b.inst(7, "FLUTE", 0, volume=0.36, attack=0.04, decay=0.4, sustain=0.74, release=0.2, cutoff=0.54, p1=0.5, pan=0.1, detune=0.1, reverb=0.44, vibrato=0.7)

    # each chord: the cello's note, then viola, violin and what the cembalo adds on top
    chord = {"Dm": "D2 F3 A4 D5", "Bb": "Bb1 F3 Bb4 D5", "Gm": "G2 G3 Bb4 D5", "A": "A1 E3 A4 C#5",
             "C": "C2 E3 G4 C5", "F": "F2 F3 A4 C5"}

    def orchestra(changes: str, march: bool = True) -> dict:
        low, mid, top, high = zip(*(chord[c].split() for c in changes.split()), strict=True)
        rows = list(zip(mid, top, high))
        figure = {}
        for bar, (m, t, h) in enumerate(rows):
            for i, k in enumerate((0, 1, 2, 1, 3, 2, 1, 2) * 2):
                pitch = (note(m) + 12, note(t), note(h), note(m) + 24)[k]
                figure[bar * 16 + i] = (pitch, 0x68 if i % 4 == 0 else 0x48, H)
        cello = ([(0, 0, 0x7F), (3, 0, 0x50), (4, 12, 0x68), (6, 0, 0x58), (8, 0, 0x78), (11, 0, 0x50), (12, 12, 0x68), (14, 7, 0x60)]
                 if march else [(0, 0, 0x70), (8, 7, 0x58), (15, None)])
        return {"cello": bars(b, list(low), cello, C), "viola": rhythm(b, list(mid), "x..............=", V),
                "violin": rhythm(b, list(top), "x..............=", W), "cembalo": ride(b, figure, ech=(0x10, 0x40) if march else (0x50, 0x90))}

    first, second = orchestra("Dm Bb Gm A"), orchestra("Dm C Bb A")
    calm, calm2 = orchestra("F C Dm Bb", march=False), orchestra("F C Bb A", march=False)
    drum = b.chain([b.drums("x.gxx.gxx.gxx.xx", "D-3", S)] * 4)
    drum_roll = b.chain([b.drums("x.gxx.gxx.gxx.xx", "D-3", S)] * 3
                        + [b.drums("ggooggooxxxxXXXX", "D-3", S, {12: ("R", 2), 13: ("R", 2), 14: ("R", 2), 15: ("R", 2)})])
    timpani = rhythm(b, ["D2", "D2", "D2", "A1"], "X.......X..x....", T)
    timpani_end = b.chain([b.drums("X.......X..x....", "D-2", T)] * 3 + [b.drums("X.x.X.x.XxxxXXXX", "A-1", T)])
    theme = [sing(b, "D4:3 D4':1 A4:5 G4:1 F4:2 A4:2 D5:2 | F5!:6 E5:1 D5:1 Bb4:4 r:2 D5:1 F5:1 |"
                     "G5:3 F5:1 D5:2 Bb4:4 G4:1 A4:1 Bb4:4 | A4:3 C#5:1 E5:2 G5!:6 E5*:2 r:2", R, dry=0x10),
             sing(b, "D4:3 D4':1 A4:5 D5:1 F5:2 E5:2 D5:2 | E5:3 C5:1 G4:4 r:2 C5':1 D5':1 E5:4 |"
                     "F5:3 D5:1 Bb4:2 Bb5!:6 A5:1 F5:1 D5:2 | E5:3 C#5:1 A4*:8 r:4", R, dry=0x10)]
    # the flute answers where the brass holds still
    answer = [sing(b, "r:10 A5':1 D6':1 F6:2 E6:1 D6:1 | r:10 Bb5':1 D6':1 F6*:4 | r:10 G5:1 Bb5:1 D6*:4 | r:12 E6^:4", F),
              sing(b, "r:10 F6:1 E6:1 D6:4 | r:8 G5':1 C6':1 E6*:6 | r:12 D6:1 F6:1 D6:2 | r:4 C#6':1 E6':1 A6!*:8 r:2", F)]
    song = [sing(b, "C6!:5 A5:1 F5:2 r:2 G5:1 A5:1 C6:4 | E6:3 D6:1 C6:2 G5:6 r:2 G5':1 A5':1 |"
                    "A5:2 D6:1 F6!:5 E6:1 D6:1 A5:4 r:2 | D6:3 C6:1 Bb5:2 F5*:8 r:2", F),
            sing(b, "C6!:5 A5:1 F5:2 r:2 A5:1 C6:1 F6:4 | G6!:3 E6:1 C6:6 r:2 E6':1 F6':1 E6:2 |"
                    "F6:6 D6:1 Bb5:1 F5:4 Bb5:1 D6:1 F6:2 | E6:3 F6:1 E6:1 C#6:3 A5*:6 r:2", F)]
    drum, drum_roll = wet(b, drum, rvb=(0x50, 0x70)), wet(b, drum_roll, rvb=(0x50, 0x50, 0xB0))

    def pair(x: dict, y: dict) -> dict:
        return {k: [x[k], y[k]] for k in x}

    # the whole orchestra states it, then the garden
    b.section(2, timpani=[timpani, timpani_end], snare=[drum, drum_roll], brass=theme, **pair(first, second))
    b.section(2, flute=song, **pair(calm, calm2))
    b.section(1, cembalo=second["cembalo"], viola=second["viola"], violin=second["violin"], timpani=timpani_end)
    b.section(2, timpani=[timpani, timpani_end], snare=[drum, drum_roll], brass=theme, flute=answer, **pair(first, second))
    b.section(4, flute=song, **pair(calm, calm2))
    b.section(1, timpani=timpani, snare=drum, **first)
    b.section(1, timpani=timpani_end, snare=drum_roll, **second)
    b.section(4, timpani=[timpani, timpani_end], snare=[drum, drum_roll], brass=theme, flute=answer, **pair(first, second))
    b.section(2, flute=song, timpani=[b.rest_chain, timpani_end], **pair(calm, calm2))
    return b.save("09_sky_citadel.json")


# --- 10. Bamboo Shade: a Japanese scale over funk, E minor --------------------------------------------

def bamboo_shade() -> Path:
    b = Builder("Bamboo Shade", 106, ["KICK", "SNARE", "HAT", "BASS", "EP1", "EP2", "KOTO", "SHAKU"])
    K = b.inst(0, "KICK", 3, volume=0.94, decay=0.26, p1=5.0, p2=0.02)
    S = b.inst(1, "SNARE", 4, volume=0.54, decay=0.17, cutoff=0.85, p1=0.66)
    H = b.inst(2, "HAT", 5, volume=0.18, decay=0.035, pan=0.25)
    TK = b.inst(3, "TAIKO", 3, volume=0.9, decay=0.6, p1=1.2, p2=0.05, reverb=0.24)
    B = b.inst(4, "SLAP", 2, volume=0.5, decay=0.2, sustain=0.24, release=0.04, p1=1.0, p2=2.8, reverb=0.02)
    E1 = b.inst(5, "EPIANO1", 2, volume=0.2, decay=1.1, sustain=0.14, release=0.3, cutoff=0.66, p1=1.0, p2=0.8, pan=-0.35, detune=0.14, reverb=0.3)
    E2 = b.inst(6, "EPIANO2", 2, volume=0.2, decay=1.1, sustain=0.14, release=0.3, cutoff=0.66, p1=1.0, p2=0.8, pan=0.35, detune=0.14, reverb=0.3)
    O = b.inst(7, "KOTO", 1, volume=0.8, attack=0.001, decay=0.3, release=0.2, cutoff=0.42, reso=0.35, p2=0.65, pan=0.2, detune=0.1, reverb=0.34)
    F = b.inst(8, "SHAKU", 0, volume=0.42, attack=0.05, decay=0.4, sustain=0.74, release=0.22, cutoff=0.52, reso=0.15, p1=0.46, pan=-0.1, detune=0.08, reverb=0.44, vibrato=0.8)

    k1, k2 = b.drums("X..x..X...x..x..", "C-2", K), b.drums("X..x..X..xX.....", "C-2", K)
    s1, s2 = b.drums("....X..g.g..X..g", "D-3", S), b.drums("....X..g.g..X.xx", "D-3", S)
    kick, snare = b.chain([k1, k2, k1, k2]), b.chain([s1, s1, s1, s2])
    fill = b.chain([s1, s1, s1, b.drums("X..xX.x.XgXgXxXX", "D-3", S)])
    hat = b.chain([b.drums("x.oox.oxx.oox.xo", "F#6", H)] * 4)
    taiko = b.chain([b.drums("X.....x.X..x.x..", "G-1", TK)] * 3 + [b.drums("X..X..X.XxXxXXXX", "G-1", TK)])

    slap = [(0, 0, 0x7F), (2, None), (3, 12, 0x70), (4, None), (6, 0, 0x60), (7, 0, 0x50), (9, None), (10, 7, 0x68),
            (11, 12, 0x78), (12, None), (13, 0, 0x60), (14, 7, 0x60)]
    bass_a, bass_b = bars(b, ["E1", "C1", "D1", "E1"], slap, B), bars(b, ["E1", "C1", "A1", "B1"], slap, B)
    comp = "..x=..X.=.x=..o="
    ep_a = voices("G4 D5 | G4 B4 | F#4 A4 | G4 D5")
    ep_b = voices("G4 D5 | G4 B4 | G4 C5 | A4 D#5")
    chords_a = {"ep1": rhythm(b, ep_a[0], comp, E1), "ep2": rhythm(b, ep_a[1], comp, E2)}
    chords_b = {"ep1": rhythm(b, ep_b[0], comp, E1), "ep2": rhythm(b, ep_b[1], comp, E2)}

    # E F# G B C, the hirajoshi scale
    koto = sing(b, "E5':1 B4':1 E5':1 F#5:1 G5:2 B5!:4 r:2 C6:1 B5:1 G5:2 | G5:1 F#5:1 E5:4 r:2 C5':1 E5':1 G5:2 B5:4 |"
                   "A5':1 A5':1 r:1 A5:1 F#5:2 D5:4 F#5:1 A5:1 D6!:4 | B5^:4 G5:1 F#5:1 E5:2 B4*:6 r:2", O)
    pluck = tune(b, "E4:3 B4:3 E5:2 G5:3 F#5:3 E5:2 | C5:3 G5:3 B5:2 C6:3 B5:3 G5:2 |"
                    "A4:3 E5:3 A5:2 C6:3 B5:3 A5:2 | B4:3 F#5:3 A5:2 B5:3 D#6:3 F#6:2", O, 0x50)
    s_a = sing(b, "r:2 B4':1 B4':1 E5:4 F#5~:1 G5:3 F#5:1 E5:1 B4:2 | C5:6 r:2 B4':1 C5':1 E5~:2 G5:4 |"
                  "A5!:5 F#5:1 D5:2 r:2 D5':1 F#5':1 A5:4 | B5:1 C6~:1 B5~:2 G5:1 F#5:1 E5*:8 r:2", F)
    s_b = sing(b, "E6!:7 C6:1 B5:2 G5:1 F#5:1 B5:4 | C6^:4 B5:1 G5:3 E5:6 r:2 |"
                  "r:1 A5':1 C6':1 E6:3 C6:1 B5:1 A5:4 C6:1 E6:3 | D#6~:6 r:2 B5:1 F#5:1 D#5:2 F#5*:2 r:2", F, throw=0xC0)
    pluck = wet(b, pluck, ech=(0x20, 0x80))
    snare, fill = wet(b, snare, rvb=0x2C, ech={28: 0x70, 32: 0, 60: 0x90}), wet(b, fill, rvb=(0x2C, 0x2C, 0x90), ech=0)
    chords_a, chords_b = wet(b, chords_a, ech=(0x10, 0x50)), wet(b, chords_b, ech=(0x50, 0x10))
    taiko = wet(b, taiko, rvb=(0x40, 0xA0))

    # straight into the groove
    b.section(2, kick=kick, snare=[snare, fill], hat=hat, bass=bass_a, koto=koto, **chords_a)
    b.section(4, kick=kick, snare=[snare, snare, snare, fill], hat=hat, bass=[bass_a, bass_b], shaku=[s_a, s_b],
              ep1=[chords_a["ep1"], chords_b["ep1"]], ep2=[chords_a["ep2"], chords_b["ep2"]])
    b.section(2, kick=taiko, koto=pluck, shaku=[b.rest_chain, s_b])
    b.section(2, kick=kick, snare=[snare, fill], hat=hat, bass=bass_a, koto=koto, **chords_a)
    b.section(4, kick=kick, snare=[snare, snare, snare, fill], hat=hat, bass=[bass_a, bass_b], shaku=[s_a, s_b], koto=[b.rest_chain, pluck],
              ep1=[chords_a["ep1"], chords_b["ep1"]], ep2=[chords_a["ep2"], chords_b["ep2"]])
    b.section(1, koto=koto)
    b.section(1, shaku=s_a, kick=taiko, **chords_a)
    return b.save("10_bamboo_shade.json")


# --- 11 to 13: synth film music of the 1980s ------------------------------------------------
# A clipped synth lead with its echo, sequenced bass, bright FM mallets and gated drums.

def echo(b: Builder, text: str, inst: int, vel: int = 0x38, late: int = 3) -> int:
    """The tune again, later and softer, for a second track."""
    return steps(b, {at + late: (NOTE_OFF, None, None) if pitch is None else (pitch, vel, inst)
                     for at, pitch, _ in notes(text) if at + late < 64})


def stabs(b: Builder, chords: str, pattern: str, inst: int) -> int:
    """One chord a bar ('G3m Eb3 ...') on one track, its notes sounded together by CHD."""
    cells = {}
    for bar, name in enumerate(chords.split()):
        shape = ("H", 0x37 if name.endswith("m") else 0x47)
        for i, ch in enumerate(pattern):
            if ch == "=":
                cells[bar * 16 + i] = (NOTE_OFF, None, None)
            elif ch in VEL:
                cells[bar * 16 + i] = (note(name.removesuffix("m")), VEL[ch], inst, shape)
    return steps(b, cells)


def picked(chords: str, order: str, inst: int) -> dict[int, tuple]:
    """Each bar's notes ('G4 Bb4 D5 | ...') picked in turn by order's digits."""
    return {bar * 16 + i: (note(names.split()[int(ch)]), 0x68 if i % 4 == 0 else 0x48, inst)
            for bar, names in enumerate(chords.split("|")) for i, ch in enumerate(order) if ch != "."}


def ostinato(b: Builder, chords: str, order: str, inst: int) -> int:
    return steps(b, picked(chords, order, inst))


# --- 11. Palm Shadow: synth funk, G minor -----------------------------------------------------

def palm_shadow() -> Path:
    b = Builder("Palm Shadow", 114, ["KICK", "SNARE", "HAT", "BASS", "CLAV", "PLUCK", "LEAD", "VOX"])
    K = b.inst(0, "LINNKICK", 3, volume=0.94, decay=0.24, p1=5.0, p2=0.02)
    S = b.inst(1, "GATESNR", 4, volume=0.6, decay=0.2, sustain=0.0, release=0.04, cutoff=0.82, p1=0.78, reverb=0.32)
    H = b.inst(2, "HAT", 5, volume=0.18, decay=0.035, pan=0.2)
    B = b.inst(3, "SYNBASS", 1, volume=0.62, decay=0.2, sustain=0.34, release=0.05, cutoff=0.4, reso=0.5, p2=0.45, detune=0.14, reverb=0.02)
    C = b.inst(4, "CLAV", 0, volume=0.2, decay=0.12, release=0.04, cutoff=0.78, reso=0.2, p1=0.2, pan=-0.35, detune=0.12, reverb=0.14)
    M = b.inst(5, "PLUCK", 6, volume=0.62, attack=0.002, decay=0.16, release=0.1, cutoff=0.42, reso=0.25, p1=0.7, p2=0.5, pan=0.35, detune=0.4, reverb=0.34)
    L = b.inst(6, "PLUCKLD", 1, volume=0.68, decay=0.28, sustain=0.34, release=0.08, cutoff=0.6, reso=0.3, p2=0.35, detune=0.24, reverb=0.24, vibrato=0.3)
    E = b.inst(7, "VOX", 7, volume=0.62, attack=0.009, decay=0.5, sustain=0.74, release=0.12, cutoff=0.5, reso=0.35, p1=0.12, p2=0.35, pan=0.05, detune=0.3, reverb=0.34, vibrato=0.4)

    k = b.drums("X.....x.X.x.....", "C-2", K)
    kick = b.chain([k, k, k, b.drums("X.....x.X.x...x.", "C-2", K)])
    s = b.drums("....X.......X...", "D-3", S)
    snare = b.chain([s] * 4)
    fill = b.chain([s] * 3 + [b.drums("....X..X..X.XxXX", "D-3", S)])
    hat = b.chain([b.drums("x.o.x.oox.o.x.oo", "F#6", H)] * 4)

    line = [(0, 0, 0x7F), (2, None), (3, 0, 0x68), (4, None), (6, 12, 0x70), (7, None), (9, 0, 0x58), (10, 0, 0x78), (12, None),
            (13, 7, 0x60), (14, 12, 0x70), (15, None)]
    bass_a, bass_b = bars(b, ["G1", "G1", "Eb1", "F1"], line, B), bars(b, ["C2", "D2", "Eb2", "F2"], line, B)
    clav_a = stabs(b, "G3m G3m Eb3 F3", "..x=..x=.x=...x=", C)
    clav_b = stabs(b, "C4m D4m Eb4 F4", "..x=..x=.x=...x=", C)
    pick = "0.2.1.20..1.2.1."
    pick_a = ostinato(b, "G4 Bb4 D5 | G4 Bb4 D5 | G4 Bb4 Eb5 | F4 A4 C5", pick, M)
    pick_b = ostinato(b, "G4 C5 Eb5 | F4 A4 D5 | G4 Bb4 Eb5 | A4 C5 F5", pick, M)
    a1 = ("G5':1 G5':1 r:1 Bb5:2 G5:1 F5:1 D5:5 r:2 F5:1 F#5:1 | G5:2 r:1 D5':1 F5':1 D5:1 C5:1 Bb4:3 r:2 D5:4 |"
          "Eb5':1 Eb5':1 r:1 G5:2 Bb5!:5 A5:1 G5:1 Eb5:2 r:2 | F5:3 A5:1 C6:2 A5:1 F5:1 C5*:6 r:2")
    a2 = ("G5':1 G5':1 r:1 Bb5:2 G5:1 F5:1 D6!:5 C6:1 Bb5:1 G5:2 | D5:1 F5:1 G5:4 r:2 Bb5^:4 G5:1 F5:1 D5:2 |"
          "r:1 Eb5':1 G5':1 Bb5:1 Eb6!:6 D6:1 C6:1 Bb5:2 G5:2 | A5:3 C6:3 F6!*:6 r:4")
    b1 = ("G5!:7 F5:1 Eb5:2 r:2 C5:1 Eb5:1 G5:2 | A5:3 F5:1 D5:6 r:2 F5':1 G5':1 A5:2 |"
          "Bb5!:5 G5:1 Eb5:2 G5:1 Bb5:1 Eb6:6 | D6:1 C6:3 A5:2 F5*:8 r:2")
    lead = [sing(b, x, L, dry=0x38) for x in (a1, a2)]
    # a voice throws in a word, and has the chorus to itself
    late = [sing(b, "r:16 | r:11 G4':1 Bb4*:3 r:1 | r:16 | r:10 C5':1 C5':1 A4*:3 r:1", E, 0x58, words=OPEN),
            sing(b, "r:16 | r:16 | r:16 | r:10 C5':1 C5':1 F5!*:4", E, 0x58, words=OPEN)]
    late_b = sing(b, b1, E, throw=0xC0, words=OPEN)
    lead_b = second(b, b1, L, [("C Eb G", 1), ("D F A", 1), ("Eb G Bb", 1), ("F A C", 1)])
    snare, fill = wet(b, snare, rvb={0: 0x52, 60: 0xB0}, ech=0), wet(b, fill, rvb=(0x52, 0x52, 0xB0), ech=0)
    pick_a, pick_b = wet(b, pick_a, cut=(0x50, 0x88), ech=0x60), wet(b, pick_b, cut=(0x88, 0x60), ech=0x38)
    clav_a, clav_b = wet(b, clav_a, ech=(0, 0x50)), wet(b, clav_b, ech=(0x50, 0))

    # the tune with the whole band, then the band without it
    b.section(2, kick=kick, snare=[snare, fill], hat=hat, bass=bass_a, clav=clav_a, lead=lead, vox=late)
    b.section(2, kick=kick, snare=[snare, fill], hat=hat, bass=bass_b, clav=clav_b, pluck=pick_b)
    b.section(4, kick=kick, snare=[snare, snare, snare, fill], hat=hat, bass=bass_a, clav=clav_a, lead=lead, vox=late)
    b.section(2, kick=kick, snare=[snare, fill], hat=hat, bass=bass_b, clav=clav_b, pluck=pick_b, lead=lead_b, vox=late_b)
    b.section(2, pluck=pick_a, hat=hat, kick=[b.rest_chain, kick])
    b.section(2, pluck=pick_a, kick=kick, snare=[snare, fill], hat=hat, bass=bass_a, clav=clav_a)
    b.section(4, kick=kick, snare=[snare, snare, snare, fill], hat=hat, bass=bass_a, clav=clav_a, pluck=pick_a, lead=lead, vox=late)
    b.section(2, kick=kick, snare=[snare, fill], hat=hat, bass=bass_b, clav=clav_b, pluck=pick_b, lead=lead_b, vox=late_b)
    return b.save("11_palm_shadow.json")


# --- 12. Convertible Sky: driving synth pop, D major ---------------------------------------------

def convertible_sky() -> Path:
    b = Builder("Convertible Sky", 134, ["KICK", "SNARE", "HAT", "BASS", "KEYS", "BRASS1", "BRASS2", "SAX"])
    K = b.inst(0, "KICK", 3, volume=0.94, decay=0.24, p1=5.5, p2=0.02)
    S = b.inst(1, "BIGSNARE", 4, volume=0.6, decay=0.24, release=0.04, cutoff=0.84, p1=0.74, reverb=0.34)
    H = b.inst(2, "HAT", 5, volume=0.16, decay=0.04, pan=0.2)
    CR = b.inst(3, "CRASH", 5, volume=0.24, decay=0.9, pan=-0.15)
    B = b.inst(4, "SEQBASS", 1, volume=0.44, decay=0.16, sustain=0.34, release=0.04, cutoff=0.42, reso=0.35, p2=0.35, detune=0.14, reverb=0.02)
    Y = b.inst(5, "SUPERKEY", 6, volume=0.5, attack=0.002, decay=0.2, release=0.12, cutoff=0.46, reso=0.2, p1=0.7, p2=0.5, pan=-0.35, detune=0.4, reverb=0.34)
    R1 = b.inst(6, "SYNBRS1", 1, volume=0.3, attack=0.012, decay=0.3, sustain=0.6, release=0.1, cutoff=0.56, reso=0.15, p2=0.3, pan=-0.3, detune=0.4, reverb=0.3)
    R2 = b.inst(7, "SYNBRS2", 1, volume=0.3, attack=0.012, decay=0.3, sustain=0.6, release=0.1, cutoff=0.56, reso=0.15, p2=0.3, pan=0.3, detune=0.46, reverb=0.3)
    X = b.inst(8, "SAX", 0, volume=0.33, attack=0.015, decay=0.4, sustain=0.7, release=0.12, cutoff=0.6, reso=0.35, p1=0.28, pan=0.05, detune=0.14, reverb=0.34, vibrato=0.6)

    kick = b.chain([b.drums("X...X...X...X...", "C-2", K)] * 4)
    s = b.drums("....X.......X...", "D-3", S)
    snare, fill = b.chain([s] * 4), b.chain([s] * 3 + [b.drums("X..X..X.X.X.XXXX", "D-3", S)])
    h = b.drums("..x...x...x...x.", "F#6", H)
    crash = b.phrase({0: ("C-6", 0x7F, CR), **{i: ("F#6", 0x60, H) for i in (6, 10, 14)}})
    hat, hat_crash = b.chain([h] * 4), b.chain([crash, h, h, h])

    run = [(i, 12 if i in (6, 14) else 0, 0x7F if i % 8 == 0 else 0x60) for i in range(0, 16, 2)] + [(15, 7, 0x50)]
    # (bass, brass 1, brass 2, the keys' notes)
    parts = {"verse": ("D2 C2 G1 D2", "F#4 E4 D4 F#4", "A4 G4 B4 A4", "D5 F#5 A5 | C5 E5 G5 | B4 D5 G5 | D5 F#5 A5"),
             "chorus": ("B1 G1 D2 A1", "D4 D4 F#4 E4", "F#4 B4 A4 C#5", "B4 D5 F#5 | B4 D5 G5 | A4 D5 F#5 | A4 C#5 E5"),
             "lift": ("E2 G1 A1 A1", "E4 D4 E4 E4", "G4 B4 A4 C#5", "B4 E5 G5 | B4 D5 G5 | A4 C#5 E5 | C#5 E5 A5")}

    def band(name: str, brass: str) -> dict:
        low, one, two, keys = parts[name]
        return {"bass": bars(b, low.split(), run, B), "brass1": rhythm(b, one.split(), brass, R1),
                "brass2": rhythm(b, two.split(), brass, R2), "keys": ostinato(b, keys, "0.12.02.1.02.12.", Y)}

    punch, hold = "X.=...X.=..X..=.", "X............=.."
    verse = [sing(b, "r:2 A4':1 D5':1 F#5:4 E5:1 D5:1 A4:4 r:2 | C5':1 C5':1 r:1 E5:2 G5:5 E5:1 D5:1 C5:4 |"
                     "B4:3 D5:1 G5:2 F#5:1 D5:5 r:2 B4:1 D5:1 | F#5:1 E5:1 D5:4 A4*:6 r:4", X),
             sing(b, "r:2 A4':1 D5':1 F#5:4 G5:1 A5:5 r:2 | G5':1 G5':1 r:1 G5:2 E5:3 C5:2 E5:1 G5:1 C6!:4 |"
                     "B5:3 A5:1 G5:2 D5:4 r:2 G5:1 A5:1 B5:2 | A5^:4 F#5:1 E5:1 D5*:8 r:2", X)]
    chorus = sing(b, "B5!:3 A5:1 F#5:2 D5:2 r:2 D5':1 F#5':1 B5:4 | A5:1 G5:5 r:2 G5':1 B5':1 D6!:6 |"
                     "C#6:1 A5:5 F#5:2 r:2 A5:1 B5:1 D6:4 | C#6:3 B5:1 A5:2 E5*:8 r:2", X)
    # one figure, a step up each bar
    lift = sing(b, "G5':1 G5':1 r:1 G5:1 B5:4 A5:1 G5:1 E5:6 | B5':1 B5':1 r:1 B5:1 D6:4 B5:1 A5:1 G5:6 |"
                   "C#6':1 C#6':1 r:1 C#6:1 E6!:6 C#6:1 D6:1 E6:4 | F#6~:1 E6:3 C#6:2 A5*:8 r:2", X, throw=0xC0)
    snare, fill = wet(b, snare, rvb={0: 0x58, 60: 0xB0}, ech=0), wet(b, fill, rvb=(0x58, 0x58, 0xB0), ech=0)
    v, c, up, open_ = band("verse", punch), band("chorus", hold), band("lift", hold), band("verse", hold)
    for part, cut, ech in ((v, 0x70, 0x20), (c, (0x70, 0x98), 0x38), (up, (0x98, 0xC0), 0x38), (open_, (0x30, 0x70), 0x90)):
        part["keys"] = wet(b, part["keys"], cut=cut, ech=ech)

    # a fanfare: held brass, and the drums answering each bar
    b.section(1, kick=b.chain([b.drums("X.......X.......", "C-2", K)] * 4), hat=b.chain([b.phrase({0: ("C-6", 0x7F, CR)})] * 4),
              snare=b.chain([b.drums("....X.....X.X.X.", "D-3", S)] * 3 + [b.drums("X..X..X.X.X.XXXX", "D-3", S)]), **up)
    for again in range(2):
        b.section(2, kick=kick, snare=[snare, fill], hat=[hat_crash, hat], **v)
        b.section(2, kick=kick, snare=[snare, fill], hat=[hat_crash, hat], sax=verse, bass=v["bass"], keys=v["keys"],
                  **({"brass1": v["brass1"], "brass2": v["brass2"]} if again else {}))
        for _ in range(1 + again):
            b.section(1, kick=kick, snare=snare, hat=hat_crash, sax=chorus, **c)
            b.section(1, kick=kick, snare=fill, hat=hat_crash, sax=lift, **up)
        if not again:                       # the road opens: no drums, held chords
            b.section(2, hat=hat, **open_)
    b.section(2, kick=kick, snare=[snare, fill], hat=[hat_crash, hat], **v)
    return b.save("12_convertible_sky.json")


# --- 13. Night Stakeout: slow suspense, C minor ------------------------------------------------------

def night_stakeout() -> Path:
    b = Builder("Night Stakeout", 98, ["KICK", "SNARE", "HAT", "SEQ", "PAD1", "PAD2", "PLUCK", "LEAD"])
    K = b.inst(0, "KICK", 3, volume=0.9, decay=0.3, p1=4.0, p2=0.025)
    R = b.inst(1, "RIM", 4, volume=0.36, decay=0.07, cutoff=0.9, p1=0.45, pan=-0.15, reverb=0.34)
    S = b.inst(2, "GATESNR", 4, volume=0.6, decay=0.26, release=0.04, cutoff=0.78, p1=0.8, reverb=0.34)
    H = b.inst(3, "HAT", 5, volume=0.14, decay=0.03, pan=0.25)
    Q = b.inst(4, "SEQ", 1, volume=0.52, decay=0.14, sustain=0.14, release=0.04, cutoff=0.35, reso=0.6, p2=0.3, detune=0.12, reverb=0.1)
    P1 = b.inst(5, "PAD1", 6, volume=0.4, attack=0.35, decay=1.5, sustain=0.8, release=0.7, cutoff=0.46, reso=0.1, p1=0.9, pan=-0.45, detune=0.54, reverb=0.44)
    P2 = b.inst(6, "PAD2", 6, volume=0.4, attack=0.35, decay=1.5, sustain=0.8, release=0.7, cutoff=0.46, reso=0.1, p1=0.9, pan=0.45, detune=0.6, reverb=0.44)
    G = b.inst(7, "PLUCK", 6, volume=1.0, attack=0.002, decay=0.3, release=0.2, cutoff=0.4, reso=0.3, p1=0.6, p2=0.4, pan=0.3, detune=0.4, reverb=0.5)
    L = b.inst(8, "HUM", 7, volume=0.66, attack=0.02, decay=0.6, sustain=0.74, release=0.2, cutoff=0.3, reso=0.3, p1=0.2, p2=0.25, detune=0.28, reverb=0.44, vibrato=0.5)

    k = b.drums("X......x..X.....", "C-2", K)
    kick = b.chain([k] * 4)
    r = b.drums("....x..o....x...", "A-4", R)
    rim = b.chain([r, r, r, b.drums("....x..o..o.x.xo", "A-4", R)])
    s = b.drums("....X.......X...", "D-3", S)
    snare, fill = b.chain([s] * 4), b.chain([s] * 3 + [b.drums("....X.....X.XXXX", "D-3", S)])
    hat = b.chain([b.drums("o.oxo.oxo.oxo.ox", "F#6", H)] * 4)

    def seq(roots: str, first: int, last: int) -> int:
        """Sixteenths on root, fifth and octave, the filter moving across the four bars."""
        line = (0, 0, 12, 0, 7, 0, 12, 0, 0, 0, 12, 7, 0, 12, 7, 0)
        return steps(b, {bar * 16 + i: (note(root) + up, 0x7F if i % 4 == 0 else 0x50, Q, ("C", first + (last - first) * (bar * 16 + i) // 63))
                         for bar, root in enumerate(roots.split()) for i, up in enumerate(line)})

    watch, turn = "C2 C2 Ab1 Bb1", "F1 C2 Db2 G1"
    pads = voices("Eb4 G4 | Eb4 G4 | Eb4 C5 | D4 Bb4")
    pads_b = voices("F4 Ab4 | Eb4 G4 | F4 Ab4 | D4 B4")
    swell = "x.............=."
    pad = {"pad1": rhythm(b, pads[0], swell, P1), "pad2": rhythm(b, pads[1], swell, P2)}
    pad_b = {"pad1": rhythm(b, pads_b[0], swell, P1), "pad2": rhythm(b, pads_b[1], swell, P2)}
    drops = tune(b, "r:3 G5:3 C6:5 D6:5 | r:3 Eb6:3 D6:5 G5:5 | r:3 Eb5:3 Ab5:5 C6:5 | r:3 D6:3 Bb5:5 F5:5", G, 0x48)
    drops_b = tune(b, "r:3 C6:3 Ab5:5 F5:5 | r:3 G5:3 Eb5:5 G5:5 | r:3 F5:3 Ab5:5 Db6:5 | r:3 D6:3 B5:5 G5:5", G, 0x48)
    hum = (0x30, 0x60, 0x88, 0x48)
    theme = sing(b, "r:4 G4':1 G4':1 C5:2 Eb5!:6 D5:2 | C5:3 Eb5:1 G4*:8 r:4 |"
                    "r:4 Ab4':1 C5':1 Eb5:2 Ab5!:5 G5:1 Eb5:2 | F5:6 D5:1 C5:1 Bb4*:6 r:2", L, throw=0xC0, words=hum)
    theme_b = sing(b, "Ab5!:6 G5:1 F5:1 C5:4 r:2 F5:1 G5:1 | Eb5:1 D5:1 C5:6 r:2 C5':1 Eb5':1 G5:4 |"
                      "F5:3 Ab5:1 Db6!:8 C6:1 Ab5:1 F5:2 | B5:3 D6:1 B5:2 G5*:8 r:2", L, throw=0xC0, words=OPEN)
    drops, drops_b = wet(b, drops, ech=0x80, rvb=(0x60, 0xA0)), wet(b, drops_b, ech=0xA0, rvb=(0xA0, 0x60))
    rim = wet(b, rim, ech={24: 0x80, 32: 0, 58: 0xA0}, rvb=0x58)
    snare, fill = wet(b, snare, rvb={0: 0x58, 60: 0xB0}, ech=0), wet(b, fill, rvb=(0x58, 0x58, 0xC0), ech=0)

    # the theme with no beat under it; then the watch begins
    b.section(1, lead=theme, pluck=drops, **pad)
    b.section(2, seq=seq(watch, 0x40, 0x60), pluck=drops, kick=kick, snare=rim, hat=hat, **pad)
    b.section(2, seq=seq(watch, 0x50, 0x68), kick=kick, snare=rim, hat=hat, lead=theme, **pad)
    b.section(1, seq=seq(turn, 0x60, 0x90), kick=kick, snare=fill, hat=hat, lead=theme_b, **pad_b)
    b.section(2, seq=seq(watch, 0x60, 0x80), kick=kick, snare=[snare, fill], hat=hat, pluck=drops, lead=theme, **pad)
    b.section(1, pluck=drops_b, **pad_b)
    b.section(1, seq=seq(watch, 0x18, 0x60), pluck=drops, snare=rim)
    b.section(2, seq=seq(watch, 0x60, 0x80), kick=kick, snare=[snare, fill], hat=hat, pluck=drops, lead=theme, **pad)
    b.section(1, seq=seq(turn, 0x68, 0xA0), kick=kick, snare=fill, hat=hat, lead=theme_b, pluck=drops_b, **pad_b)
    b.section(1, seq=seq(watch, 0x80, 0x28), kick=kick, snare=rim, hat=hat, **pad)
    return b.save("13_night_stakeout.json")


# --- 14 and 15: for driving ----------------------------------------------------------------------------
# The first is a bright, fast funk rock with a popping bass and a lead in thirds.
# The second is Latin fusion on FM keys, major sevenths, congas and a brass tune over them.

def under(text: str, scales: list[tuple]) -> str:
    """below(), with each bar's own scale: (its notes, degrees down)."""
    return " | ".join(below(bar, *scale) for bar, scale in zip(text.split("|"), scales, strict=True))


# --- 14. Azure Circuit: fast funk rock, E major -------------------------------------------------------------

def azure_circuit() -> Path:
    b = Builder("Azure Circuit", 156, ["KICK", "SNARE", "HAT", "BASS", "ORGAN", "PAD", "LEAD", "HARM"])
    K = b.inst(0, "KICK", 3, volume=0.94, decay=0.22, p1=5.5, p2=0.02)
    S = b.inst(1, "SNARE", 4, volume=0.6, decay=0.17, cutoff=0.88, p1=0.68, reverb=0.24)
    H = b.inst(2, "HAT", 5, volume=0.22, decay=0.04, pan=0.2)
    CR = b.inst(3, "CRASH", 5, volume=0.26, decay=0.9, pan=-0.15, reverb=0.2)
    B = b.inst(4, "POPBASS", 2, volume=0.48, decay=0.22, sustain=0.3, release=0.04, p1=1.0, p2=2.8, reverb=0.02)
    O = b.inst(5, "ORGAN", 0, volume=0.16, decay=0.16, sustain=0.5, release=0.05, cutoff=0.66, p1=0.35, pan=-0.35, detune=0.24, reverb=0.24)
    P = b.inst(6, "STRINGS", 6, volume=0.24, attack=0.08, decay=0.8, sustain=0.8, release=0.3, cutoff=0.55, p1=0.9, pan=0.3, detune=0.54, reverb=0.44)
    L = b.inst(7, "BRASSLD", 1, volume=0.62, attack=0.009, decay=0.35, sustain=0.64, release=0.12, cutoff=0.6, reso=0.15, p2=0.25,
               detune=0.3, reverb=0.32, vibrato=0.5)
    M = b.inst(8, "BRASSHM", 1, volume=0.38, attack=0.012, decay=0.35, sustain=0.6, release=0.12, cutoff=0.55, reso=0.1, p2=0.2,
               pan=0.25, detune=0.34, reverb=0.34, vibrato=0.4)

    k1, k2 = b.drums("X..x..x.X.x.....", "C-2", K), b.drums("X..x..x.X.x...x.", "C-2", K)
    kick = b.chain([k1, k2, k1, k2])
    s = b.drums("....X..g.g..X..g", "D-3", S)
    snare, fill = b.chain([s] * 4), b.chain([s] * 3 + [b.drums("....X.xxX.xxXxXX", "D-3", S)])
    h = b.drums("x.o.x.oox.o.x.oo", "F#6", H)
    crash = b.phrase({0: ("C-6", 0x7F, CR), **{i: ("F#6", 0x50, H) for i in range(4, 16, 2)}})
    hat, hat_crash = b.chain([h] * 4), b.chain([crash, h, h, h])

    pop = [(0, 0, 0x7F), (2, 0, 0x50), (3, 12, 0x74), (4, None), (6, 0, 0x70), (7, 12, 0x60), (8, 0, 0x78), (9, None), (10, 7, 0x68),
           (11, 12, 0x70), (12, None), (13, 0, 0x58), (14, 10, 0x60), (15, 12, 0x68)]
    drive = [(i, 12 if i in (6, 14) else 0, 0x7F if i % 8 == 0 else 0x60) for i in range(0, 16, 2)]
    # (bass, organ chords, string chords)
    parts = {"theme": ("E1 D1 A1 B1", "E4 D4 A3 B3", "E3 D3 A3 B3"),
             "answer": ("C#2 A1 F#1 B1", "C#4m A3 F#3m B3", "C#4m A3 F#3m B3"),
             "lift": ("C2 D2 E2 E1", "C4 D4 E4 E4", "C4 D4 E4 E4")}
    major, flat7, turn = ("E F# G# A B C# D#",), ("E F# G# A B C# D",), ("G A B C D E F#",)

    def band(name: str, line: list, cut: str) -> dict:
        low, chords, held = parts[name]
        return {"bass": bars(b, low.split(), line, B), "organ": stabs(b, chords, cut, O), "pad": stabs(b, held, "x.............=.", P)}

    def lead(text: str, scales: list[tuple]) -> dict:
        return {"lead": sing(b, text, L), "harm": second(b, text, M, scales, 0x50)}

    a1 = lead("r:2 B4':1 E5':1 G#5:3 F#5:1 E5:2 B5!:6 | A5:1 F#5:3 D5:4 r:2 D5':1 F#5':1 A5:4 |"
              "C#6:3 B5:1 A5:2 E5:4 r:2 A5:1 B5:1 C#6:2 | D#6!:3 C#6:1 B5:2 F#5*:8 r:2", [major, flat7, flat7, major])
    a2 = lead("r:2 B4':1 E5':1 G#5:3 B5:1 E6!:6 D#6:1 C#6:1 | D6:3 A5:1 F#5:4 r:2 A5:1 D6:1 F#6:4 |"
              "E6^:4 C#6:1 A5:1 E5:2 A5:1 C#6:1 E6:6 | D#6:1 E6:1 F#6!:4 D#6:2 B5*:6 r:2", [major, flat7, flat7, major])
    # the same words twice, a step higher, and a different end each time
    answer = lead("G#5':1 G#5':1 r:1 G#5:2 E5:1 C#5:5 r:1 E5:1 G#5:3 | C#6!:5 B5:1 A5:2 E5:6 r:2 |"
                  "A5':1 A5':1 r:1 A5:2 F#5:1 C#5:5 r:1 F#5:1 A5:3 | D#6!:5 C#6:1 B5:2 F#5:4 B5:1 D#6:1 F#6:2", [("C# E G#", 1)] + [major] * 3)
    lift = lead("G6!:5 E6:1 C6:2 r:2 E6:1 G6:1 E6:4 | F#6:5 D6:1 A5:2 r:2 D6:1 F#6:1 A6:4 | G#6!:12 r:4 |"
                "r:4 E5':1 G#5':1 B5':1 r:1 C#6:1 B5:1 G#5:2 E6*:4", [turn, flat7, major, major])
    snare, fill = wet(b, snare, rvb={0: 0x40, 60: 0x90}, ech=0), wet(b, fill, rvb=(0x40, 0x40, 0xB0), ech=0)
    chop = "..x=x=.x=.x=.x=."
    theme, reply, up = band("theme", pop, chop), band("answer", drive, chop), band("lift", drive, "x=.x=.x=x=.x=.x=")
    for part, ech in ((theme, (0, 0x40)), (reply, 0x40), (up, (0x40, 0x80))):
        part["organ"] = wet(b, part["organ"], ech=ech)
    drums = dict(kick=kick, hat=[hat_crash, hat])

    # flat out from the line
    b.section(1, snare=snare, **reply, **answer, **drums)
    b.section(1, snare=fill, **up, **lift, **drums)
    for again in range(2):
        for _ in range(1 + again):
            b.section(1, snare=snare, **theme, **a1, **drums)
            b.section(1, snare=fill, **theme, **a2, **drums)
        b.section(1, snare=snare, **reply, **answer, **drums)
        b.section(1, snare=fill, **up, **lift, **drums)
        b.section(2, snare=[snare, fill], **theme, **drums)
        if not again:                       # a breath: bass, strings and the cymbal
            b.section(2, hat=hat, kick=[b.rest_chain, kick], snare=[b.rest_chain, fill], bass=reply["bass"], pad=reply["pad"], **answer)
    return b.save("14_azure_circuit.json")


# --- 15. Palm Coast Run: Latin fusion, C major ---------------------------------------------------------------

def palm_coast_run() -> Path:
    b = Builder("Palm Coast Run", 146, ["KICK", "SNARE", "PERC", "BASS", "KEYS", "NYLON", "LEAD", "HARM"])
    K = b.inst(0, "KICK", 3, volume=0.9, decay=0.22, p1=4.5, p2=0.02)
    S = b.inst(1, "SNARE", 4, volume=0.5, decay=0.15, cutoff=0.9, p1=0.62, reverb=0.22)
    R = b.inst(2, "RIM", 4, volume=0.36, decay=0.06, cutoff=0.9, p1=0.42, reverb=0.24)
    T = b.inst(3, "SHAKER", 5, volume=0.16, attack=0.006, decay=0.05, pan=0.25)
    C = b.inst(4, "CONGA", 3, volume=0.42, decay=0.17, p1=0.35, p2=0.015, pan=-0.3, reverb=0.22)
    B = b.inst(5, "FMBASS", 2, volume=0.5, decay=0.3, sustain=0.34, release=0.05, p1=1.0, p2=2.0, reverb=0.02)
    Y = b.inst(6, "FMKEYS", 2, volume=0.18, decay=0.7, sustain=0.1, release=0.12, p1=1.0, p2=1.2, pan=-0.3, detune=0.16, reverb=0.3)
    X = b.inst(7, "NYLON", 1, volume=0.42, attack=0.001, decay=0.2, release=0.12, cutoff=0.4, reso=0.25, p2=0.55, pan=0.35, detune=0.1, reverb=0.3)
    L = b.inst(8, "BRASSLD", 1, volume=0.46, attack=0.01, decay=0.4, sustain=0.7, release=0.12, cutoff=0.58, reso=0.15, p2=0.3, detune=0.3, reverb=0.34, vibrato=0.5)
    M = b.inst(9, "BRASSHM", 1, volume=0.28, attack=0.014, decay=0.4, sustain=0.64, release=0.12, cutoff=0.54, reso=0.1, p2=0.25, pan=0.25, detune=0.34, reverb=0.4, vibrato=0.4)

    kick = b.chain([b.drums("X..xX..xX..xX..x", "C-2", K)] * 4)
    s = b.drums("....X..g..g.X..g", "D-3", S)
    snare = b.chain([s] * 4)
    fill = b.chain([s] * 3 + [b.drums("X..X..X.xxX.XxXX", "D-3", S)])
    clave = [b.drums("x..x..x.....x...", "A-4", R), b.drums("....x...x..x..x.", "A-4", R)]
    rim = b.chain(clave * 2)
    # shaker and two congas on one track
    p = b.phrase({**{i: ("C-7", 0x68 if i % 4 == 0 else 0x38, T) for i in (0, 1, 4, 5, 8, 9, 12, 13)},
                  2: ("G-3", 0x50, C), 6: ("G-3", 0x70, C), 7: ("G-3", 0x48, C), 10: ("G-3", 0x50, C), 14: ("C-3", 0x78, C), 15: ("C-3", 0x58, C)})
    perc = b.chain([p] * 4)

    tumble = [(0, 0, 0x7F), (3, 7, 0x60), (5, None), (6, 12, 0x70), (7, None), (8, 0, 0x74), (10, None), (11, 7, 0x60), (12, 12, 0x70),
              (13, None), (14, 0, 0x68)]
    # The keys leave the root to the bass: A minor over F is F's major seventh.
    # (bass, keys' chords, the guitar's notes)
    parts = {"theme": ("F1 G1 E1 A1", "A3m E4m G3 C4", "A4 C5 E5 | B4 D5 G5 | B4 D5 G5 | C5 E5 G5"),
             "hill": ("D2 G1 C2 A1", "F4 G4 E4m A3", "A4 C5 F5 | B4 D5 G5 | B4 E5 G5 | A4 C#5 E5"),
             "sea": ("Bb1 A1 G1 C2", "D4m C4 Bb3 C4", "A4 D5 F5 | G4 C5 E5 | Bb4 D5 F5 | G4 C5 E5")}

    def band(name: str, cut: str = "x.=x=.x=..x=x=..") -> dict:
        low, chords, picked = parts[name]
        return {"bass": bars(b, low.split(), tumble, B), "keys": stabs(b, chords, cut, Y),
                "nylon": ostinato(b, picked, "0.12.02.1.20.12.", X)}

    c_major, f_major = ("C D E F G A B",), ("F G A Bb C D E",)

    def lead(text: str, scales: list[tuple]) -> dict:
        return {"lead": sing(b, text, L), "harm": second(b, text, M, scales, 0x50)}

    a1 = lead("r:2 A4':1 C5':1 E5:4 D5:1 C5:1 A4:2 C5:1 E5:3 | D5:1 B4:3 G4:4 r:2 B4:1 D5:1 G5:4 |"
              "B5!:5 A5:1 G5:2 E5:2 r:2 D5:1 E5:1 G5:2 | A5:1 G5:1 E5:4 C5:2 A4*:6 r:2", [c_major] * 4)
    a2 = lead("r:2 A4':1 C5':1 E5:4 G5:1 A5:1 C6!:6 | B5:3 A5:1 G5:2 D5:4 r:2 G5:1 A5:1 B5:2 |"
              "D6^:4 B5:1 G5:1 E5:4 G5:1 B5:1 D6:4 | C6:1 B5:1 A5:2 r:1 E6!:5 C6*:4 r:2", [c_major] * 4)
    hill = lead("F5:3 A5:1 D6!:6 C6:1 A5:1 F5:4 | B5:5 A5:1 G5:2 D5:4 r:2 F5:1 G5:1 |"
                "E5':1 G5':1 r:1 B5:5 G5:1 E5:1 C5:2 E5:4 | C#6!:3 B5:1 A5:2 G5:4 E5*:4 r:2", [c_major] * 3 + [("A C# E G", 1)])
    sea = lead("D6!:7 C6:1 A5:2 F5:6 | E5:1 G5:1 C6:6 r:2 A5:1 G5:1 E5:4 |"
               "Bb5:5 A5:1 G5:2 D5:4 F5:1 A5:1 Bb5:2 | G5:1 A5:1 G5:2 E5*:8 r:4", [("D F A", 1)] + [f_major] * 3)
    snare, fill = wet(b, snare, rvb={0: 0x38, 60: 0x90}, ech=0), wet(b, fill, rvb=(0x38, 0x38, 0xA0), ech=0)
    rim = wet(b, rim, rvb=0x40, ech={28: 0x60, 32: 0, 60: 0x90})
    theme, climb, calm = band("theme"), band("hill"), band("sea", "x.............=.")
    for part, ech in ((theme, 0x10), (climb, (0x10, 0x50)), (calm, 0x90)):
        part["nylon"], part["keys"] = wet(b, part["nylon"], ech=ech), wet(b, part["keys"], ech=ech)
    drums = dict(kick=kick, perc=perc)

    # the hill first, with the horns
    b.section(2, snare=[snare, fill], **climb, **hill, **drums)
    b.section(2, snare=[snare, fill], **theme, **drums)
    for again in range(2):
        b.section(1, snare=snare, **theme, **a1, **drums)
        b.section(1, snare=fill, **theme, **a2, **drums)
        b.section(2, snare=[snare, fill], **climb, **hill, **drums)
        b.section(1, snare=snare, **theme, **a1, **drums)
        b.section(1, snare=fill, **theme, **a2, **drums)
        if not again:                       # the sea comes into view
            b.section(2, snare=rim, perc=perc, **calm, **sea)
            b.section(2, snare=[rim, fill], **theme, **drums)
    b.section(2, snare=[rim, fill], perc=perc, **calm, **sea)
    return b.save("15_palm_coast_run.json")


# --- 16 to 20: a band on a dance floor ------------------------------------------------------------------
# A rock group on a club's four to the
# floor, minor keys, sung lines that hammer one note, folk song scales, sections
# that build a layer at a time, a chorus of voices.

def sweep(b: Builder, roots: str, line: tuple, inst: int, first: int, last: int) -> int:
    """Each bar's root under a figure of 16 (semitones up, None a gap), the
    filter moving from first to last (CUT) across the four bars."""
    return steps(b, {bar * 16 + i: (note(root) + up, 0x78 if i % 4 == 0 else 0x50, inst, ("C", first + (last - first) * (bar * 16 + i) // 63))
                     for bar, root in enumerate(roots.split()) for i, up in enumerate(line) if up is not None})


def sung(b: Builder, text: str, lead: int, harm: int, scales: list[tuple], words: tuple = OPEN) -> dict:
    """The LEAD and VOICES tracks: a tune, and the same lower by each bar's scale."""
    return {"lead": sing(b, text, lead, throw=0xC0, words=words), "voices": second(b, text, harm, scales, 0x54)}


FLOOR = "X...X...X...X..."


# --- 16. Midnight Current: dance rock, A minor ----------------------------------------------------------------

def midnight_current() -> Path:
    b = Builder("Midnight Current", 128, ["KICK", "SNARE", "HAT", "BASS", "GUITAR", "SEQ", "LEAD", "VOICES"])
    K = b.inst(0, "KICK", 3, volume=0.94, decay=0.27, p1=6.0, p2=0.02)
    S = b.inst(1, "SNARE", 4, volume=0.54, decay=0.17, cutoff=0.86, p1=0.7, reverb=0.22)
    H = b.inst(2, "HAT", 5, volume=0.2, decay=0.035, pan=0.2)
    O = b.inst(3, "OPENHAT", 5, volume=0.22, decay=0.14, pan=0.2)
    B = b.inst(4, "OCTBASS", 1, volume=0.52, decay=0.2, sustain=0.4, release=0.04, cutoff=0.42, reso=0.3, p2=0.3, detune=0.12, reverb=0.02)
    G = b.inst(5, "CUTGTR", 0, volume=0.16, decay=0.1, sustain=0.1, release=0.04, cutoff=0.74, reso=0.15, p1=0.22, pan=-0.4, detune=0.14, reverb=0.18)
    Q = b.inst(6, "SEQ", 1, volume=0.5, decay=0.13, sustain=0.1, release=0.05, cutoff=0.5, reso=0.45, p2=0.2, pan=0.4, detune=0.2, reverb=0.3)
    L = b.inst(7, "VOXLEAD", 7, volume=0.62, attack=0.009, decay=0.5, sustain=0.74, release=0.12, cutoff=0.5, reso=0.35, p1=0.12, p2=0.35, detune=0.3, reverb=0.34, vibrato=0.4)
    V = b.inst(8, "VOICES", 6, volume=0.5, attack=0.03, decay=0.5, sustain=0.74, release=0.2, cutoff=0.54, p1=0.9, pan=0.2, detune=0.54, reverb=0.5)

    kick = b.chain([b.drums(FLOOR, "C-2", K)] * 4)
    s = b.drums("....X.......X...", "D-3", S)
    snare, fill = b.chain([s] * 4), b.chain([s] * 3 + [b.drums("X.X.X.X.XXXXXXXX", "D-3", S)])
    h = b.phrase({i: ("F#6", v, x) for i, v, x in [(0, 0x38, H), (2, 0x74, O), (4, 0x38, H), (6, 0x74, O), (8, 0x38, H), (10, 0x74, O),
                                                    (12, 0x38, H), (14, 0x74, O), (15, 0x30, H)]})
    hat = b.chain([h] * 4)
    octaves = [(i, 12 if i % 4 == 2 else 0, 0x7F if i % 8 == 0 else 0x60) for i in range(0, 16, 2)] + [(15, 7, 0x48)]
    arch = (0, None, 12, 7, None, 12, 0, None, 15, None, 12, 7, None, 12, 7, None)
    low = {"verse": "A1 A1 F1 G1", "chorus": "F1 G1 E1 A1"}
    chords = {"verse": "A3m A3m F3 G3", "chorus": "F3 G3 E3m A3m"}
    bass = {k: bars(b, v.split(), octaves, B) for k, v in low.items()}
    cut = {k: stabs(b, v, "..x=x=.x=.x=x=o=", G) for k, v in chords.items()}
    seq = [sweep(b, "A3 A3 A3 A3", arch, Q, a, z) for a, z in ((0x50, 0x70), (0x70, 0x98), (0x98, 0xB8))]

    v1 = ("A4':1 A4':1 r:1 A4:2 C5:1 B4:1 A4:1 G4:4 r:2 E4:1 G4:1 | A4':1 A4':1 r:1 A4:2 E5!:5 D5:1 C5:1 A4:2 r:2 |"
          "C5':1 C5':1 r:1 C5:2 D5:1 C5:1 A4:1 F4:4 r:2 A4:1 C5:1 | D5:3 B4:1 G4*:8 r:4")
    v2 = ("E5':1 E5':1 r:1 E5:2 G5:1 E5:1 D5:1 C5:4 r:2 A4:1 C5:1 | E5':1 E5':1 r:1 E5:2 A5!:5 G5:1 E5:1 C5:2 r:2 |"
          "A5:3 G5:1 F5:2 C5:4 r:2 F5:1 G5:1 A5:2 | B5^:4 A5:1 G5:1 D5*:8 r:2")
    verse = [sing(b, x, L, words=DARK) for x in (v1, v2)]
    c1 = sung(b, "A5!:6 G5:1 F5:1 C5:4 r:2 F5:1 A5:1 | B5:6 A5:1 G5:1 D5:4 r:2 G5:1 B5:1 |"
                 "D6^:4 B5:1 G5:1 E5:2 r:2 E5':1 G5':1 B5:4 | C6:3 B5:1 A5:2 E5*:8 r:2", L, V, [("C D E F G A B",)] * 4)
    c2 = sung(b, "A5!:6 G5:1 F5:1 C6:4 r:2 A5:1 C6:1 | D6:6 C6:1 B5:1 G5:4 r:2 B5:1 D6:1 |"
                 "E6!:5 D6:1 B5:2 G5:2 B5:1 D6:1 E6:4 | C6^:4 B5:1 A5*:9 r:2", L, V, [("C D E F G A B",)] * 4)
    held = [rhythm(b, x, "x.............=.", V) for x in (["E4", "E4", "C4", "D4"], ["C4", "D4", "E4", "E4"])]

    snare, fill = wet(b, snare, rvb={0: 0x38, 60: 0xA0}, ech=0), wet(b, fill, rvb=(0x38, 0x38, 0xB0), ech=0)
    cut = {"verse": wet(b, cut["verse"], ech=(0, 0x60)), "chorus": wet(b, cut["chorus"], ech=0x20)}
    seq = [wet(b, x, ech=e) for x, e in zip(seq, ((0x90, 0x60), 0x60, (0x40, 0x80)))]

    # the chorus over the kick alone; the band answers
    b.section(1, kick=kick, **c1)
    b.section(1, kick=kick, hat=hat, snare=fill, bass=bass["chorus"], guitar=cut["chorus"], seq=seq[2])
    for again in range(2):
        b.section(2, kick=kick, hat=hat, snare=snare, bass=bass["verse"], guitar=cut["verse"], lead=verse, **({"voices": held[0]} if again else {}))
        b.section(1, voices=held[1], seq=seq[1], bass=b.chain([b.rest] * 4), snare=fill, kick=kick)
        for _ in range(1 + again):
            b.section(1, kick=kick, hat=hat, snare=snare, bass=bass["chorus"], guitar=cut["chorus"], **c1)
            b.section(1, kick=kick, hat=hat, snare=fill, bass=bass["chorus"], guitar=cut["chorus"], **c2)
        b.section(2, kick=kick, hat=hat, snare=snare, bass=bass["verse"], guitar=cut["verse"], seq=[seq[1], seq[2]])
    b.section(1, seq=seq[0], kick=kick, voices=held[0])
    return b.save("16_midnight_current.json")


# --- 17. Lantern River: a folk song over a club beat, D minor -----------------------------------------------------

def lantern_river() -> Path:
    b = Builder("Lantern River", 120, ["KICK", "TAIKO", "HAT", "BASS", "SHAMI", "ORGAN", "LEAD", "VOICES"])
    K = b.inst(0, "KICK", 3, volume=0.94, decay=0.28, p1=5.5, p2=0.02)
    T = b.inst(1, "TAIKO", 3, volume=0.62, decay=0.5, p1=1.0, p2=0.05, reverb=0.3)
    C = b.inst(2, "CLAP", 4, volume=0.48, decay=0.15, cutoff=0.8, reso=0.15, p1=0.88, reverb=0.3)
    H = b.inst(3, "HAT", 5, volume=0.2, decay=0.04, pan=0.25)
    B = b.inst(4, "BASS", 1, volume=0.52, decay=0.25, sustain=0.4, release=0.05, cutoff=0.38, reso=0.3, p2=0.25, reverb=0.02)
    M = b.inst(5, "SHAMISEN", 1, volume=0.46, attack=0.001, decay=0.16, release=0.08, cutoff=0.5, reso=0.4, p2=0.6, pan=-0.35, detune=0.06, reverb=0.24)
    O = b.inst(6, "ORGAN", 0, volume=0.12, attack=0.02, decay=0.5, sustain=0.7, release=0.15, cutoff=0.58, p1=0.45, pan=0.35, detune=0.3, reverb=0.4)
    L = b.inst(7, "FUE", 0, volume=0.32, attack=0.025, decay=0.4, sustain=0.74, release=0.18, cutoff=0.6, reso=0.1, p1=0.46, detune=0.1, reverb=0.42, vibrato=0.8)
    V = b.inst(8, "VOICES", 7, volume=0.42, attack=0.02, decay=0.5, sustain=0.74, release=0.2, cutoff=0.5, reso=0.3, p1=0.15, p2=0.4, pan=0.15, detune=0.6, reverb=0.5, vibrato=0.3)

    kick = b.chain([b.drums(FLOOR, "C-2", K)] * 4)
    def drum(low: str, clap: str) -> int:
        return b.phrase({i: ("G-1", VEL[x], T) if x in VEL else ("D-3", VEL[y], C)
                         for i, (x, y) in enumerate(zip(low, clap)) if x in VEL or y in VEL})
    fest = [drum("X..x..x.......x.", "....x.......x..."), drum("X..x..x...x.x.xx", "....x...........")]
    taiko = b.chain(fest * 2)
    alone = b.chain([b.drums("X..x..x...x...x.", "G-1", T)] * 3 + [b.drums("X..x..x.x.xxXxXX", "G-1", T)])
    hat = b.chain([b.drums("o.x.o.x.o.x.o.xo", "F#6", H)] * 4)
    pump = [(0, None), (2, 0, 0x70), (4, None), (6, 0, 0x70), (8, None), (10, 0, 0x70), (12, None), (14, 12, 0x68), (15, 7, 0x50)]
    bass_a, bass_b = bars(b, ["D2", "C2", "Bb1", "C2"], pump, B), bars(b, ["Bb1", "C2", "A1", "D2"], pump, B)
    wash = "x.............=."
    organ_a, organ_b = stabs(b, "D3m C3 Bb2 C3", wash, O), stabs(b, "Bb2 C3 A2m D3m", wash, O)
    pick = "0.1200.10.12.21."
    shami_a = ostinato(b, "D4 A4 D5 | C4 G4 C5 | D4 F4 D5 | C4 G4 C5", pick, M)
    shami_b = ostinato(b, "D4 F4 D5 | C4 G4 C5 | C4 A4 E5 | D4 A4 D5", pick, M)
    dm, c, bb, am = ("D F A", 1), ("C E G", 1), ("Bb D F", 1), ("A C E", 1)

    a1 = ("A4:1 D5:5 F5:1 G5:1 A5:4 G5:1 F5:1 D5:2 | G5:3 F5:1 D5:2 C5*:6 r:2 C5:1 D5:1 |"
          "F5:1 G5:1 F5:4 D5:2 r:2 D5':1 F5':1 Bb4:4 | C5:3 D5:1 F5~:1 G5*:9 r:2")
    a2 = ("A5:1 D6!:5 C6:1 A5:1 G5:4 A5:1 C6:1 A5:2 | G5:3 A5:1 G5:1 E5:1 C5*:6 r:2 G5:1 A5:1 |"
          "D6:5 C6:1 A5:2 F5:4 r:2 F5:1 G5:1 | A5^:4 G5:1 F5~:1 G5*:8 r:2")
    verse = [sing(b, x, L) for x in (a1, a2)]
    c1 = ("D6!:7 C6:1 Bb5:2 F5:4 r:2 | E5':1 G5':1 r:1 C6:5 A5:1 G5:1 E5:4 r:2 |"
          "A5:3 C6:1 E6!:6 D6:1 C6:1 A5:4 | F5:1 G5:1 A5:2 D5*:10 r:2")
    c2 = ("D6!:7 C6:1 Bb5:2 F5:4 r:2 | E5':1 G5':1 r:1 C6:5 D6:1 E6:1 G6!:4 r:2 |"
          "E6:3 D6:1 C6:2 A5:4 C6:1 D6:1 E6:4 | F6!:3 E6:1 D6*:10 r:2")
    chorus = [sung(b, x, L, V, [bb, c, am, dm], words=()) for x in (c1, c2)]
    call = rhythm(b, ["D4", "E4", "D4", "E4"], "x.....x.....=...", V)
    call = wet(b, call, cut=(0x50, 0xC0), ech=(0x20, 0xA0))        # "oh" to "eh"
    chorus = [{**x, "voices": wet(b, x["voices"], cut=(0x80, 0x60))} for x in chorus]
    taiko, alone = wet(b, taiko, rvb=0x40), wet(b, alone, rvb=(0x40, 0xC0))
    shami_a, shami_b = wet(b, shami_a, ech=(0x10, 0x60)), wet(b, shami_b, ech=0x20)

    # drums and voices call, as at a festival
    b.section(1, kick=kick, taiko=alone, shami=shami_a, voices=call)
    for again in range(2):
        b.section(2, kick=kick, taiko=taiko, hat=hat, bass=bass_a, organ=organ_a, lead=verse, shami=shami_a)
        for _ in range(1 + again):
            b.section(1, kick=kick, taiko=taiko, hat=hat, bass=bass_b, organ=organ_b, shami=shami_b, **chorus[0])
            b.section(1, kick=kick, taiko=taiko, hat=hat, bass=bass_b, organ=organ_b, shami=shami_b, **chorus[1])
        b.section(1, kick=kick, taiko=taiko, hat=hat, bass=bass_a, shami=shami_a, voices=call)
        if not again:                       # the flute alone, across the water
            b.section(1, lead=wet(b, verse[0], ech=0x90), organ=organ_a)
            b.section(1, taiko=alone, voices=call, organ=organ_a)
    b.section(1, kick=kick, taiko=taiko, hat=hat, bass=bass_a, shami=shami_a, voices=call)
    return b.save("17_lantern_river.json")


# --- 18. Deep Tank: minimal techno, a layer at a time, C minor -----------------------------------------------------

def deep_tank() -> Path:
    b = Builder("Deep Tank", 125, ["KICK", "CLAP", "HAT", "BASS", "BLIP", "SEQ", "CHORD", "VOICES"])
    K = b.inst(0, "DEEPKICK", 3, volume=1.0, decay=0.36, p1=5.0, p2=0.025)
    C = b.inst(1, "CLAP", 4, volume=0.42, decay=0.16, cutoff=0.78, reso=0.15, p1=0.9, reverb=0.34)
    H = b.inst(2, "HAT", 5, volume=0.18, decay=0.03, pan=0.25)
    O = b.inst(3, "OPENHAT", 5, volume=0.2, decay=0.18, pan=0.25)
    B = b.inst(4, "SUBBASS", 2, volume=0.5, decay=0.22, sustain=0.4, release=0.05, p1=1.0, p2=1.2, reverb=0.02)
    P = b.inst(5, "DROPLET", 6, volume=0.84, attack=0.001, decay=0.09, release=0.06, cutoff=0.4, reso=0.5, p1=0.5, p2=0.5, pan=-0.45, detune=0.34, reverb=0.5)
    Q = b.inst(6, "SEQ", 1, volume=0.36, decay=0.15, sustain=0.1, release=0.05, cutoff=0.4, reso=0.6, p2=0.2, pan=0.3, detune=0.12, reverb=0.24)
    D = b.inst(7, "DUBCHORD", 6, volume=0.9, attack=0.002, decay=0.2, release=0.2, cutoff=0.5, reso=0.25, p1=0.9, p2=0.3, pan=-0.15, detune=0.54, reverb=0.6)
    V = b.inst(8, "VOICES", 7, volume=0.66, attack=0.03, decay=0.8, sustain=0.8, release=0.4, cutoff=0.4, reso=0.35, p1=0.2, p2=0.3, detune=0.5, reverb=0.54, vibrato=0.4)

    kick = b.chain([b.drums(FLOOR, "C-2", K)] * 4)
    drop = b.chain([b.drums(FLOOR, "C-2", K)] * 3 + [b.drums("X...X...X.......", "C-2", K)])
    c = b.drums("....X.......X...", "D-3", C)
    clap, roll = b.chain([c] * 4), b.chain([c, c, b.drums(FLOOR, "D-3", C), b.drums("X.X.X.X.XXXXXXXX", "D-3", C)])
    tick = b.chain([b.drums("o.ooo.ooo.ooo.oo", "F#6", H)] * 4)
    hat = b.chain([b.phrase({i: ("F#6", 0x78, O) if i % 4 == 2 else ("F#6", 0x40, H) for i in range(16) if i % 4 != 1})] * 4)
    still, moving = "C2 C2 Ab1 Bb1", "F1 C2 Ab1 Bb1"
    sub = [(0, None), (2, 0, 0x78), (3, 0, 0x50), (5, None), (6, 0, 0x70), (8, None), (10, 0, 0x78), (11, 12, 0x50), (12, None), (14, 0, 0x68)]
    bass, bass_b = bars(b, still.split(), sub, B), bars(b, moving.split(), sub, B)
    # three against four: the bubbles take three bars' worth to come round
    drops = steps(b, {i: (note(("G5", "C6", "Eb5", "D5")[i // 3 % 4]), 0x68 if i % 4 == 0 else 0x44, P) for i in range(0, 48, 3)}
                  | {i: (note(("G5", "C6", "Bb5", "F5")[i // 3 % 4]), 0x50, P) for i in range(48, 64, 3)})
    line = (0, 0, 12, None, 0, 7, None, 0, 12, 0, None, 7, 0, None, 12, 7)
    def seq(a: int, z: int, roots: str = "C3 C3 Ab2 Bb2") -> int:
        return sweep(b, roots, line, Q, a, z)
    dub, dub_b = (stabs(b, x, "...x=.....x=....", D) for x in ("C4m C4m Ab3 Bb3", "F3m C4m Ab3 Bb3"))
    hum = (0x40, 0x70, 0x98, 0x58)
    theme = sing(b, "G4':1 G4':1 r:1 C5:9 Bb4:1 G4:1 r:2 | r:4 Eb5:8 D5:1 C5*:3 |"
                    "C5:3 Eb5:1 Ab4*:8 r:4 | F5!:6 D5:1 C5:1 Bb4*:6 r:2", V, throw=0xD0, words=hum)
    theme_b = sing(b, "Ab4':1 C5':1 r:1 F5:9 Eb5:1 C5:1 r:2 | G5:6 Eb5:1 D5:1 C5*:6 r:2 |"
                      "Eb5:3 C5:1 Ab4:4 r:2 C5:1 Eb5:1 Ab5!:4 | F5:3 D5:1 Bb4*:10 r:2", V, throw=0xD0, words=hum)
    # the echo is an instrument here: chords, drops and claps are played into it
    drops = wet(b, drops, ech=(0x40, 0xB0), rvb=(0x60, 0xB0))
    dub, dub_b = wet(b, dub, ech=(0x60, 0xC0), cut=(0x68, 0x98)), wet(b, dub_b, ech=(0xC0, 0x80), cut=(0x98, 0x70))
    clap, roll = wet(b, clap, rvb=0x58, ech={28: 0x90, 32: 0, 60: 0xC0}), wet(b, roll, rvb=(0x58, 0xC0), ech=0)

    b.section(1, blip=drops)
    b.section(2, blip=drops, kick=kick, hat=[b.rest_chain, tick])
    b.section(2, blip=drops, kick=kick, hat=tick, bass=bass, clap=[b.rest_chain, clap])
    b.section(2, kick=kick, hat=tick, bass=bass, clap=clap, seq=[seq(0x20, 0x40), seq(0x40, 0x60)])
    b.section(2, kick=[kick, drop], hat=hat, bass=bass, clap=[clap, roll], seq=[seq(0x60, 0x70), seq(0x70, 0x90)], chord=dub)
    b.section(2, kick=kick, hat=hat, bass=[bass, bass_b], clap=clap, chord=[dub, dub_b], blip=drops, voices=[theme, theme_b])
    b.section(1, chord=dub, voices=theme, blip=drops)
    b.section(1, chord=dub_b, voices=theme_b, clap=roll, seq=seq(0x20, 0x90, "F2 C3 Ab2 Bb2"))
    b.section(4, kick=kick, hat=hat, bass=[bass, bass_b], clap=[clap, clap, clap, roll], chord=[dub, dub_b], voices=[theme, theme_b],
              seq=[seq(0x80, 0x98), seq(0x98, 0x80, "F2 C3 Ab2 Bb2")])
    b.section(2, kick=kick, hat=tick, bass=bass, clap=clap, seq=[seq(0x80, 0x50), seq(0x50, 0x20)])
    b.section(1, kick=kick, blip=drops)
    return b.save("18_deep_tank.json")


# --- 19. Television Gold: disco from an old song show, G major --------------------------------------------------------

def television_gold() -> Path:
    b = Builder("Television Gold", 132, ["KICK", "SNARE", "HAT", "BASS", "GUITAR", "STRINGS", "LEAD", "VOICES"])
    K = b.inst(0, "KICK", 3, volume=0.92, decay=0.23, p1=5.0, p2=0.02)
    S = b.inst(1, "SNARE", 4, volume=0.56, decay=0.18, cutoff=0.84, p1=0.7, reverb=0.24)
    H = b.inst(2, "HAT", 5, volume=0.18, decay=0.035, pan=0.2)
    O = b.inst(3, "OPENHAT", 5, volume=0.2, decay=0.15, pan=0.2)
    Z = b.inst(4, "SYNDRUM", 3, volume=0.5, decay=0.3, p1=1.6, p2=0.12, pan=0.2, reverb=0.3)
    B = b.inst(5, "DISCOBAS", 2, volume=0.48, decay=0.22, sustain=0.34, release=0.04, p1=1.0, p2=2.3, reverb=0.02)
    G = b.inst(6, "CUTGTR", 0, volume=0.16, decay=0.09, sustain=0.1, release=0.03, cutoff=0.78, reso=0.1, p1=0.2, pan=-0.4, detune=0.12, reverb=0.14)
    T = b.inst(7, "STRINGS", 6, volume=0.42, attack=0.03, decay=0.5, sustain=0.74, release=0.2, cutoff=0.6, p1=0.9, pan=0.35, detune=0.5, reverb=0.42, vibrato=0.4)
    L = b.inst(8, "VOXLEAD", 7, volume=0.62, attack=0.009, decay=0.5, sustain=0.74, release=0.12, cutoff=0.5, reso=0.35, p1=0.12, p2=0.35, detune=0.3, reverb=0.34, vibrato=0.4)
    V = b.inst(9, "VOICES", 7, volume=0.4, attack=0.02, decay=0.5, sustain=0.74, release=0.16, cutoff=0.5, reso=0.3, p1=0.15, p2=0.3, pan=-0.2, detune=0.6, reverb=0.44, vibrato=0.4)

    kick = b.chain([b.drums(FLOOR, "C-2", K)] * 4)
    s = b.drums("....X.......X..g", "D-3", S)
    toms = b.phrase({0: ("D-3", 0x7F, S), 3: ("D-3", 0x60, S), 6: ("D-3", 0x7F, S), 8: ("A-3", 0x78, Z), 10: ("A-3", 0x68, Z),
                     12: ("E-3", 0x78, Z), 14: ("C-3", 0x7F, Z)})
    snare, fill = b.chain([s] * 4), b.chain([s] * 3 + [toms])
    hat = b.chain([b.phrase({i: ("F#6", 0x78, O) if i % 4 == 2 else ("F#6", 0x60 if i % 4 == 0 else 0x30, H) for i in range(16) if i % 4 != 3})] * 4)
    walk = [(0, 0, 0x7F), (2, 12, 0x60), (3, 0, 0x50), (4, 0, 0x70), (6, 12, 0x68), (8, 0, 0x7F), (10, 12, 0x60), (11, 7, 0x58),
            (12, 0, 0x70), (14, 12, 0x68), (15, 7, 0x50)]
    # (bass, guitar chords, the strings' long notes)
    parts = {"verse": ("G1 D2 E2 C2", "G3 D4 E3m C4", "D5 A4 B4 C5"), "chorus": ("C2 D2 B1 E2", "C4 D4 B3m E4m", "G5 A5 F#5 G5")}
    def band(name: str) -> dict:
        low, chords, high = parts[name]
        return {"bass": bars(b, low.split(), walk, B), "guitar": stabs(b, chords, "x=xx=.x=x=xx=.x=", G),
                "strings": rhythm(b, high.split(), "x............=..", T)}
    verse, chorus = band("verse"), band("chorus")
    riff = tune(b, "D5:1 E5:1 G5:2 A5:2 B5:4 A5:2 G5:4 | D5:1 E5:1 F#5:2 A5:2 D6:4 B5:2 A5:4 |"
                   "E5:1 G5:1 B5:2 D6:2 E6:4 D6:2 B5:4 | C6:3 B5:3 G5:2 E5:4 r:4", T, 0x68)
    v1 = sing(b, "B4':1 D5':1 r:1 D5:2 E5:1 D5:5 r:1 B4:1 D5:3 | A4:1 D5:5 F#5:1 E5:1 D5:4 A4:2 r:2 |"
                 "G5:3 F#5:1 E5:2 B4:4 r:2 E5:1 F#5:1 G5:2 | E5^:4 D5:1 C5:1 G4*:8 r:2", L, words=DARK)
    v2 = sing(b, "B4':1 D5':1 r:1 G5:2 A5:1 B5!:5 r:1 A5:1 G5:3 | A5:1 F#5:5 D5:1 F#5:1 A5:6 r:2 |"
                 "B5:3 A5:1 G5:2 E5:4 r:2 G5:1 A5:1 B5:2 | C6!:3 B5:1 G5:2 E5*:8 r:2", L, words=DARK)
    key = ("G A B C D E F#",)
    scales = [key, key, ("D E F# A B",), ("E G B", 1)]
    c1 = sung(b, "E5':1 G5':1 r:1 C6!:5 B5:1 A5:1 G5:4 r:2 | F#5':1 A5':1 r:1 D6!:5 C6:1 B5:1 A5:4 r:2 |"
                 "B5:3 D6:1 F#6!:6 D6:1 B5:1 F#5:4 | G5:1 A5:1 B5:2 E5*:10 r:2", L, V, scales)
    c2 = sung(b, "E5':1 G5':1 r:1 C6!:5 B5:1 A5:1 G5:4 r:2 | F#5':1 A5':1 r:1 D6!:5 C6:1 B5:1 A5:4 r:2 |"
                 "D6^:4 B5:1 F#5:1 D5:2 F#5:1 B5:1 D6:6 | G6!:3 F#6:1 E6*:10 r:2", L, V, scales)
    snare, fill = wet(b, snare, rvb={0: 0x40, 60: 0xA0}, ech=0), wet(b, fill, rvb=(0x40, 0x40, 0xA0), ech=0)
    for part, ech in ((verse, (0, 0x50)), (chorus, 0x28)):
        part["guitar"] = wet(b, part["guitar"], ech=ech)
    show = {**verse, "strings": riff}
    drums = dict(kick=kick, hat=hat)

    # curtain up, band and strings together
    b.section(2, snare=[snare, fill], **show, **drums)
    for again in range(2):
        b.section(2, snare=snare, lead=[v1, v2], **({**verse, "strings": b.rest_chain} if not again else verse), **drums)
        for _ in range(1 + again):
            b.section(1, snare=snare, **chorus, **c1, **drums)
            b.section(1, snare=fill, **chorus, **c2, **drums)
        b.section(2, snare=[snare, fill], **show, **drums)
        if not again:                       # guitar, claps and the singers
            b.section(2, kick=kick, snare=[snare, fill], guitar=wet(b, chorus["guitar"], ech=0x90), bass=[b.rest_chain, chorus["bass"]], voices=[c1["voices"], c2["voices"]])
    b.section(1, snare=snare, **chorus, **c1, **drums)
    b.section(1, snare=fill, **chorus, **c2, **drums)
    return b.save("19_television_gold.json")


# --- 20. First Train Home: piano, then the floor, E minor ------------------------------------------------------------------

def first_train_home() -> Path:
    b = Builder("First Train Home", 96, ["KICK", "SNARE", "HAT", "BASS", "PIANO", "PAD", "LEAD", "VOICES"])
    K = b.inst(0, "SOFTKICK", 3, volume=0.88, decay=0.34, p1=4.0, p2=0.03)
    S = b.inst(1, "SNARE", 4, volume=0.46, decay=0.2, cutoff=0.8, p1=0.72, reverb=0.4)
    R = b.inst(2, "CLICK2", 4, volume=0.26, decay=0.04, cutoff=0.92, p1=0.4, pan=-0.2, reverb=0.34)
    H = b.inst(3, "HAT", 5, volume=0.16, decay=0.035, pan=0.25)
    B = b.inst(4, "ROUNDBAS", 2, volume=0.48, decay=0.6, sustain=0.5, release=0.1, p1=1.0, p2=0.8, reverb=0.02)
    P = b.inst(5, "SOFTKEYS", 2, volume=0.26, attack=0.001, decay=0.8, release=0.3, cutoff=0.62, p1=1.0, p2=0.8, pan=-0.2, detune=0.1, reverb=0.42)
    D = b.inst(6, "SUPERPAD", 6, volume=0.25, attack=0.25, decay=1.5, sustain=0.84, release=0.7, cutoff=0.5, p1=0.9, pan=0.3, detune=0.54, reverb=0.54)
    L = b.inst(7, "VOXLEAD", 7, volume=0.5, attack=0.02, decay=0.5, sustain=0.74, release=0.2, cutoff=0.45, reso=0.3, p1=0.2, p2=0.3, detune=0.24, reverb=0.44, vibrato=0.5)
    V = b.inst(8, "VOICES", 7, volume=0.4, attack=0.05, decay=0.6, sustain=0.74, release=0.3, cutoff=0.4, reso=0.25, p1=0.2, p2=0.3, pan=-0.15, detune=0.6, reverb=0.54, vibrato=0.4)

    pulse = b.chain([b.drums("X.........X.....", "C-2", K)] * 4)
    floor = b.chain([b.drums(FLOOR, "C-2", K)] * 4)
    rails = b.chain([b.drums("x.o...x.x.o...xo", "A-4", R)] * 4)      # the train over the joints
    s = b.drums("....X.......X...", "D-3", S)
    snare, fill = b.chain([s] * 4), b.chain([s] * 3 + [b.drums("....X...X.X.XxXX", "D-3", S)])
    hat = b.chain([b.drums("o.xoo.xoo.xoo.xo", "F#6", H)] * 4)
    slow = [(0, 0, 0x78), (6, 0, 0x50), (8, 7, 0x60), (12, 12, 0x58), (15, None)]
    run = [(i, 12 if i % 4 == 2 else 0, 0x78 if i % 8 == 0 else 0x58) for i in range(0, 16, 2)]
    home, away = "C2 G1 D2 E2", "A1 B1 C2 D2"
    piano = ostinato(b, "C4 G4 E5 | B3 G4 D5 | D4 A4 F#5 | E4 B4 G5", "0.12.12.0.12.121", P)
    piano_b = ostinato(b, "C4 A4 E5 | B3 F#4 D5 | C4 G4 E5 | D4 A4 F#5", "0.12.12.0.12.121", P)
    wash = "x.............=."
    pad, pad_b = stabs(b, "C4 G3 D4 E3m", wash, D), stabs(b, "A3m B3m C4 D4", wash, D)
    t1 = ("r:2 E4':1 G4':1 E5!:6 D5:1 C5:1 G4:4 | B4:1 D5:1 B4*:6 r:4 G4:1 B4:1 D5:2 |"
          "F#5:5 E5:1 D5:2 A4:4 r:2 D5:1 E5:1 | G5:3 F#5:1 E5:2 B4*:8 r:2")
    t2 = ("r:2 E4':1 G4':1 E5!:6 G5:1 A5:1 G5:4 | D5:1 G5:1 B5*:6 r:2 A5:1 G5:1 D5:4 |"
          "A5:5 F#5:1 D5:2 F#5:4 r:2 F#5:1 G5:1 | A5:1 G5:3 E5:2 B4*:8 r:2")
    # one figure climbing with the chords
    t3 = ("C5:1 E5:1 A5:6 G5:1 E5:1 C5:4 r:2 | D5:1 F#5:1 B5:6 A5:1 F#5:1 D5:4 r:2 |"
          "G5:1 C6:1 E6!:6 D6:1 C6:1 G5:4 r:2 | F#5:1 A5:1 D6!*:12 r:2")
    solo = [sing(b, x, L, words=DARK) for x in (t1, t2, t3)]
    chords = [("C E G", 1), ("G B D", 1), ("D F# A", 1), ("E G B", 1)]
    full = [sung(b, x, L, V, chords) for x in (t1, t2)]
    rise = sung(b, t3, L, V, [("A C E", 1), ("B D F#", 1), ("C E G", 1), ("D F# A", 1)])
    low, low_run = bars(b, home.split(), slow, B), bars(b, home.split(), run, B)
    low_b, low_run_b = bars(b, away.split(), slow, B), bars(b, away.split(), run, B)

    quiet, quiet_b = wet(b, piano, ech=0x70), wet(b, piano_b, ech=0x70)
    piano, piano_b = wet(b, piano, ech=0x20), wet(b, piano_b, ech=(0x20, 0x60))
    snare, fill = wet(b, snare, rvb={0: 0x60, 60: 0xB0}, ech=0), wet(b, fill, rvb=(0x60, 0x60, 0xC0), ech=0)
    rails = wet(b, rails, rvb=(0x58, 0x90), ech=(0, 0x50))

    # a choir over the piano, before the words
    b.section(1, piano=quiet_b, pad=pad_b, **rise)
    b.section(2, piano=quiet, snare=rails, lead=solo[:2])
    b.section(2, piano=piano, snare=rails, kick=pulse, bass=low, pad=pad, lead=solo[:2])
    b.section(1, piano=piano_b, snare=fill, kick=pulse, bass=low_b, pad=pad_b, hat=hat, lead=solo[2])
    b.section(1, kick=floor, snare=snare, hat=hat, bass=low_run, piano=piano, pad=pad, **full[0])
    b.section(1, kick=floor, snare=fill, hat=hat, bass=low_run, piano=piano, pad=pad, **full[1])
    b.section(1, piano=quiet, pad=pad, snare=rails)
    b.section(1, piano=piano_b, pad=pad_b, snare=fill, **rise)
    b.section(1, kick=floor, snare=snare, hat=hat, bass=low_run, piano=piano, pad=pad, **full[0])
    b.section(1, kick=floor, snare=snare, hat=hat, bass=low_run, piano=piano, pad=pad, **full[1])
    b.section(1, kick=floor, snare=fill, hat=hat, bass=low_run_b, piano=piano_b, pad=pad_b, **rise)
    b.section(1, kick=floor, snare=snare, hat=hat, bass=low_run, piano=piano, pad=pad, **full[1])
    b.section(1, piano=quiet, pad=pad, snare=rails)
    return b.save("20_first_train_home.json")


# --- 21 to 25: techno that is all rhythm ---------------------------------------------------------------
# Hardly a tune in them. What changes from section to section is how far the
# filter (CUT), the room (RVB) and the echo (ECH) are turned up on each track.

def hits(pattern: str, pitch: str, inst: int) -> dict[int, tuple]:
    """Four bars of a drum pattern of one, two or four ('|' between them).
    r, R: a roll of two or three."""
    each = [bar.replace(" ", "") for bar in pattern.split("|")]
    assert len(each) in (1, 2, 4) and all(len(bar) == 16 for bar in each), pattern
    cells = {}
    for i in range(64):
        ch = each[i // 16 % len(each)][i % 16]
        if ch in VEL:
            cells[i] = (note(pitch), VEL[ch], inst)
        elif ch in "rR":
            cells[i] = (note(pitch), VEL["x"], inst, ("R", 2 if ch == "r" else 3))
        elif ch == "=":
            cells[i] = (NOTE_OFF, None, None)
    return cells


def riff(roots: str, figure: str, inst: int) -> dict[int, tuple]:
    """A figure of 16 on each bar's root: semitones up, '.' a gap, '=' lets go;
    '!' after a number accents it, '~' slides into it."""
    cells = {}
    for i in range(64):
        x = figure.split()[i % 16]
        if x == "=":
            cells[i] = (NOTE_OFF, None, None)
        elif x != ".":
            up = int(x.rstrip("!~"))
            cells[i] = (note(roots.split()[i // 16]) + up, 0x7F if "!" in x else 0x58, inst, *([("S", 2)] if "~" in x else []))
    return cells


def ride(b: Builder, cells: dict[int, tuple], cut=None, rvb=None, ech=None) -> int:
    """The cells as a chain, with effects turned as they play. A number: set so.
    A tuple: from one to the next across the four bars, moved on each hit.
    A dict: step -> level, a sudden change there. A level outlasts its chain,
    so a track that rides one says so in all its chains."""
    cells = dict(cells)
    first = min((i for i, cell in cells.items() if cell[1] is not None), default=0)
    plans = []
    for cmd, level in (("C", cut), ("V", rvb), ("E", ech)):
        if level is None:
            continue
        if isinstance(level, dict):
            changes = {0: 0} | level
        elif isinstance(level, int):
            changes = {0: level}
        else:
            changes = {}
            for i in sorted({0} | cells.keys()):
                k, part = divmod(i * (len(level) - 1), 63)
                a, z = level[k], level[min(k + 1, len(level) - 1)]
                changes[i] = round(a + (z - a) * part / 63)
        plans.append((cmd, changes, isinstance(level, dict)))

    def put(i: int, cmd: str, v: int) -> None:
        cell = cells.get(i, (NOTE_NONE, None, None))
        assert len(cell) < 5 and 0 <= v <= 0xFF, f"{cmd} {v} on step {i}"
        cells[i] = (*cell, (cmd, v))
    # where they start, before the first note or with it, and then the moves
    for cmd, changes, _ in plans:
        put(next(k for k in range(first + 1) if len(cells.get(k, ())) < 5), cmd, changes[0])
    for cmd, changes, must in plans:
        last = changes.pop(0)
        for i, v in sorted(changes.items()):
            if v != last and (must or len(cells[i]) < 5):
                put(i, cmd, v)
                last = v
    return steps(b, cells)


def stacked(chords: str, pattern: str, inst: int, cmd: str = "H") -> dict[int, tuple]:
    """Each bar's three notes ('A3 C4 E4 | ...') on one track in a drum pattern:
    together (CHD), or one after another (cmd "A", ARP). Written note by note,
    so that a chord can move to the nearest notes of the next."""
    cells = {}
    for bar, names in enumerate(chords.split("|")):
        low, mid, top = (note(x) for x in names.split())
        assert 0 < mid - low < 16 and 0 < top - low < 16, names
        for i, ch in enumerate(pattern):
            if ch == "=":
                cells[bar * 16 + i] = (NOTE_OFF, None, None)
            elif ch in VEL:
                cells[bar * 16 + i] = (low, VEL[ch], inst, (cmd, (mid - low) << 4 | (top - low)))
    return cells


MARKS = re.compile(r"[!,~*'^]")


def sing(b: Builder, text: str, inst: int, vel: int = 0x58, dry: int = 0x28, throw: int = 0xA0, cut=None, words: tuple = ()) -> int:
    """A melody with its phrasing, in the form of notes(). After a pitch:
    '!' loud, ',' soft, '~' slides into it, '*' thrown into the echo (ECH throw,
    back to dry with the next note), "'" cut short, '^' stuttered. '-' holds the
    note, across a bar too. words: the vowels a VOX sings, one a note, in turn."""
    cells, echoes, at, thrown, sung_ = {}, {0: dry}, 0, False, 0
    for k, bar in enumerate(text.split("|")):
        assert at == 16 * k, f"bar {k} is not 16 steps: {text}"
        for item in bar.split():
            name, length = item.split(":")
            pitch, length = MARKS.sub("", name), int(length)
            if pitch == "r":
                cells[at] = (NOTE_OFF, None, None)
            elif pitch != "-":
                loud = 0x7F if "!" in name else 0x38 if "," in name else vel + (0x10 if length >= 4 else 0)
                fx = [(cmd, v) for mark, cmd, v in (("~", "S", 3), ("^", "R", 2), ("'", "K", 4)) if mark in name][:1]
                if "*" in name or thrown:
                    thrown = "*" in name
                    echoes[at] = throw if thrown else dry
                if words and len(fx) + (at in echoes) < 2:
                    fx.append(("C", words[sung_ % len(words)]))
                sung_ += 1
                cells[at] = (note(pitch), loud, inst, *fx)
            at += length
    assert at == 64, f"not four bars: {text}"
    return ride(b, cells, ech=echoes, cut=cut)


def second(b: Builder, text: str, inst: int, scales: list[tuple], vel: int = 0x48, **levels) -> int:
    """A second voice under a tune of sing()'s, by each bar's scale (see under)."""
    return sing(b, under(MARKS.sub("", text), scales), inst, vel, **levels)


def cells_of(b: Builder, chain: int, without: str = "") -> dict[int, tuple]:
    """What a chain is made of, without the effects of these letters."""
    cells = {}
    for bar, (phrase, up) in enumerate(b.s.chains[chain][:4]):
        for i, st in enumerate(b.s.phrases[phrase]):
            fx = [tuple(f) for f in st.fx if f and f[0] not in without]
            if st.note != NOTE_NONE or fx:
                pitch = st.note if st.note in (NOTE_NONE, NOTE_OFF) else st.note + up
                cells[bar * 16 + i] = (pitch, st.vel, st.inst, *fx)
    return cells


def wet(b: Builder, chain, **levels):
    """A chain once more, with its effects turned (see ride) in
    place of any it had of the same kind; a list or a dict
    of chains as well."""
    if isinstance(chain, dict):
        return {k: wet(b, x, **levels) for k, x in chain.items()}
    if isinstance(chain, list):
        return [wet(b, x, **levels) for x in chain]
    letters = {"cut": "C", "rvb": "V", "ech": "E"}
    return ride(b, cells_of(b, chain, "".join(letters[k] for k in levels)), **levels)


# --- 21. Rubber Parade: acid on one note, A -----------------------------------------------------------------

def rubber_parade() -> Path:
    b = Builder("Rubber Parade", 134, ["KICK", "CLAP", "HAT", "CONGA", "ACID", "ACID2", "HONK", "RIDE"])
    K = b.inst(0, "BIGKICK", 3, volume=1.0, decay=0.36, p1=6.5, p2=0.025)
    C = b.inst(1, "CLAP", 4, volume=0.5, decay=0.17, cutoff=0.78, reso=0.2, p1=0.92, reverb=0.14)
    H = b.inst(2, "HAT", 5, volume=0.2, decay=0.03, pan=0.2)
    O = b.inst(3, "OPENHAT", 5, volume=0.22, decay=0.16, pan=0.2)
    G = b.inst(4, "CONGA", 3, volume=0.42, decay=0.13, p1=1.5, p2=0.02, pan=-0.35, reverb=0.12)
    A = b.inst(5, "RUBBER", 1, volume=0.46, decay=0.17, release=0.04, cutoff=0.3, reso=0.86, p2=0.5, pan=-0.1, reverb=0.04)
    Q = b.inst(6, "SQUELCH", 0, volume=0.24, decay=0.1, release=0.03, cutoff=0.4, reso=0.84, p1=0.5, pan=0.4, reverb=0.1)
    N = b.inst(7, "HONK", 2, volume=0.24, attack=0.004, decay=0.16, release=0.06, p1=0.5, p2=2.6, pan=-0.2, detune=0.14, reverb=0.2)
    R = b.inst(8, "RIDE", 5, volume=0.14, decay=0.32, pan=-0.3)

    kick, stop = (ride(b, hits(x, "C2", K), rvb=5) for x in (FLOOR, f"{FLOOR}|{FLOOR}|{FLOOR}|X...X.....x.X..."))
    boom = ride(b, hits("X...............|................|X...............|......x...X.....", "C2", K), rvb=(0x60, 0xD0))
    back = hits("....X.......X...", "D3", C)
    clap = ride(b, back, rvb=0x26, ech=0)
    clap_throw = ride(b, back, rvb=0x26, ech={44: 0xB0, 48: 0, 60: 0xD0})
    roll = ride(b, hits("....X.......X...|....X...X...X...|X...X...X...X...|X.X.X.X.XXXXrrRR", "D3", C), rvb=(0x20, 0x30, 0xC0), ech=(0, 0, 0x90))
    tick = b.chain([b.drums("x.o.x.o.x.o.x.oo", "F#6", H)] * 4)
    hat = steps(b, hits("x.g.x.g.x.g.x.gg", "F#6", H) | {i: ("F#6", 0x78, O) for i in range(2, 64, 4)})
    conga = {i: (note(p), v, G) for bar in range(4) for i, p, v in
             ((bar * 16 + 2, "A3", 0x58), (bar * 16 + 5, "A3", 0x40), (bar * 16 + 7, "E3", 0x70), (bar * 16 + 10, "A3", 0x60),
              (bar * 16 + 11, "A3", 0x38), (bar * 16 + 13, "E3", 0x60), (bar * 16 + 15, "C4", 0x68))}
    congas, congas_up = ride(b, conga, rvb=0x18, ech=0), ride(b, conga, rvb=(0x18, 0x90), ech=(0, 0x80))
    one = "0! . 0 12! 0 . 0~ 0 12! 0 . 3!~ 0 . 10 12~"
    def acid(cut, ech=0, roots="A1 A1 A1 A1", figure=one) -> int:
        return ride(b, riff(roots, figure, A), cut=cut, ech=ech)
    turn = "A1 A1 C2 G1"
    dots = riff("A3 A3 A3 A3", ". 0 . . 0! . . 0 . . 12 . 0! . . 7", Q)
    def squelch(cut, ech) -> int:
        return ride(b, dots, cut=cut, ech=ech)
    call = hits("..X..x..........|................|..X..x....x.X...|................", "A3", N)
    honk, honk_far = ride(b, call, rvb=0x30, ech={5: 0x90, 8: 0, 44: 0xC0, 50: 0}), ride(b, call, rvb=0xB0, ech=0xD0)
    ring = b.chain([b.drums("x.o.x.o.x.o.x.o.", "D#6", R)] * 4)

    # the whole parade at once, only heard through a closed filter
    b.section(2, kick=[kick, stop], clap=[clap, clap_throw], hat=tick, conga=congas, acid=[acid((0x20, 0x58)), acid((0x58, 0xA8))])
    b.section(2, kick=kick, hat=hat, acid=[acid((0x90, 0x40)), acid((0x40, 0x70, 0x30))], honk=honk, clap=clap)
    b.section(2, kick=kick, hat=hat, acid=acid((0x40, 0x90), roots=turn), acid2=[squelch(0x30, 0), squelch((0x30, 0x90), (0x20, 0xC0))], conga=congas, clap=[clap, clap_throw])
    b.section(1, conga=congas_up, acid2=squelch((0x90, 0x40), (0x50, 0xC0)), clap=roll)
    b.section(4, kick=[kick, kick, kick, stop], clap=[clap, clap_throw], hat=hat, ride=ring, conga=congas, honk=[honk, b.rest_chain],
              acid=[acid((0x70, 0xB0), (0, 0x90), roots=turn), acid((0xB0, 0x60), (0x90, 0), roots=turn)])
    # emptied out: a boom in a hall and the acid far away
    b.section(1, kick=boom, acid=acid((0x60, 0x18), (0, 0xC0)), honk=honk_far)
    b.section(1, kick=boom, acid=acid((0x18, 0x40), (0xC0, 0x60)), conga=congas_up)
    b.section(1, acid=acid((0x40, 0xC0), (0x60, 0)), clap=roll, hat=tick)
    b.section(4, kick=[kick, kick, kick, stop], clap=[clap, clap_throw], hat=hat, ride=ring, conga=congas,
              acid=[acid((0xB0, 0x80, 0xC0), (0, 0, 0xA0), roots=turn), acid((0xC0, 0x50), (0xA0, 0, 0x60), roots=turn)], acid2=[squelch((0x40, 0x80), (0x40, 0xC0)), squelch((0x80, 0x40), 0xC0)],
              honk=[b.rest_chain, honk])
    b.section(2, kick=kick, hat=tick, conga=[congas, congas_up], acid=[acid((0x50, 0x28)), acid((0x28, 0x18), (0, 0x60))])
    return b.save("21_rubber_parade.json")


# --- 22. Vending Machine: electro with the hiccups, D ---------------------------------------------------------

def vending_machine() -> Path:
    b = Builder("Vending Machine", 126, ["KICK", "SNARE", "HAT", "COIN", "CLUNK", "BASS", "ROBOT", "ZAP"])
    K = b.inst(0, "BOXKICK", 3, volume=1.0, decay=0.42, p1=4.5, p2=0.03)
    S = b.inst(1, "SNARE", 4, volume=0.54, decay=0.15, cutoff=0.86, p1=0.7, reverb=0.1)
    H = b.inst(2, "HAT", 5, volume=0.2, decay=0.03, pan=0.25)
    O = b.inst(3, "OPENHAT", 5, volume=0.2, decay=0.14, pan=0.25)
    N = b.inst(4, "COIN", 2, volume=0.16, attack=0.001, decay=0.14, release=0.08, p1=2.7, p2=1.1, pan=0.45, reverb=0.12)
    U = b.inst(5, "CLUNK", 2, volume=0.36, attack=0.001, decay=0.07, release=0.03, p1=1.41, p2=2.4, pan=-0.4, reverb=0.08)
    B = b.inst(6, "MOTOR", 1, volume=0.46, decay=0.2, sustain=0.34, release=0.03, cutoff=0.36, reso=0.5, p2=0.3, detune=0.08, reverb=0.02)
    V = b.inst(7, "ROBOT", 0, volume=0.3, attack=0.004, decay=0.25, sustain=0.6, release=0.04, cutoff=0.4, reso=0.78, p1=0.18, pan=0.05, detune=0.1, reverb=0.12)
    Z = b.inst(8, "ZAP", 3, volume=0.32, decay=0.14, p1=12.0, p2=0.05, pan=-0.15, reverb=0.2)

    beat = hits("X..x..X...x.....|X..x..X...x..x..", "C2", K)
    kick, kick_b = ride(b, beat, rvb=5), ride(b, hits("X.....x...X.....|X..x..X...x.X.X.", "C2", K), rvb=5)
    sn = hits("....X.......X...|....X.......X..g", "D3", S)
    snare = ride(b, sn, rvb=0x18, ech=0)
    snare_room = ride(b, sn, rvb={0: 0x18, 12: 0xC0, 16: 0x18, 44: 0xC0, 48: 0x18}, ech={12: 0x70, 16: 0, 60: 0xC0})
    fill = ride(b, hits("....X.......X...|....X.......X...|....X.......X.x.|X..X..X.r.r.RRRR", "D3", S), rvb=(0x18, 0x18, 0xA0), ech=0)
    hat = b.chain([b.drums("x.xxx.x.x.xxx.xo", "F#6", H)] * 4)
    hat_o = steps(b, hits("xgxgxgxgxgxgxgxg", "F#6", H) | {bar * 16 + i: ("F#6", 0x74, O) for bar in range(4) for i in (6, 14)})
    money = {i: (note(p), v, N) for bar in range(4) for i, p, v in
             ((bar * 16, "D6", 0x70), (bar * 16 + 1, "A6", 0x50), (bar * 16 + 6, "D6", 0x58), (bar * 16 + 9, "F6", 0x60), (bar * 16 + 14, "A6", 0x48))}
    def coin(rvb, ech) -> int:
        return ride(b, money, rvb=rvb, ech=ech)
    parts = hits("..X..o.x..X..o..|..X..o.x..X.r...", "A3", U)
    clunk, clunk_far = ride(b, parts, rvb=0x14, ech=0), ride(b, parts, rvb=(0x14, 0xC0), ech=(0, 0x90))
    walk = "0! . . 0 . 12 0! . . 0 . . 10! . 12 ."
    def motor(cut, roots="D2 D2 D2 D2", ech=0) -> int:
        return ride(b, riff(roots, walk, B), cut=cut, ech=ech)
    # the filter's peak jumps about, which makes vowels of a buzz
    def robot(words: str, vowels: tuple, ech) -> int:
        cells = riff("D3 D3 D3 D3", words, V)
        talk = {i: vowels[k % len(vowels)] for k, i in enumerate(i for i in sorted(cells) if cells[i][0] != NOTE_OFF)}
        return ride(b, cells, cut=talk, ech=ech)
    says, asks = "0! . 0 = 0! . . = . . 0 0 3 . = .", "0! = 0 = 0 = 5! . . = . . . . . ."
    hello, change = robot(says, (0x48, 0x90, 0x60, 0xB0, 0x50), {0: 0, 24: 0x90, 32: 0, 56: 0xC0}), robot(asks, (0x90, 0x50, 0xA8, 0x68), 0x90)
    zap = ride(b, hits("..............X.|................|..............X.|..........x.x.x.", "A3", Z), rvb=(0x20, 0x90), ech=0x60)

    # the machine asks first, over a beat of coins
    b.section(1, robot=change, coin=coin(0x20, (0x90, 0)), clunk=clunk)
    b.section(3, kick=kick, snare=[snare, snare_room, fill], hat=hat, clunk=clunk, robot=[hello, b.rest_chain, hello], bass=[motor((0x40, 0x70)), motor((0x70, 0x38)), motor((0x38, 0x90))])
    b.section(4, kick=[kick, kick_b], snare=[snare, snare_room, snare, fill], hat=hat_o, coin=[coin(0x20, 0), coin(0x20, (0, 0xF0))],
              bass=[motor((0x60, 0x90), "D2 D2 F2 C2"), motor((0x90, 0x50), "D2 D2 F2 C2")], zap=[b.rest_chain, zap])
    # a dry box, then the same box in a stairwell
    b.section(1, kick=kick, clunk=clunk, snare=ride(b, sn, rvb=0, ech=0))
    b.section(1, kick=ride(b, beat, rvb=(2, 0x70)), clunk=clunk_far, snare=ride(b, sn, rvb=(0, 0xE0), ech=(0, 0x70)), robot=change)
    b.section(1, coin=coin((0x20, 0xD0), 0xC0), robot=change, kick=ride(b, hits("X...............", "C2", K), rvb=0x70), bass=motor((0x18, 0x60), ech=(0x90, 0)))
    b.section(1, clunk=clunk, snare=fill, hat=hat, robot=hello, bass=motor((0x60, 0xB0)))
    b.section(4, kick=[kick, kick_b], snare=[snare, snare_room, snare, fill], hat=hat_o, clunk=[clunk, clunk_far], coin=[coin(0x20, 0x60), coin((0x20, 0xA0), 0xC0)],
              robot=[hello, b.rest_chain], bass=[motor((0x90, 0xB8), "D2 D2 F2 C2"), motor((0xB8, 0x60), "D2 D2 F2 C2")], zap=[b.rest_chain, zap])
    b.section(2, kick=kick, hat=hat, clunk=[clunk, clunk_far], bass=[motor((0x60, 0x30)), motor((0x30, 0x18))], coin=coin(0x20, (0, 0xA0)))
    return b.save("22_vending_machine.json")


# --- 23. Steam Festival: festival drums in a bathhouse, E --------------------------------------------------------

def steam_festival() -> Path:
    b = Builder("Steam Festival", 138, ["KICK", "TAIKO", "RIM", "GONG", "HAT", "BASS", "SHOUT", "CLAP"])
    K = b.inst(0, "KICK", 3, volume=0.98, decay=0.3, p1=6.0, p2=0.02)
    T = b.inst(1, "TAIKO", 3, volume=0.62, decay=0.34, p1=1.9, p2=0.03, pan=-0.25, reverb=0.14)
    M = b.inst(2, "RIM", 4, volume=0.36, decay=0.035, cutoff=0.95, p1=0.35, pan=0.35, reverb=0.12)
    G = b.inst(3, "KANE", 2, volume=0.12, attack=0.001, decay=0.12, release=0.1, p1=5.4, p2=1.5, pan=0.5, reverb=0.14)
    H = b.inst(4, "HAT", 5, volume=0.2, decay=0.03, pan=-0.2)
    O = b.inst(5, "OPENHAT", 5, volume=0.22, decay=0.15, pan=-0.2)
    B = b.inst(6, "PIPES", 1, volume=0.48, decay=0.14, sustain=0.14, release=0.03, cutoff=0.3, reso=0.7, p2=0.4, reverb=0.02)
    V = b.inst(7, "SHOUT", 1, volume=0.34, attack=0.006, decay=0.16, release=0.05, cutoff=0.55, reso=0.55, p2=0.3, detune=0.5, reverb=0.24)
    C = b.inst(8, "HANDS", 4, volume=0.46, decay=0.12, cutoff=0.84, p1=0.95, pan=0.1, reverb=0.2)

    kick, stop = b.chain([b.drums(FLOOR, "C-2", K)] * 4), steps(b, hits(f"{FLOOR}|{FLOOR}|{FLOOR}|X...X...X.......", "C2", K))
    strokes = {bar * 16 + i: (note(p), v, T) for bar in range(4) for i, p, v in
               ((0, "E2", 0x7F), (3, "E2", 0x60), (6, "B2", 0x70), (8, "E2", 0x7F), (10, "B2", 0x50), (11, "B2", 0x60), (12, "D3", 0x78), (14, "B2", 0x58))}
    strokes |= {i: (note(p), 0x7F, T) for i, p in ((56, "D3"), (57, "D3"), (58, "B2"), (59, "B2"), (60, "E2"), (61, "E2"), (62, "E2"), (63, "E2"))}
    def taiko(rvb, ech=0) -> int:
        return ride(b, strokes, rvb=rvb, ech=ech)
    edge = hits("x.xx.xx.x.xx.xr.", "A4", M)
    def rim(rvb, ech=0) -> int:
        return ride(b, edge, rvb=rvb, ech=ech)
    # kon-chiki-chin
    chiki = hits("X...x.xoX...x.xo", "B5", G)
    def gong(rvb, ech=0) -> int:
        return ride(b, chiki, rvb=rvb, ech=ech)
    hat = steps(b, {i: ("F#6", 0x78, O) if i % 4 == 2 else ("F#6", 0x44, H) for i in range(64) if i % 4 != 1})
    tick = b.chain([b.drums("..x...x...x...xo", "F#6", H)] * 4)
    pump = ". . 0! 0 . . 0! 0 . . 0! 12 . . 0! 10"
    def pipes(cut, roots="E2 E2 E2 E2", ech=0) -> int:
        return ride(b, riff(roots, pump, B), cut=cut, ech=ech)
    calls = {i: (note(p), v, V, ("H", 0x07)) for i, p, v in ((4, "E4", 0x7F), (6, "E4", 0x60), (20, "D4", 0x7F), (36, "E4", 0x7F), (38, "E4", 0x60), (52, "G4", 0x7F), (54, "E4", 0x70))}
    def shout(level: dict) -> int:
        return ride(b, calls, ech=level)
    hey, hey_far = shout({20: 0xA0, 24: 0, 54: 0xC0}), shout({0: 0xC0})
    pairs = hits("....X.......X...|....X.......X.X.", "D3", C)
    hands = ride(b, pairs, rvb=0x28, ech=0)
    build = ride(b, hits("X.......X.......|X...X...X...X...|X.X.X.X.X.X.X.X.|XXXXXXXXrrrrRRRR", "D3", C), rvb=(0xD0, 0x80, 0x20), ech=0)

    # from the far end of the bathhouse, all wet, up to the edge of the drum
    b.section(2, taiko=[taiko((0xFF, 0xB0), 0x60), taiko((0xB0, 0x18))], gong=[gong(0xE0, 0x60), gong((0xE0, 0x20))], rim=[b.rest_chain, rim((0xC0, 0x18))], shout=[hey_far, b.rest_chain])
    b.section(4, kick=[kick, kick, kick, stop], taiko=taiko(0x18), rim=rim(0x14), hat=[tick, hat], bass=[pipes((0x20, 0x50)), pipes((0x50, 0x80)), pipes((0x80, 0x48)), pipes((0x48, 0xA0))], clap=[b.rest_chain, hands])
    b.section(4, kick=[kick, kick, kick, stop], taiko=[taiko(0x18), taiko((0x18, 0x18, 0xB0))], hat=hat, gong=gong(0x20), clap=hands, shout=[hey, b.rest_chain],
              bass=[pipes((0x70, 0xA0), "E2 E2 G2 D2"), pipes((0xA0, 0x60), "E2 E2 G2 D2")])
    # steam: only rim and gong, going under
    b.section(1, rim=rim((0x14, 0xF0), (0, 0x90)), gong=gong((0x20, 0xF0), (0, 0xA0)), kick=kick)
    b.section(1, rim=rim((0xF0, 0x80), 0x90), shout=hey_far, taiko=ride(b, hits("X...............|................|X.....x.........|................", "E2", T), rvb=0xFF, ech=0x70))
    b.section(1, rim=rim((0x80, 0x14)), taiko=taiko((0xC0, 0x18)), bass=pipes((0x18, 0x98), ech=(0x90, 0)), clap=build)
    b.section(4, kick=[kick, kick, kick, stop], taiko=[taiko(0x18), taiko((0x18, 0x18, 0xB0))], rim=rim(0x14), hat=hat, gong=[gong(0x20, 0x20), gong(0x20, 0x70)], clap=hands,
              shout=[hey, b.rest_chain], bass=[pipes((0x98, 0xC0), "E2 E2 G2 D2"), pipes((0xC0, 0x70), "E2 E2 G2 D2")])
    b.section(2, kick=kick, taiko=[taiko((0x18, 0x60)), taiko((0x60, 0xFF), (0, 0x60))], hat=tick, bass=[pipes((0x70, 0x38)), pipes((0x38, 0x18))])
    return b.save("23_steam_festival.json")


# --- 24. Paper Robot: big breaks under water, G -----------------------------------------------------------------

def paper_robot() -> Path:
    b = Builder("Paper Robot", 118, ["KICK", "SNARE", "HAT", "BONGO", "BASS", "WAH", "STAB", "SCRATCH"])
    K = b.inst(0, "FATKICK", 3, volume=1.0, decay=0.3, p1=4.5, p2=0.025)
    S = b.inst(1, "FATSNARE", 4, volume=0.74, decay=0.2, cutoff=0.88, reso=0.15, p1=0.66, reverb=0.12)
    H = b.inst(2, "HAT", 5, volume=0.24, decay=0.05, pan=0.2)
    O = b.inst(3, "OPENHAT", 5, volume=0.24, decay=0.2, pan=0.2)
    G = b.inst(4, "BONGO", 3, volume=0.36, decay=0.09, p1=1.4, p2=0.01, pan=-0.4, reverb=0.14)
    B = b.inst(5, "FUZZBASS", 1, volume=0.58, decay=0.3, sustain=0.5, release=0.04, cutoff=0.42, reso=0.45, p2=0.35, detune=0.14, reverb=0.02)
    W = b.inst(6, "WAH", 0, volume=0.24, attack=0.002, decay=0.1, sustain=0.2, release=0.03, cutoff=0.5, reso=0.74, p1=0.24, pan=0.4, detune=0.1, reverb=0.12)
    T = b.inst(7, "BRASSHIT", 1, volume=0.34, attack=0.004, decay=0.24, release=0.1, cutoff=0.66, reso=0.15, p2=0.3, pan=-0.1, detune=0.4, reverb=0.2)
    Z = b.inst(8, "SCRATCH", 4, volume=0.36, attack=0.009, decay=0.07, cutoff=0.6, reso=0.8, p1=1.0, pan=-0.3, reverb=0.1)

    kicks = hits("X.x.......X..x..|X.x....x..X.....", "C2", K)
    backs = hits("....X..g.g..X..g|....X..g.g..X.x.", "D3", S)
    tops = {i: (note("F#6"), 0x74, O) if i % 16 == 14 else (note("F#6"), 0x68 if i % 4 == 0 else 0x3C, H) for i in range(0, 64, 2)}
    def drums(cut) -> dict:
        """The kit through one filter."""
        return {"kick": ride(b, kicks, cut=cut), "snare": ride(b, backs, cut=cut, rvb=0x1C, ech=0), "hat": ride(b, tops, cut=cut)}
    plain = {**drums(0xFF), "snare": ride(b, backs, cut=0xE0, rvb=0x1C, ech=0)}
    thrown = ride(b, backs, cut=0xE0, rvb=0x1C, ech={44: 0xA0, 48: 0, 60: 0xD0, 63: 0})
    fill = ride(b, hits("....X..g.g..X..g|....X..g.g..X.x.|....X..g.g..X..g|X..X..X..X.Xr.RR", "D3", S), cut=0xE0, rvb=(0x1C, 0x1C, 0x90), ech=0)
    bongo = {bar * 16 + i: (note(p), v, G) for bar in range(4) for i, p, v in
             ((1, "D4", 0x40), (3, "D4", 0x60), (6, "G3", 0x70), (7, "D4", 0x48), (9, "D4", 0x58), (11, "G3", 0x68), (14, "D4", 0x60), (15, "D4", 0x40))}
    bongos, bongos_far = ride(b, bongo, rvb=0x20, ech=0), ride(b, bongo, rvb=(0x20, 0xB0), ech=(0, 0xA0))
    lick = "0! . . 0 . . 3~ . 0! . 12 . 10 . 0 ="
    def bass(cut, roots="G1 G1 G1 G1") -> int:
        return ride(b, riff(roots, lick, B), cut=cut)
    turn = "G1 G1 Bb1 C2"
    scrub = riff("G3 G3 G3 G3", "0 . 0 0! . 0 . 0 0! . 0 . 0 0! . 0", W)
    def wah(cut, ech=0) -> int:
        return ride(b, scrub, cut=cut, ech=ech)
    opens, spread = (0x40, 0xA0, 0x50, 0xB0, 0x40), (0, 0xA0, 0x20, 0xE0)
    punch = {i: (note("G3"), v, T, ("H", 0x3A)) for i, v in ((0, 0x7F), (3, 0x68), (32, 0x7F), (35, 0x68), (38, 0x70))}
    hit = ride(b, punch, ech={3: 0x90, 8: 0, 38: 0xC0, 44: 0})
    hit_far = ride(b, {0: punch[0]}, ech=0xE0)
    scratch = ride(b, hits("........x.xx....|........x.xxr.x.", "D4", Z), cut={i: (0x60, 0xB0, 0x80, 0xD0)[i // 2 % 4] for i in range(0, 64, 2)}, ech=0)

    # a drummer under water, and up through the surface
    b.section(1, **drums((0x38, 0x48, 0x98)), wah=wah((0x30, 0x60), 0x80))
    b.section(1, **drums((0x98, 0xFF)), wah=wah((0x60, 0xB0), (0x80, 0)), scratch=scratch)
    b.section(4, **{**plain, "snare": [plain["snare"], thrown, plain["snare"], fill]}, bass=[bass((0x50, 0x80)), bass((0x80, 0x60), turn)], stab=[hit, b.rest_chain], bongo=[b.rest_chain, bongos])
    b.section(2, kick=plain["kick"], hat=plain["hat"], bongo=[bongos, bongos_far], wah=wah(opens, spread), scratch=[b.rest_chain, scratch], snare=[plain["snare"], fill])
    b.section(3, **{**plain, "snare": [thrown, plain["snare"], fill]}, bass=[bass((0x70, 0xA0), turn), bass((0xA0, 0x60), turn)], wah=wah(opens, spread), stab=[hit, b.rest_chain])
    # the water closes again
    b.section(1, **drums((0xFF, 0x30)), bass=bass((0x60, 0x18)), stab=hit_far)
    b.section(1, bongo=bongos_far, wah=wah((0x30, 0x80), 0xA0), kick=ride(b, hits("X...............", "C2", K), cut=0x50))
    b.section(1, **{**drums((0x30, 0x60, 0xFF)), "snare": ride(b, hits("....X.......X...|....X.......X...|X...X...X...X...|X.X.X.X.rrrrRRRR", "D3", S), cut=(0x40, 0xFF), rvb=0x1C, ech=0)}, bass=bass((0x18, 0xA0)))
    b.section(4, **{**plain, "snare": [plain["snare"], thrown, plain["snare"], fill]}, bass=[bass((0xA0, 0xC0), turn), bass((0xC0, 0x70), turn)], wah=wah(opens, spread), stab=[hit, b.rest_chain], bongo=[bongos, bongos_far], scratch=[b.rest_chain, scratch])
    b.section(1, **plain, bass=bass((0x70, 0x28)), bongo=bongos_far)
    return b.save("24_paper_robot.json")


# --- 25. Last Train Siren: hard and fast, F ----------------------------------------------------------------------

def last_train_siren() -> Path:
    b = Builder("Last Train Siren", 146, ["KICK", "SNARE", "HAT", "RUMBLE", "BLEEP", "HOOVER", "TOM", "RIDE"])
    K = b.inst(0, "HARDKICK", 3, volume=1.0, decay=0.28, p1=8.0, p2=0.02)
    S = b.inst(1, "SNARE", 4, volume=0.5, decay=0.14, cutoff=0.88, p1=0.8, reverb=0.14)
    H = b.inst(2, "HAT", 5, volume=0.2, decay=0.03, pan=0.2)
    O = b.inst(3, "OPENHAT", 5, volume=0.24, decay=0.13, pan=0.2)
    B = b.inst(4, "RUMBLE", 1, volume=0.44, decay=0.12, sustain=0.2, release=0.03, cutoff=0.26, reso=0.4, p2=0.2, reverb=0.02)
    N = b.inst(5, "BLEEP", 0, volume=0.2, attack=0.001, decay=0.07, release=0.03, cutoff=0.7, reso=0.3, p1=0.5, pan=0.4, reverb=0.12)
    V = b.inst(6, "HOOVER", 1, volume=0.3, attack=0.01, decay=0.5, sustain=0.6, release=0.08, cutoff=0.6, reso=0.2, p2=0.2, pan=-0.1, detune=0.7, reverb=0.2)
    T = b.inst(7, "TOM", 3, volume=0.5, decay=0.15, p1=2.2, p2=0.03, pan=-0.35, reverb=0.12)
    R = b.inst(8, "RIDE", 5, volume=0.16, decay=0.28, pan=-0.3)

    four = hits(FLOOR, "C2", K)
    kick, stop = ride(b, four, rvb=3), ride(b, hits(f"{FLOOR}|{FLOOR}|{FLOOR}|X...X...X.rrR...", "C2", K), rvb=3)
    tunnel = ride(b, four, rvb=(3, 0xB0))
    back = hits("....X.......X...|....X.......X..x", "D3", S)
    snare, snare_far = ride(b, back, cut=0xE0, rvb=0x20, ech=0), ride(b, back, cut=0xE0, rvb=(0x20, 0xC0), ech=(0, 0x90))
    train = ".XXX.XXX.XXX.XXX"
    build = ride(b, hits(f"{train}|{train}|XXXXXXXXXXXXXXXX|rrrrrrrrRRRRRRRR", "D3", S), cut=(0x50, 0xFF), rvb=(0x10, 0x90), ech=0)
    fill = ride(b, hits("....X.......X...|....X.......X...|....X.......X...|X.xX.xX.rrrrRRRR", "D3", S), cut=0xE0, rvb=(0x20, 0x20, 0x80), ech=0)
    hat = steps(b, {i: ("F#6", 0x7C, O) if i % 4 == 2 else ("F#6", 0x44, H) for i in range(64)})
    tick = b.chain([b.drums("x.oox.oox.oox.oo", "F#6", H)] * 4)
    roll = ". 0 0! 0 . 0 0! 0 . 0 0! 0 . 0 0! 12"
    def rumble(cut, roots="F1 F1 F1 F1", ech=0) -> int:
        return ride(b, riff(roots, roll, B), cut=cut, ech=ech)
    turn = "F1 F1 Ab1 Eb1"
    # bleeps in threes against the four
    morse = {i: (note(("F5", "F5", "C6")[i // 3 % 3]), 0x74 if i % 4 == 0 else 0x54, N) for i in range(0, 63, 3)}
    def bleep(cut, ech) -> int:
        return ride(b, morse, cut=cut, ech=ech)
    wail = {0: (note("F3"), 0x7F, V, ("H", 0x07)), 3: (note("F3"), 0x68, V, ("H", 0x07)), 6: (note("Ab3"), 0x7F, V, ("H", 0x07)), 10: (NOTE_OFF, None, None),
            32: (note("F3"), 0x7F, V, ("H", 0x07)), 35: (note("F3"), 0x68, V, ("H", 0x07)), 38: (note("Eb3"), 0x7F, V, ("H", 0x07)), 44: (NOTE_OFF, None, None)}
    hoover = ride(b, wail, ech={6: 0xA0, 10: 0, 35: 0x60, 38: 0xE0, 44: 0})
    siren = ride(b, {0: (note("F3"), 0x7F, V)} | {i: (note("C4" if i // 8 % 2 else "F3"), 0x70, V, ("S", 0x18)) for i in range(8, 64, 8)} | {63: (NOTE_OFF, None, None)},
                 cut=(0x20, 0x99), ech=(0x20, 0x90))
    drum = {bar * 16 + i: (note(p), v, T) for bar in range(4) for i, p, v in ((2, "C3", 0x70), (3, "C3", 0x50), (7, "F2", 0x78), (10, "C3", 0x68), (13, "F2", 0x70), (15, "Eb3", 0x60))}
    def toms(rvb, ech=0) -> int:
        return ride(b, drum, rvb=rvb, ech=ech)
    ring = b.chain([b.drums("x.x.x.x.x.x.x.x.", "D#6", R)] * 4)

    # the doors are already closing
    b.section(1, hoover=siren, snare=build, bleep=bleep(0x70, (0x90, 0)))
    b.section(4, kick=[kick, kick, kick, stop], snare=[snare, snare, snare, fill], hat=hat, rumble=[rumble((0x38, 0x60)), rumble((0x60, 0x40))], hoover=[hoover, b.rest_chain], tom=[b.rest_chain, toms(0x18)])
    b.section(4, kick=[kick, kick, kick, stop], hat=[tick, hat], tom=[toms(0x18), toms((0x18, 0x90), (0, 0x80))], rumble=[rumble((0x30, 0x50)), rumble((0x50, 0x90))], bleep=[bleep((0x40, 0x80), 0x20), bleep((0x80, 0xC0), (0x20, 0xA0))], snare=[b.rest_chain, snare])
    # into the tunnel, kick and all
    b.section(1, kick=tunnel, snare=snare_far, rumble=rumble((0x90, 0x20)), bleep=bleep((0xC0, 0x40), 0xC0))
    b.section(1, bleep=bleep((0x40, 0x90), 0xE0), tom=toms((0xE0, 0x80), 0x80), hoover=siren)
    b.section(1, snare=build, rumble=rumble((0x20, 0xA0), ech=(0x80, 0)), bleep=bleep((0x90, 0xD0), (0xC0, 0)), tom=toms((0x80, 0x18)))
    b.section(6, kick=[kick, kick, kick, stop, kick, stop], snare=[snare, snare, snare, fill], hat=hat, ride=ring, tom=[toms(0x18), toms((0x18, 0xA0), (0, 0xA0))], hoover=[hoover, b.rest_chain],
              rumble=[rumble((0x60, 0xA0), turn), rumble((0xA0, 0x60), turn)], bleep=[b.rest_chain, bleep((0x60, 0xB0), (0x40, 0xE0))])
    b.section(2, kick=[kick, tunnel], hat=tick, rumble=[rumble((0x60, 0x30)), rumble((0x30, 0x18))], tom=[toms(0x18), toms((0x18, 0xD0), (0, 0x90))])
    return b.save("25_last_train_siren.json")


if __name__ == "__main__":
    for build in (night_drive, pixel_quest, warehouse, amen_rush, tidepool,
                  neon_avenue, riot_grid, crimson_wind, sky_citadel, bamboo_shade,
                  palm_shadow, convertible_sky, night_stakeout,
                  azure_circuit, palm_coast_run,
                  midnight_current, lantern_river, deep_tank, television_gold, first_train_home,
                  rubber_parade, vending_machine, steam_festival, paper_robot, last_train_siren):
        build()
