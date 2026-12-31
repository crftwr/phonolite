"""The two screens. Both are plain PuiKit widgets that draw on the base-unit
grid (one unit = one monospaced cell), so they run on every backend - the
memory backend in tests, macOS windows on a Mac, the Duo's two displays.

Top (16:9, looked at):  the whole song, what is heard now, scope, levels.
Bottom (4:3, touched):  the editor of the current screen.

Both are laid out as windows on a desktop. On the top screen the visualizer is
the desktop: the windows are dark glass, dense enough to read through whatever
it draws, and leave a part of it uncovered.
"""

from __future__ import annotations

import math
import time

from puikit import Font, Style, TextAttribute
from puikit.event import Event, EventType
from puikit.widgets.base import Widget

from .engine import FX, INST_TYPES, STEPS, TRACKS
from .model import hex2, inst_fields, note_name

BG = (8, 10, 14)            # the desktop, and text on a bright fill
WINDOW = (19, 22, 29)
EDGE = (48, 54, 67)
LINE = (38, 43, 54)
WELL = (11, 13, 18)         # sunk into a window: a meter's or slider's track
CAP = (45, 51, 64)          # a key in the hint bar
TEXT = (226, 230, 237)
DIM = (150, 158, 173)
FAINT = (82, 90, 106)
AMBER = (255, 184, 92)
CYAN = (98, 200, 255)
GREEN = (134, 226, 122)
RED = (245, 117, 124)
PURPLE = (199, 146, 234)
PLAYBG = (24, 58, 38)
CURBG = (44, 47, 57)
BEATBG = (25, 29, 38)

# With the visualizer behind the top screen the windows let some of it through.
# The text in front of it is what sets how much: see test_glass_keeps_text_readable.
GLASS = {WINDOW: (12, 14, 20, 218), EDGE: (150, 165, 200, 90), LINE: (150, 165, 200, 45),
         WELL: (0, 0, 0, 110), PLAYBG: (46, 150, 84, 110), BEATBG: (255, 255, 255, 13)}
SHADOW = (0, 0, 0, 90)
GAP_X, GAP_Y = 1.0, 0.45    # between windows: about the same on the glass (a unit is twice as high as wide)
HEAD_Y, ROWS_Y = 1.3, 2.4    # the bottom screen: where a window's column names and rows start
MATRIX_W = 53               # the song on the top screen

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

    def label(self, x, y, s, fg=TEXT, bold=False) -> float:
        """Text in the UI's proportional face, for names and titles (values
        stay on the grid). Returns where it ends."""
        style = Style(fg=fg, attr=TextAttribute.BOLD if bold else TextAttribute.NORMAL)
        self.ctx.draw_text(x, y, s, style, ink=False)
        return x + self.ctx.measure_text(s, style)

    def label_width(self, s, bold=False) -> float:
        return self.ctx.measure_text(s, Style(attr=TextAttribute.BOLD if bold else TextAttribute.NORMAL))

    def pill(self, x, y, w, h, color, radius=5.0, edge=None):
        """A rounded fill; its edge only where there are real corners."""
        if w > 0 and h > 0:
            self.ctx.round_rect(x, y, w, h, Style(bg=color, fg=edge if self.ctx.vector_shapes else None),
                                radius, {"fill": True})

    def cell(self, x, y, s):
        """The value under the cursor."""
        self.pill(x - 0.8, y + 0.04, len(s) + 1.6, 0.92, AMBER)
        self.ctx.draw_text(x, y, s, Style(fg=BG, font=GRID, attr=TextAttribute.BOLD), ink=False)

    def window(self, x, y, w, h, title="", sub="", glass=False, color=AMBER):
        """A window with its title bar, which is one row high."""
        look = GLASS if glass else {}
        if glass:
            self.pill(x - 0.35, y - 0.05, w + 0.7, h + 0.3, SHADOW, 12.0)
        self.pill(x, y, w, h, look.get(WINDOW, WINDOW), 9.0, look.get(EDGE, EDGE))
        if title:
            end = self.label(x + 1, y + 0.12, title, color, bold=True)
            if sub:
                self.label(end + 1, y + 0.12, sub, DIM)
            self.rect(x + 0.1, y + 1.2, w - 0.2, 0.04, look.get(LINE, LINE))


def hint_keys(hint: str) -> list[tuple[str, str]]:
    """"A:OPEN X:SAVE AS A COPY" as [("A", "OPEN"), ("X", "SAVE AS A COPY")]."""
    keys: list[list[str]] = []
    for word in hint.split():
        key, colon, does = word.partition(":")
        if colon:
            keys.append([key, does])
        elif keys:
            keys[-1][1] += " " + word
    return [(k, does) for k, does in keys]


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
        if not glass:
            p.rect(0, 0, p.w, p.h, BG)
        self._menu_bar(p, a, glass)
        top, bottom = 2.0, p.h - 0.4
        p.window(0.6, top, MATRIX_W + 0.6, bottom - top, "SONG", a.path.stem if a.path else "", glass)
        self._song_matrix(p, a, 0.9, top + 1.4, int(bottom - top - 2.5), glass)
        x = 0.6 + MATRIX_W + 0.6 + GAP_X
        self._side(p, a, x, p.w - 0.6 - x, top, bottom, glass)

    def _menu_bar(self, p, a, glass):
        look = GLASS if glass else {}
        p.pill(0.6, 0.2, p.w - 1.2, 1.4, look.get(WINDOW, WINDOW), 9.0, look.get(EDGE, EDGE))
        x = 1.2
        for name in SCREENS[:4]:
            w = p.label_width(name, bold=True) + 2
            if name == a.screen:
                p.pill(x, 0.38, w, 1.04, AMBER, 6.0)
            p.label(x + 1, 0.4, name, BG if name == a.screen else DIM, bold=True)
            x += w + 0.5
        clk = a.sync.clock
        right = []
        if a.recording:
            right.append(("● REC", RED))
        right.append(("▶ PLAY" if clk.playing else "■ STOP", GREEN if clk.playing else DIM))
        right.append((f"{a.song.bpm:5.1f} BPM", TEXT))
        right.append((f"CPU {clk.cpu * 100:3.0f}%", RED if clk.cpu > 0.7 else DIM))
        x = p.w - 1.8 - sum(len(s) for s, _ in right) - 2 * (len(right) - 1)
        for s, c in right:
            p.text(x, 0.4, s, c)
            x += len(s) + 2

    def _song_matrix(self, p, a, x0, y0, rows, glass):
        """The song, a row at a time as blocks PuiKit keeps: this screen is
        redrawn every frame for the scope, and a row is built again only when
        its key changes. All a row's drawing depends on must be in its key."""
        muted = tuple(a.muted)
        names = tuple(a.song.track_names)
        p.ctx.draw_block(("head", names, muted, a.track), x0, y0, (MATRIX_W, 1),
                         lambda b: self._song_head(Painter(b), names, muted, a.track))
        heard_rows = [a.sync.pos[t].song_row for t in range(TRACKS)] if a.sync.clock.playing else []
        top = a.song_scroll_for(rows)
        for i in range(rows):
            r = top + i
            cells = tuple(a.song.song[r])
            heard = tuple(t for t, row in enumerate(heard_rows) if row == r)
            cursor = a.track if a.screen == "SONG" and r == a.song_row else None
            p.ctx.draw_block((r, cells, heard, muted, cursor, glass), x0, y0 + 1 + i, (MATRIX_W, 1),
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
            p.pill(0.1, 0.03, MATRIX_W - 0.2, 0.94, GLASS[band] if glass else band)
        p.text(1, 0, _hex(r), GREEN if heard else DIM)
        for t, v in enumerate(cells):
            cx = 5 + t * 6
            if t == cursor:
                p.cell(cx, 0, hex2(v))
            else:
                fg = FAINT if v is None or (muted[t] and t not in heard) else (GREEN if t in heard else TEXT)
                p.text(cx, 0, hex2(v), fg, bold=t in heard)

    def _side(self, p, a, x, w, top, bottom, glass):
        """The windows beside the song. With the visualizer the scope is
        lower, and TRACKS takes what it leaves."""
        look = GLASS if glass else {}
        now_h, levels_h = 5.2, 6.6
        now_y = bottom - now_h
        levels_y = now_y - GAP_Y - levels_h
        scope_h = 5.2 if glass else levels_y - GAP_Y - top
        ix, iw = x + 1, w - 2           # inside a window

        # the master output, as heard now
        p.window(x, top, w, scope_h, "SCOPE", glass=glass, color=DIM)
        sy, sh = top + 1.5, scope_h - 1.8
        p.rect(ix, sy + sh / 2, iw, 0.05, look.get(LINE, LINE))
        cols = int(iw * 4)
        samples = a.scope_samples(cols * 8)
        p.ctx.draw_polyline(ix, sy, scope_line(samples, cols, iw, sh), Style(fg=CYAN), width=1.5)

        if glass:
            y = top + scope_h + GAP_Y
            self._tracks(p, a, x, y, w, levels_y - GAP_Y - y)

        p.window(x, levels_y, w, levels_h, "LEVELS", glass=glass, color=DIM)
        lv = a.levels()
        my, mh = levels_y + 1.6, levels_h - 2.9
        pitch = iw / (TRACKS + 2.5)
        bw = pitch * 0.62
        for t in range(TRACKS + 2):
            v = min(1.0, (lv[t] if t < len(lv) else 0) * 1.6)
            bx = ix + (t + (0.5 if t >= TRACKS else 0)) * pitch + (pitch - bw) / 2
            c = RED if v > 0.95 else (AMBER if t == a.track else (TEXT if t >= TRACKS else CYAN))
            if t < TRACKS and a.muted[t]:
                c = FAINT
            p.pill(bx, my, bw, mh, look.get(WELL, WELL), 4.0)
            if v > 0.01:
                p.pill(bx, my + mh * (1 - v), bw, mh * v, c, 4.0)
            p.text(bx + bw / 2 - 0.5, my + mh + 0.1, str(t + 1) if t < TRACKS else "LR"[t - TRACKS],
                   AMBER if t == a.track else DIM)

        # where the current track is, and how long things take
        pos = a.sync.pos[a.track]
        p.window(x, now_y, w, now_h, f"T{a.track + 1} {a.song.track_names[a.track]}", glass=glass)
        y = now_y + 1.5
        if a.sync.clock.playing and pos.phrase >= 0:
            p.text(ix, y, f"ROW {_hex(pos.song_row)}  CH {pos.chain if pos.chain != 0xffff else '--':>2}"
                   f".{pos.chain_step:X}  PH {_hex(pos.phrase)}.{pos.phrase_step:X}", GREEN)
        else:
            p.text(ix, y, "ROW --  CH --.-  PH --.-", FAINT)
        lat = a.sync.latency.summary()
        live = f"LIVE {a.live_mode}" + (f" {a.fixed_ms:.0f}ms" if a.live_mode == "FIXED" else "")
        p.text(ix, y + 1.1, live, DIM)
        if lat:
            p.text(ix + 14, y + 1.1, f"in→snd {lat[0]:.1f}ms ({lat[1]:.0f}-{lat[2]:.0f})", TEXT)
        p.text(ix, y + 2.2, f"AV out {a.sync.output_latency_ns() / 1e6:.1f}  disp "
               f"{a.sync.display_latency_ms:.1f}  ofs {a.sync.offset_ms:+.1f} ms", DIM)
        # calibration flash: on the frame the click is heard
        if a.calib and a.calib_flash():
            p.pill(x, top, w, levels_y + levels_h - top, AMBER, 9.0)
            p.ctx.draw_text(x + w / 2 - 2, (top + levels_y + levels_h) / 2 - 0.5, "BEAT",
                            Style(fg=BG, font=GRID, attr=TextAttribute.BOLD), ink=False)


    @staticmethod
    def _tracks(p, a, x, y, w, h):
        """What every track plays, as heard: note, and the effects at work."""
        p.window(x, y, w, h, "TRACKS", glass=True, color=DIM)
        half, rows = (w - 2) / 2, TRACKS // 2
        pitch = min(1.3, (h - 1.6) / rows)
        room = max(1, int((half - 12) // 6))        # how many effects fit
        for t, now in enumerate(a.now.tracks):
            tx, ty = x + 1 + t // rows * half, y + 1.45 + t % rows * pitch
            muted = a.muted[t]
            p.text(tx, ty, str(t + 1), AMBER if t == a.track else DIM)
            p.text(tx + 2, ty, a.song.track_names[t][:5], FAINT if muted else DIM)
            p.text(tx + 8, ty, "---" if now.note is None else note_name(now.note),
                   FAINT if muted or now.note is None else TEXT)
            for k, (f, v) in enumerate(now.fx()[:room]):
                p.text(tx + 12 + k * 6, ty, f"{FX[f]}{v:02X}", FAINT if muted else PURPLE if f == "C" else AMBER)


class BottomView(Widget):
    """The bottom screen: the editor."""

    focusable = True

    def __init__(self, app):
        self.app = app
        self._w = 64.0         # the width and SONG's rows, as last drawn (for taps)
        self._song_rows = 20

    def draw(self, ctx) -> None:
        a, p = self.app, Painter(ctx)
        p.rect(0, 0, p.w, p.h, BG)
        self._w, self._song_rows = p.w, int(p.h - 1.1 - ROWS_Y)
        if a.pads.which():
            a.pads.draw(self, p)
        else:
            getattr(self, "_" + a.screen.lower())(p, a)
        self._hint_bar(p, a)

    def _hint_bar(self, p, a):
        """The keys as caps, each with what it does; a message takes the right end."""
        y, room = p.h - 1, p.w - 1.2
        if a.message:
            w = p.label_width(a.message, bold=True) + 2
            p.pill(p.w - 0.4 - w, y + 0.04, w, 0.92, AMBER, 6.0)
            p.label(p.w + 0.6 - w, y, a.message, BG, bold=True)
            room -= w + 0.6
        keys = hint_keys(a.hint())
        widths = [len(k) + 1 + 0.3 + p.label_width(does) for k, does in keys]
        while keys and sum(widths) + 0.4 * (len(keys) - 1) > room:
            keys.pop(), widths.pop()
        gap = min(1.8, (room - sum(widths)) / max(1, len(keys) - 1))
        x = 0.6
        for (k, does), w in zip(keys, widths):
            p.pill(x, y + 0.08, len(k) + 1, 0.84, CAP, 5.0)
            p.text(x + 0.5, y, k, TEXT)
            p.label(x + len(k) + 1.3, y, does, DIM)
            x += w + gap

    def handle_event(self, event: Event) -> bool:
        if event.type is EventType.MOUSE_CLICK and event.y is not None:
            return self.app.tap(event.x, math.floor(event.y - ROWS_Y), self._w, self._song_rows)
        return False

    # --- screens ---------------------------------------------------------------

    def window(self, p, a, title, sub="", x=0.3, end=None, state=True):
        """A window down to the hint bar, from x to end; its title bar is row
        0. The one edited shows REC and FOLLOW."""
        end = p.w - 0.3 if end is None else end
        p.window(x, 0.05, end - x, p.h - 1.15, title, sub, color=AMBER if state else TEXT)
        if state:
            for on, name, color in ((a.follow, "FOLLOW", CYAN), (a.recording, "● REC", RED)):
                if on:
                    end -= p.label_width(name, bold=True) + 1
                    p.label(end, 0.17, name, color, bold=True)

    def _row_bg(self, p, y, cursor, heard, beat, width):
        """The band behind a row, width units wide from the window's edge."""
        color = PLAYBG if heard else CURBG if cursor else BEATBG if beat else None
        if color:
            p.pill(0.6, y + 0.03, width - 0.9, 0.94, color)

    def _song(self, p, a):
        self.window(p, a, "SONG", f"T{a.track + 1} {a.song.track_names[a.track]}")
        rows = self._song_rows
        top = a.song_scroll_for(rows)
        xs = song_columns(p.w)
        p.text(1, HEAD_Y, "ROW", DIM)
        for t in range(TRACKS):
            p.text(xs[t], HEAD_Y, f"T{t + 1}", AMBER if t == a.track else DIM)
        for i in range(rows):
            r = top + i
            y = ROWS_Y + i
            heard = {t for t in range(TRACKS) if a.sync.clock.playing and a.sync.pos[t].song_row == r}
            self._row_bg(p, y, r == a.song_row, bool(heard), r % 4 == 0, p.w - 0.3)
            p.text(1, y, _hex(r), GREEN if heard else DIM)
            for t in range(TRACKS):
                v = a.song.song[r][t]
                x = xs[t]
                if r == a.song_row and t == a.track:
                    p.cell(x, y, hex2(v))
                else:
                    p.text(x, y, hex2(v), FAINT if v is None else (GREEN if t in heard else TEXT))

    def _chain(self, p, a):
        ch = a.chain
        (x_ph, x_tsp), end = chain_columns(p.w)
        self.window(p, a, f"CHAIN {_hex(ch)}", f"T{a.track + 1} {a.song.track_names[a.track]}", end=end)
        for x, name in ((1, "ST"), (x_ph, "PH"), (x_tsp, "TSP")):
            p.text(x, HEAD_Y, name, DIM)
        pos = a.sync.pos[a.track]
        for s in range(STEPS):
            y = ROWS_Y + s
            ph, tsp = a.song.chains[ch][s]
            heard = a.sync.clock.playing and pos.chain == ch and pos.chain_step == s
            self._row_bg(p, y, s == a.chain_step, heard, s % 4 == 0, end)
            p.text(1, y, f"{s:X}", GREEN if heard else DIM)
            cells = [(x_ph, hex2(ph), ph is None), (x_tsp, f"{tsp:+03d}" if tsp else "00", ph is None)]
            for col, (x, txt, empty) in enumerate(cells):
                if s == a.chain_step and col == a.chain_col:
                    p.cell(x, y, txt)
                else:
                    p.text(x, y, txt, FAINT if empty else TEXT)
        # the phrase under the cursor, read only
        ph = a.song.chains[ch][a.chain_step][0]
        self.window(p, a, "PHRASE --" if ph is None else f"PHRASE {_hex(ph)}", x=end + 0.5, state=False)
        if ph is not None:
            for s, st in enumerate(a.song.phrases[ph]):
                heard = a.sync.clock.playing and pos.phrase == ph and pos.phrase_step == s
                p.text(end + 2, ROWS_Y + s, f"{s:X}  {note_name(st.note)}  {hex2(st.vel)}  {hex2(st.inst)}  "
                       f"{_fx_text(st.fx[0]):<5}  {_fx_text(st.fx[1])}",
                       GREEN if heard else (FAINT if st.empty() else DIM))

    def _phrase(self, p, a):
        ph = a.phrase
        pos = a.sync.pos[a.track]
        xs, end = phrase_columns(p.w)
        self.window(p, a, f"PHRASE {_hex(ph)}", f"T{a.track + 1} {a.song.track_names[a.track]}"
                     + (f" · CHAIN {_hex(a.chain)}" if a.chain is not None else ""), end=end)
        p.text(1, HEAD_Y, "ST", DIM)
        for col, name in ((0, "NOTE"), (1, "VEL"), (2, "INS"), (3, "FX1"), (5, "FX2")):
            p.text(xs[col], HEAD_Y, name, DIM)
        for s in range(STEPS):
            y = ROWS_Y + s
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
                    p.cell(x, y, txt)
                else:
                    p.text(x, y, txt, FAINT if empty else (GREEN if heard else TEXT))
        # what the instrument of the cursor row is
        st = a.song.phrases[ph][a.phrase_step]
        inst = st.inst if st.inst is not None else a.last_inst
        i = a.song.insts[inst]
        self.window(p, a, f"INST {_hex(inst)}", x=end + 0.5, state=False)
        x = end + 1.5
        p.label(x, HEAD_Y + 0.2, f"{i.name}", TEXT, bold=True)
        p.label(x, HEAD_Y + 1.2, INST_TYPES[i.type], CYAN)
        p.text(x, ROWS_Y + 2, "OCT", DIM)
        p.text(x + 4, ROWS_Y + 2, str(a.octave), TEXT)
        p.text(x, ROWS_Y + 4, "FX", DIM)
        for k, (letter, name) in enumerate(FX.items()):
            p.text(x + (k % 2) * 7, ROWS_Y + 5 + k // 2, f"{name}", TEXT if (st.fx[0] or [None])[0] == letter else DIM)

    def _inst(self, p, a):
        i = a.song.insts[a.inst]
        self.window(p, a, f"INST {_hex(a.inst)}", i.name)
        rows = [("TYPE", INST_TYPES[i.type], None)]
        for idx, label, lo, hi, _ in inst_fields(i.type):
            v = i.params[idx]
            rows.append((label, f"{v:6.3f}", (v - lo) / (hi - lo) if hi > lo else 0.0))
        for r, (label, txt, frac) in enumerate(rows):
            y = ROWS_Y + r
            cur = r == a.inst_row
            self._row_bg(p, y, cur, False, False, p.w - 0.3)
            p.label(1.5, y, label, AMBER if cur else DIM)
            if cur:
                p.cell(11, y, txt)
            else:
                p.text(11, y, txt, TEXT)
            if frac is not None:            # a slider
                x, w, k = 21, p.w - 23.5, max(0.0, min(1.0, frac))
                p.pill(x, y + 0.4, w, 0.2, WELL, 3.0)
                p.pill(x, y + 0.4, w * k, 0.2, AMBER if cur else CYAN, 3.0)
                if p.ctx.vector_shapes:
                    p.pill(x + w * k - 0.5, y + 0.25, 1.0, 0.5, AMBER if cur else TEXT, None)

    def _songs(self, p, a):
        self.window(p, a, "SONGS", f"now: {a.path.stem if a.path else 'not saved yet'}")
        p.text(1, HEAD_Y, "NAME", DIM)
        p.text(p.w - 18, HEAD_Y, "CHANGED", DIM)
        rows = self._song_rows
        top = a.file_scroll_for(rows)
        for i, path in enumerate(a.files[top:top + rows]):
            y, cur, now = ROWS_Y + i, top + i == a.file_row, a.is_open(path)
            if cur:
                self._row_bg(p, y, True, False, False, p.w - 0.3)
            if now:
                p.text(1, y, "●", GREEN)
            p.label(3, y, path.stem[:int(p.w) - 22], AMBER if cur else (GREEN if now else TEXT), bold=cur)
            try:
                when = ("sample" if a.library.is_bundled(path) else
                        time.strftime("%Y-%m-%d %H:%M", time.localtime(path.stat().st_mtime)))
            except OSError:
                when = "gone"
            p.text(p.w - 18, y, when, DIM)
        if not a.files:
            p.text(3, ROWS_Y, "No songs here yet", DIM)

    def _lat(self, p, a):
        self.window(p, a, "LATENCY", "A/V sync and input response")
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
            y = ROWS_Y + r
            cur = row is not None and row == a.lat_row
            self._row_bg(p, y, cur, False, False, p.w - 0.3)
            p.label(1.5, y, label, AMBER if cur else DIM)
            p.text(11, y, txt[: int(p.w) - 12], AMBER if cur else TEXT, bold=cur)
        y = 2 + len(lines) + 1
        p.label(1.5, y, "START: click on/off. Adjust OFFSET with R1+left/right until", DIM)
        p.label(1.5, y + 1, "the top screen flashes on it. Piano keys: input latency.", DIM)
        if a.calib:
            p.label(1.5, y + 3, "● CALIBRATING", AMBER, bold=True)
