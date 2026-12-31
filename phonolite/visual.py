"""The sound visualizer behind the top screen: what its pictures (scenes.py) are
told each frame about what is heard.

They get only a few numbers. Drums are told by the type of the instrument that
plays, and their time is when they are heard (AVSync), so the picture keeps to
the sound as the playhead does.
"""

from __future__ import annotations

import math
from pathlib import Path

from puikit import shaderc

from .engine import INST_TYPES, NOTE_NONE, NOTE_OFF, TRACKS
from .scenes import LONG_AGO, SLOTS, SLOTS_A_BEAT, WALLS

KICK, SNARE, HAT = (INST_TYPES.index(n) for n in ("KICK", "SNARE", "HAT"))

# Where shaders cannot be compiled (Android), they come translated:
# android_app/make_shader_bundle.py puts them here.
BUNDLE = Path(__file__).with_name("shaders.zip")
if BUNDLE.exists():
    shaderc.add_bundle(str(BUNDLE))


class Visualizer:
    """What the shader is told each frame."""

    def __init__(self, tracker):
        self.t = tracker
        self.level = [0.0] * TRACKS
        self.wall = [[0.0] * 16 for _ in WALLS]
        self.hit = {KICK: [-1e18, -1e18], SNARE: [-1e18], HAT: [-1e18]}   # when heard, ns
        self.sparks = 0
        self.slot, self.pace = float(SLOTS), 0.0
        self._last_ns: float | None = None
        self._sent: dict = {}

    def take_over(self, old: Visualizer) -> None:
        """Go on from another's state, telling all of it: the picture is new."""
        self.__dict__.update(old.__dict__)
        self._sent = {}

    def params(self, now_ns: int | None = None) -> dict:
        """The values that changed since the last call; empty when all is
        still, so that the scene can rest."""
        t, sync = self.t, self.t.sync
        shown = sync.display_ns(t.engine.now_ns() if now_ns is None else now_ns)
        dt = 0.0 if self._last_ns is None else min(0.1, max(0.0, (shown - self._last_ns) / 1e9))
        self._last_ns = shown

        for s in sync.heard:
            step = t.song.phrases[s.phrase][s.phrase_step]
            if t.muted[s.track] or step.note in (NOTE_NONE, NOTE_OFF) or step.inst is None:
                continue
            kind = t.song.insts[step.inst].type
            if kind in self.hit:
                self.hit[kind] = [sync.heard_ns(s.frame), *self.hit[kind]][:len(self.hit[kind])]
                self.sparks = (self.sparks + (kind == HAT)) % 997

        # Up at once, down slowly: a level is the peak of the last few ms only.
        fall = math.exp(-dt / 0.16)
        for i, v in enumerate(t.levels()[:TRACKS]):
            v = min(1.0, v * 1.6) ** 0.6        # as the ear has it: a quiet track shows too
            self.level[i] = v if v > self.level[i] else self.level[i] * fall
            if self.level[i] < 0.002:
                self.level[i] = 0.0
        # What was heard moves away at the tempo, and with notes played by hand;
        # it coasts to a stop with the sound.
        want = t.song.bpm / 60.0 if sync.clock.playing or max(self.level) > 0.05 else 0.0
        self.pace += (want - self.pace) * (1.0 - math.exp(-dt / (0.15 if want else 0.6)))
        if not want and self.pace < 0.01:
            self.pace = 0.0
        was = int(self.slot)
        self.slot += self.pace * SLOTS_A_BEAT * dt
        for n in range(was, int(self.slot) + 1):       # a slot keeps the loudest of its time
            for i, v in enumerate(self.level):
                m, at = self.wall[i // 4 * 4 + n % SLOTS // 4], n % 4 * 4 + i % 4
                m[at] = round(max(v, m[at]) if n == was else v, 3)
        if not want:                  # silence: what was heard fades where it is, to a bare picture
            fall = math.exp(-dt / 0.30)
            self.wall = [[round(v * fall, 3) if v > 0.01 else 0.0 for v in m] for m in self.wall]

        def age(kind, n=0):
            return min(LONG_AGO, max(0.0, (shown - self.hit[kind][n]) / 1e9))

        def fade(kind, tau):
            v = math.exp(-age(kind) / tau)
            return v if v > 0.002 else 0.0
        now = {**{w: tuple(m) for w, m in zip(WALLS, self.wall)},
               "drums": (age(KICK), age(KICK, 1), fade(SNARE, 0.11), fade(HAT, 0.07)),
               "slot": self.slot, "sparks": float(self.sparks)}
        changed = {k: v for k, v in now.items() if self._sent.get(k) != v}
        self._sent.update(changed)
        return changed
