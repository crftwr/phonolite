"""What is around the bottom screen's content, on every screen: the bar at the
top that says where one is and goes elsewhere, the bar of what can be done
here, and the sheets that open over the content (MORE, MENU, HELP).

Everything the app does is a touch away from here. Each button also shows the
gamepad's or the keyboard's shortcut for it, to learn on the way.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from .buttons import QUESTIONS
from . import naming
from .model import hex2
from .ui import (ACT_H, AMBER, BG, CAP, CYAN, DIM, EDGE, EDIT, FAINT, GREEN, LIVE, NAV_H, TEXT, TOP_Y, WINDOW)

REPEAT_AFTER, REPEAT_EVERY = 0.4, 0.09      # a button held, in seconds

#: The shortcut of each action: (on the gamepad, on a keyboard).
KEYS = {
    ("a", None): ("A", "⏎"), ("b", None): ("R1+B", "⌫"), ("back", None): ("B", "Esc"), ("y", None): ("Y", "Z"), ("x", None): ("X", "X"),
    ("play", None): ("START", "Space"), ("play_song", None): ("R2+ST", "⇧Space"),
    ("edit", (0, 1)): ("R1+↓", "⌥↓"), ("edit", (0, -1)): ("R1+↑", "⌥↑"),
    ("edit", (-1, 0)): ("R1+←", "⌥←"), ("edit", (1, 0)): ("R1+→", "⌥→"),
    ("nav", (0, -1)): ("L1+↑", "⇧↑"), ("nav", (0, 1)): ("L1+↓", "⇧↓"),
    ("track", -1): ("L1", ""), ("track", 1): ("R1", ""),
    ("copy", None): ("L2+A", "⌘C"), ("cut", None): ("L2+B", "⌘X"), ("paste", None): ("L2+Y", "⌘V"),
    ("clone", None): ("L2+X", "⌘D"), ("undo", None): ("L2+←", "⌘Z"), ("redo", None): ("L2+→", "⇧⌘Z"),
    ("jump", -1): ("L2+↑", "⌘↑"), ("jump", 1): ("L2+↓", "⌘↓"),
    ("save", None): ("L2+SEL", "⌘S"), ("songs", None): ("L2+ST", "⌘O"),
    ("rec", None): ("R2+A", "R"), ("follow", None): ("R2+B", "V"),
    ("solo", None): ("R2+X", "⇧X"), ("unmute", None): ("R2+Y", "⌘U"),
    ("tempo", 1): ("R2+↑", "]"), ("tempo", -1): ("R2+↓", "["),
    ("octave", -1): ("R2+←", "-"), ("octave", 1): ("R2+→", "="),
    ("view", None): ("L2", ","), ("live", None): ("R2", "."), ("menu", None): ("SELECT", "Tab"),
    ("visual", None): ("L1+SEL", "⌘B"),
}


@dataclass(frozen=True)
class Act:
    """A button: Tracker.on_<name>(arg)."""
    label: str
    name: str
    arg: object = None
    wide: int = 1
    on: bool = False
    repeat: bool = False        # again and again while it is held
    note: str = ""              # what it does, in the menu
    key: tuple | None = None    # its shortcut, where KEYS does not tell

    def shortcut(self, source: str) -> str:
        pad, keys = self.key or KEYS.get((self.name, self.arg), ("", ""))
        return pad if source == "pad" else keys


def _less(label="−", arg=(0, 1)) -> Act:
    return Act(label, "edit", arg, repeat=True)


def _more(label="+", arg=(0, -1)) -> Act:
    return Act(label, "edit", arg, repeat=True)


def bpm(t) -> list[Act]:
    return [Act("BPM −", "tempo", -1, repeat=True), Act(f"TAP {t.song.bpm:g}", "tap_tempo"),
            Act("BPM +", "tempo", 1, repeat=True)]


def loop(t) -> Act:
    return Act("LOOP ROW", "loop_row", on=t.live.loop)


def muting(t, label) -> Act:
    """X mutes, but where it is one of the drums."""
    return Act(label, "mute", on=t.muted[t.track], key=("", "") if t.drumming() else ("X", "X"))


def actions(t) -> list[Act]:
    """The bar at the bottom: what is done most on this screen."""
    s, undo, more = t.song, Act("UNDO", "undo", repeat=True), Act("MORE…", "more", on=t.sheet == "more")
    rec = Act("● REC", "rec", on=t.recording)
    mute, solo = muting(t, "MUTE"), Act("SOLO", "solo")
    if t.sheet == "name":
        return naming_actions(t)
    if t.layer:
        return layer_actions(t)
    if t.screen in ("SONG", "CHAIN"):
        here = s.song[t.song_row][t.track] if t.screen == "SONG" else s.chains[t.chain][t.chain_step][0]
        what = "CHAIN" if t.screen == "SONG" else "PHRASE"
        last = t.last_chain if t.screen == "SONG" else t.last_phrase
        first = Act(f"ADD {what} {last:02X}" if here is None else f"OPEN {what} {here:02X} ›", "a", wide=2)
        view = Act("LIST", "view") if t.view == "draw" else \
            Act("DRAW" if t.screen == "CHAIN" and t.chain_col else "PICK", "view")
        return [first, Act("NEW", "y"), Act("CLEAR", "b"), _less(), _more(), view, undo, more]
    if t.screen == "PHRASE":
        st, col = s.phrases[t.phrase][t.phrase_step], t.phrase_col
        there = (0 < st.note < 128, st.vel is not None, st.inst is not None, *[st.fx[0] is not None] * 2,
                 *[st.fx[1] is not None] * 2)[col]
        name = ("NOTE", "VELOCITY", "INST", "FX1", "FX1", "FX2", "FX2")[col]
        first = Act("HEAR IT" if there and col == 0 else f"ADD {name}", "a", wide=2) if not there or col == 0 else \
            Act("OPEN INST ›", "go", "INST", wide=2, key=("L1+→", "⇧→"))
        view = Act("LIST" if t.view == "draw" else "PICK" if col == 2 else "DRAW", "view")
        return [first, Act("OFF", "y"), Act("CLEAR", "b"), _less(), _more(), view, undo, more]
    if t.screen == "INST":
        return [Act("HEAR IT", "a", wide=2), Act("‹ INST", "nav", (0, -1), repeat=True),
                Act("INST ›", "nav", (0, 1), repeat=True), _less(), _more(), Act("NAME", "name_inst"), Act("CLONE", "clone"), undo, more]
    if t.screen == "SONGS":
        return [Act("OPEN", "a", wide=2), Act("NEW SONG", "y", wide=2), Act("SAVE A COPY", "x", wide=2),
                Act("RENAME", "name_song"),
                Act("SAVE", "save"), Act("BACK", "back")]
    if t.screen == "LAT":
        return [Act("CLICK ON/OFF", "play", wide=2, on=t.calib), _less(), _more(), _less("− 5", (-1, 0)),
                _more("+ 5", (1, 0)), Act("RESET", "b"), Act("BACK", "back")]
    if t.screen == "KEYS":
        return [rec, mute, solo, loop(t), Act("CLEAR", "clear_bar"), undo, more]
    if t.screen == "DRUMS":
        if t.pads.steps:
            return [Act("PADS", "view"), Act("CLEAR", "clear_bar"), mute, solo, loop(t), undo, more]
        return [rec, Act("CLICK", "click", on=t.click), loop(t), Act("CLEAR", "clear_bar"), Act("STEPS", "view"), undo, more]
    if t.screen == "FX":
        return [Act("HOLD", "hold", on=t.live.hold, key=("Y", "Z")), Act("ALL OFF", "back"), loop(t), *bpm(t), more]
    return [*bpm(t), loop(t), Act("ALL ON", "unmute"), Act("RESET", "faders"), more]


def naming_actions(t) -> list[Act]:
    """Below the letters of "name"."""
    return [Act("OK", "name_ok", wide=2, key=("START", "⏎")), Act("CLEAR", "name_clear"),
            Act("CANCEL", "name_cancel", key=("B", "Esc"))]


def layer_actions(t) -> list[Act]:
    """What the buttons do while L2 or R2 is held: to be read off the bar."""
    if t.layer == "l2":
        return [Act("COPY", "copy"), Act("CUT", "cut"), Act("PASTE", "paste"), Act("CLONE", "clone"),
                Act("UNDO", "undo"), Act("REDO", "redo"), Act("JUMP", "jump", 1), Act("SAVE", "save"),
                Act("SONGS", "songs")]
    return [Act("REC", "rec", on=t.recording), Act("FOLLOW", "follow", on=t.follow), Act("SOLO", "solo"),
            Act("ALL ON", "unmute"), Act("BPM −", "tempo", -1), Act("BPM +", "tempo", 1), Act("OCT −", "octave", -1),
            Act("OCT +", "octave", 1), Act("PLAY ROW", "play_song")]


def more_actions(t) -> list[Act]:
    """MORE: everything else that can be done here, five in a row."""
    out = []
    if t.screen in EDIT:
        out += [Act("COPY", "copy"), Act("CUT", "cut"), Act("PASTE", "paste"), Act("CLONE", "clone"), Act("REDO", "redo"),
                _less("− BIG STEP", (-1, 0)), _more("+ BIG STEP", (1, 0)), Act("JUMP UP", "jump", -1, repeat=True),
                Act("JUMP DOWN", "jump", 1, repeat=True), Act("FOLLOW", "follow", on=t.follow)]
    else:
        out += [Act("UNDO", "undo", repeat=True), Act("REDO", "redo", repeat=True), Act("FX OFF", "fx_off"),
                Act("FADERS 80", "faders"), Act("FOLLOW", "follow", on=t.follow)]
    # on INST, L1 with up and down is for the instruments
    track = [("track", -1), ("track", 1)] if t.screen == "INST" else [("nav", (0, -1)), ("nav", (0, 1))]
    return out + [
        Act("‹ TRACK", *track[0]), Act("TRACK ›", *track[1]), muting(t, f"MUTE T{t.track + 1}"),
        Act(f"SOLO T{t.track + 1}", "solo"), Act("ALL TRACKS ON", "unmute"),
        Act(f"PLAY ROW {t.song_row:02X}", "play_song"), loop(t), Act("● REC", "rec", on=t.recording),
        Act("OCTAVE −", "octave", -1, repeat=True), Act("OCTAVE +", "octave", 1, repeat=True),
        *bpm(t), Act("SAVE", "save"), Act("CLOSE", "more", key=("B", "Esc"))]


def menu_actions(t) -> list[Act]:
    return [
        Act("SONGS", "songs", note="open, start or copy a song"),
        Act("SAVE", "save", note=f"to {t.path.stem if t.path else 'song.phonolite'}"),
        Act("HELP", "help", note="how a song is built, and the shortcuts"),
        Act(f"VISUAL: {t.visual or 'OFF'}", "visual", note="a moving picture behind the top screen"),
        Act("NAME SONG", "name_song", note="what its file is called"),
        Act(f"NAME TRACK {t.track + 1}", "name_track", note=f"now {t.song.track_names[t.track]}"),
        Act(f"NAME INST {t.inst_here():02X}", "name_inst", note=f"now {t.song.insts[t.inst_here()].name}"),
        Act("LATENCY", "lat", note="match what is seen to what is heard"),
        Act("BUTTONS", "buttons", note="which gamepad button is OK, which goes back"),
        Act("EXPORT WAV", "export", on=t.export is not None, note="the song once, with the mutes and faders"),
        Act("PRIVACY POLICY", "privacy", note="opens in the web browser"),
        Act("CLOSE", "menu", note="back to where you were"),
    ]


def name_key(t, key: str) -> Act:
    """A key of the keyboard (naming.ROWS)."""
    shift = t.naming.shift
    return {
        " ": Act("SPACE", "type", " ", key=("Y", "Space")),
        "delete": Act("DEL", "name_delete", repeat=True, key=("X", "⌫")),
        "ok": Act("OK", "name_ok", wide=2, key=("START", "⏎")),
        "shift": Act("CAPS" if shift == "lock" else "⇧", "name_shift", on=bool(shift), key=("L2", "")),
        "left": Act("←", "caret", -1, repeat=True, key=("L1", "")),
        "right": Act("→", "caret", 1, repeat=True, key=("R1", "")),
    }.get(key) or Act(key.upper() if shift else key, "type", key)


SHEETS = {"more": (more_actions, 5, "MORE"), "menu": (menu_actions, 2, "MENU")}
#: What is done while a name is typed.
TYPING = {"type", "name_delete", "name_clear", "name_shift", "caret", "name_ok", "name_cancel"}
#: ... and by which of the pad's buttons, as they are called elsewhere.
PAD_TYPING = {"x": ("name_delete", None), "b": ("name_delete", None), "y": ("type", " "), "play": ("name_ok", None),
              "view": ("name_shift", None), "back": ("name_cancel", None)}
#: A sheet stays open for these: they are used several times in a row.
STAYS = {"edit", "jump", "nav", "track", "tempo", "tap_tempo", "octave", "undo", "redo", "mute", "solo", "unmute", "rec",
         "follow", "loop_row", "visual", *TYPING}

LEVELS = (
    ("SONG", "One column a track. The rows play from top to bottom; each cell is a chain."),
    ("CHAIN", "Phrases, played one after the other. Several cells can use the same chain."),
    ("PHRASE", "16 steps, one bar: notes, how loud, which instrument, effects."),
    ("INST", "The instrument: the sound a step is played with."),
)
HELP_PAGES = 3


class Shell:
    def __init__(self, tracker):
        self.t = tracker
        self.cursor = 0                     # on a sheet, for the buttons
        self.page = 0                       # of HELP
        self._aim: tuple | None = None      # on the keyboard: (the cursor, the x it moves up and down along)
        self._held: tuple | None = None     # (the Act that repeats, when next)

    def shortcut(self, act: Act) -> str:
        """As it is printed on the buttons of this pad."""
        text = act.shortcut(self.t.input_source)
        return self.printed(text) if self.t.input_source == "pad" else text

    def printed(self, text: str) -> str:
        *held, last = text.split("+")
        return "+".join([*held, self.t.buttons.names().get(last, last)])

    # --- where things are ---------------------------------------------------------

    def nav(self, w: float) -> list[tuple[float, float, str]]:
        """(x, width, what) of the top bar: "menu", the four screens of this
        side, "live" to the other side, "play"."""
        t = self.t
        side = LIVE if t.screen in LIVE else EDIT
        end = w - 17.0
        each = (end - 7.0) / 4
        return [(0.3, 6.5, "menu"), *((7.0 + i * each, each, name) for i, name in enumerate(side)),
                (end + 0.2, 8.2, "live"), (w - 8.4, 8.1, "play")]

    def bar(self, w: float) -> list[tuple[float, float, Act]]:
        acts = actions(self.t)
        each = (w - 0.6) / sum(a.wide for a in acts)
        out, x = [], 0.3
        for a in acts:
            out.append((x, a.wide * each, a))
            x += a.wide * each
        return out

    def sheet(self, w: float, h: float) -> list[tuple[float, float, float, float, Act]]:
        """The buttons of the open sheet."""
        if self.t.sheet == "name":
            return self._keyboard(w, h)
        if self.t.sheet not in SHEETS:
            return []
        make, cols, _ = SHEETS[self.t.sheet]
        acts = make(self.t)
        rows = math.ceil(len(acts) / cols)
        top, end = TOP_Y + 1.6, h - ACT_H - 0.6
        cw, rh = (w - 1.8) / cols, min(5.0, (end - top) / rows)
        return [(0.9 + i % cols * cw, top + i // cols * rh, cw, rh, a) for i, a in enumerate(acts)]

    def _keyboard(self, w: float, h: float) -> list[tuple[float, float, float, float, Act]]:
        top, end = TOP_Y + 4.3, h - ACT_H - 0.5
        unit, rh, out = (w - 1.8) / naming.WIDTH, (end - top) / len(naming.ROWS), []
        for r, row in enumerate(naming.ROWS):
            x = 0.9
            for key, wide in row:
                if key:
                    out.append((x, top + r * rh, wide * unit, rh, name_key(self.t, key)))
                x += wide * unit
        return out

    def _step(self, dx: int, dy: int) -> None:
        """The D-pad on the keyboard. Up and down keep to the column one came from."""
        keys = self._keyboard(*self.t.pads.size)
        x, y, wide, _, _ = keys[min(self.cursor, len(keys) - 1)]
        if dx:
            row = [i for i, k in enumerate(keys) if k[1] == y]
            self.cursor = max(row[0], min(row[-1], self.cursor + dx))
            self._aim = None
            return
        if self._aim is None or self._aim[0] != self.cursor:
            self._aim = self.cursor, x + wide / 2
        ys = sorted({k[1] for k in keys})
        to = ys[max(0, min(len(ys) - 1, ys.index(y) + dy))]
        aim = self._aim[1]
        self.cursor = min((i for i, k in enumerate(keys) if k[1] == to),
                          key=lambda i: round(max(keys[i][0] - aim, aim - keys[i][0] - keys[i][2], 0), 3))
        self._aim = self.cursor, aim

    # --- the finger ----------------------------------------------------------------

    def down(self, x: float, y: float, t_in: int) -> bool:
        """A finger came down. False: it is on the content."""
        t, (w, h) = self.t, self.t.pads.size
        if t.sheet == "buttons":            # a touch puts it off
            t.sheet = None
            return True
        if y < TOP_Y - 0.1:
            what = next((k for x0, wide, k in self.nav(w) if x0 <= x < x0 + wide), None)
            if what in ("menu", "live", "play"):
                self.do(Act("", what), t_in)
            elif what:
                self.do(Act("", "go", what), t_in)
            return True
        if y >= h - ACT_H - 0.2:
            act = next((a for x0, wide, a in self.bar(w) if x0 <= x < x0 + wide), None)
            if act:
                self.do(act, t_in)
            return True
        if t.sheet is None:
            return False
        if t.sheet == "help":
            self.turn(1)
            return True
        for i, (x0, y0, wide, tall, act) in enumerate(self.sheet(w, h)):
            if x0 <= x < x0 + wide and y0 <= y < y0 + tall:
                self.cursor = i
                self.do(act, t_in)
        return True

    def do(self, act: Act, t_in: int) -> None:
        t = self.t
        t.song.mark()                       # one press, however long, is one step to undo
        if t.sheet and act.name not in STAYS and act.name not in ("more", "menu", "help", "buttons", "play"):
            t.sheet = None
        t.act(act.name, act.arg, t_in)
        self._held = (act, t.engine.now_ns() + REPEAT_AFTER * 1e9) if act.repeat else None
        t.dirty = True

    def up(self) -> bool:
        self._held, was = None, self._held
        return was is not None

    def frame(self) -> None:
        """Once a frame: a button held does it again."""
        if self._held:
            act, due = self._held
            now = self.t.engine.now_ns()
            if now >= due:
                self.t.act(act.name, act.arg, now)
                self._held = act, now + REPEAT_EVERY * 1e9
                self.t.dirty = True

    # --- the buttons, on a sheet ------------------------------------------------------

    def turn(self, d: int) -> None:
        self.page += d
        if not 0 <= self.page < HELP_PAGES:
            self.page, self.t.sheet = 0, None

    def typed(self, event) -> tuple[str, object] | None:
        """What a real keyboard does to a name being typed; None for the rest."""
        # a D-pad's directions come as arrows too, but they choose the letter
        if self.t.sheet != "name" or event.hints.get("gamepad") or event.modifiers & {"cmd", "ctrl", "alt"}:
            return None
        if event.char and event.char.isprintable():     # one no name can have is let go: it is no shortcut here
            return "type", event.char
        return {"enter": ("name_ok", None), "backspace": ("name_delete", None), "left": ("caret", -1),
                "right": ("caret", 1)}.get(event.key)

    def button(self, name: str, arg, t_in: int) -> bool:
        """What a key does while a sheet is open. False: what it always does."""
        t = self.t
        if t.sheet == "name" and name not in ("move", "a"):
            if name in ("menu", "quit"):
                return False
            act = ("caret", arg) if name == "track" else PAD_TYPING.get(name)
            if act:
                t.act(*act, t_in)
        elif name in ("b", "back"):
            t.sheet = None
        elif t.sheet == "buttons":
            return False
        elif t.sheet == "help":
            if name not in ("a", "move"):
                return False
            self.turn(1 if name == "a" else arg[0])
        elif t.sheet == "name":
            if name == "a":
                keys = self._keyboard(*t.pads.size)
                self.do(keys[min(self.cursor, len(keys) - 1)][4], t_in)
                self._held = None
            else:
                self._step(*arg)
        elif name in ("move", "a"):
            make, cols, _ = SHEETS[t.sheet]
            acts = make(t)
            if name == "a":
                self.do(acts[min(self.cursor, len(acts) - 1)], t_in)
                self._held = None
            else:
                self.cursor = max(0, min(len(acts) - 1, self.cursor + arg[0] + arg[1] * cols))
        else:
            return False
        return True

    # --- drawing ---------------------------------------------------------------------

    def _fit(self, p, text, room, bold=False) -> str:
        while text and p.label_width(text, bold=bold) > room:
            text = text[:-1]
        return text

    def _key(self, p, x, y, w, h, act: Act, chosen=False) -> None:
        """An action's button: what it does, and below it the shortcut."""
        p.pill(x + 0.12, y + 0.05, w - 0.24, h - 0.1, AMBER if act.on else CAP, 7.0, TEXT if chosen else None)
        fg = BG if act.on else CYAN if act.wide > 1 else TEXT
        text = self._fit(p, act.label, w - 0.5, True)
        low = self.shortcut(act)
        mid = y + h / 2 - (1.0 if low else 0.5)
        p.label(x + (w - p.label_width(text, bold=True)) / 2, mid, text, fg, bold=True)
        if low:
            low = self._fit(p, low, w - 0.4)
            p.label(x + (w - p.label_width(low)) / 2, mid + 1.0, low, BG if act.on else DIM)

    def draw_nav(self, p) -> None:
        t = self.t
        trail = dict(zip(EDIT, t.trail()))
        playing = bool(t.sync.clock.playing)
        for x, w, what in self.nav(p.w):
            h = NAV_H - 0.25
            fill, fg, text, number = CAP, TEXT, what, ""
            if what == "menu":
                text = "MENU"
                fill, fg = (AMBER, BG) if t.sheet in ("menu", "help") else (CAP, TEXT)
            elif what == "live":
                text = "‹ EDIT" if t.screen in LIVE else "LIVE ›"
                fg = CYAN
            elif what == "play":
                text = "■ STOP" if playing else "▶ LOOP" if t.screen in ("PHRASE", "INST") else "▶ PLAY"
                fill, fg = (GREEN, BG) if playing else (CAP, GREEN)
            else:
                here = what == t.screen
                if what in trail:
                    number = hex2(trail[what])
                fill = AMBER if here else WINDOW
                fg = BG if here else FAINT if what in trail and trail[what] is None else TEXT
            gap = 0.9 if what in EDIT and what != "SONG" else 0.0
            p.pill(x + 0.1 + gap, 0.15, w - 0.2 - gap, h, fill, 7.0, None if fill == AMBER else EDGE)
            if gap:
                p.label(x + 0.1, 0.15 + h / 2 - 0.5, "›", DIM, bold=True)
            wide = p.label_width(text, bold=True) + (0.6 + len(number) if number else 0)
            tx = x + gap + (w - gap - wide) / 2
            tx = p.label(tx, 0.15 + h / 2 - 0.5, text, fg, bold=True)
            if number:
                p.text(tx + 0.6, 0.15 + h / 2 - 0.5, number, fg if fill == AMBER or fg == FAINT else CYAN)

    def draw_bar(self, p) -> None:
        for x, w, act in self.bar(p.w):
            self._key(p, x, p.h - ACT_H - 0.05, w, ACT_H, act)

    def draw_message(self, p) -> None:
        """At the right of the title bar, over whatever is there."""
        if self.t.message:
            w = p.label_width(self.t.message, bold=True) + 2
            p.pill(p.w - 0.8 - w, TOP_Y + 0.1, w, 1.05, AMBER, 6.0)
            p.label(p.w + 0.2 - w, TOP_Y + 0.12, self.t.message, BG, bold=True)

    def draw_sheet(self, view, p) -> None:
        t = self.t
        if t.sheet == "help":
            return self._draw_help(view, p)
        if t.sheet == "buttons":
            view.window(p, t, "BUTTONS", f"{self.page + 1} of {len(QUESTIONS)} · touch the screen to do it later", state=False)
            lines = self._wrap(p, QUESTIONS[self.page], p.w - 12)
            for k, line in enumerate(lines):
                p.label((p.w - p.label_width(line, bold=True)) / 2, p.h - 8 + k * 1.2, line, AMBER, bold=True)
            for k, (dx, dy) in enumerate(((0, 1), (1, 0), (-1, 0), (0, -1))):       # bottom, right, left, top
                want = k == 0 if self.page == 0 else k < 2
                p.pill(p.w / 2 - 2 + dx * 5, 8.2 + dy * 2.5, 4, 2, AMBER if want else CAP, None)
            return
        if t.sheet == "name":
            self._draw_name(view, p)
        else:
            _, _, title = SHEETS[t.sheet]
            view.window(p, t, title, f"on {t.screen}" if t.sheet == "more" else "", state=False)
        for i, (x, y, w, h, act) in enumerate(self.sheet(p.w, p.h)):
            chosen = i == self.cursor and t.input_source == "pad"
            if t.sheet != "menu":
                self._key(p, x, y, w, h, act, chosen)
                continue
            p.pill(x + 0.2, y + 0.2, w - 0.4, h - 0.4, CAP, 9.0, TEXT if chosen else EDGE)
            p.label(x + 1.4, y + h / 2 - 1.1, act.label, AMBER, bold=True)
            p.label(x + 1.4, y + h / 2 + 0.1, self._fit(p, act.note, w - 2.4), DIM)
            low = self.shortcut(act)
            p.label(x + w - 1.4 - p.label_width(low), y + h / 2 - 1.1, low, DIM)

    def _draw_name(self, view, p) -> None:
        n, y = self.t.naming, TOP_Y + 1.7
        view.window(p, self.t, n.title, f"{len(n.text)} of {n.limit} letters", state=False)
        p.pill(1.1, y, p.w - 2.2, 2.2, CAP, 7.0, EDGE)
        end = p.label(2.2, y + 0.6, n.text[:n.caret], TEXT, bold=True)
        p.rect(end + 0.05, y + 0.45, 0.15, 1.3, AMBER)
        p.label(end + 0.25, y + 0.6, n.text[n.caret:], TEXT, bold=True)

    def _draw_help(self, view, p) -> None:
        t, y = self.t, TOP_Y + 1.6
        view.window(p, t, "HELP", f"page {self.page + 1} of {HELP_PAGES} · touch for the next", state=False)
        if self.page == 0:
            for i, (name, what) in enumerate(LEVELS):
                x = 1.2 + i * 3.0
                p.pill(x, y, 9.5, 1.7, AMBER if name == t.screen else CAP, 7.0)
                p.label(x + (9.5 - p.label_width(name, bold=True)) / 2, y + 0.35, name,
                        BG if name == t.screen else TEXT, bold=True)
                if i:
                    p.label(x - 1.8, y + 0.2, "└", DIM, bold=True)
                for k, line in enumerate(self._wrap(p, what, p.w - x - 11.5)):
                    p.label(x + 10.3, y + k * 0.95 - 0.05, line, DIM)
                y += 2.5
            for line in ("Touch a value to select it; touch it again to go inside.",
                         "The bar at the top is the way you came: touch it to go back.",
                         "The bar below is what can be done here; MORE has the rest.",
                         "PICK and DRAW set values with a finger. LIVE is for playing."):
                y += 1.15
                p.label(1.5, y, line, TEXT)
            return
        if self.page == 1:
            for name, what in (
                    ("KEYS", "A keyboard. Lower on a key is louder. REC writes what you play into the song."),
                    ("DRUMS", "Pads to tap. With REC on the row goes round and keeps what you tap. ROLL "
                              "repeats a pad you hold. STEPS shows the hits as a grid, to put right by hand."),
                    ("FX", "Pick an effect and hold a finger on the pad; it stops when you let go. HOLD keeps it. "
                           "Choose at the right which tracks go through."),
                    ("MIX", "Volume, mute and solo for each track."),
                    ("LOOP ROW", "The song stays on its row until you switch it off: room to play over it.")):
                p.label(1.5, y, name, AMBER, bold=True)
                for line in self._wrap(p, what, p.w - 13.5):
                    p.label(11.5, y, line, TEXT)
                    y += 1.1
                y += 0.5
            p.label(1.5, y, "Faders, mutes and effects are not saved with the song.", DIM)
            return
        pad = t.input_source == "pad"
        rows = [("✚" if pad else "Arrows", "move"), ("R1 + ✚" if pad else "⌥ + arrows", "change the value"),
                ("L1 + ←→" if pad else "⇧ + ←→", "go in / out"), ("L1 + ↑↓" if pad else "⇧ + ↑↓", "track"),
                *((self.shortcut(a), what) for a, what in (
                    (Act("", "a"), "add / open"), (Act("", "back"), "back"), (Act("", "b"), "clear"), (Act("", "y"), "new / note off"),
                    (Act("", "x"), "mute"), (Act("", "play"), "play / stop"), (Act("", "menu"), "menu"),
                    (Act("", "view"), "list / draw"), (Act("", "live"), "edit / live"),
                    (Act("", "visual"), "visualizer"), (Act("", "songs"), "songs"), (Act("", "save"), "save"),
                    (Act("", "copy"), "copy"), (Act("", "cut"), "cut"), (Act("", "paste"), "paste"),
                    (Act("", "clone"), "clone"), (Act("", "undo"), "undo"), (Act("", "redo"), "redo"),
                    (Act("", "jump", 1), "jump"), (Act("", "rec"), "rec"), (Act("", "follow"), "follow"),
                    (Act("", "solo"), "solo"), (Act("", "unmute"), "all tracks on"),
                    (Act("", "tempo", 1), "tempo"), (Act("", "octave", 1), "octave"),
                    (Act("", "play_song"), "play this row")))]
        if not pad:
            rows += [("1 – 8", "go to a screen"), ("a w s e d …", "play notes")]
        each = math.ceil(len(rows) / 2)
        for i, (k, what) in enumerate(rows):
            x, y0 = 1.5 + i // each * (p.w / 2 - 0.5), y + i % each * 1.05
            p.label(x, y0, k, AMBER, bold=True)
            p.label(x + 11, y0, what, TEXT)

    @staticmethod
    def _wrap(p, text, room) -> list[str]:
        lines = [""]
        for word in text.split():
            line = f"{lines[-1]} {word}".strip()
            if lines[-1] and p.label_width(line) > room:
                lines.append(word)
            else:
                lines[-1] = line
        return lines

