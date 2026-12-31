"""The song as a WAV file: played once by an engine of its own, on a thread of
its own, faster than it sounds. What is playing meanwhile goes on."""

from __future__ import annotations

import json
import threading
import wave
from array import array
from pathlib import Path

from .engine import TRACKS, Engine
from .model import SONG_ROWS, STEPS, Song

RATE = 48000
CHUNK = RATE // 10
QUIET = 1e-4            # -80 dB: the end has died away
LONGEST_TAIL = 15.0     # seconds; what still sounds then is faded out
FADE = 1.0


def first_row(song: Song) -> int | None:
    """Where the song starts: the first row with a chain on it."""
    return next((r for r, row in enumerate(song.song) if any(c is not None for c in row)), None)


def bars_once(song: Song, row: int) -> int:
    """How many phrases long the song is from a row, once through: until each
    track that plays has come to the end of its rows, where it would go back.
    Follows advance() and join_tracks() in the engine, so change both together."""
    def steps(chain) -> int:
        """The phrases a chain plays: from its first one to the gap after it."""
        cells = [ph is not None for ph, _ in song.chains[chain]]
        start = cells.index(True) if True in cells else 0
        return next((i for i in range(start + 1, STEPS) if not cells[i]), STEPS) - start

    at: dict[int, list[int]] = {}       # track: its row, the phrases left there
    done: set[int] = set()
    entered, bars = row, 0
    while True:
        for t, chain in enumerate(song.song[entered] if entered is not None else ()):
            if t not in at and chain is not None:
                at[t] = [entered, steps(chain)]
        if done >= set(at):
            return bars
        bars, entered = bars + 1, None
        for t in sorted(at):
            here = at[t]
            here[1] -= 1
            if here[1]:
                continue
            r = here[0] + 1
            if r >= SONG_ROWS or song.song[r][t] is None:
                done.add(t)
                r = here[0]
                while r > 0 and song.song[r - 1][t] is not None:
                    r -= 1
            entered = r
            at[t] = [r, steps(song.song[r][t])]


class Export(threading.Thread):
    """Writes ``path``. ``progress`` goes from 0 to 1; once the thread has
    ended, ``error`` tells what went wrong, None when nothing did."""

    def __init__(self, song: Song, path: Path, muted, volume):
        super().__init__(name="export", daemon=True)
        self.path = Path(path)
        self.progress = 0.0
        self.error: str | None = None
        self.cancelled = False
        self._text = song.text()            # as it is now: editing goes on
        self._muted, self._volume = list(muted), list(volume)

    def run(self) -> None:
        try:
            self._write()
        except Exception as e:
            self.error = getattr(e, "strerror", None) or str(e) or type(e).__name__
        if self.error or self.cancelled:
            self.path.unlink(missing_ok=True)

    def _write(self) -> None:
        engine = Engine(sample_rate=RATE)
        try:
            song = Song.from_json(json.loads(self._text), engine)
            for t in range(TRACKS):
                engine.set_track(t, self._volume[t], 0.0)
                engine.mute(t, self._muted[t])
            row = first_row(song)
            length = int(bars_once(song, row) * STEPS * RATE * 60 / (song.bpm * 4))
            engine.play_song(row)
            with wave.open(str(self.path), "wb") as f:
                f.setnchannels(2)
                f.setsampwidth(2)
                f.setframerate(RATE)
                done = 0
                while done < length and not self.cancelled:
                    n = min(CHUNK, length - done)
                    f.writeframesraw(engine.render_s16(n)[0])
                    done += n
                    self.progress = done / length
                engine.stop()
                self._ring_out(engine, f, 60 / (song.bpm * 4))
        finally:
            engine.close()

    def _ring_out(self, engine: Engine, f, step: float) -> None:
        """Releases, reverb and echo, until nothing is left of them."""
        wait = max(0.5, 4 * step) * RATE        # longer than the echo's gaps
        silence, silent, done = [], 0, 0
        while silent < wait and not self.cancelled:
            pcm, peak = engine.render_s16(CHUNK)
            done += CHUNK
            left = LONGEST_TAIL * RATE - done
            if left < FADE * RATE:
                pcm = array("h", pcm)
                for i in range(len(pcm)):
                    pcm[i] = int(pcm[i] * max(0.0, (left + CHUNK - i // 2) / (FADE * RATE + CHUNK)))
            if peak < QUIET:                    # kept back: written only if more comes
                silence.append(pcm)
                silent += CHUNK
            else:
                for part in (*silence, pcm):
                    f.writeframesraw(part)
                silence, silent = [], 0
            if left <= 0:
                break


def free_name(folder: Path, stem: str) -> Path:
    """stem.wav, or stem 2.wav ... : an earlier export is never written over."""
    path, n = folder / f"{stem}.wav", 2
    while path.exists():
        path, n = folder / f"{stem} {n}.wav", n + 1
    return path
