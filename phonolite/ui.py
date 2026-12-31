"""The two screens. Both are plain PuiKit widgets that draw on the base-unit
grid (one unit = one monospaced cell), so they run on every backend - the
memory backend in tests, macOS windows on a Mac, the Duo's two displays.

Top (16:9, looked at):  the whole song, what is heard now, scope, levels.
Bottom (4:3, touched):  the editor of the current screen.
"""

from __future__ import annotations

import time

from puikit import Font, Style, TextAttribute
from puikit.event import Event, EventType
from puikit.widgets.base import Widget

from .engine import FX, INST_TYPES, STEPS, TRACKS
from .model import hex2, inst_fields, note_name

BG = (0, 0, 0)
PANEL = (13, 16, 21)
LINE = (34, 38, 46)
TEXT = (214, 218, 224)
DIM = (125, 133, 144)
FAINT = (70, 76, 88)
AMBER = (255, 180, 84)
CYAN = (89, 194, 255)
GREEN = (127, 217, 98)
RED = (240, 113, 120)
PURPLE = (199, 146, 234)
PLAYBG = (18, 40, 26)
CURBG = (70, 50, 14)
BEATBG = (9, 11, 15)

# With the visualizer behind the top screen its fills let it through, and a
# veil keeps the text readable over it.
VEIL = (0, 0, 0, 125)
GLASS = {PANEL: (13, 16, 21, 170), PLAYBG: (46, 130, 74, 120), BEATBG: (255, 255, 255, 14)}

GRID = Font(monospace=True)     # a GUI backend draws text that names no font proportionally

SCREENS = ("SONG", "CHAIN", "PHRASE", "INST", "LAT")
TRACK_COLORS = (CYAN, CYAN, CYAN, GREEN, GREEN, PURPLE, PURPLE, PURPLE)


# Where the bottom screen's columns start, spread over its width: what is drawn
# and what a tap finds are worked out from the same numbers.

def song_columns(w: float) -> list[float]:
    pitch = (w - 6) / TRACKS
    return [6 + t * pitch for t in range(TRACKS)]


def chain_columns(w: float) -> tuple[list[float], float]:
    """(phrase, transpose), and where the list ends."""
    k = max(1.0, w * 0.35 / 14)
    return [5 * k, 9 * k], 14 * k


def phrase_columns(w: float) -> tuple[list[float], float]:
    """(note, vel, inst, fx1 cmd, fx1 val, fx2 cmd, fx2 val), and where the
    list ends: the instrument's panel takes 16 units after it."""
    k = max(1.0, (w - 16) / 34)
    return [x * k for x in (4, 9, 13, 18, 22, 26, 30)], 34 * k


def column_at(columns: list[float], x: float) -> int:
    """The column a tap at x is on: a cell's box starts one unit before its text."""
    return max([i for i, x0 in enumerate(columns) if x >= x0 - 1], default=0)


def scope_line(samples: list[float], cols: int, w: float, h: float) -> list[float]:
    """The samples as one line in a w by h box (x0, y0, x1, y1, ...): each of
    the columns gives its lowest and its highest, so no peak is lost."""
    n = min(cols, len(samples))
    if n < 1:
        return []
    per = len(samples) // n
    step, mid = w / n, h / 2
    line: list[float] = []
    for i in range(n):
        chunk = samples[i * per:(i + 1) * per]
        a, b = min(chunk), max(chunk)
        if chunk[0] > chunk[-1]:        # falling: the highest comes first
            a, b = b, a
        x = i * step
        line += (x + step * 0.25, mid - a * mid, x + step * 0.75, mid - b * mid)
    return line


class Painter:
    """A few shorthands over a DrawContext."""

    def __init__(self, ctx):
        self.ctx = ctx
        self.w, self.h = ctx.size_units

    def text(self, x, y, s, fg=TEXT, bg=None, bold=False):
        self.ctx.draw_text(x, y, s, Style(
            fg=fg, bg=bg, font=GRID, attr=TextAttribute.BOLD if bold else TextAttribute.NORMAL))

    def rect(self, x, y, w, h, color):
        if w > 0 and h > 0:
            self.ctx.fill_rect(x, y, w, h, Style(bg=color))

    def bar(self, y, color=PANEL):
        self.rect(0, y, self.w, 1, color)


def _fx_text(fx) -> str:
    return "---" if not fx else f"{FX.get(fx[0], '?')}{fx[1]:02X}"


def _hex(v: int) -> str:
    return f"{v:02X}"


class TopView(Widget):
    """The top screen: display only."""

    def __init__(self, app):
        self.app = app

    def draw(self, ctx) -> None:
        a, p = self.app, Painter(ctx)
        glass = ctx.wallpaper           # something shows from behind: the visualizer
        if glass:
            p.rect(0, 1, 53, p.h - 1, VEIL)
        else:
            p.rect(0, 0, p.w, p.h, BG)
        # header
        p.bar(0, GLASS[PANEL] if glass else PANEL)
        x = 1
        for name in SCREENS[:4]:
            cur = name == a.screen
            p.text(x, 0, f" {name} ", BG if cur else DIM, AMBER if cur else None, bold=cur)
            x += len(name) + 3
        clk = a.sync.clock
        right = []
        if a.recording:
            right.append(("● REC", RED))
        right.append(("▶ PLAY" if clk.playing else "■ STOP", GREEN if clk.playing else DIM))
        right.append((f"{a.song.bpm:5.1f} BPM", TEXT))
        right.append((f"CPU {clk.cpu * 100:3.0f}%", RED if clk.cpu > 0.7 else DIM))
        s = "  ".join(t for t, _ in right)
        x = p.w - len(s) - 1
        for t, c in right:
            p.text(x, 0, t, c)
            x += len(t) + 2

        self._song_matrix(p, a, 0, 2, int(p.h) - 3, glass)
        self._side(p, a, 54, glass)

    def _song_matrix(self, p, a, x0, y0, rows, glass):
        """The song, a row at a time as blocks PuiKit keeps: this screen is
        redrawn every frame for the scope, and a row is built again only when
        its key changes. All a row's drawing depends on must be in its key."""
        muted = tuple(a.muted)
        names = tuple(a.song.track_names)
        p.ctx.draw_block(("head", names, muted, a.track), x0, y0, (53, 1),
                         lambda b: self._song_head(Painter(b), names, muted, a.track))
        heard_rows = [a.sync.pos[t].song_row for t in range(TRACKS)] if a.sync.clock.playing else []
        top = a.song_scroll_for(rows)
        for i in range(rows):
            r = top + i
            cells = tuple(a.song.song[r])
            heard = tuple(t for t, row in enumerate(heard_rows) if row == r)
            cursor = a.track if a.screen == "SONG" and r == a.song_row else None
            p.ctx.draw_block((r, cells, heard, muted, cursor, glass), x0, y0 + 1 + i, (53, 1),
                             lambda b: self._song_row(Painter(b), r, cells, heard, muted, cursor, glass))

    @staticmethod
    def _song_head(p, names, muted, track):
        p.text(1, 0, "ROW", DIM)
        for t in range(TRACKS):
            col = AMBER if t == track else (FAINT if muted[t] else DIM)
            p.text(5 + t * 6, 0, names[t][:5] + ("·" if muted[t] else ""), col, bold=t == track)

    @staticmethod
    def _song_row(p, r, cells, heard, muted, cursor, glass):
        band = PLAYBG if heard else (BEATBG if r % 4 == 0 else None)
        if band:
            p.rect(0, 0, 53, 1, GLASS[band] if glass else band)
        p.text(1, 0, _hex(r), GREEN if heard else DIM)
        for t, v in enumerate(cells):
            cx = 5 + t * 6
            if t == cursor:
                p.text(cx - 1, 0, f" {hex2(v)} ", BG, AMBER, bold=True)
            else:
                fg = FAINT if v is None or (muted[t] and t not in heard) else (GREEN if t in heard else TEXT)
                p.text(cx, 0, hex2(v), fg, bold=t in heard)

    def _side(self, p, a, x0, glass):
        w = p.w - x0 - 1
        if glass:
            p.rect(x0 - 1, 1, p.w - x0 + 1, p.h - 1, (0, 0, 0, 95))      # lighter: less to read here
        p.rect(x0 - 1, 1, 0.12, p.h - 1, LINE)
        # scope: the master output, as heard now
        p.text(x0, 2, "SCOPE", DIM)
        sh, sy = 7.0, 3.0
        if not glass:
            p.rect(x0, sy, w, sh, (6, 8, 11))
        p.rect(x0, sy + sh / 2, w, 0.06, LINE)
        cols = int(w * 4)
        samples = a.scope_samples(cols * 8)
        p.ctx.draw_polyline(x0, sy, scope_line(samples, cols, w, sh), Style(fg=CYAN), width=1.5)
        # levels
        p.text(x0, 11, "LEVELS", DIM)
        lv = a.levels()
        mh = 6.0
        for t in range(TRACKS + 2):
            v = min(1.0, (lv[t] if t < len(lv) else 0) * 1.6)
            x = x0 + t * 4 + (1 if t >= TRACKS else 0)
            p.rect(x, 12, 2.5, mh, GLASS[BEATBG] if glass else (17, 20, 26))
            c = RED if v > 0.95 else (AMBER if t == a.track else (TEXT if t >= TRACKS else CYAN))
            if a.muted[t] if t < TRACKS else False:
                c = FAINT
            p.rect(x, 12 + mh * (1 - v), 2.5, mh * v, c)
            p.text(x + 0.5, 18, str(t + 1) if t < TRACKS else "LR"[t - TRACKS], DIM)
        # where the current track is
        pos = a.sync.pos[a.track]
        y = 20
        p.rect(x0, y - 0.5, w, 0.06, LINE)
        p.text(x0, y, f"T{a.track + 1} {a.song.track_names[a.track]:<6}", AMBER)
        if a.sync.clock.playing and pos.phrase >= 0:
            p.text(x0 + 11, y, f"ROW {_hex(pos.song_row)}  CH {pos.chain if pos.chain != 0xffff else '--':>2}"
                   f".{pos.chain_step:X}  PH {_hex(pos.phrase)}.{pos.phrase_step:X}", GREEN)
        lat = a.sync.latency.summary()
        live = f"LIVE {a.live_mode}" + (f" {a.fixed_ms:.0f}ms" if a.live_mode == "FIXED" else "")
        p.text(x0, y + 1, live, DIM)
        if lat:
            p.text(x0 + 16, y + 1, f"in→snd {lat[0]:4.1f}ms ({lat[1]:.1f}-{lat[2]:.1f})", TEXT)
        p.text(x0, y + 2, f"AV  out {a.sync.output_latency_ns() / 1e6:4.1f}  disp "
               f"{a.sync.display_latency_ms:4.1f}  ofs {a.sync.offset_ms:+5.1f} ms", DIM)
        # calibration flash: on the frame the click is heard
        if a.calib and a.calib_flash():
            p.rect(x0, 3, w, 15, AMBER)
            p.text(x0 + w / 2 - 3, 10, "BEAT", BG, AMBER, bold=True)


class BottomView(Widget):
    """The bottom screen: the editor."""

    focusable = True

    def __init__(self, app):
        self.app = app
        self._rows_y = 2       # where the editor's rows start (for taps)
        self._w = 64.0         # the width and SONG's rows, as last drawn (for taps)
        self._song_rows = 21

    def draw(self, ctx) -> None:
        a, p = self.app, Painter(ctx)
        p.rect(0, 0, p.w, p.h, BG)
        p.bar(0)
        self._w, self._song_rows = p.w, int(p.h) - 3
        getattr(self, "_" + a.screen.lower())(p, a)
        # hint bar
        p.bar(p.h - 1)
        room = int(p.w) - 2 - (len(a.message) + 2 if a.message else 0)
        p.text(1, p.h - 1, a.hint()[:max(0, room)], DIM)
        if a.message:
            p.text(p.w - len(a.message) - 1, p.h - 1, a.message, AMBER)

    def handle_event(self, event: Event) -> bool:
        if event.type is EventType.MOUSE_CLICK and event.y is not None:
            return self.app.tap(event.x, int(event.y) - self._rows_y, self._w, self._song_rows)
        return False

    # --- screens ---------------------------------------------------------------

    def _title(self, p, a, title, sub):
        p.text(1, 0, title, AMBER, bold=True)
        p.text(len(title) + 2, 0, sub, DIM)
        state = ("REC " if a.recording else "") + ("FOLLOW" if a.follow else "")
        p.text(p.w - len(state) - 1, 0, state, RED if a.recording else CYAN)

    def _row_bg(self, p, y, cursor_row, heard, beat, width):
        if heard:
            p.rect(0, y, width, 1, PLAYBG)
        elif beat:
            p.rect(0, y, width, 1, BEATBG)

    def _song(self, p, a):
        self._title(p, a, "SONG", f"T{a.track + 1} {a.song.track_names[a.track]}")
        rows = self._song_rows
        top = a.song_scroll_for(rows)
        xs = song_columns(p.w)
        p.text(1, 1, "ROW", DIM)
        for t in range(TRACKS):
            p.text(xs[t], 1, f"T{t + 1}", AMBER if t == a.track else DIM)
        for i in range(rows):
            r = top + i
            y = 2 + i
            heard = {t for t in range(TRACKS) if a.sync.clock.playing and a.sync.pos[t].song_row == r}
            self._row_bg(p, y, r == a.song_row, bool(heard), r % 4 == 0, p.w)
            p.text(1, y, _hex(r), GREEN if heard else DIM)
            for t in range(TRACKS):
                v = a.song.song[r][t]
                x = xs[t]
                if r == a.song_row and t == a.track:
                    p.text(x - 1, y, f" {hex2(v)} ", BG, AMBER, bold=True)
                else:
                    p.text(x, y, hex2(v), FAINT if v is None else (GREEN if t in heard else TEXT))
        self._rows_y = 2

    def _chain(self, p, a):
        ch = a.chain
        self._title(p, a, f"CHAIN {_hex(ch)}", f"T{a.track + 1} {a.song.track_names[a.track]}")
        (x_ph, x_tsp), end = chain_columns(p.w)
        for x, name in ((1, "ST"), (x_ph, "PH"), (x_tsp, "TSP")):
            p.text(x, 1, name, DIM)
        pos = a.sync.pos[a.track]
        for s in range(STEPS):
            y = 2 + s
            ph, tsp = a.song.chains[ch][s]
            heard = a.sync.clock.playing and pos.chain == ch and pos.chain_step == s
            self._row_bg(p, y, s == a.chain_step, heard, s % 4 == 0, end)
            p.text(1, y, f"{s:X}", GREEN if heard else DIM)
            cells = [(x_ph, hex2(ph), ph is None), (x_tsp, f"{tsp:+03d}" if tsp else "00", ph is None)]
            for col, (x, txt, empty) in enumerate(cells):
                if s == a.chain_step and col == a.chain_col:
                    p.text(x - 1, y, f" {txt} ", BG, AMBER, bold=True)
                else:
                    p.text(x, y, txt, FAINT if empty else TEXT)
        # the phrase under the cursor, read only
        ph = a.song.chains[ch][a.chain_step][0]
        p.rect(end + 1, 1, 0.12, 17, LINE)
        if ph is not None:
            p.text(end + 3, 1, f"PHRASE {_hex(ph)}", DIM)
            for s, st in enumerate(a.song.phrases[ph]):
                heard = a.sync.clock.playing and pos.phrase == ph and pos.phrase_step == s
                p.text(end + 3, 2 + s, f"{s:X}  {note_name(st.note)}  {hex2(st.vel)}  {hex2(st.inst)}  "
                       f"{_fx_text(st.fx[0]):<5}  {_fx_text(st.fx[1])}",
                       GREEN if heard else (FAINT if st.empty() else DIM))
        self._rows_y = 2

    def _phrase(self, p, a):
        ph = a.phrase
        self._title(p, a, f"PHRASE {_hex(ph)}", f"T{a.track + 1} {a.song.track_names[a.track]}"
                    + (f" · CHAIN {_hex(a.chain)}" if a.chain is not None else ""))
        pos = a.sync.pos[a.track]
        xs, end = phrase_columns(p.w)
        p.text(1, 1, "ST", DIM)
        for col, name in ((0, "NOTE"), (1, "VEL"), (2, "INS"), (3, "FX1"), (5, "FX2")):
            p.text(xs[col], 1, name, DIM)
        for s in range(STEPS):
            y = 2 + s
            st = a.song.phrases[ph][s]
            heard = a.sync.clock.playing and pos.phrase == ph and pos.phrase_step == s
            self._row_bg(p, y, s == a.phrase_step, heard, s % 4 == 0, end)
            p.text(1, y, f"{s:X}", GREEN if heard else DIM)
            f1, f2 = st.fx
            cells = [note_name(st.note), hex2(st.vel), hex2(st.inst),
                     FX[f1[0]] if f1 else "---", hex2(f1[1] if f1 else None),
                     FX[f2[0]] if f2 else "---", hex2(f2[1] if f2 else None)]
            for col, (x, txt) in enumerate(zip(xs, cells)):
                empty = txt.startswith("-")
                if s == a.phrase_step and col == a.phrase_col:
                    p.text(x - 1, y, f" {txt} ", BG, AMBER, bold=True)
                else:
                    p.text(x, y, txt, FAINT if empty else (GREEN if heard else TEXT))
        # what the instrument of the cursor row is
        st = a.song.phrases[ph][a.phrase_step]
        inst = st.inst if st.inst is not None else a.last_inst
        i = a.song.insts[inst]
        p.rect(end + 1, 1, 0.12, 17, LINE)
        x = end + 3
        p.text(x, 2, f"INST {_hex(inst)}", DIM)
        p.text(x, 3, f"{i.name}", TEXT, bold=True)
        p.text(x, 4, INST_TYPES[i.type], CYAN)
        p.text(x, 6, "OCT", DIM)
        p.text(x + 4, 6, str(a.octave), TEXT)
        p.text(x, 8, "FX", DIM)
        for k, (letter, name) in enumerate(FX.items()):
            p.text(x + (k % 2) * 7, 9 + k // 2, f"{name}", TEXT if (st.fx[0] or [None])[0] == letter else DIM)
        self._rows_y = 2

    def _inst(self, p, a):
        i = a.song.insts[a.inst]
        self._title(p, a, f"INST {_hex(a.inst)}", i.name)
        rows = [("TYPE", INST_TYPES[i.type], None)]
        for idx, label, lo, hi, _ in inst_fields(i.type):
            v = i.params[idx]
            rows.append((label, f"{v:6.3f}", (v - lo) / (hi - lo) if hi > lo else 0.0))
        for r, (label, txt, frac) in enumerate(rows):
            y = 2 + r
            cur = r == a.inst_row
            p.text(1, y, f"{label:<8}", AMBER if cur else DIM)
            p.text(10, y, f" {txt} ", BG if cur else TEXT, AMBER if cur else None, bold=cur)
            if frac is not None:
                p.rect(20, y + 0.3, p.w - 22, 0.4, (17, 20, 26))
                p.rect(20, y + 0.3, (p.w - 22) * max(0.0, min(1.0, frac)), 0.4, AMBER if cur else CYAN)
        p.text(1, 2 + len(rows) + 1, "A: audition   R1+D-pad: value   L1+up/down: instrument", DIM)
        self._rows_y = 2

    def _songs(self, p, a):
        self._title(p, a, "SONGS", f"now: {a.path.stem if a.path else 'not saved yet'}")
        p.text(1, 1, "NAME", DIM)
        p.text(p.w - 17, 1, "CHANGED", DIM)
        rows = self._song_rows
        top = a.file_scroll_for(rows)
        for i, path in enumerate(a.files[top:top + rows]):
            y, cur, now = 2 + i, top + i == a.file_row, a.is_open(path)
            if cur:
                p.rect(0, y, p.w, 1, CURBG)
            if now:
                p.text(1, y, "●", GREEN)
            p.text(3, y, path.stem[:int(p.w) - 22], AMBER if cur else (GREEN if now else TEXT), bold=cur)
            try:
                when = ("sample" if a.library.is_bundled(path) else
                        time.strftime("%Y-%m-%d %H:%M", time.localtime(path.stat().st_mtime)))
            except OSError:
                when = "gone"
            p.text(p.w - 17, y, when, DIM)
        if not a.files:
            p.text(3, 2, "No songs here yet", DIM)
        self._rows_y = 2

    def _lat(self, p, a):
        self._title(p, a, "LATENCY", "A/V sync and input response")
        clk = a.sync.clock
        lat, jit = a.sync.latency.summary(), a.sync.jitter.summary()
        lines = [
            ("DEVICE", a.engine.info, None),
            ("BUFFER", f"{clk.out_ns / 1e6:.1f} ms to output (measured)" if clk.out_ns else
             f"{clk.period}×{clk.periods} frames = {clk.period * clk.periods / (clk.sample_rate or 48000) * 1000:.1f} ms", None),
            ("CPU", f"{clk.cpu * 100:.0f}%   xruns {clk.xruns}", None),
            ("", "", None),
            ("OUT +", f"{a.sync.output_extra_ms:5.1f} ms   (added by the device)", 0),
            ("DISPLAY", f"{a.sync.display_latency_ms:5.1f} ms   (drawn → on screen)", 1),
            ("OFFSET", f"{a.sync.offset_ms:+5.1f} ms   (calibration)", 2),
            ("LIVE", a.live_mode + (f" {a.fixed_ms:.0f} ms" if a.live_mode == "FIXED" else "  (as soon as possible)"), 3),
            ("", "", None),
            ("IN→SND", "--" if not lat else f"{lat[0]:5.1f} ms  min {lat[1]:.1f}  max {lat[2]:.1f}  n={len(a.sync.latency.samples)}", None),
            ("JITTER", "--" if not jit else f"{jit[0]:5.2f} ms  max {jit[2]:.2f}  (off the FIXED booking)", None),
        ]
        for r, (label, txt, row) in enumerate(lines):
            y = 2 + r
            cur = row is not None and row == a.lat_row
            p.text(1, y, f"{label:<8}", AMBER if cur else DIM)
            p.text(10, y, txt[: int(p.w) - 11], BG if cur else TEXT, AMBER if cur else None)
        y = 2 + len(lines) + 1
        p.text(1, y, "START: click on/off. Adjust OFFSET with R1+left/right until", DIM)
        p.text(1, y + 1, "the top screen flashes on it. Piano keys: input latency.", DIM)
        if a.calib:
            p.text(1, y + 3, "● CALIBRATING", AMBER, bold=True)
        self._rows_y = 2
