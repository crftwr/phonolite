"""Which of a gamepad's four face buttons is which.

A pad names them by letter, but where a letter sits is not fixed: the Duo's
own settings (Controller Style) swap them, whatever is printed on the buttons,
and which one means OK is a custom that differs between consoles. None of it
can be read from the device, so it is asked, once, by pressing.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from pathlib import Path

LAYOUTS = {"south": {"a": "south", "b": "east", "x": "west", "y": "north"},      # by where the A it reports is
           "east": {"a": "east", "b": "south", "x": "north", "y": "west"}}
#: What PhonoView.kt calls a D-pad direction that is still held: it moves the
#: cursor again like a press, but a press it is not.
REPEAT = "_repeat"
HELD = {f"dpad_{d}{REPEAT}": f"dpad_{d}" for d in ("up", "down", "left", "right")}
QUESTIONS = (
    "Press the BOTTOM one of the four buttons.",
    "Press the button with A printed on it.",
    "Press the button that should mean OK. The one beside it will go back.",
)


@dataclass
class Buttons:
    reported: str = "south"     # where the button is that the pad calls A
    printed: str = "south"      # where the one is that has A printed on it
    confirm: str = "south"      # where the one is that means OK
    settled: bool = False       # asked and answered

    @property
    def layout(self) -> dict[str, str]:
        return LAYOUTS[self.reported] | HELD

    def names(self) -> dict[str, str]:
        """What is printed on the buttons that shortcuts call A (OK), B
        (back), X (the left one) and Y (the top one)."""
        at = {where: letter.upper() for letter, where in LAYOUTS[self.printed].items()}
        back = "east" if self.confirm == "south" else "south"
        return {"A": at[self.confirm], "B": at[back], "X": at["west"], "Y": at["north"]}

    def answer(self, step: int, letter: str) -> bool:
        """The button pressed for a question. False: it cannot be that one."""
        if step == 0:
            if letter not in "ab":
                return False
            self.reported = "south" if letter == "a" else "east"
            return True
        where = self.layout[letter]
        if where not in LAYOUTS:
            return False
        if step == 1:
            self.printed = where
        else:
            self.confirm, self.settled = where, True
        return True

    def save(self, path: Path | None) -> None:
        if path:
            path.write_text(json.dumps(asdict(self)))

    @classmethod
    def load(cls, path: Path | None) -> Buttons:
        try:
            b = cls(**json.loads(path.read_text())) if path else cls()
            b.names(), b.layout
            return b
        except (OSError, ValueError, TypeError, KeyError):
            return cls()
