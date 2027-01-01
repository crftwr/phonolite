"""The songs there are to open: the files of one folder, and those that come
with the app (Android), which are copied there when first opened."""

from __future__ import annotations

import errno
import shutil
from pathlib import Path


class Library:
    def __init__(self, folder: Path, *, bundled: Path | None = None, extra: Path | None = None,
                 last: Path | None = None):
        """``extra``: one more song, kept outside the folder. ``last``: the
        file that remembers which song was open."""
        self.folder, self.bundled, self.extra, self.last = Path(folder), bundled, extra, last

    def songs(self) -> list[Path]:
        """By name. A bundled song counts until there is a copy of it."""
        # An empty file is a copy that was cut short: the bundled one stands in.
        own = {p.name: p for p in self.folder.glob("*.json") if p.stat().st_size}
        if self.bundled:
            own = {p.name: p for p in self.bundled.glob("*.json")} | own
        found = [own[n] for n in sorted(own, key=str.lower)]
        if self.extra and self.extra.exists() and self.extra.resolve() not in [p.resolve() for p in found]:
            found.insert(0, self.extra)
        return found

    def is_bundled(self, path: Path) -> bool:
        return self.bundled is not None and path.parent == self.bundled

    def own(self, path: Path) -> Path:
        """The file to open and save for a listed one."""
        if not self.is_bundled(path):
            return path
        copy = self.folder / path.name
        if not copy.exists() or not copy.stat().st_size:
            self.folder.mkdir(parents=True, exist_ok=True)
            part = copy.with_name(copy.name + ".part")      # whole or not at all, as Song.save
            shutil.copyfile(path, part)
            part.replace(copy)
        return copy

    def fresh(self, stem: str) -> Path:
        """A name nothing has yet: stem_01.json, stem_02.json ..."""
        self.folder.mkdir(parents=True, exist_ok=True)
        head, _, tail = stem.rpartition("_")
        if head and len(tail) == 2 and tail.isdigit():      # a copy of a copy counts on
            stem = head
        taken = {p.name.lower() for p in self.songs()}
        n = 1
        while f"{stem}_{n:02d}.json".lower() in taken or (self.folder / f"{stem}_{n:02d}.json").exists():
            n += 1
        return self.folder / f"{stem}_{n:02d}.json"

    def rename(self, path: Path, stem: str) -> Path:
        """Give a song's file another name. It goes into the folder, if it was
        kept outside. FileExistsError: a song has that name, maybe a bundled one."""
        new = self.folder / f"{stem}.json"
        taken = new.name.lower() in {p.name.lower() for p in self.songs() if p != path}
        if taken or (new.exists() and not (path.exists() and new.samefile(path))):
            raise FileExistsError(errno.EEXIST, "THE NAME IS TAKEN")
        self.folder.mkdir(parents=True, exist_ok=True)
        if path.exists():
            path.rename(new)
        return new

    def opened(self, path: Path) -> None:
        if self.last:
            self.last.write_text(str(path))

    def last_opened(self) -> Path | None:
        try:
            path = Path(self.last.read_text()) if self.last else None
            return path if path and path.is_file() else None
        except (OSError, ValueError):
            return None
