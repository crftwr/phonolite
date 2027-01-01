"""Typing a name: of a track, an instrument or a song.

A keyboard of our own on the bottom screen and not the system's: on the Duo
that one goes to the screen that has the keys, the top one, and a D-pad has to
do as well as a finger. A real keyboard types straight into it.
"""

from __future__ import annotations

import time

#: Laid out as XeFM's, which is like a real keyboard: the letter rows staggered,
#: Shift left of Z, Backspace and Enter at the right edge, the arrows below.
#: Each key is (what it types or does, its width); "" is a gap. All rows are
#: equally wide, so that the edges meet.
ROWS = (
    (*((c, 1) for c in "1234567890"), ("delete", 1.75)),
    (("", 0.5), *((c, 1) for c in "qwertyuiop-"), ("", 0.25)),
    (("", 0.75), *((c, 1) for c in "asdfghjkl"), ("ok", 2)),
    (("shift", 1.25), *((c, 1) for c in "zxcvbnm_+#"), ("", 0.5)),
    (("", 2.25), (" ", 6.5), ("left", 1.5), ("right", 1.5)),
)
WIDTH = 11.75
FIRST = 11                  # the key the D-pad starts on: Q
LOCK_TAP = 0.35             # seconds: Shift twice within it stays on
LETTERS = "".join(k for row in ROWS for k, _ in row if len(k) == 1)
CHARS = frozenset(LETTERS + LETTERS.upper())        # all of them may be in a file's name


class Naming:
    """A name being typed. ``done(text)`` takes it, and returns what is wrong
    with it, or None. upper: it starts with Shift locked. Shift is for letters
    only, those of a real keyboard too."""

    def __init__(self, title: str, text: str, limit: int, done, *, upper: bool = True):
        self.title, self.text, self.limit, self.done = title, text, limit, done
        self.shift = "lock" if upper else ""        # "once": for the next letter
        self._tapped = 0.0
        self.caret = len(text)

    def tap_shift(self) -> None:
        now = time.monotonic()
        again, self._tapped = now - self._tapped <= LOCK_TAP, now
        self.shift = "once" if not self.shift else "lock" if self.shift == "once" and again else ""

    def type(self, char: str) -> None:
        if char in CHARS and len(self.text) < self.limit:
            self.text = self.text[:self.caret] + (char.upper() if self.shift else char) + self.text[self.caret:]
            self.caret += 1
            if self.shift == "once" and char.isalpha():
                self.shift = ""

    def delete(self) -> None:
        if self.caret:
            self.text = self.text[:self.caret - 1] + self.text[self.caret:]
            self.caret -= 1

    def clear(self) -> None:
        self.text, self.caret = "", 0

    def move(self, d: int) -> None:
        self.caret = max(0, min(len(self.text), self.caret + d))
