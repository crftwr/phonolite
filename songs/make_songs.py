"""Builds the sample songs in this folder (songs/*.json).

    python songs/make_songs.py

Each song row is one chain per track, and every chain is four phrases long
(4 bars), so all tracks turn the row together. A track that should be silent
in a section plays a rest chain rather than an empty cell: an empty cell would
send it back to the start of its block (LSDj's rule) instead of keeping quiet.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from phonolite.model import NAMES, NOTE_OFF, Instrument, Song, Step  # noqa: E402

HERE = Path(__file__).resolve().parent
VEL = {"X": 0x7F, "x": 0x60, "o": 0x40, "g": 0x22}   # accent, normal, soft, ghost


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
        d = dict(volume=0.5, attack=0.002, decay=0.3, sustain=0.0, release=0.1,
                 cutoff=1.0, reso=0.0, p1=0.5, p2=0.0, pan=0.0)
        d.update(p)
        self.s.insts[i] = Instrument(name, type_, [d[k] for k in
                                     ("volume", "attack", "decay", "sustain", "release",
                                      "cutoff", "reso", "p1", "p2", "pan")])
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

    def save(self, filename: str) -> Path:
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
    b = Builder("Night Drive", 100, ["KICK", "SNARE", "HAT", "BASS", "ARP", "LEAD", "PAD", "OHAT"])
    K = b.inst(0, "KICK", 3, volume=1.0, decay=0.4, p1=5.0, p2=0.035)
    S = b.inst(1, "SNARE", 4, volume=0.55, decay=0.22, cutoff=0.8, p1=0.75)
    H = b.inst(2, "HAT", 5, volume=0.22, decay=0.04, pan=0.2)
    B = b.inst(3, "SAWBASS", 1, volume=0.5, decay=0.25, sustain=0.5, release=0.08, cutoff=0.3, reso=0.4, p2=0.35)
    A = b.inst(4, "ARP", 0, volume=0.22, decay=0.15, sustain=0.3, cutoff=0.7, p1=0.3, pan=-0.35)
    L = b.inst(5, "LEAD", 0, volume=0.28, attack=0.01, decay=0.4, sustain=0.6, release=0.25, cutoff=0.62, reso=0.2, p1=0.42, pan=0.15)
    P = b.inst(6, "PAD", 2, volume=0.22, attack=0.4, decay=1.5, sustain=0.7, release=1.2, p1=2.0, p2=0.8, pan=-0.1)
    O = b.inst(7, "OHAT", 5, volume=0.2, decay=0.22, pan=-0.2)

    kick = b.chain([b.drums("X...X...X...X...", "C-2", K)] * 3 + [b.drums("X...X...X...X.x.", "C-2", K)])
    kick4 = b.chain([b.drums("X...............", "C-2", K)] * 4)
    snare = b.chain([b.drums("....X.......X...", "D-3", S)] * 3
                    + [b.drums("....X.......X.xx", "D-3", S, {14: ("R", 2)})])
    fill = b.chain([b.drums("....X.......X...", "D-3", S)] * 3
                   + [b.drums("x.x.x.x.XxXxXXXX", "D-3", S)])
    hat = b.chain([b.drums("x.o.x.o.x.o.x.oo", "F#6", H)] * 4)
    ohat = b.chain([b.drums("..x...x...x...x.", "A#6", O)] * 4)

    # A minor - F - C - G, one bar each, by transposing one bass bar from A
    bass_bar = b.line([(0, n("A-1"), 0x7F), (3, n("A-2"), 0x50), (4, n("A-1"), 0x70), (6, n("A-1"), 0x60),
                       (8, n("A-1"), 0x7F), (10, n("A-2"), 0x50, ("S", 2)), (11, n("A-1"), 0x60),
                       (12, n("A-1"), 0x7F), (14, n("E-2"), 0x60)], B)
    prog = [0, -4, 3, -2]
    bass = b.chain([(bass_bar, t) for t in prog])
    bass_hold = b.chain([(b.line([(0, n("A-1"), 0x7F), (12, NOTE_OFF)], B), t) for t in prog])
    arp_m = b.line([(i, n("A-4"), 0x60 if i % 4 else 0x7F, ("A", 0x37)) for i in range(0, 16, 2)], A)
    arp_M = b.line([(i, n("A-4"), 0x60 if i % 4 else 0x7F, ("A", 0x47)) for i in range(0, 16, 2)], A)
    arp = b.chain([(arp_m, 0), (arp_M, -4), (arp_M, 3), (arp_M, -2)])
    pad_m = b.line([(0, n("A-3"), 0x60, ("A", 0x37)), (15, NOTE_OFF)], P)
    pad_M = b.line([(0, n("A-3"), 0x60, ("A", 0x47)), (15, NOTE_OFF)], P)
    pad = b.chain([(pad_m, 0), (pad_M, -4), (pad_M, 3), (pad_M, -2)])
    m1 = b.line([(0, n("E-5"), 0x70), (4, n("C-5")), (6, n("D-5")), (8, n("E-5"), 0x70), (12, n("G-5"), ("S", 3)), (15, NOTE_OFF)], L, 0x60)
    m2 = b.line([(0, n("F-5"), 0x70), (4, n("E-5")), (8, n("C-5"), 0x70), (14, NOTE_OFF)], L, 0x60)
    m3 = b.line([(0, n("E-5"), 0x70), (2, n("G-5")), (4, n("C-6"), 0x70), (8, n("B-5")), (12, n("G-5")), (15, NOTE_OFF)], L, 0x60)
    m4 = b.line([(0, n("D-5"), 0x70), (4, n("B-4")), (8, n("D-5"), 0x70, ("A", 0x05)), (14, NOTE_OFF)], L, 0x60)
    m5 = b.line([(0, n("A-5"), 0x7F, ("S", 4)), (6, n("G-5")), (8, n("E-5"), 0x70), (12, n("C-5")), (15, NOTE_OFF)], L, 0x60)
    lead_a = b.chain([m1, m2, m3, m4])
    lead_b = b.chain([m5, m2, m3, (m4, 0)])

    b.section(2, pad=pad, arp=arp)
    b.section(2, kick=kick, hat=hat, pad=pad, arp=arp, bass=bass_hold)
    b.section(4, kick=kick, snare=[snare, snare, snare, fill], hat=hat, bass=bass, arp=arp, pad=pad)
    b.section(4, kick=kick, snare=[snare, snare, snare, fill], hat=hat, ohat=ohat, bass=bass, arp=arp, lead=[lead_a, lead_b])
    b.section(2, pad=pad, arp=arp, kick=kick4, bass=bass_hold)
    b.section(4, kick=kick, snare=[snare, snare, snare, fill], hat=hat, ohat=ohat, bass=bass, arp=arp, pad=pad, lead=[lead_a, lead_b])
    b.section(2, pad=pad, arp=arp, hat=hat)
    return b.save("01_night_drive.json")


# --- 2. Pixel Quest: chiptune, C major -------------------------------------------

def pixel_quest() -> Path:
    b = Builder("Pixel Quest", 150, ["NOISE", "SNARE", "BASS", "LEAD", "HARM", "ARP", "KICK"])
    NZ = b.inst(0, "NOISE", 5, volume=0.25, decay=0.03)
    SN = b.inst(1, "NSNARE", 4, volume=0.45, decay=0.12, p1=0.95)
    BS = b.inst(2, "TRIBASS", 0, volume=0.35, decay=0.12, sustain=0.6, release=0.03, p1=0.5, cutoff=0.45)
    LD = b.inst(3, "PULSE12", 0, volume=0.25, decay=0.2, sustain=0.6, release=0.05, p1=0.125, pan=0.1)
    HM = b.inst(4, "PULSE25", 0, volume=0.16, decay=0.2, sustain=0.5, release=0.05, p1=0.25, pan=-0.3)
    AR = b.inst(5, "ARP50", 0, volume=0.13, decay=0.08, sustain=0.4, release=0.02, p1=0.5, pan=0.35)
    KK = b.inst(6, "CHIPKICK", 3, volume=0.8, decay=0.18, p1=8.0, p2=0.015)

    noise = b.chain([b.drums("x.o.x.o.x.o.x.o.", "C-7", NZ)] * 4)
    noise_r = b.chain([b.drums("x.o.x.o.x.o.x.o.", "C-7", NZ)] * 3 + [b.drums("xxxxxxxxXxXxXXXX", "C-7", NZ)])
    snare = b.chain([b.drums("....X.......X...", "G-4", SN)] * 3 + [b.drums("....X.......X.XX", "G-4", SN)])
    kick = b.chain([b.drums("X.....X...X.....", "C-3", KK)] * 4)

    # C - Am - F - G
    prog = [0, -3, 5, 7]
    bass_bar = b.line([(0, n("C-2")), (2, n("C-3")), (4, n("C-2")), (6, n("C-3")), (8, n("C-2")),
                       (10, n("C-3")), (12, n("G-2")), (14, n("E-2"))], BS, 0x70)
    bass = b.chain([(bass_bar, t) for t in prog])
    arpM = b.line([(i, n("C-5"), 0x60, ("A", 0x47)) for i in range(16)], AR)
    arpm = b.line([(i, n("C-5"), 0x60, ("A", 0x37)) for i in range(16)], AR)
    arp = b.chain([(arpM, 0), (arpm, -3), (arpM, 5), (arpM, 7)])

    t1 = b.line([(0, n("E-5")), (2, n("G-5")), (4, n("C-6"), 0x7F), (8, n("B-5")), (10, n("A-5")), (12, n("G-5")), (14, n("E-5"))], LD, 0x60)
    t2 = b.line([(0, n("A-5"), 0x7F), (4, n("G-5")), (6, n("E-5")), (8, n("C-5")), (12, n("E-5")), (14, n("D-5"))], LD, 0x60)
    t3 = b.line([(0, n("F-5"), 0x7F), (2, n("A-5")), (4, n("C-6")), (6, n("A-5")), (8, n("F-5")), (12, n("A-5"), ("S", 2)), (14, n("C-6"))], LD, 0x60)
    t4 = b.line([(0, n("D-6"), 0x7F), (4, n("B-5")), (8, n("G-5"), ("A", 0x0C)), (12, n("B-5")), (14, n("D-6"))], LD, 0x60)
    t5 = b.line([(0, n("C-6"), 0x7F), (8, NOTE_OFF), (10, n("G-5")), (12, n("E-5")), (14, n("G-5"))], LD, 0x60)
    theme_a = b.chain([t1, t2, t3, t4])
    theme_b = b.chain([t1, t2, t3, t5])
    h1 = b.line([(0, n("C-5")), (4, n("E-5")), (8, n("G-5")), (12, n("C-5"))], HM, 0x50)
    harm = b.chain([(h1, t) for t in prog])
    # bridge: Am - Em - F - G, a call and answer
    bprog = [-3, 4, 5, 7]
    br1 = b.line([(0, n("C-6"), 0x7F), (3, n("B-5")), (6, n("A-5")), (10, n("E-5")), (12, NOTE_OFF)], LD, 0x60)
    br2 = b.line([(0, n("A-5"), 0x7F, ("R", 3)), (4, n("G-5")), (8, n("F-5")), (12, n("D-5"), ("S", 2))], LD, 0x60)
    bridge = b.chain([(br1, -3), (br1, 4), (br2, 0), (br2, 2)])
    bridge_bass = b.chain([(bass_bar, t) for t in bprog])
    bridge_arp = b.chain([(arpm, -3), (arpm, 4), (arpM, 5), (arpM, 7)])

    b.section(2, arp=arp, noise=noise)
    b.section(4, arp=arp, noise=noise, kick=kick, snare=snare, bass=bass, lead=[theme_a, theme_b])
    b.section(4, arp=arp, noise=[noise, noise, noise, noise_r], kick=kick, snare=snare, bass=bass, lead=[theme_a, theme_b], harm=harm)
    b.section(4, arp=bridge_arp, noise=noise, snare=snare, bass=bridge_bass, lead=bridge)
    b.section(4, arp=arp, noise=[noise, noise, noise, noise_r], kick=kick, snare=snare, bass=bass, lead=[theme_a, theme_b], harm=harm)
    b.section(2, arp=arp, lead=theme_b, harm=harm)
    return b.save("02_pixel_quest.json")


# --- 3. Warehouse: techno, acid line ------------------------------------------------

def warehouse() -> Path:
    b = Builder("Warehouse", 130, ["KICK", "CLAP", "HAT", "ACID", "STAB", "RIDE", "PERC"])
    K = b.inst(0, "KICK909", 3, volume=1.0, decay=0.45, p1=7.0, p2=0.025)
    C = b.inst(1, "CLAP", 4, volume=0.45, decay=0.18, cutoff=0.7, reso=0.2, p1=0.9)
    H = b.inst(2, "HAT", 5, volume=0.22, decay=0.035, pan=0.25)
    A = b.inst(3, "303", 1, volume=0.45, decay=0.18, sustain=0.0, release=0.05, cutoff=0.25, reso=0.85, p2=0.55)
    S = b.inst(4, "STAB", 2, volume=0.22, decay=0.3, release=0.2, p1=1.5, p2=3.0, pan=-0.2)
    R = b.inst(5, "RIDE", 5, volume=0.14, decay=0.3, pan=-0.3)
    P = b.inst(6, "PERC", 2, volume=0.25, decay=0.08, p1=3.5, p2=4.0, pan=0.4)

    kick = b.chain([b.drums("X...X...X...X...", "C-2", K)] * 4)
    kick_end = b.chain([b.drums("X...X...X...X...", "C-2", K)] * 3 + [b.drums("X...X...X.......", "C-2", K)])
    clap = b.chain([b.drums("....X.......X...", "D-3", C)] * 4)
    roll = b.chain([b.drums("....X.......X...", "D-3", C), b.drums("....X...X...X...", "D-3", C),
                    b.drums("X...X...X...X...", "D-3", C, {12: ("R", 3)}), b.drums("X.X.X.X.XxXxXXXX", "D-3", C, {12: ("R", 2)})])
    hat = b.chain([b.drums("..x...x...x...x.", "F#6", H)] * 4)
    hat16 = b.chain([b.drums("o.x.o.x.o.x.o.xo", "F#6", H)] * 4)
    ride = b.chain([b.drums("x.o.x.o.x.o.x.o.", "D#6", R)] * 4)
    perc = b.chain([b.drums("...x..x....x.x..", "A-4", P)] * 4)

    def acid(cut: list[int]) -> int:
        notes = [(0, n("A-1"), 0x7F), (2, n("A-2"), 0x50), (3, n("A-1"), 0x60), (5, n("C-2"), 0x7F, ("S", 1)),
                 (6, n("A-1"), 0x50), (8, n("A-1"), 0x7F), (10, n("E-2"), 0x60), (11, n("G-2"), 0x7F, ("S", 1)),
                 (13, n("A-1"), 0x50), (14, n("A-2"), 0x70)]
        cells = []
        for k, item in enumerate(notes):
            fx = [x for x in item[3:] if isinstance(x, tuple)]
            cells.append((item[0], item[1], item[2], ("C", cut[k % len(cut)]), *fx))
        return b.line(cells, A)

    # the filter opens across a chain, phrase by phrase
    acid_lo = b.chain([acid([0x18, 0x20]), acid([0x20, 0x28]), acid([0x28, 0x30]), acid([0x30, 0x38])])
    acid_mid = b.chain([acid([0x38, 0x48]), acid([0x48, 0x58]), acid([0x58, 0x68]), acid([0x68, 0x78])])
    acid_hi = b.chain([acid([0x80, 0x98]), acid([0x98, 0xB0]), acid([0xB0, 0x90]), acid([0x90, 0x70])])
    stab_p = b.line([(0, n("A-4"), 0x60, ("A", 0x37)), (3, n("A-4"), 0x40, ("A", 0x37)), (10, n("A-4"), 0x50, ("A", 0x37))], S)
    stab = b.chain([stab_p, stab_p, (stab_p, 3), (stab_p, -2)])

    b.section(2, kick=kick, hat=hat)
    b.section(2, kick=kick, hat=hat, perc=perc, acid=acid_lo)
    b.section(4, kick=[kick, kick, kick, kick_end], clap=[clap, clap, clap, roll], hat=hat16, perc=perc, acid=[acid_lo, acid_mid])
    b.section(4, kick=kick, clap=clap, hat=hat16, ride=ride, acid=[acid_mid, acid_hi], stab=stab)
    b.section(2, acid=acid_hi, ride=ride, stab=stab)
    b.section(2, acid=acid_mid, clap=[clap, roll], hat=hat16)
    b.section(4, kick=kick, clap=clap, hat=hat16, ride=ride, perc=perc, acid=[acid_hi, acid_mid], stab=stab)
    b.section(2, kick=[kick, kick_end], hat=hat, acid=acid_lo)
    return b.save("03_warehouse.json")


# --- 4. Amen Rush: drum & bass, 172 BPM -----------------------------------------------

def amen_rush() -> Path:
    b = Builder("Amen Rush", 172, ["KICK", "SNARE", "HAT", "REESE", "BELL", "PAD", "RIDE"])
    K = b.inst(0, "KICK", 3, volume=0.95, decay=0.25, p1=6.0, p2=0.02)
    S = b.inst(1, "SNARE", 4, volume=0.55, decay=0.15, cutoff=0.85, p1=0.65)
    H = b.inst(2, "HAT", 5, volume=0.2, decay=0.03, pan=0.3)
    R = b.inst(3, "REESE", 1, volume=0.45, attack=0.01, decay=0.6, sustain=0.8, release=0.1, cutoff=0.18, reso=0.35, p2=0.15)
    B = b.inst(4, "BELL", 2, volume=0.22, decay=0.8, release=0.6, p1=3.5, p2=2.0, pan=0.25)
    P = b.inst(5, "PAD", 2, volume=0.18, attack=0.8, decay=2.0, sustain=0.8, release=1.5, p1=1.0, p2=0.5, pan=-0.25)
    RD = b.inst(6, "RIDE", 5, volume=0.12, decay=0.35, pan=-0.35)

    k1, k2 = b.drums("X.........X.....", "C-2", K), b.drums("X.........X..x..", "C-2", K)
    s1 = b.drums("....X..g.g..X...", "D-3", S)
    s2 = b.drums("....X..g.gX.X..g", "D-3", S)
    s3 = b.drums(".g..X..g.g..X.xX", "D-3", S, {14: ("R", 2)})
    kick = b.chain([k1, k2, k1, k2])
    snare = b.chain([s1, s2, s1, s3])
    hat = b.chain([b.drums("x.x.x.x.x.x.x.x.", "F#6", H)] * 4)
    ride = b.chain([b.drums("x.o.x.o.x.o.x.o.", "D#6", RD)] * 4)
    # D minor: Dm - Bb - Gm - A
    prog = [0, -4, 5, 7]
    reese_bar = b.line([(0, n("D-1"), 0x7F), (6, n("D-1"), 0x60, ("C", 0x40)), (10, n("F-1"), 0x7F, ("S", 3)), (14, NOTE_OFF)], R)
    reese = b.chain([(reese_bar, t) for t in prog])
    reese_long = b.chain([(b.line([(0, n("D-1"), 0x7F, ("C", 0x30))], R), t) for t in prog])
    bell1 = b.line([(0, n("A-5"), 0x60), (3, n("F-5"), 0x40), (6, n("D-5"), 0x50), (10, n("A-5"), 0x40)], B)
    bell2 = b.line([(0, n("D-6"), 0x60), (4, n("C-6"), 0x40), (8, n("A-5"), 0x50), (12, n("F-5"), 0x40)], B)
    bell = b.chain([(bell1, 0), (bell1, -4), (bell2, -2), (bell2, 0)])
    pad_m = b.line([(0, n("D-4"), 0x60, ("A", 0x37)), (15, NOTE_OFF)], P)
    pad_M = b.line([(0, n("D-4"), 0x60, ("A", 0x47)), (15, NOTE_OFF)], P)
    pad = b.chain([(pad_m, 0), (pad_M, -4), (pad_m, 5), (pad_M, 7)])

    b.section(2, pad=pad, bell=bell)
    b.section(2, pad=pad, bell=bell, hat=hat, snare=b.chain([s1, s1, s1, s3]))
    b.section(4, kick=kick, snare=snare, hat=hat, reese=reese, pad=pad)
    b.section(4, kick=kick, snare=snare, hat=hat, ride=ride, reese=reese, bell=bell)
    b.section(2, pad=pad, bell=bell, reese=reese_long)
    b.section(4, kick=kick, snare=snare, hat=hat, ride=ride, reese=reese, bell=bell, pad=pad)
    b.section(2, pad=pad, ride=ride)
    return b.save("04_amen_rush.json")


# --- 5. Tidepool: downtempo, E minor -----------------------------------------------------

def tidepool() -> Path:
    b = Builder("Tidepool", 84, ["KICK", "RIM", "SHAKER", "BASS", "KEYS", "BELLS", "PAD", "LEAD"])
    K = b.inst(0, "SOFTKICK", 3, volume=0.8, decay=0.5, p1=3.0, p2=0.04)
    RM = b.inst(1, "RIM", 4, volume=0.3, decay=0.06, cutoff=0.9, p1=0.4)
    SH = b.inst(2, "SHAKER", 5, volume=0.12, attack=0.01, decay=0.06, pan=0.3)
    BS = b.inst(3, "SUB", 2, volume=0.5, decay=0.6, sustain=0.6, release=0.2, p1=1.0, p2=0.3)
    KY = b.inst(4, "EPIANO", 2, volume=0.25, decay=1.2, release=0.5, p1=1.0, p2=1.6, pan=-0.2)
    BL = b.inst(5, "BELLS", 2, volume=0.18, decay=1.6, release=1.0, p1=3.5, p2=2.2, pan=0.35)
    PD = b.inst(6, "PAD", 2, volume=0.18, attack=1.2, decay=3.0, sustain=0.85, release=2.0, p1=2.0, p2=0.6)
    LD = b.inst(7, "FLUTE", 0, volume=0.2, attack=0.05, decay=0.5, sustain=0.6, release=0.4, cutoff=0.45, p1=0.48, pan=-0.1)

    # a lazy swing: the off-beats are pushed late by two ticks (DLY)
    kick = b.chain([b.phrase({0: ("C-2", 0x7F, K), 7: ("C-2", 0x50, K, ("D", 2)), 10: ("C-2", 0x60, K)})] * 4)
    rim = b.chain([b.phrase({4: ("A-4", 0x60, RM), 12: ("A-4", 0x60, RM), 15: ("A-4", 0x30, RM, ("D", 3))})] * 4)
    shaker = b.chain([b.phrase({i: ("C-7", 0x60 if i % 4 == 0 else 0x38, SH, ("D", 2) if i % 4 == 2 else None)
                                for i in range(0, 16, 2)})] * 4)
    # Em9 - Cmaj7 - Am7 - B7, keys play the shells with ARP
    prog = [0, -4, 5, 7]
    bass_bar = b.line([(0, n("E-1"), 0x7F), (6, n("E-1"), 0x50, ("D", 2)), (10, n("B-1"), 0x60, ("S", 4)), (14, NOTE_OFF)], BS)
    bass = b.chain([(bass_bar, t) for t in prog])
    keys_m = b.line([(0, n("E-4"), 0x60, ("A", 0x7A)), (6, n("G-4"), 0x40, ("D", 2)), (10, n("B-4"), 0x50)], KY)
    keys_M = b.line([(0, n("E-4"), 0x60, ("A", 0x7B)), (6, n("G#4"), 0x40, ("D", 2)), (10, n("B-4"), 0x50)], KY)
    keys = b.chain([(keys_m, 0), (keys_M, -4), (keys_m, 5), (keys_M, 7)])
    bells1 = b.line([(0, n("B-5"), 0x50), (5, n("G-5"), 0x30), (8, n("E-6"), 0x40), (13, n("D-6"), 0x30)], BL)
    bells2 = b.line([(2, n("F#6"), 0x40), (8, n("B-5"), 0x30), (11, n("A-5"), 0x30, ("D", 3))], BL)
    bells = b.chain([bells1, (bells2, -4), (bells1, 5), (bells2, 7)])
    pad_m = b.line([(0, n("E-3"), 0x60, ("A", 0x37)), (15, NOTE_OFF)], PD)
    pad_M = b.line([(0, n("E-3"), 0x60, ("A", 0x47)), (15, NOTE_OFF)], PD)
    pad = b.chain([(pad_m, 0), (pad_M, -4), (pad_m, 5), (pad_M, 7)])
    f1 = b.line([(0, n("B-5"), 0x60), (4, n("A-5"), ("S", 3)), (6, n("G-5")), (8, n("E-5"), 0x60), (14, NOTE_OFF)], LD, 0x48)
    f2 = b.line([(0, n("G-5"), 0x60), (3, n("A-5")), (6, n("B-5"), ("S", 4)), (10, n("D-6"), 0x60), (15, NOTE_OFF)], LD, 0x48)
    f3 = b.line([(0, n("E-6"), 0x60, ("S", 5)), (8, n("D-6")), (10, n("B-5")), (12, n("A-5"), ("S", 3)), (15, NOTE_OFF)], LD, 0x48)
    f4 = b.line([(0, n("F#5"), 0x60), (6, n("A-5")), (8, n("B-5"), 0x50), (14, NOTE_OFF)], LD, 0x48)
    flute = b.chain([f1, f2, f3, f4])

    b.section(2, pad=pad, bells=bells)
    b.section(2, pad=pad, bells=bells, keys=keys, shaker=shaker)
    b.section(4, kick=kick, rim=rim, shaker=shaker, bass=bass, keys=keys, pad=pad)
    b.section(4, kick=kick, rim=rim, shaker=shaker, bass=bass, keys=keys, lead=flute, bells=bells)
    b.section(2, pad=pad, bells=bells, bass=bass)
    b.section(4, kick=kick, rim=rim, shaker=shaker, bass=bass, keys=keys, lead=flute, pad=pad)
    b.section(2, pad=pad, keys=keys, bells=bells)
    return b.save("05_tidepool.json")


if __name__ == "__main__":
    for build in (night_drive, pixel_quest, warehouse, amen_rush, tidepool):
        build()
