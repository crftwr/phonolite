"""Typing a name: of a track, an instrument or a song.

A keyboard of our own on the bottom screen and not the system's: on the Duo
that one goes to the screen that has the keys, the top one, and a D-pad has to
do as well as a finger. A real keyboard types straight into it.
"""

from __future__ import annotations

ROWS = ("1234567890", "QWERTYUIOP", "ASDFGHJKL-", "ZXCVBNM_+#")
COLUMNS = 10
CHARS = frozenset("".join(ROWS) + "".join(ROWS).lower() + " ")      # all of them may be in a file's name


class Naming:
    """A name being typed. ``done(text)`` takes it, and returns what is wrong
    with it, or None. upper: letters are capitals, also those of a keyboard."""

    def __init__(self, title: str, text: str, limit: int, done, *, upper: bool = True):
        self.title, self.text, self.limit, self.done, self.upper = title, text, limit, done, upper
        self.caret = len(text)

    def keys(self) -> str:
        keys = "".join(ROWS)
        return keys if self.upper else keys.lower()

    def type(self, char: str) -> None:
        if char in CHARS and len(self.text) < self.limit:
            self.text = self.text[:self.caret] + (char.upper() if self.upper else char) + self.text[self.caret:]
            self.caret += 1

    def delete(self) -> None:
        if self.caret:
            self.text = self.text[:self.caret - 1] + self.text[self.caret:]
            self.caret -= 1

    def clear(self) -> None:
        self.text, self.caret = "", 0

    def move(self, d: int) -> None:
        self.caret = max(0, min(len(self.text), self.caret + d))
