"""Audio/video sync and input latency, worked out from the engine's clock.

The audio clock is the master. The engine stamps every step it plays with the
frame it starts on, and publishes a smoothed mapping between frames and the
monotonic clock. From those, for the moment the next video frame will be on
the screen, we know which frame is coming out of the speaker - and show
exactly the steps that have been heard by then, no earlier, no later.

    heard_frame(t) = frame whose sound reaches the ear at time t
                   = map_frame + (t - output_latency - map_ns) * sr

    shown at       = now + display_latency      (when this frame is seen)

Both latencies are estimates the platform gives us (or not): the remainder is
the user's calibration offset, which the LAT screen measures.
"""

from __future__ import annotations

import statistics
from collections import deque
from dataclasses import dataclass, field

from .engine import TRACKS, Engine


@dataclass
class TrackPos:
    song_row: int = -1
    chain: int = -1
    chain_step: int = -1
    phrase: int = -1
    phrase_step: int = -1
    frame: int = 0          # the frame this step started on


@dataclass
class LatencyStats:
    samples: deque = field(default_factory=lambda: deque(maxlen=64))

    def add(self, ms: float) -> None:
        self.samples.append(ms)

    def summary(self) -> tuple[float, float, float] | None:
        """(mean, min, max) in ms of the recent input -> sound latencies."""
        if not self.samples:
            return None
        s = list(self.samples)
        return statistics.fmean(s), min(s), max(s)


class AVSync:
    def __init__(self, engine: Engine, *, output_extra_ms: float = 0.0,
                 display_latency_ms: float = 16.7, offset_ms: float = 0.0):
        self.engine = engine
        #: What the device adds past the buffers we know of (DAC, OS mixer).
        self.output_extra_ms = output_extra_ms
        #: From "drawn now" to "on the glass": compositor + scan-out.
        self.display_latency_ms = display_latency_ms
        #: The user's calibration (LAT screen): + shows the playhead later.
        self.offset_ms = offset_ms
        self.clock = engine.clock()
        self.pending: deque = deque()            # steps not heard yet
        self.pos = [TrackPos() for _ in range(TRACKS)]
        self.heard: list = []                    # the steps the last update() moved to
        self.latency = LatencyStats()
        self.jitter = LatencyStats()             # |fixed-mode target - actual|
        self._sent: dict[int, int] = {}          # note id -> frame it was booked on
        self.ignore: set[int] = set()            # notes that are not live input (clicks)

    # --- the mapping ----------------------------------------------------------

    @property
    def sr(self) -> float:
        return self.clock.sample_rate or 48000.0

    def output_latency_ns(self) -> float:
        c = self.clock
        if c.out_ns:                    # measured, not worked out from the buffers
            return c.out_ns + self.output_extra_ms * 1e6
        buffered = (c.period * max(c.periods, 1)) / self.sr if c.period else 0.0
        return (buffered + self.output_extra_ms / 1000.0) * 1e9

    def frame_at(self, t_ns: float) -> float:
        """The frame being heard at monotonic time t_ns."""
        c = self.clock
        return c.map_frame + (t_ns - self.output_latency_ns() - c.map_ns) * self.sr / 1e9

    def heard_ns(self, frame: float) -> float:
        """When `frame` reaches the ear."""
        c = self.clock
        return c.map_ns + (frame - c.map_frame) / self.sr * 1e9 + self.output_latency_ns()

    def display_ns(self, now_ns: int) -> float:
        return now_ns + (self.display_latency_ms + self.offset_ms) * 1e6

    # --- once per video frame -------------------------------------------------

    def update(self, now_ns: int | None = None) -> bool:
        """Read what the engine did and move what is shown up to what is heard
        when this frame is seen. True when a track's position changed."""
        e = self.engine
        self.clock = e.clock()
        self.pending.extend(e.poll_steps())
        now = e.now_ns() if now_ns is None else now_ns
        upto = self.frame_at(self.display_ns(now))
        self.heard = []
        while self.pending and self.pending[0].frame <= upto:
            s = self.pending.popleft()
            p = self.pos[s.track]
            p.song_row, p.chain, p.chain_step = s.song_row, s.chain, s.chain_step
            p.phrase, p.phrase_step, p.frame = s.phrase, s.phrase_step, s.frame
            self.heard.append(s)
        for lat in e.poll_latency():
            if lat.id in self.ignore:
                self.ignore.discard(lat.id)
                continue
            heard = self.heard_ns(lat.frame)
            self.latency.add((heard - lat.t_ns) / 1e6)
            target = self._sent.pop(lat.id, None)
            if target is not None:
                self.jitter.add(abs(lat.frame - target) / self.sr * 1000.0)
        return bool(self.heard)

    def stopped(self) -> None:
        self.pending.clear()
        for p in self.pos:
            p.__init__()

    def heard_frame_now(self) -> float:
        return self.frame_at(self.display_ns(self.engine.now_ns()))

    # --- live notes -----------------------------------------------------------

    def book(self, t_input_ns: int, fixed_ms: float) -> int:
        """The frame to start a live note on in fixed-latency mode: the one heard
        exactly `fixed_ms` after the input, whatever the jitter of the path in
        between. 0 (as soon as possible) when that frame has already gone."""
        f = int(self.frame_at(t_input_ns + fixed_ms * 1e6))
        c = self.engine.clock()
        return f if f > c.frame + c.period else 0

    def note_booked(self, note_id: int, frame: int) -> None:
        if frame:
            self._sent[note_id] = frame
