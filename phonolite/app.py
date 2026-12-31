"""Phonolite: the app. Two PuiKit windows (the Duo's two screens), one engine.

Run:  python -m phonolite [song.json] [--fps 120] [--period 128] [--null-audio] [--visual tunnel]

Input is read as the Duo's buttons, whichever device sends it:

    Duo (gamepad)        Mac keyboard          does
    D-pad                arrows                move the cursor
    R1 + D-pad           Option + arrows       change the value (up/down ±1, left/right ±12/±16)
    L1 + D-pad           Shift + arrows        left/right: SONG ⇄ CHAIN ⇄ PHRASE ⇄ INST; up/down: track
                                               (on INST: the instrument)
    L1 / R1 alone        -                     the track before / after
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

  L2 held: editing (Cmd may be Ctrl)
    L2 + A / B / Y       Cmd + C / X / V       copy / cut / paste the cell, step or instrument
    L2 + X               Cmd + D               clone: a copy under a free number, put in its place
    L2 + left / right    Cmd + left / right, Cmd+Z / Shift+Cmd+Z   undo / redo
    L2 + up / down       Cmd + up / down       jump 4 rows (SONG: 16)
    L2 + SELECT          Cmd + S               save
    L2 + START           Cmd + O               the SONGS screen: A open, Y new, X save as a copy, B back

  R2 held: playing
    R2 + A / B           R / V                 REC / FOLLOW
    R2 + X / Y           Shift + X / Cmd + U   solo the track / unmute all
    R2 + up / down       ] / [                 tempo up / down
    R2 + left / right    - / =                 octave down / up
    R2 + START           Shift + Space         play the song from the cursor's row, on any screen

  While L2 or R2 is held the bottom screen is a touch pad (pads.py): L2 for the
  values under the cursor, R2 for tracks, mutes and a keyboard. On a Mac , and .
  switch these pads on and off, for the mouse.
"""

from __future__ import annotations

import argparse
import sys
import time
from collections import deque
from copy import deepcopy
from pathlib import Path

from puikit import Font, Panel
from puikit.backends import create_backend
from puikit.event import Event, EventType
from puikit.layout import Item, VSplit

from .engine import CHAINS, EMPTY, FX_ORDER, INSTS, NOTE_NONE, NOTE_OFF, PHRASES, SONG_ROWS, STEPS, TRACKS, Engine
from .library import Library
from .model import Instrument, Song, Step, demo_song, inst_fields, new_song
from .now import NowPlaying
from .sync import AVSync
from . import visual
from .pads import Pads
from .scenes import SCENES, scene
from .ui import SCREENS, BottomView, TopView, chain_columns, column_at, phrase_columns, song_columns

TOP_SIZE = (96, 27)        # base units: 16:9 at the Duo's cell pitch
BOTTOM_SIZE = (64, 24)     # 4:3
PIANO = "awsedftgyhujk"    # C .. C, like most DAWs' computer keyboard
CLICK_TRACK, CLICK_INST = 7, 31

ARROWS = {"up": (0, -1), "down": (0, 1), "left": (-1, 0), "right": (1, 0),
          "dpad_up": (0, -1), "dpad_down": (0, 1), "dpad_left": (-1, 0), "dpad_right": (1, 0)}

#: The pad's buttons that change what the others do while held.
PAD_MODIFIERS = ("l1", "r1", "l2", "r2")
#: What a button does with a trigger held. One not listed does nothing.
LAYERS = {
    "l2": {"confirm": ("copy", None), "cancel": ("cut", None), "north": ("paste", None), "west": ("clone", None),
           "dpad_left": ("undo", None), "dpad_right": ("redo", None),
           "dpad_up": ("jump", -1), "dpad_down": ("jump", 1), "select": ("save", None),
           "start": ("songs", None)},
    "r2": {"confirm": ("rec", None), "cancel": ("follow", None), "west": ("solo", None), "north": ("unmute", None),
           "dpad_up": ("tempo", 1), "dpad_down": ("tempo", -1),
           "dpad_left": ("octave", -1), "dpad_right": ("octave", 1), "start": ("play_song", None)},
}
#: A trigger with A or B arrives by where the button sits.
FACE = {"south": "confirm", "east": "cancel"}
LAYER_HINTS = {
    "l2": "A:COPY B:CUT Y:PASTE X:CLONE ↑↓:JUMP ←→:UNDO SE:SAVE ST:SONGS",
    "r2": "A:REC B:FOLLOW X:SOLO Y:UNMUTE ↑↓:BPM ←→:OCT START:SONG",
}
#: Cmd (or Ctrl) and a key.
COMMANDS = {"s": "save", "q": "quit", "b": "visual", "c": "copy", "x": "cut", "v": "paste",
            "d": "clone", "z": "undo", "o": "songs", "u": "unmute"}


def logical(event: Event) -> tuple[str, object] | None:
    """A KEY event as a Duo button action: ("move"|"edit"|"nav", (dx, dy)),
    ("a"|"b"|"x"|"y"|"play"|"select", None), ("track", ±1), ("piano", n), ..."""
    k, mods = event.key, event.modifiers
    if k is None:
        return None
    for trigger, layer in LAYERS.items():
        if trigger in mods:
            return layer.get(FACE.get(k, k))
    command = "cmd" in mods or "ctrl" in mods
    if k in ARROWS:
        d = ARROWS[k]
        if "r1" in mods or "alt" in mods:
            return "edit", d
        if "l1" in mods or "shift" in mods:
            return "nav", d
        if command:
            return LAYERS["l2"]["dpad_" + k.removeprefix("dpad_")]
        return "move", d
    if k in ("pageup", "pagedown"):                   # L1 + up/down on a pad
        return "nav", (0, -1 if k == "pageup" else 1)
    if command and len(k) == 1:
        name = COMMANDS.get(k)
        if name == "undo" and "shift" in mods:
            name = "redo"
        return (name, None) if name else None
    if event.means("enter") and k not in ("space",):
        return "a", None
    if k in ("cancel", "backspace", "delete") or event.means("escape"):
        return "b", None
    if k in ("north", "z"):
        return "y", None
    if k in ("west", "x"):
        return ("solo" if "shift" in mods else "x"), None
    if k in ("start", "space"):
        return ("play_song" if "shift" in mods else "play"), None
    if k in ("select", "tab"):
        return ("visual" if "l1" in mods or "shift" in mods else "select"), None
    if k in ("l1", "r1"):
        return "track", -1 if k == "l1" else 1
    if not mods and k in PIANO:
        return "piano", PIANO.index(k)
    if k in ("-", "="):
        return "octave", -1 if k == "-" else 1
    if k in ("[", "]"):
        return "tempo", -1 if k == "[" else 1
    if k == "r":
        return "rec", None
    if k == "v":
        return "follow", None
    if k in (",", "."):
        return "pin", "l2" if k == "," else "r2"
    return None


class Tracker:
    def __init__(self, engine: Engine, song: Song, *, path: Path | None = None,
                 library: Library | None = None):
        self.engine = engine
        self.library = library or Library(path.parent if path else Path("."))
        self.sync = AVSync(engine)
        self.muted = [False] * TRACKS
        # where the user is
        self.screen = "PHRASE"
        self.prev_screen = "PHRASE"
        self.songs_from = "SONG"            # where SONGS goes back to
        self.files: list[Path] = []         # what SONGS lists
        self.file_row, self._file_top = 0, 0
        # modes
        self.octave = 4
        self.recording = False
        self.follow = False
        self.visual: str | None = None      # the visualizer's picture (scenes.SCENES) behind the top screen
        self.live_mode = "ASAP"
        self.fixed_ms = 20.0
        self.calib = False
        self._calib_next = 0.0
        self._calib_beats: deque = deque()
        self.input_source = "keys"
        self.layer: str | None = None       # the trigger held on the pad ("l2", "r2"), for the hints and pads
        self.pinned: str | None = None      # the same, kept on from the keyboard
        self.now = NowPlaying()
        self._ringing: int | None = None    # a note a finger holds: the frame it was booked on, or 0
        self.message = ""
        self._message_until = 0.0
        self.dirty = True
        self.clipboard: tuple | None = None     # (the screen it is from, what was copied)
        self._take(song, path)
        for t in range(TRACKS):
            engine.set_track(t, 0.8, 0.0)

    def _take(self, song: Song, path: Path | None) -> None:
        """Work on this song, from its start."""
        self.song = song
        self.path = path
        self.pads = Pads(self)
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
        # a short click for calibration
        song.set_inst(CLICK_INST, Instrument("CLICK", 0, [0.6, 0.0005, 0.02, 0.0, 0.01, 1.0, 0.0, 0.5, 0.0, 0.0]))
        song.forget()
        self._saved = song.text()            # what the file has: tells whether there are edits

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
        if self.layer:
            return LAYER_HINTS[self.layer]
        if self.pads.which():
            return f"{',' if self.pinned == 'l2' else '.'}:CLOSE THE PAD"
        pad = self.input_source == "pad"
        a, b, val, play = ("A", "B", "R1+✚", "START") if pad else ("⏎", "⌫", "⌥+→", "␣")
        new, inst, back = ("Y", "L1+↑↓", "SELECT") if pad else ("Z", "⇧+↑↓", "⇥")
        return {
            "SONG": f"{a}:ENTER {b}:CLEAR {val}:VALUE X:MUTE {new}:NEW {play}:PLAY",
            "CHAIN": f"{a}:ENTER {b}:CLEAR {val}:VALUE X:MUTE {new}:NEW {play}:PLAY",
            "PHRASE": f"{a}:ENTER {b}:CLEAR {val}:VALUE X:MUTE {new}:OFF {play}:LOOP",
            "INST": f"{a}:AUDITION {val}:VALUE {inst}:INST {play}:LOOP",
            "SONGS": f"{a}:OPEN {new}:NEW X:SAVE AS A COPY {b}:BACK",
            "LAT": f"{val}:ADJUST {b}:RESET STATS {play}:CLICK {back}:BACK",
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
            self.song.mark()             # one press is one step to undo
            getattr(self, "on_" + name)(arg, t_in) if name in ("piano",) else getattr(self, "on_" + name)(arg)
            self.dirty = True
            return True
        return self._touch(event, t_in)

    def _touch(self, event: Event, t_in: int) -> bool:
        """A finger on the pads. What they do not take is left to the Panel."""
        if event.type is EventType.MOUSE_DOWN and self.pads.which() and event.button == "left":
            self.pads.down(event.x, event.y, t_in)
            return True
        if event.type is EventType.MOUSE_DRAG:
            return self.pads.drag(event.x, event.y, t_in)
        if event.type is EventType.MOUSE_UP:
            return self.pads.end(t_in)
        return False

    def on_pin(self, pad):
        self.pads.end(self.engine.now_ns())
        self.pinned = None if self.pinned == pad else pad

    def hold(self, layer: str | None) -> None:
        """The trigger held on the pad changed."""
        self.pads.end(self.engine.now_ns())
        self.layer, self.dirty = layer, True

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
        elif self.screen == "SONGS":
            self.file_row = max(0, min(len(self.files) - 1, self._file_top + row))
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
        self._saved = self.song.text()
        self.say(f"SAVED {path.stem}")
        if self.screen == "SONGS":
            self._list_songs()

    # the SONGS screen -------------------------------------------------------------

    def on_songs(self, _):
        if self.screen == "SONGS":
            self.screen = self.songs_from
            return
        if self.screen == "LAT":
            self.on_select(None)
        self.songs_from, self.screen = self.screen, "SONGS"
        self._list_songs()

    def _list_songs(self):
        """Read the folder again, with the cursor on the open song."""
        self.files = self.library.songs()
        self.file_row = next((i for i, p in enumerate(self.files) if self.is_open(p)), 0)

    def is_open(self, path: Path) -> bool:
        return self.path is not None and path.resolve() == self.path.resolve()

    def edited(self) -> bool:
        return self.song.text() != self._saved

    def file_scroll_for(self, rows: int) -> int:
        self._file_top = max(self.file_row - rows + 1, min(self._file_top, self.file_row))
        return self._file_top

    def _switch(self, make) -> bool:
        """Leave the song, its edits saved, for the one make() gives with its
        path. When either fails the song stays."""
        try:
            if self.edited():
                self.song.save(self.path or self.library.fresh("untitled"))
                self._saved = self.song.text()
        except OSError as e:
            self.say(f"NOT SAVED: {e.strerror}", 3)
            return False
        try:
            song, path = make()
        except (OSError, ValueError, TypeError, KeyError, IndexError, AttributeError):
            self.say("CANNOT OPEN THIS FILE", 3)
            return False
        self.engine.stop()
        self.sync.stopped()
        self.set_mutes([False] * TRACKS)
        self.recording = False
        song.engine = self.engine
        song.push_all()
        self._take(song, path)
        self.screen = "SONG"
        self.library.opened(path)
        return True

    def _open_file(self):
        if not self.files:
            return
        listed = self.files[self.file_row]
        if self.is_open(listed):
            self.screen = "SONG"
            return

        def make():
            song = Song.load(listed)
            return song, self.library.own(listed)
        if self._switch(make):
            self.say(f"OPENED {self.path.stem}")

    def _new_file(self):
        def make():
            song, path = new_song(), self.library.fresh("song")
            song.save(path)
            return song, path
        if self._switch(make):
            self.say(f"NEW {self.path.stem}")

    def _save_copy(self):
        """Go on in a copy; the file it was keeps what was last saved."""
        try:
            path = self.library.fresh(self.path.stem.removesuffix(".phonolite") if self.path else "song")
            self.song.save(path)
        except OSError as e:
            return self.say(f"NOT SAVED: {e.strerror}", 3)
        self.path, self._saved = path, self.song.text()
        self.library.opened(path)
        self._list_songs()
        self.say(f"SAVED AS {path.stem}")

    def on_select(self, _):
        if self.screen == "SONGS":
            self.screen = self.songs_from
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
        if self.screen == "SONGS":
            return
        if dy and self.screen == "INST":
            self.inst = self.last_inst = (self.inst + dy) % CLICK_INST
            return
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
                return self.say("NO CHAIN HERE")
            self.chain = ch
        elif target == "PHRASE" and self.screen == "CHAIN":
            ph = self.song.chains[self.chain][self.chain_step][0]
            if ph is None:
                return self.say("NO PHRASE HERE")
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
        elif self.screen == "SONGS":
            self.file_row = max(0, min(len(self.files) - 1, self.file_row + dy))

    def on_jump(self, dy):
        if self.screen == "SONG":
            self.on_move((0, dy * 16))
        elif self.screen != "LAT":
            self.on_move((0, dy * 4))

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
            self.audition(st, self.engine.now_ns())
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
        if self.screen == "SONGS":
            return self._open_file()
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
                self.audition(st, self.engine.now_ns())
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
            self.audition(Step(self.last_note, 0x7F, self.inst), self.engine.now_ns())

    def on_b(self, _):
        if self.screen == "SONGS":
            return self.on_songs(None)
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
        if self.screen == "SONGS":
            return self._new_file()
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
        if self.screen == "SONGS":
            return self._save_copy()
        self.muted[self.track] = not self.muted[self.track]
        self.engine.mute(self.track, self.muted[self.track])

    def set_mutes(self, muted):
        for t, m in enumerate(muted):
            if m != self.muted[t]:
                self.muted[t] = m
                self.engine.mute(t, m)

    def on_solo(self, _):
        """Only the current track; again, all of them."""
        solo = [t != self.track for t in range(TRACKS)]
        if self.muted == solo:
            return self.on_unmute(None)
        self.set_mutes(solo)
        self.say(f"SOLO T{self.track + 1}", 0.8)

    def on_unmute(self, _):
        self.set_mutes([False] * TRACKS)
        self.say("ALL TRACKS ON", 0.8)

    def on_tempo(self, d):
        self.song.set_tempo(self.song.bpm + d)
        self.say(f"BPM {self.song.bpm:g}", 0.8)

    # copy, clone, undo ------------------------------------------------------------

    def on_copy(self, _):
        """What the cursor is on: SONG's cell, a chain's or a phrase's whole
        step, the instrument."""
        s = self.song
        if self.screen == "SONG":
            what = s.song[self.song_row][self.track]
        elif self.screen == "CHAIN":
            what = s.chains[self.chain][self.chain_step]
        elif self.screen == "PHRASE":
            what = s.phrases[self.phrase][self.phrase_step]
        elif self.screen == "INST":
            what = s.insts[self.inst]
        else:
            return
        self.clipboard = self.screen, deepcopy(what)
        self.say("COPIED", 0.8)

    def on_cut(self, _):
        if self.screen not in ("SONG", "CHAIN", "PHRASE"):
            return
        self.on_copy(None)
        self._put({"SONG": None, "CHAIN": [None, 0], "PHRASE": Step()}[self.screen])
        self.say("CUT", 0.8)

    def on_paste(self, _):
        if self.screen in ("LAT", "SONGS"):
            return
        if self.clipboard is None:
            return self.say("NOTHING COPIED")
        source, what = self.clipboard
        if source != self.screen:
            return self.say(f"COPIED FROM {source}")
        self._put(deepcopy(what))
        self.say("PASTED", 0.8)

    def _put(self, what):
        """Replace what on_copy would copy."""
        s = self.song
        if self.screen == "SONG":
            s.set_song(self.song_row, self.track, what)
        elif self.screen == "CHAIN":
            s.set_chain(self.chain, self.chain_step, *what)
        elif self.screen == "PHRASE":
            s.set_step(self.phrase, self.phrase_step, what)
        elif self.screen == "INST":
            s.set_inst(self.inst, what)

    def on_clone(self, _):
        """Copy the chain, phrase or instrument to a free number and use the
        copy here, so that editing it leaves the other places alone."""
        s = self.song
        if self.screen == "SONG":
            old = s.song[self.song_row][self.track]
            if old is None:
                return self.say("NO CHAIN HERE")
            new = s.free_chain()
            if new is None:
                return self.say("NO FREE CHAIN")
            for i, (ph, tsp) in enumerate(s.chains[old]):
                s.set_chain(new, i, ph, tsp)
            s.set_song(self.song_row, self.track, new)
            self.last_chain = new
            self.say(f"CHAIN {old:02X} → {new:02X}")
        elif self.screen in ("CHAIN", "PHRASE"):
            old = s.chains[self.chain][self.chain_step][0]
            if self.screen == "PHRASE" and old != self.phrase:
                return self.say("OPEN IT FROM ITS CHAIN")      # nowhere to put the copy
            if old is None:
                return self.say("NO PHRASE HERE")
            new = s.free_phrase()
            if new is None:
                return self.say("NO FREE PHRASE")
            for i, st in enumerate(s.phrases[old]):
                s.set_step(new, i, deepcopy(st))
            s.set_chain(self.chain, self.chain_step, new)
            self.last_phrase = new
            if self.screen == "PHRASE":
                self.phrase = new
            self.say(f"PHRASE {old:02X} → {new:02X}")
        elif self.screen == "INST":
            old, new = self.inst, s.free_inst()
            if new is None:
                return self.say("NO FREE INST")
            s.set_inst(new, deepcopy(s.insts[old]))
            self.inst = self.last_inst = new
            self.say(f"INST {old:02X} → {new:02X}")

    def on_undo(self, _):
        self._say_undone("UNDO", self.song.undo())

    def on_redo(self, _):
        self._say_undone("REDO", self.song.redo())

    def _say_undone(self, name, edit):
        if edit is None:
            return self.say(f"NOTHING TO {name}")
        setter, args = edit
        what = {"set_song": "SONG", "set_chain": "CHAIN", "set_step": "PHRASE", "set_inst": "INST",
                "set_tempo": "BPM"}[setter.__name__]
        self.say(f"{name} {what}" + ("" if what == "BPM" else f" {args[0]:02X}"))

    def on_play_song(self, _):
        """The song from the cursor's row, whatever the screen and what plays."""
        if self.screen == "LAT":
            return
        if self.engine.clock().playing:
            self.engine.stop()
            self.sync.stopped()
        self.engine.play_song(self.song_row)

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
        self.play_note((self.octave + 1) * 12 + semitone, self.last_vel, t_in)

    def play_note(self, note: int, vel: int | None, t_in: int, hold: bool = False) -> None:
        """A note played by hand, recorded when REC is on. hold: it sounds
        until let_go()."""
        self.audition(Step(note, vel, self.last_inst), t_in, hold)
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
        self.song.set_step(self.phrase, step, Step(note, vel, self.last_inst))

    def audition(self, st: Step, t_in: int, hold: bool = False) -> None:
        if st.note in (NOTE_NONE, NOTE_OFF):
            return
        inst = st.inst if st.inst is not None else self.last_inst
        at = self.sync.book(t_in, self.fixed_ms) if self.live_mode == "FIXED" else 0
        nid = self.engine.note_on(self.track, st.note, st.vel or 0x7F, inst, t_ns=t_in, at_frame=at)
        self.sync.note_booked(nid, at)
        if hold:
            self._ringing = at
            return
        # no key-up from a pad button: end the note after a while
        clk = self.sync.clock
        start = at or (clk.frame + clk.period * 2)
        self.engine.note_off(self.track, at_frame=int(start + self.sync.sr * 0.35))

    def let_go(self, t_in: int) -> None:
        """End the note a finger held; one booked ahead starts first."""
        if self._ringing is None:
            return
        at, self._ringing = self._ringing, None
        end = self.sync.book(t_in, self.fixed_ms) if at else 0
        self.engine.note_off(self.track, at_frame=max(end, at + int(self.sync.sr * 0.03)) if at else 0)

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
        if self.sync.clock.playing:
            self.now.update(self.song, self.sync.heard)
        elif self.sync.pos[0].phrase < 0 and any(n.inst is not None for n in self.now.tracks):
            self.now.stopped()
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
        backend.set_gamepad(modifiers=PAD_MODIFIERS)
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
        self.backend.set_gamepad(modifiers=PAD_MODIFIERS)     # a button let go out of sight is not held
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
        if changed and event.type is not EventType.MOUSE_DRAG:      # those come fast: the next frame draws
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
        held = self.backend.gamepad.held
        layer = next((m for m in LAYERS if m in held), None)
        if layer != self.t.layer:
            self.t.hold(layer)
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


def main(argv=None, on_start=None, library: Library | None = None) -> None:
    """``on_start`` gets the App once it is made (the Android launcher keeps it).
    ``library``: the songs to choose from; by default the ones beside the song,
    or in songs/."""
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
    if library is None:
        folder = path.parent if path else Path("songs") if Path("songs").is_dir() else Path(".")
        library = Library(folder, extra=Path("song.phonolite.json"))
    if path:
        library.opened(path)
    engine.start("null" if args.null_audio else None)
    print("audio:", engine.info, file=sys.stderr)

    kwargs = {"width": TOP_SIZE[0], "height": TOP_SIZE[1], "title": "Phonolite — top"}
    if args.backend not in ("memory", "tui"):
        kwargs["base_font"] = Font(size=args.font_size, monospace=True)
    backend = create_backend(args.backend, **kwargs)
    with backend:
        tracker = Tracker(engine, song, path=path, library=library)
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
