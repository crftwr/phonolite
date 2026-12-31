"""Phonolite: the app. Two PuiKit windows (the Duo's two screens), one engine.

Run:  python -m phonolite [song.json] [--fps 120] [--period 128] [--null-audio] [--visual tunnel]

Input is read as the Duo's buttons, whichever device sends it:

    Duo (gamepad)        Mac keyboard          does
    D-pad                arrows                move the cursor
    R1 + D-pad           Option + arrows       change the value (up/down ±1, left/right ±12/±16)
    L1 + D-pad           Shift + arrows        left/right: SONG ⇄ CHAIN ⇄ PHRASE ⇄ INST; up/down: track
    A (confirm)          Enter                 put a value in / audition
    B (cancel)           Backspace             clear
    Y                    Z                     note OFF (phrase) / a new chain or phrase
    X                    X                     mute the track
    START                Space                 play / stop
    SELECT               Tab                   the LATENCY screen
    -                    a w s e d f t g y h u j k   play notes (records when REC is on)
    -                    - / =                 octave down / up
    -                    R / V                 REC / FOLLOW
    L1 + SELECT          Shift+Tab, Ctrl/Cmd+B the sound visualizer behind the top screen
"""

from __future__ import annotations

import argparse
import sys
import time
from collections import deque
from pathlib import Path

from puikit import Font, Panel
from puikit.backends import create_backend
from puikit.event import Event, EventType
from puikit.layout import Item, VSplit

from .engine import CHAINS, EMPTY, FX_ORDER, INSTS, NOTE_NONE, NOTE_OFF, PHRASES, SONG_ROWS, STEPS, TRACKS, Engine
from .model import Instrument, Song, Step, demo_song, inst_fields
from .sync import AVSync
from . import visual
from .scenes import SCENES, scene
from .ui import SCREENS, BottomView, TopView, chain_columns, column_at, phrase_columns, song_columns

TOP_SIZE = (96, 27)        # base units: 16:9 at the Duo's cell pitch
BOTTOM_SIZE = (64, 24)     # 4:3
PIANO = "awsedftgyhujk"    # C .. C, like most DAWs' computer keyboard
CLICK_TRACK, CLICK_INST = 7, 31

ARROWS = {"up": (0, -1), "down": (0, 1), "left": (-1, 0), "right": (1, 0),
          "dpad_up": (0, -1), "dpad_down": (0, 1), "dpad_left": (-1, 0), "dpad_right": (1, 0)}


def logical(event: Event) -> tuple[str, object] | None:
    """A KEY event as a Duo button action: ("move"|"edit"|"nav", (dx, dy)),
    ("a"|"b"|"x"|"y"|"play"|"select", None), ("track", ±1), ("piano", n), ..."""
    k, mods = event.key, event.modifiers
    if k is None:
        return None
    if k in ARROWS:
        d = ARROWS[k]
        if "r1" in mods or "alt" in mods:
            return "edit", d
        if "l1" in mods or "shift" in mods:
            return "nav", d
        return "move", d
    if k in ("pageup", "pagedown"):                   # L1 + up/down on a pad
        return "nav", (0, -1 if k == "pageup" else 1)
    if ("cmd" in mods or "ctrl" in mods) and k in ("s", "q"):
        return ("save" if k == "s" else "quit"), None
    if ("cmd" in mods or "ctrl" in mods) and k == "b":
        return "visual", None
    if event.means("enter") and k not in ("space",):
        return "a", None
    if k in ("cancel", "backspace", "delete") or event.means("escape"):
        return "b", None
    if k in ("north", "z"):
        return "y", None
    if k in ("west", "x"):
        return "x", None
    if k in ("start", "space"):
        return "play", None
    if k in ("select", "tab"):
        return ("visual" if "l1" in mods or "shift" in mods else "select"), None
    if k in ("l1", "r1"):
        return "track", -1 if k == "l1" else 1
    if not mods and k in PIANO:
        return "piano", PIANO.index(k)
    if k in ("-", "="):
        return "octave", -1 if k == "-" else 1
    if k == "r":
        return "rec", None
    if k == "v":
        return "follow", None
    return None


class Tracker:
    def __init__(self, engine: Engine, song: Song, *, path: Path | None = None):
        self.engine = engine
        self.song = song
        self.path = path
        self.sync = AVSync(engine)
        self.muted = [False] * TRACKS
        # where the user is
        self.screen = "PHRASE"
        self.prev_screen = "PHRASE"
        self.track = 3
        self.song_row = 0
        self._song_top = 0
        self.chain = song.song[0][self.track] if song.song[0][self.track] is not None else 0
        self.chain_step, self.chain_col = 0, 0
        self.phrase = song.chains[self.chain][0][0] or 0
        self.phrase_step, self.phrase_col = 0, 0
        self.inst, self.inst_row = 3, 0
        self.lat_row = 0
        # what A puts in
        self.last_note, self.last_vel, self.last_inst = 60, None, 3
        self.last_chain, self.last_phrase = 0, 0
        self.last_fx = ["A", 0]
        self.octave = 4
        # modes
        self.recording = False
        self.follow = False
        self.visual: str | None = None      # the visualizer's picture (scenes.SCENES) behind the top screen
        self.live_mode = "ASAP"
        self.fixed_ms = 20.0
        self.calib = False
        self._calib_next = 0.0
        self._calib_beats: deque = deque()
        self.input_source = "keys"
        self.message = ""
        self._message_until = 0.0
        self.dirty = True
        # a short click for calibration
        song.set_inst(CLICK_INST, Instrument("CLICK", 0, [0.6, 0.0005, 0.02, 0.0, 0.01, 1.0, 0.0, 0.5, 0.0, 0.0]))
        for t in range(TRACKS):
            engine.set_track(t, 0.8, 0.0)

    # --- small helpers --------------------------------------------------------

    def say(self, text: str, seconds: float = 1.5) -> None:
        self.message = text
        self._message_until = time.monotonic() + seconds
        self.dirty = True

    def song_scroll_for(self, rows: int) -> int:
        target = self.song_row
        if self.follow and self.sync.clock.playing and self.sync.pos[self.track].song_row >= 0:
            target = self.sync.pos[self.track].song_row
        if target < self._song_top:
            self._song_top = target
        elif target >= self._song_top + rows:
            self._song_top = target - rows + 1
        return max(0, min(self._song_top, SONG_ROWS - rows))

    def scope_samples(self, n: int) -> list[float]:
        return self.engine.scope(int(self.sync.heard_frame_now()), n)

    def levels(self) -> list[float]:
        return self.engine.levels()

    def calib_flash(self) -> bool:
        heard = self.sync.heard_frame_now()
        win = self.sync.sr * 0.07
        return any(b <= heard < b + win for b in self._calib_beats)

    def hint(self) -> str:
        pad = self.input_source == "pad"
        a, b, val, play = ("A", "B", "R1+✚", "START") if pad else ("⏎", "⌫", "⌥+→", "␣")
        return {
            "SONG": f"{a}:入れる {b}:消す {val}:値 X:ミュート {play}:再生",
            "CHAIN": f"{a}:入れる {b}:消す {val}:値 Y:新規 {play}:再生",
            "PHRASE": f"{a}:入れる {b}:消す {val}:値 Y:OFF {play}:ループ",
            "INST": f"{a}:試聴 {val}:値 {play}:ループ",
            "LAT": f"{val}:調整 {play}:クリック SELECT:戻る",
        }[self.screen]

    # --- input ----------------------------------------------------------------

    def handle(self, event: Event) -> bool:
        """Every window's events come here. True when something changed."""
        t_in = self.engine.now_ns()          # first thing: when the input happened
        if event.type is EventType.KEY:
            self.input_source = "pad" if event.hints.get("gamepad") or event.key in (
                "confirm", "cancel", "start", "select", "north", "west", "l1", "r1") or "dpad" in (event.key or "") else "keys"
            act = logical(event)
            if act is None:
                return False
            name, arg = act
            getattr(self, "on_" + name)(arg, t_in) if name in ("piano",) else getattr(self, "on_" + name)(arg)
            self.dirty = True
            return True
        return False

    def tap(self, x: float, row: int, w: float, song_rows: int) -> bool:
        """A touch on the bottom screen, w units wide: put the cursor there."""
        if row < 0:
            return False
        if self.screen == "PHRASE" and row < STEPS:
            self.phrase_step = row
            self.phrase_col = column_at(phrase_columns(w)[0], x)
        elif self.screen == "CHAIN" and row < STEPS:
            self.chain_step, self.chain_col = row, column_at(chain_columns(w)[0], x)
        elif self.screen == "SONG":
            self.song_row = min(SONG_ROWS - 1, self.song_scroll_for(song_rows) + min(row, song_rows - 1))
            self.track = column_at(song_columns(w), x)
        elif self.screen == "INST":
            self.inst_row = max(0, min(row, len(inst_fields(self.song.insts[self.inst].type))))
        self.dirty = True
        return True

    def on_quit(self, _):
        raise SystemExit

    def on_save(self, _):
        path = self.path or Path("song.phonolite.json")
        self.song.save(path)
        self.path = path
        self.say(f"saved {path.name}")

    def on_select(self, _):
        if self.screen == "LAT":
            self.screen = self.prev_screen
            if self.calib:
                self.toggle_calib()
        else:
            self.prev_screen, self.screen = self.screen, "LAT"

    def on_track(self, d):
        self.track = (self.track + d) % TRACKS
        self.say(f"T{self.track + 1} {self.song.track_names[self.track]}", 0.8)

    def on_octave(self, d):
        self.octave = max(0, min(8, self.octave + d))
        self.say(f"OCT {self.octave}", 0.8)

    def on_rec(self, _):
        self.recording = not self.recording

    def on_visual(self, _):
        """The next picture; after the last, none."""
        order = [None, *SCENES]
        self.visual = order[(order.index(self.visual) + 1) % len(order)]
        self.say(f"VISUAL {self.visual or 'OFF'}", 1.2)

    def on_follow(self, _):
        self.follow = not self.follow

    def on_nav(self, d):
        dx, dy = d
        if dy:
            return self.on_track(dy)
        order = SCREENS[:4]
        if self.screen not in order:
            return
        i = order.index(self.screen) + dx
        if not 0 <= i < len(order):
            return
        target = order[i]
        if target == "CHAIN":
            ch = self.song.song[self.song_row][self.track] if self.screen == "SONG" else self.chain
            if ch is None:
                return self.say("チェーンがない")
            self.chain = ch
        elif target == "PHRASE" and self.screen == "CHAIN":
            ph = self.song.chains[self.chain][self.chain_step][0]
            if ph is None:
                return self.say("フレーズがない")
            self.phrase = ph
        elif target == "INST":
            st = self.song.phrases[self.phrase][self.phrase_step]
            self.inst = st.inst if st.inst is not None else self.last_inst
        self.screen = target

    def on_move(self, d):
        dx, dy = d
        if self.screen == "SONG":
            self.song_row = max(0, min(SONG_ROWS - 1, self.song_row + dy))
            self.track = max(0, min(TRACKS - 1, self.track + dx))
        elif self.screen == "CHAIN":
            self.chain_step = (self.chain_step + dy) % STEPS
            self.chain_col = max(0, min(1, self.chain_col + dx))
        elif self.screen == "PHRASE":
            self.phrase_step = (self.phrase_step + dy) % STEPS
            self.phrase_col = max(0, min(6, self.phrase_col + dx))
        elif self.screen == "INST":
            n = len(inst_fields(self.song.insts[self.inst].type)) + 1
            self.inst_row = (self.inst_row + dy) % n
        elif self.screen == "LAT":
            self.lat_row = (self.lat_row + dy) % 4

    # value edits ---------------------------------------------------------------

    def on_edit(self, d):
        dx, dy = d
        big = dx != 0
        delta = (dx if big else -dy)
        s = self.song
        if self.screen == "SONG":
            v = s.song[self.song_row][self.track]
            if v is None:
                return
            v = max(0, min(CHAINS - 1, v + delta * (16 if big else 1)))
            s.set_song(self.song_row, self.track, v)
            self.last_chain = v
        elif self.screen == "CHAIN":
            ph, tsp = s.chains[self.chain][self.chain_step]
            if ph is None:
                return
            if self.chain_col == 0:
                ph = max(0, min(PHRASES - 1, ph + delta * (16 if big else 1)))
                s.set_chain(self.chain, self.chain_step, ph)
                self.last_phrase = ph
            else:
                tsp = max(-48, min(48, tsp + delta * (12 if big else 1)))
                s.set_chain(self.chain, self.chain_step, ph, tsp)
        elif self.screen == "PHRASE":
            self._edit_step(delta, big)
        elif self.screen == "INST":
            self._edit_inst(delta, big)
        elif self.screen == "LAT":
            step = 5.0 if big else 0.5
            sy = self.sync
            if self.lat_row == 0:
                sy.output_extra_ms = max(0.0, sy.output_extra_ms + delta * step)
            elif self.lat_row == 1:
                sy.display_latency_ms = max(0.0, sy.display_latency_ms + delta * step)
            elif self.lat_row == 2:
                sy.offset_ms += delta * step
            else:
                if big or self.live_mode == "ASAP":
                    self.live_mode = "FIXED" if self.live_mode == "ASAP" else "ASAP"
                else:
                    self.fixed_ms = max(2.0, self.fixed_ms + delta)

    def _edit_step(self, delta, big):
        st = self.song.phrases[self.phrase][self.phrase_step]
        st = Step(st.note, st.vel, st.inst, [list(f) if f else None for f in st.fx])
        col = self.phrase_col
        if col == 0:
            if st.note in (NOTE_NONE, NOTE_OFF):
                return
            st.note = max(1, min(127, st.note + delta * (12 if big else 1)))
            self.last_note = st.note
            self._audition(st, self.engine.now_ns())
        elif col == 1:
            if st.vel is None:
                return
            st.vel = self.last_vel = max(0, min(0x7F, st.vel + delta * (16 if big else 1)))
        elif col == 2:
            if st.inst is None:
                return
            st.inst = self.last_inst = max(0, min(INSTS - 2, st.inst + delta * (4 if big else 1)))
        else:
            k = 0 if col < 5 else 1
            f = st.fx[k]
            if f is None:
                return
            if col in (3, 5):
                f[0] = FX_ORDER[(FX_ORDER.index(f[0]) + delta) % len(FX_ORDER)]
            else:
                f[1] = max(0, min(0xFF, f[1] + delta * (16 if big else 1)))
            self.last_fx = list(f)
        self.song.set_step(self.phrase, self.phrase_step, st)

    def _edit_inst(self, delta, big):
        inst = self.song.insts[self.inst]
        inst = Instrument(inst.name, inst.type, list(inst.params))
        if self.inst_row == 0:
            inst.type = (inst.type + delta) % 6
        else:
            fields = inst_fields(inst.type)
            if self.inst_row - 1 >= len(fields):
                return
            idx, _, lo, hi, step = fields[self.inst_row - 1]
            inst.params[idx] = round(max(lo, min(hi, inst.params[idx] + delta * step * (10 if big else 1))), 4)
        self.song.set_inst(self.inst, inst)

    # A, B, X, Y ----------------------------------------------------------------

    def on_a(self, _):
        s = self.song
        if self.screen == "SONG":
            if s.song[self.song_row][self.track] is None:
                s.set_song(self.song_row, self.track, self.last_chain)
            else:
                self.on_nav((1, 0))
        elif self.screen == "CHAIN":
            ph = s.chains[self.chain][self.chain_step][0]
            if ph is None:
                s.set_chain(self.chain, self.chain_step, self.last_phrase)
            else:
                self.phrase = ph
                self.screen = "PHRASE"
        elif self.screen == "PHRASE":
            st = s.phrases[self.phrase][self.phrase_step]
            st = Step(st.note, st.vel, st.inst, [list(f) if f else None for f in st.fx])
            col = self.phrase_col
            if col == 0:
                if st.note in (NOTE_NONE, NOTE_OFF):
                    st.note = self.last_note
                    if st.inst is None:
                        st.inst = self.last_inst
                self._audition(st, self.engine.now_ns())
            elif col == 1 and st.vel is None:
                st.vel = self.last_vel if self.last_vel is not None else 0x7F
            elif col == 2 and st.inst is None:
                st.inst = self.last_inst
            elif col >= 3:
                k = 0 if col < 5 else 1
                if st.fx[k] is None:
                    st.fx[k] = list(self.last_fx)
            s.set_step(self.phrase, self.phrase_step, st)
        elif self.screen == "INST":
            self._audition(Step(self.last_note, 0x7F, self.inst), self.engine.now_ns())

    def on_b(self, _):
        s = self.song
        if self.screen == "SONG":
            v = s.song[self.song_row][self.track]
            if v is not None:
                self.last_chain = v
            s.set_song(self.song_row, self.track, None)
        elif self.screen == "CHAIN":
            ph = s.chains[self.chain][self.chain_step][0]
            if ph is not None:
                self.last_phrase = ph
            s.set_chain(self.chain, self.chain_step, None, 0)
        elif self.screen == "PHRASE":
            st = s.phrases[self.phrase][self.phrase_step]
            st = Step(st.note, st.vel, st.inst, [list(f) if f else None for f in st.fx])
            col = self.phrase_col
            if col == 0:
                st.note, st.inst, st.vel = NOTE_NONE, None, None
            elif col == 1:
                st.vel = None
            elif col == 2:
                st.inst = None
            else:
                st.fx[0 if col < 5 else 1] = None
            s.set_step(self.phrase, self.phrase_step, st)
        elif self.screen == "LAT":
            self.sync.latency.samples.clear()
            self.sync.jitter.samples.clear()

    def on_y(self, _):
        s = self.song
        if self.screen == "PHRASE":
            st = s.phrases[self.phrase][self.phrase_step]
            s.set_step(self.phrase, self.phrase_step, Step(NOTE_OFF, None, None, [list(f) if f else None for f in st.fx]))
        elif self.screen == "SONG":
            c = s.free_chain()
            if c is not None:
                s.set_song(self.song_row, self.track, c)
                self.last_chain = c
        elif self.screen == "CHAIN":
            p = s.free_phrase()
            if p is not None:
                s.set_chain(self.chain, self.chain_step, p)
                self.last_phrase = p

    def on_x(self, _):
        self.muted[self.track] = not self.muted[self.track]
        self.engine.mute(self.track, self.muted[self.track])

    def on_play(self, _):
        if self.screen == "LAT":
            return self.toggle_calib()
        if self.sync.clock.playing or self.engine.clock().playing:
            self.engine.stop()
            self.sync.stopped()
            return
        if self.screen in ("PHRASE", "INST"):
            self.engine.play_phrase(self.track, self.phrase)
        elif self.screen == "CHAIN":
            row = next((r for r in range(SONG_ROWS) if s_has(self.song, r, self.track, self.chain)), 0)
            self.engine.play_song(row)
        else:
            self.engine.play_song(self.song_row)

    # live notes ----------------------------------------------------------------

    def on_piano(self, semitone, t_in):
        note = (self.octave + 1) * 12 + semitone
        st = Step(note, self.last_vel, self.last_inst)
        self._audition(st, t_in)
        self.last_note = note
        if not self.recording or self.screen != "PHRASE":
            return
        pos = self.sync.pos[self.track]
        playing = self.sync.clock.playing and pos.phrase == self.phrase
        if playing:
            # Quantize by when the key was pressed, not when this code ran.
            f_in = self.sync.frame_at(t_in)
            step_len = self.sync.sr * 60.0 / (self.song.bpm * 4)
            k = round((f_in - pos.frame) / step_len)
            step = (pos.phrase_step + k) % STEPS
        else:
            step = self.phrase_step
            self.phrase_step = (self.phrase_step + 1) % STEPS
        self.song.set_step(self.phrase, step, Step(note, self.last_vel, self.last_inst))

    def _audition(self, st: Step, t_in: int) -> None:
        if st.note in (NOTE_NONE, NOTE_OFF):
            return
        inst = st.inst if st.inst is not None else self.last_inst
        at = self.sync.book(t_in, self.fixed_ms) if self.live_mode == "FIXED" else 0
        nid = self.engine.note_on(self.track, st.note, st.vel or 0x7F, inst, t_ns=t_in, at_frame=at)
        self.sync.note_booked(nid, at)
        # no key-up from a pad button: end the note after a while
        clk = self.sync.clock
        start = at or (clk.frame + clk.period * 2)
        self.engine.note_off(self.track, at_frame=int(start + self.sync.sr * 0.35))

    # calibration ----------------------------------------------------------------

    def toggle_calib(self):
        self.calib = not self.calib
        self._calib_beats.clear()
        if self.calib:
            c = self.engine.clock()
            self._calib_next = c.frame + c.period * 4 + self.sync.sr * 0.1

    def _book_clicks(self):
        c = self.sync.clock
        beat = self.sync.sr * 60.0 / self.song.bpm
        while self._calib_next < c.frame + self.sync.sr * 0.25:
            f = int(self._calib_next)
            self.sync.ignore.add(self.engine.note_on(CLICK_TRACK, 96, 0x7F, CLICK_INST, at_frame=f))
            self._calib_beats.append(f)
            self._calib_next += beat
        heard = self.sync.heard_frame_now()
        while self._calib_beats and self._calib_beats[0] < heard - self.sync.sr:
            self._calib_beats.popleft()

    # --- once per video frame ---------------------------------------------------

    def frame(self) -> tuple[bool, bool]:
        """(top needs a redraw, bottom needs a redraw)."""
        moved = self.sync.update()
        if self.calib:
            self._book_clicks()
        if self.follow and moved and self.sync.clock.playing:
            pos = self.sync.pos[self.track]
            if self.screen == "PHRASE" and pos.phrase >= 0:
                self.phrase = pos.phrase
            if self.screen == "CHAIN" and 0 <= pos.chain < CHAINS:
                self.chain = pos.chain
        if self.message and time.monotonic() > self._message_until:
            self.message = ""
            self.dirty = True
        live = bool(self.sync.clock.playing) or self.calib or max(self.levels()) > 0.002
        bottom = self.dirty or moved
        self.dirty = False
        return live or bottom, bottom


def s_has(song: Song, row: int, track: int, chain: int) -> bool:
    return song.song[row][track] == chain


# --- running it ---------------------------------------------------------------

class App:
    """The windows, and the frame pump that drives both."""

    def __init__(self, backend, tracker: Tracker, fps: float = 120.0, *, handheld: bool = False,
                 font_size: float = 15.0):
        self.backend = backend
        self.t = tracker
        self.fps = fps
        #: On the Duo: the screens' sizes are given, so the font is fitted to
        #: them, and the system may end the app once it is out of sight.
        self.handheld = handheld
        self.font_size = font_size
        self.suspended = False
        self.visualizer: visual.Visualizer | None = None
        self.shown: str | None = None      # the picture set as the background
        self.top = Panel(backend)
        self.top.tap_targets = False          # looked at, not touched
        self.top.set_layout(VSplit(Item(TopView(tracker), hints={"reveal_mode": "transparent"})))
        self.bottom_window = None
        if handheld:
            self.fit_font()        # before the bottom window, which is sized by it
        self.bottom_window = backend.create_window(*BOTTOM_SIZE, title="Phonolite — bottom",
                                                   platform_options={"android": {}})
        self.bottom_window.on_event = self._on_bottom_event
        self.bottom = Panel(backend, window=self.bottom_window)
        self.bottom_view = BottomView(tracker)
        self.bottom.set_layout(VSplit(Item(self.bottom_view)))
        self._place_bottom()
        if handheld:
            tracker.input_source = "pad"
            self.fit_font()
            backend.set_background_handler(self.suspend)
        self.frame_times: deque = deque(maxlen=240)

    def _place_bottom(self) -> None:
        try:
            x, y, w, h = self.backend.main_window().frame_px()
            bx, by, bw, bh = self.bottom_window.frame_px()
            self.bottom_window.move_to_px(x + (w - bw) / 2, y + h + 8)
        except Exception:
            pass

    def fit_font(self) -> None:
        """The largest font with which both screens hold their layouts. On a
        screen of its own the bottom window is scaled to BOTTOM_SIZE's height
        (MainActivity.present), so the top one decides. With one screen, the
        bottom window is docked under the top one: the two share its height."""
        b = self.backend
        tw, th = b.size_units
        docked = len(b.screen_frames()) < 2
        if self.bottom_window is None:
            if docked:
                return
            bw, bh = BOTTOM_SIZE[0] * 9, BOTTOM_SIZE[1] * 9     # not there yet: no limit
        else:
            bw, bh = self.bottom_window.size_units
        if docked:
            k = min(tw / TOP_SIZE[0], bw / BOTTOM_SIZE[0], (th + bh) / (TOP_SIZE[1] + BOTTOM_SIZE[1]))
        else:
            k = min(tw / TOP_SIZE[0], th / TOP_SIZE[1], bw / BOTTOM_SIZE[0], bh / BOTTOM_SIZE[1])
        k *= 0.999                          # not a row less by rounding
        if k <= 0 or abs(k - 1) < 0.005:    # a view not laid out yet, or fitted already
            return
        self.font_size *= k
        b.set_base_font(Font(size=self.font_size, monospace=True))     # a RESIZE follows
        if docked:
            uw, uh = b.base_pixel_size
            self.bottom_window.resize_to_px(bw * uw, BOTTOM_SIZE[1] * uh)

    def suspend(self) -> None:
        """Out of sight: save, and let go of the audio device."""
        if self.suspended:
            return
        self.suspended = True
        t = self.t
        if t.calib:
            t.toggle_calib()
        t.engine.stop()
        t.sync.stopped()
        t.on_save(None)
        t.engine.stop_device()

    def resume(self) -> None:
        self.suspended = False
        self.t.engine.start(self.t.engine.backend)
        self.t.dirty = True

    def _on_bottom_event(self, event: Event) -> None:
        self.on_event(event, from_bottom=True)

    def on_event(self, event: Event, from_bottom: bool = False) -> None:
        if event.type is EventType.RESIZE:
            if self.handheld:
                self.fit_font()
            self.render(True, True)
            return
        # Input first, drawing after: a live note is queued before any frame.
        changed = self.t.handle(event)
        if not changed and from_bottom:
            changed = self.bottom.dispatch_event(event)
        if changed:
            self.render(True, True)

    def render(self, top: bool, bottom: bool) -> None:
        if top:
            self.top.render()
        if bottom:
            self.bottom.render()

    def visualize(self) -> None:
        """Set the visualizer as the top screen's background or take it away,
        as the tracker says, and tell it what is heard now."""
        if self.t.visual != self.shown:
            self.shown = self.t.visual
            old, self.visualizer = self.visualizer, visual.Visualizer(self.t) if self.shown else None
            if old and self.visualizer:
                self.visualizer.take_over(old)
            self.backend.set_background(scene(self.shown) if self.shown else None)
            self.t.dirty = True
        if self.visualizer:
            values = self.visualizer.params()
            if values:
                self.backend.set_scene_params("background", **values)

    def frame(self) -> None:
        if self.suspended:
            if not self.backend.main_window.is_visible():
                self.backend.call_later(0.1, self.frame)
                return
            self.resume()
        t0 = time.perf_counter()
        redraw = self.t.frame()
        self.visualize()
        self.render(*redraw)
        took = time.perf_counter() - t0
        self.frame_times.append(took)
        # From this frame's start, so drawing does not add to the period; never
        # at once, so waiting input goes first.
        self.backend.call_later(max(0.001, 1.0 / self.fps - took), self.frame)

    def run(self) -> None:
        self.render(True, True)
        self.backend.call_later(1.0 / self.fps, self.frame)
        try:
            self.backend.run_event_loop(self.on_event)
        except SystemExit:
            pass


def main(argv=None, on_start=None) -> None:
    """``on_start`` gets the App once it is made (the Android launcher keeps it)."""
    ap = argparse.ArgumentParser(description="Phonolite (PuiKit)")
    ap.add_argument("song", nargs="?", help="a song .json (default: the demo)")
    ap.add_argument("--backend", default="gui")
    ap.add_argument("--font-size", type=float, default=15.0)
    ap.add_argument("--fps", type=float, default=120.0, help="frame pump rate")
    ap.add_argument("--period", type=int, default=128, help="audio frames per callback")
    ap.add_argument("--periods", type=int, default=2)
    ap.add_argument("--visual", choices=list(SCENES), type=str.upper,
                    help="the sound visualizer's picture behind the top screen (L1 + SELECT goes through them)")
    ap.add_argument("--null-audio", action="store_true", help="a silent real-time clock")
    args = ap.parse_args(argv)
    handheld = args.backend == "android"

    engine = Engine(period=args.period, periods=args.periods)
    path = Path(args.song) if args.song else None
    song = Song.load(path, engine) if path and path.exists() else demo_song(engine)
    engine.start("null" if args.null_audio else None)
    print("audio:", engine.info, file=sys.stderr)

    kwargs = {"width": TOP_SIZE[0], "height": TOP_SIZE[1], "title": "Phonolite — top"}
    if args.backend not in ("memory", "tui"):
        kwargs["base_font"] = Font(size=args.font_size, monospace=True)
    backend = create_backend(args.backend, **kwargs)
    with backend:
        tracker = Tracker(engine, song, path=path)
        tracker.visual = args.visual
        if path:
            tracker.screen = "SONG"      # a song file opens on its arrangement
        app = App(backend, tracker, fps=args.fps, handheld=handheld, font_size=args.font_size)
        if on_start is not None:
            on_start(app)
        app.run()
    engine.close()


if __name__ == "__main__":
    main()
