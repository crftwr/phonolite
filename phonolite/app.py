"""Phonolite: the app. Two PuiKit windows (the Duo's two screens), one engine.

Run:  python -m phonolite [song.json] [--fps 120] [--period 128] [--null-audio] [--visual tunnel]

The bottom screen has buttons for everything (shell.py), each with its shortcut
written on it. The shortcuts are the Duo's buttons, whichever device sends them:

    Duo (gamepad)        Mac keyboard          does
    D-pad                arrows                move the cursor
    R1 + D-pad           Option + arrows       change the value (up/down ±1, left/right ±12/±16)
    L1 + D-pad           Shift + arrows        left/right: the screen before / after; up/down: track
                                               (on INST: the instrument)
    L1 / R1 alone        -                     the track before / after
    L2 alone             ,                     SONG, CHAIN, PHRASE: the list or the touch pad (PICK, DRAW)
    R2 alone             .                     EDIT ⇄ LIVE
    -                    1 .. 8                SONG CHAIN PHRASE INST KEYS DRUMS FX MIX
    A (confirm)          Enter                 put a value in / go inside / audition
    B (cancel)           Esc                   back: a level up, or out of a menu
    R1 + B               Backspace             clear
    Y                    Z                     note OFF (phrase) / a new chain or phrase
    X                    X                     mute the track
    START                Space                 play / stop
    SELECT               Tab                   MENU
    -                    a w s e d f t g y h u j k   play notes (records when REC is on)
    A B X Y, left, right a s d f g h           on DRUMS: the pads (up/down: the roll)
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
"""

from __future__ import annotations

import argparse
import math
import sys
import tempfile
import time
import webbrowser
from collections import deque
from copy import deepcopy
from pathlib import Path

from puikit import Font, Panel
from puikit.backends import create_backend
from puikit.event import Event, EventType
from puikit.layout import Item, VSplit

from .buttons import REPEAT, Buttons
from .engine import (CHAINS, EMPTY, FX_ORDER, INST_TYPES, INSTS, NOTE_NONE, NOTE_OFF, PHRASES, SONG_ROWS, STEPS, TRACKS,
                     Engine)
from .export import Export, first_row, free_name
from .library import Library
from .live import Live, chain_length, own_phrase
from .model import UNREADABLE, Instrument, Song, Step, demo_song, inst_fields, new_song
from .now import NowPlaying
from .sync import AVSync
from . import naming, visual
from .pads import Pads
from .scenes import SCENES, scene
from .shell import TYPING, Shell
from .ui import (EDIT, LIVE, ROWS_Y, BottomView, TopView, chain_columns, column_at, list_rows, phrase_columns,
                 song_columns)

TOP_SIZE = (96, 27)        # base units: 16:9 at the Duo's cell pitch
BOTTOM_SIZE = (64, 24)     # 4:3
PIANO = "awsedftgyhujk"    # C .. C, like most DAWs' computer keyboard
CLICK_TRACK, CLICK_INST = 7, 31
TRACK_NAME, INST_NAME, SONG_NAME = 8, 8, 32     # the longest names, in characters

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
#: How long a trigger is held before the bottom bar shows what it does with the
#: others: a short press is a function of its own.
HOLD_NS = 200e6
#: Cmd (or Ctrl) and a key.
COMMANDS = {"s": "save", "q": "quit", "b": "visual", "c": "copy", "x": "cut", "v": "paste",
            "d": "clone", "z": "undo", "o": "songs", "u": "unmute"}


def logical(event: Event, confirm: str = "south") -> tuple[str, object] | None:
    """A KEY event as a Duo button action: ("move"|"edit"|"nav", (dx, dy)),
    ("a"|"b"|"x"|"y"|"play"|"select", None), ("track", ±1), ("piano", n), ...
    confirm: where the pad's OK button sits; with a trigger, A and B arrive by
    where they are."""
    k, mods = event.key, event.modifiers
    if k is None:
        return None
    for trigger, layer in LAYERS.items():
        if trigger in mods:
            return layer.get({"south": "confirm", "east": "cancel"}.get(k, k) if confirm == "south"
                             else {"east": "confirm", "south": "cancel"}.get(k, k))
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
    if k in ("backspace", "delete"):
        return "b", None
    if "r1" in mods and k in ("cancel", "east" if confirm == "south" else "south"):
        return "b", None                              # R1 is for the value: here, away with it
    if k == "cancel" or event.means("escape"):
        return "back", None
    if k in ("north", "z"):
        return "y", None
    if k in ("west", "x"):
        return ("solo" if "shift" in mods else "x"), None
    if k in ("start", "space"):
        return ("play_song" if "shift" in mods else "play"), None
    if k in ("select", "tab"):
        return ("visual" if "l1" in mods or "shift" in mods else "menu"), None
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
    if k in (",", "l2"):
        return "view", None
    if k in (".", "r2"):
        return "live", None
    if not mods and k in tuple("12345678"):
        return "go", (EDIT + LIVE)[int(k) - 1]
    return None


#: Google Play wants the policy to be reachable from inside the app too.
PRIVACY_URL = "https://crftwr.github.io/phonolite/privacy.html"


class Tracker:
    def __init__(self, engine: Engine, song: Song, *, path: Path | None = None,
                 library: Library | None = None):
        self.engine = engine
        self.library = library or Library(path.parent if path else Path("."))
        self.sync = AVSync(engine)
        self.muted = [False] * TRACKS
        self.open_url = lambda url: False   # shows a web page, False if it cannot; main() sets it
        self.export: Export | None = None   # the WAV file being written
        self.export_to = Path.home() / "Music" / "Phonolite"
        self.hand_over = None               # Android: asks where to put the finished file; see on_export
        self.handed: str | None = None      # what came of that: a message, set from any thread
        # where the user is
        self.screen = "PHRASE"
        self.prev_screen = "PHRASE"
        self.view = "list"                  # or "draw": the touch pads of SONG, CHAIN and PHRASE
        self.sheet: str | None = None       # what is open over the screen: "more", "menu", "help", "name"
        self.naming: naming.Naming | None = None   # the name typed on "name"
        self.edit_screen, self.live_screen = "PHRASE", "KEYS"       # where L2's and R2's side was left
        self.shell = Shell(self)
        self._buttons_file = self.library.last.with_name("buttons.json") if self.library.last else None
        self.buttons = Buttons.load(self._buttons_file)
        self.ask_buttons = False            # to be asked about at the first press
        self.click = True                   # a click on the beat while REC is on, when a track is free for it
        self._click_at = 0.0                # the last one booked
        self._rec_loop = False              # REC switched LOOP ROW on
        self._down: tuple | None = None     # a finger on a list: (y, the row it is on, already chosen)
        self._taps: list[int] = []          # TAP's, for the tempo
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
        self.layer: str | None = None       # the trigger held on the pad ("l2", "r2"), for the bottom bar
        self.now = NowPlaying()
        self._ringing: tuple | None = None  # a note a finger holds: the frame it was booked on (or 0), its track
        self.message = ""
        self._message_until = 0.0
        self.dirty = True
        self.clipboard: tuple | None = None     # (the screen it is from, what was copied)
        self._take(song, path)
        self.live = Live(self)

    def _take(self, song: Song, path: Path | None) -> None:
        """Work on this song, from its start."""
        self.song = song
        self.path = path
        self.pads = Pads(self)
        self.track = self.live_from = 3     # live_from: the one it was when LIVE was entered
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

    def track_label(self) -> str:
        name = self.song.track_names[self.track]
        return f"T{self.track + 1}" + (f" {name}" if name != f"T{self.track + 1}" else "")

    # --- where one is ----------------------------------------------------------

    def trail(self) -> tuple:
        """The song row, and the chain, phrase and instrument the way down from
        the cursor leads to; None where there is none."""
        s, screen = self.song, self.screen if self.screen in EDIT else self.edit_screen
        chain, phrase = self.chain, self.phrase
        if screen == "SONG":
            chain = s.song[self.song_row][self.track]
            phrase = next((ph for ph, _ in s.chains[chain] if ph is not None), None) if chain is not None else None
        elif screen == "CHAIN":
            phrase = s.chains[chain][self.chain_step][0]
        if screen == "INST":
            inst = self.inst
        elif phrase is None:
            inst = None
        else:
            steps = s.phrases[phrase]
            inst = steps[self.phrase_step].inst if screen == "PHRASE" else next(
                (st.inst for st in steps if st.inst is not None), None)
            inst = self.last_inst if inst is None else inst
        return self.song_row, chain, phrase, inst

    def on_go(self, screen) -> None:
        """To a screen. Down the song it follows the cursor, up it goes back."""
        self.leave()
        if screen in LIVE:
            self.screen = self.live_screen = screen
            self.pads._seen.pop("drums", None)          # look for the drums again
            return
        if self.screen in LIVE:
            self.screen = self.edit_screen
            self.rejoin()
        if self.screen not in EDIT:
            self.screen = self.edit_screen
        _, chain, phrase, inst = self.trail()
        deep = EDIT.index(screen)
        if deep > EDIT.index(self.screen):
            if deep >= 1 and chain is None:
                return self.say("NO CHAIN HERE: ADD ONE")
            if deep >= 2 and phrase is None:
                return self.say("NO PHRASE HERE: ADD ONE")
            if chain != self.chain:
                self.chain, self.chain_step = chain, 0
            if phrase is not None and deep >= 2 and self.screen in ("SONG", "CHAIN"):
                self.phrase = phrase
                if self.screen == "SONG":
                    self.chain_step = next(i for i, (ph, _) in enumerate(self.song.chains[chain]) if ph is not None)
            if deep == 3:
                self.inst = inst
        self.screen = self.edit_screen = screen

    def rejoin(self) -> None:
        """Back from LIVE, where another track may have been chosen: go on
        with that one, unless it has nothing here."""
        if self.track != self.live_from and self.edit_screen != "SONG" and not self.walk_to(self.track):
            self.track = self.live_from

    def walk_to(self, track: int) -> bool:
        """The same place on another track. False when it has nothing there."""
        chain = self.song.song[self.song_row][track]
        steps = self.song.chains[chain] if chain is not None else []
        there = [i for i, (ph, _) in enumerate(steps) if ph is not None]
        if not there:
            return False
        self.track, self.chain = track, chain
        if self.chain_step not in there:
            self.chain_step = there[0]
        self.phrase = steps[self.chain_step][0]
        return True

    def leave(self) -> None:
        """Another screen comes: nothing of this one goes on."""
        self.pads.end(self.engine.now_ns())
        self.sheet = None
        if self.screen == "DRUMS" and self.pads.came_with is not None:
            self.track = self.pads.came_with
        if self.screen not in LIVE:
            self.live_from = self.track
        if self.screen == "LAT" and self.calib:
            self.toggle_calib()

    def on_live(self, _):
        self.on_go(self.edit_screen if self.screen in LIVE else self.live_screen)

    def on_view(self, _):
        """The list, or the touch pad for what the cursor is on. DRUMS: the
        pads, or the steps."""
        if self.screen == "DRUMS":
            self.pads.end(self.engine.now_ns())
            self.sheet, self.pads.bar = None, None
            self.pads.steps = not self.pads.steps
            return
        if self.screen not in ("SONG", "CHAIN", "PHRASE"):
            return
        self.leave()
        self.view = "list" if self.view == "draw" else "draw"

    def on_menu(self, _):
        if self.screen == "SONGS":
            return self.on_songs(None)
        if self.screen == "LAT":
            return self.on_lat(None)
        self._sheet("menu")

    def on_more(self, _):
        self._sheet("more")

    def on_help(self, _):
        self._sheet("help")

    def on_export(self, _):
        """The song once through as a WAV file, with the mutes and faders as
        they are. It goes to ``export_to``; with ``hand_over(path, name)`` it is
        a temporary file, for the system to put where the user says."""
        if self.export:
            return self._say_export()
        if first_row(self.song) is None:
            return self.say("THE SONG IS EMPTY", 3)
        try:
            if self.hand_over:
                path = Path(tempfile.gettempdir()) / "export.wav"
            else:
                self.export_to.mkdir(parents=True, exist_ok=True)
                path = free_name(self.export_to, self._export_name())
        except OSError as e:
            return self.say(f"NOT EXPORTED: {e.strerror}", 3)
        self._export_as = self._export_name()
        self.export = Export(self.song, path, self.muted, self.live.volume)
        self.export.start()
        self._say_export()

    def _export_name(self) -> str:
        return self.path.stem.removesuffix(".phonolite") if self.path else "song"

    def _say_export(self) -> None:
        text = f"EXPORTING {int(self.export.progress * 100)}%"
        if text != self.message:
            self.say(text, 3)

    def _export_frame(self) -> None:
        """Once a frame: how far it is, and what to do with the file."""
        if self.handed:
            self.handed, text = None, self.handed
            self.say(text, 4)
        if not self.export:
            return
        if self.export.is_alive():
            return self._say_export()
        done, self.export = self.export, None
        if done.error:
            self.say(f"NOT EXPORTED: {done.error}", 4)
        elif self.hand_over:
            self.say("CHOOSE WHERE TO SAVE IT")
            self.hand_over(str(done.path), f"{self._export_as}.wav")
        else:
            self.say(f"EXPORTED TO {done.path.parent.name}/{done.path.name}", 5)

    def on_privacy(self, _):
        """The privacy policy, in the browser; its address where there is none."""
        if not self.open_url(PRIVACY_URL):
            self.say(PRIVACY_URL.removeprefix("https://"), 8)

    def on_buttons(self, _):
        """Ask which face button is which (buttons.py)."""
        self.ask_buttons = False
        self._new_buttons = Buttons()
        self._sheet("buttons")

    def _answer(self, letter: str) -> None:
        if not self._new_buttons.answer(self.shell.page, letter):
            return self.say("NOT THAT ONE")
        self.shell.page += 1
        if self._new_buttons.settled:
            self.buttons, self.sheet, self.shell.page = self._new_buttons, None, 0      # App tells the pad
            try:
                self.buttons.save(self._buttons_file)
            except OSError as e:
                return self.say(f"NOT SAVED: {e.strerror}", 3)
            self.say(f"{self.buttons.names()['A']} IS OK, {self.buttons.names()['B']} GOES BACK", 3)

    # names ------------------------------------------------------------------------

    def _name(self, name: naming.Naming) -> None:
        self.naming, self.sheet = name, None
        self._sheet("name")
        self.shell.cursor = naming.FIRST

    def on_name_track(self, _):
        song, track = self.song, self.track

        def done(text):
            song.set_track_name(track, text or f"T{track + 1}")
        self._name(naming.Naming(f"NAME OF TRACK {track + 1}", song.track_names[track], TRACK_NAME, done))

    def inst_here(self) -> int:
        """The instrument the cursor leads to."""
        inst = self.trail()[3]
        return self.last_inst if inst is None else inst

    def on_name_inst(self, _):
        song, i = self.song, self.inst_here()
        nameless = Instrument().name

        def done(text):
            inst = song.insts[i]
            song.set_inst(i, Instrument(text or nameless, inst.type, list(inst.params)))
        name = song.insts[i].name
        self._name(naming.Naming(f"NAME OF INST {i:02X}", "" if name == nameless else name, INST_NAME, done))

    def on_name_song(self, _):
        """On SONGS the file the cursor is on, elsewhere the open song."""
        path = self.path
        if self.screen == "SONGS" and self.files:
            path = self.files[self.file_row]
            if self.library.is_bundled(path):
                return self.say("A SAMPLE: OPEN IT FIRST", 3)

        def done(text):
            if not text:
                return "TYPE A NAME"
            is_open = path is None or self.is_open(path)
            try:
                new = self.library.rename(path or self.library.fresh("untitled"), text)
                if is_open and not new.exists():        # it was never saved
                    self.song.save(new)
                    self._saved = self.song.text()
                if is_open:
                    self.path = new
                    self.library.opened(new)
            except OSError as e:
                return e.strerror if isinstance(e, FileExistsError) else f"NOT RENAMED: {e.strerror}"
            if self.screen == "SONGS":
                self._list_songs()
                self.file_row = next((i for i, p in enumerate(self.files) if p == new), self.file_row)
            self.say(f"NOW CALLED {new.stem}")
        name = path.stem.removesuffix(".phonolite") if path else ""
        self._name(naming.Naming("NAME OF THE SONG", name, SONG_NAME, done, upper=False))

    def on_type(self, char):
        self.naming.type(char)

    def on_name_delete(self, _):
        self.naming.delete()

    def on_name_clear(self, _):
        self.naming.clear()

    def on_name_shift(self, _):
        self.naming.tap_shift()

    def on_caret(self, d):
        self.naming.move(d)

    def on_name_ok(self, _):
        wrong = self.naming.done(self.naming.text.strip())
        if wrong:
            return self.say(wrong, 3)
        self.sheet = None

    def on_name_cancel(self, _):
        self.sheet = None

    def _sheet(self, name):
        self.pads.end(self.engine.now_ns())
        self.sheet = None if self.sheet == name else name
        self.shell.cursor = self.shell.page = 0

    # --- input ----------------------------------------------------------------

    def handle(self, event: Event) -> bool:
        """Every window's events come here. True when something changed."""
        t_in = self.engine.now_ns()          # first thing: when the input happened
        if event.type is EventType.KEY:
            self.input_source = "pad" if event.hints.get("gamepad") or event.key in (
                "confirm", "cancel", "start", "select", "north", "west", *PAD_MODIFIERS) or "dpad" in (event.key or "") else "keys"
            letter = event.hints.get("gamepad_button")
            if letter in ("a", "b", "x", "y") and (self.sheet == "buttons" or self.ask_buttons):
                if self.sheet == "buttons":
                    self._answer(letter)
                else:
                    self.on_buttons(None)
                self.dirty = True
                return True
            act = self.shell.typed(event) or logical(event, self.buttons.confirm)
            if act is None:
                return False
            name, arg = act
            if name == "move" and self.drumming() and not self.sheet and str(letter).endswith(REPEAT):
                return False                 # a pad held is one hit
            self.song.mark()             # one press is one step to undo
            if not (self.sheet and name not in TYPING and self.shell.button(name, arg, t_in)):
                self.act(name, arg, t_in)
            self.dirty = True
            return True
        return self._touch(event, t_in)

    def act(self, name: str, arg, t_in: int) -> None:
        """Do what a key or a button on the screen stands for."""
        do = getattr(self, "on_" + name)
        do(arg, t_in) if name == "piano" else do(arg)

    def _touch(self, event: Event, t_in: int) -> bool:
        """A finger on the bottom screen."""
        if event.type is EventType.MOUSE_DOWN and event.button == "left":
            self._down = None
            if self.shell.down(event.x, event.y, t_in):
                self.dirty = True
            elif self.pads.which():
                self.pads.down(event.x, event.y, t_in)
            else:
                self._list_down(event.x, event.y)
            return True
        if event.type is EventType.MOUSE_DRAG:
            return self._list_drag(event.y) if self._down else self.pads.drag(event.x, event.y, t_in)
        if event.type is EventType.MOUSE_UP:
            was, self._down = self._down, None
            if was and was[2]:
                self.enter()
            return bool(was) | self.shell.up() | self.pads.end(t_in)
        return False

    def _list_down(self, x: float, y: float) -> None:
        w, h = self.pads.size
        before = self._cell()
        self.tap(x, math.floor(y - ROWS_Y), w, list_rows(h))
        self._down = y, self._scrolled(), y >= ROWS_Y and self._cell() == before

    def _cell(self) -> tuple:
        """What the cursor is on."""
        return {"SONG": (self.song_row, self.track), "CHAIN": (self.chain_step, self.chain_col),
                "PHRASE": (self.phrase_step, self.phrase_col), "SONGS": (self.file_row,)}.get(self.screen, ())

    def _scrolled(self) -> int:
        return self._file_top if self.screen == "SONGS" else self._song_top

    def _list_drag(self, y: float) -> bool:
        """The list goes with the finger; the cursor stays on the screen."""
        y0, top0, again = self._down
        if abs(y - y0) < 0.8:
            return True
        self._down = y0, top0, False        # no longer a tap
        rows = list_rows(self.pads.size[1])
        top = top0 + round(y0 - y)
        if self.screen == "SONG":
            self._song_top = top = max(0, min(SONG_ROWS - rows, top))
            self.song_row = max(top, min(top + rows - 1, self.song_row))
        elif self.screen == "SONGS":
            self._file_top = top = max(0, min(len(self.files) - rows, top))
            self.file_row = max(top, min(top + rows - 1, len(self.files) - 1, self.file_row))
        self.dirty = True
        return True

    def enter(self) -> None:
        """The value the cursor is on, touched again: inside it, or where
        there is nothing (or nothing deeper) to what sets it."""
        s = self.song
        here = {"SONG": s.song[self.song_row][self.track],
                "CHAIN": s.chains[self.chain][self.chain_step][0] if self.chain_col == 0 else None}.get(self.screen)
        self.dirty = True
        self.song.mark()
        if self.screen == "SONGS" or here is not None:
            self.on_a(None)
        elif self.screen in ("SONG", "CHAIN", "PHRASE"):
            self.on_view(None)

    def hold(self, layer: str | None) -> None:
        """The trigger held on the pad changed."""
        self.layer, self.dirty = layer, True

    def tap(self, x: float, row: int, w: float, song_rows: int) -> bool:
        """A touch on the bottom screen, w units wide: put the cursor there."""
        if row < 0:
            if self.screen == "SONG":       # a track's name
                self.track, self.dirty = column_at(song_columns(w), x), True
            return self.screen == "SONG"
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
        elif self.screen == "LAT" and 4 <= row < 8:
            self.lat_row = row - 4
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
            self.on_lat(None)
        self.leave()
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
        except UNREADABLE:
            self.say("CANNOT OPEN THIS FILE", 3)
            return False
        self.engine.stop()
        self.sync.stopped()
        self.set_mutes([False] * TRACKS)
        self.recording = self._rec_loop = False
        self._click_at = 0.0
        self.live.reset()
        song.engine = self.engine
        song.push_all()
        self._take(song, path)
        self.screen = self.edit_screen = "SONG"
        self.view = "list"
        self.library.opened(path)
        return True

    def _open_file(self):
        if not self.files:
            return
        listed = self.files[self.file_row]
        if self.is_open(listed):
            self.screen = self.edit_screen = "SONG"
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

    def on_lat(self, _):
        """The LATENCY screen, and back."""
        if self.screen == "SONGS":
            self.screen = self.songs_from
        self.leave()
        if self.screen == "LAT":
            self.screen = self.prev_screen
        else:
            self.prev_screen, self.screen = self.screen, "LAT"

    def on_track(self, d):
        """The track before or after. Inside the song (CHAIN, PHRASE) the one
        that has something in this row, and there."""
        if self.screen in ("CHAIN", "PHRASE"):
            for k in range(1, TRACKS):
                if self.walk_to((self.track + d * k) % TRACKS):
                    break
            else:
                return self.say(f"NO OTHER TRACK IN ROW {self.song_row:02X}")
        else:
            self.track = (self.track + d) % TRACKS
        self.say(self.track_label(), 0.8)

    def on_octave(self, d):
        self.octave = max(0, min(8, self.octave + d))
        self.say(f"OCT {self.octave}", 0.8)

    def on_rec(self, _):
        """On DRUMS it also gets the row going round, for hit after hit to
        come on top; switched off, the song goes on."""
        self.recording = not self.recording
        if self.screen != "DRUMS":
            return
        if not self.recording:
            if self._rec_loop:
                self.live.set_loop(False)
            self._rec_loop = False
            return
        if not self.live.loop:
            self.live.set_loop(True)
            self._rec_loop = True
        if self.engine.clock().playing != 1:
            if all(not chain_length(self.song, c) for c in self.song.song[self.song_row]):
                own_phrase(self, self.track, self.song_row, 0)      # something to go round
            self.on_play_song(None)

    def on_click(self, _):
        self.click = not self.click

    def _book_click(self):
        """The beat, on a track that has nothing to play: with none free there
        is music enough to keep time by."""
        sync, taken = self.sync, {k for k, _, _ in self.pads.lanes}
        pos = next((p for p in sync.pos if p.phrase >= 0), None)
        if pos is None:
            return
        step = self.step_frames()
        at = pos.frame + (4 - pos.phrase_step % 4) * step
        if at > sync.clock.frame + sync.sr * 0.25 or at < self._click_at + 2 * step:
            return
        for track in reversed(range(TRACKS)):
            phrase = self.pads.shown_phrase(track)
            if track not in taken and track != self.track and not self.muted[track] and (
                    phrase is None or all(st.note in (NOTE_NONE, NOTE_OFF) for st in self.song.phrases[phrase])):
                high = pos.phrase_step >= 12
                self.sync.ignore.add(self.engine.note_on(track, 96 if high else 84, 0x60, CLICK_INST, at_frame=int(at)))
                self._click_at = at
                return

    def step_frames(self) -> float:
        """How many frames a step lasts."""
        return self.sync.sr * 60.0 / (self.song.bpm * 4)

    def drumming(self) -> bool:
        """The buttons and the letter keys are the drum pads."""
        return self.screen == "DRUMS" and not self.pads.steps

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
        order = LIVE if self.screen in LIVE else EDIT
        if self.screen not in order:
            return
        i = order.index(self.screen) + dx
        if 0 <= i < len(order):
            self.on_go(order[i])

    def on_move(self, d):
        dx, dy = d
        if self.screen in LIVE:
            self.pads.move(dx, dy)
        elif self.screen == "SONG":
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
        elif self.screen != "LAT" and self.screen not in LIVE:
            self.on_move((0, dy * 4))

    # value edits ---------------------------------------------------------------

    def on_edit(self, d):
        dx, dy = d
        big = dx != 0
        delta = (dx if big else -dy)
        s = self.song
        if self.screen in LIVE:
            self.pads.edit(dx, dy)
        elif self.screen == "SONG":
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
            inst.type = (inst.type + delta) % len(INST_TYPES)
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
        if self.screen in LIVE:
            return self.pads.confirm()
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
                self.on_go("PHRASE")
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
        if self.screen in LIVE:
            return self.pads.cancel()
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

    def on_back(self, _):
        """Out of here: a level up, or off a screen that was opened. On the
        LIVE screens the button has a job of its own."""
        if self.screen == "LAT":
            self.on_lat(None)
        elif self.screen not in EDIT:
            self.on_b(None)
        elif self.screen != "SONG":
            self.on_go(EDIT[EDIT.index(self.screen) - 1])

    def on_y(self, _):
        if self.screen == "SONGS":
            return self._new_file()
        if self.screen in LIVE:
            return self.pads.north()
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
        if self.drumming():
            return self.pads.strike(2, 0x7F, self.engine.now_ns())
        self.on_mute(None)

    def on_mute(self, _):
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

    def on_tap_tempo(self, _):
        """The tempo of the last few taps."""
        now = self.engine.now_ns()
        if self._taps and now - self._taps[-1] > 2e9:
            self._taps.clear()
        self._taps = [*self._taps[-7:], now]
        if len(self._taps) < 3:
            return self.say("TAP ON…", 1.0)
        self.song.set_tempo(round(60e9 * (len(self._taps) - 1) / (now - self._taps[0])))
        self.say(f"BPM {self.song.bpm:g}", 0.8)

    # what is set for playing (live.py) ----------------------------------------------

    def on_loop_row(self, _):
        self.live.set_loop(not self.live.loop)
        self.say("THE ROW LOOPS" if self.live.loop else "THE SONG GOES ON", 1.2)

    def on_hold(self, _):
        """An effect stays on when the finger lifts; switched off, all end."""
        self.live.hold = not self.live.hold
        if not self.live.hold:
            self.live.all_off()

    def on_fx_off(self, _):
        self.live.all_off()

    def on_faders(self, _):
        for t in range(TRACKS):
            self.live.set_volume(t, 0.8)

    def on_clear_bar(self, _):
        """DRUMS: the lane's hits. KEYS: what the track plays in the bar."""
        if self.screen == "DRUMS":
            if self.pads.lanes:
                self.pads._own = None
                self.pads.clear_lane()
            return
        if self.pads.shown_phrase(self.track) is None:
            return self.say("NOTHING HERE")
        phrase = own_phrase(self, self.track, *self.pads.place(self.track))
        if phrase is not None:
            for i in range(STEPS):
                self.song.set_step(phrase, i, Step())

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
            return self.say("ON THE EDIT SCREENS")
        self.clipboard = self.screen, deepcopy(what)
        self.say("COPIED", 0.8)

    def on_cut(self, _):
        if self.screen not in ("SONG", "CHAIN", "PHRASE"):
            return
        self.on_copy(None)
        self._put({"SONG": None, "CHAIN": [None, 0], "PHRASE": Step()}[self.screen])
        self.say("CUT", 0.8)

    def on_paste(self, _):
        if self.screen not in EDIT:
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
                "set_tempo": "BPM", "set_track_name": "TRACK"}[setter.__name__]
        number = "" if what == "BPM" else f" {args[0] + 1}" if what == "TRACK" else f" {args[0]:02X}"
        self.say(f"{name} {what}{number}")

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
            rows = [self.song_row, *range(SONG_ROWS)]
            row = next((r for r in rows if s_has(self.song, r, self.track, self.chain)), 0)
            self.engine.play_song(row)
        else:
            self.engine.play_song(self.song_row)

    # live notes ----------------------------------------------------------------

    def on_piano(self, semitone, t_in):
        if self.drumming():
            if PIANO[semitone] in "asdfgh":
                self.pads.strike("asdfgh".index(PIANO[semitone]), 0x7F, t_in)
            return
        self.play_note((self.octave + 1) * 12 + semitone, self.last_vel, t_in)

    def play_note(self, note: int, vel: int | None, t_in: int, hold: bool = False) -> None:
        """A note played by hand, recorded when REC is on. hold: it sounds
        until let_go()."""
        self.audition(Step(note, vel, self.last_inst), t_in, hold)
        self.last_note = note
        if not self.recording or self.screen not in ("PHRASE", "KEYS"):
            return
        if self.screen == "KEYS" and self.sync.clock.playing == 1:      # into what the track plays now
            return self.pads.record(self.track, self.sync.frame_at(t_in), Step(note, vel, self.last_inst))
        phrase = own_phrase(self, self.track, *self.pads.place(self.track)) if self.screen == "KEYS" else self.phrase
        if phrase is None:
            return
        pos = self.sync.pos[self.track]
        if self.sync.clock.playing and pos.phrase == phrase:
            step = self.quantized(pos, t_in)
        else:
            step = self.phrase_step
            self.phrase_step = (self.phrase_step + 1) % STEPS
        self.song.set_step(phrase, step, Step(note, vel, self.last_inst))

    def quantized(self, pos, t_in: int) -> int:
        """The step nearest to when a key was pressed, not to when this code
        ran. pos: what a track is heard to play."""
        return (pos.phrase_step + round((self.sync.frame_at(t_in) - pos.frame) / self.step_frames())) % STEPS

    def audition(self, st: Step, t_in: int, hold: bool = False, track: int | None = None,
                 end: bool = True) -> None:
        if st.note in (NOTE_NONE, NOTE_OFF):
            return
        track = self.track if track is None else track
        inst = st.inst if st.inst is not None else self.last_inst
        at = self.sync.book(t_in, self.fixed_ms) if self.live_mode == "FIXED" else 0
        nid = self.engine.note_on(track, st.note, st.vel or 0x7F, inst, t_ns=t_in, at_frame=at)
        self.sync.note_booked(nid, at)
        if hold:
            self._ringing = at, track
            return
        if not end:
            return
        # no key-up from a pad button: end the note after a while
        clk = self.sync.clock
        start = at or (clk.frame + clk.period * 2)
        self.engine.note_off(track, at_frame=int(start + self.sync.sr * 0.35))

    def let_go(self, t_in: int) -> None:
        """End the note a finger held; one booked ahead starts first."""
        if self._ringing is None:
            return
        (at, track), self._ringing = self._ringing, None
        end = self.sync.book(t_in, self.fixed_ms) if at else 0
        self.engine.note_off(track, at_frame=max(end, at + int(self.sync.sr * 0.03)) if at else 0)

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
        self._export_frame()
        self.shell.frame()
        self.pads.frame()
        if self.recording and self.click and self.sync.clock.playing == 1:
            self._book_click()
        if self.sync.clock.playing:
            self.now.update(self.song, self.sync.heard)
        elif self.sync.pos[0].phrase < 0 and any(n.inst is not None for n in self.now.tracks):
            self.now.stopped()
        if self.calib:
            self._book_clicks()
        if self.follow and moved and self.sync.clock.playing:
            pos = self.sync.pos[self.track]
            if self.screen in ("CHAIN", "PHRASE") and self.sync.clock.playing == 1 and pos.phrase >= 0:
                self.song_row, self.chain = pos.song_row, pos.chain
                if self.screen == "PHRASE":
                    self.chain_step, self.phrase = pos.chain_step, pos.phrase
        if self.message and time.monotonic() > self._message_until:
            self.message = ""
            self.dirty = True
        live = bool(self.sync.clock.playing) or self.calib or max(self.levels()) > 0.002
        bottom = self.dirty or moved or (live and self.screen in ("KEYS", "FX", "MIX"))    # their meters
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
        self._held: tuple = (None, 0)      # the trigger down on the pad, since when
        self.set_gamepad()
        tracker.ask_buttons = handheld and not tracker.buttons.settled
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

    def set_gamepad(self) -> None:
        self._buttons = b = self.t.buttons
        self.backend.set_gamepad(modifiers=PAD_MODIFIERS, layout=b.layout, confirm=b.confirm)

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
        self.set_gamepad()                  # a button let go out of sight is not held
        self.t.engine.start(self.t.engine.backend)
        self.t.live.push()                  # the engine started afresh
        self.t.dirty = True

    def _on_bottom_event(self, event: Event) -> None:
        self.on_event(event)

    def on_event(self, event: Event) -> None:
        if event.type is EventType.RESIZE:
            if self.handheld:
                self.fit_font()
            self.render(True, True)
            return
        # Input first, drawing after: a live note is queued before any frame.
        changed = self.t.handle(event)
        if self.t.buttons is not self._buttons:
            self.set_gamepad()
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
        layer, now = next((m for m in LAYERS if m in held), None), self.t.engine.now_ns()
        if layer != self._held[0]:
            self._held = layer, now
        if layer is None or now - self._held[1] >= HOLD_NS:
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


def first_song(path: Path | None, engine: Engine, library: Library) -> tuple[Song, Path | None, str]:
    """The song to start with, its path, and what to tell the user. A file that
    cannot be read must not keep the app from starting: it stays as it is, and
    another song is opened under a path of its own, for the app saves by itself."""
    if path is None or not path.exists():
        return demo_song(engine), path, ""
    try:
        return Song.load(path, engine), path, ""
    except UNREADABLE:
        print(f"cannot read {path}", file=sys.stderr)
    try:
        sample = library.bundled / path.name if library.bundled else None
        if sample and sample.exists() and path.parent == library.folder and not path.stat().st_size:
            path = library.own(sample)      # nothing in it to lose: the sample again
            return Song.load(path, engine), path, f"{path.stem} WAS EMPTY: THE SAMPLE AGAIN"
    except UNREADABLE:
        pass
    return demo_song(engine), library.fresh("song"), f"CANNOT READ {path.stem}: THE DEMO INSTEAD"


def main(argv=None, on_start=None, library: Library | None = None, open_url=webbrowser.open,
         hand_over=None) -> None:
    """``on_start`` gets the App once it is made (the Android launcher keeps it).
    ``library``: the songs to choose from; by default the ones beside the song,
    or in songs/.
    ``open_url(url)`` shows a web page, and returns False if it cannot.
    ``hand_over(path, name)`` saves an exported file where the user says, and
    answers through ``Tracker.handed``; by default it goes to ~/Music/Phonolite."""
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
    if library is None:
        folder = path.parent if path else Path("songs") if Path("songs").is_dir() else Path(".")
        library = Library(folder, extra=Path("song.phonolite.json"))
    song, path, wrong = first_song(path, engine, library)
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
        tracker.open_url = open_url
        tracker.hand_over = hand_over
        if path:
            tracker.screen = "SONG"      # a song file opens on its arrangement
        if wrong:
            tracker.say(wrong, 8)
        app = App(backend, tracker, fps=args.fps, handheld=handheld, font_size=args.font_size)
        if on_start is not None:
            on_start(app)
        app.run()
    if tracker.export:
        tracker.export.cancelled = True     # half a file is none
        tracker.export.join(2)
    engine.close()


if __name__ == "__main__":
    main()
