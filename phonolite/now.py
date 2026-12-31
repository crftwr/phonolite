"""What each track is playing, as heard: its note, instrument and the effects
at work. It follows the engine's rules (trigger_step in phono_engine.c)."""

from __future__ import annotations

from .engine import NOTE_NONE, NOTE_OFF, TRACKS

NOTE_LONG = "AHS"           # these stay with the note until the next one
LEVELS = "CVE"              # and these until the next of their kind, or the stop


class TrackNow:
    def __init__(self):
        self.note: int | None = None        # with the chain's transpose; None once let go
        self.inst: int | None = None        # stays when the note ends
        self.held: dict[str, int] = {}      # ARP, CHD, SLD: as long as the note
        self.once: list[tuple[str, int]] = []       # RET, KIL, DLY: this step only
        self.levels: dict[str, int] = {}    # CUT, RVB, ECH: until the next one, or the stop

    def fx(self) -> list[tuple[str, int]]:
        """What is at work, what passes soonest first."""
        return [*self.once, *self.held.items(), *self.levels.items()]


class NowPlaying:
    def __init__(self):
        self.stopped()

    def stopped(self) -> None:
        self.tracks = [TrackNow() for _ in range(TRACKS)]

    def update(self, song, heard) -> None:
        """heard: the steps that sound from now on (AVSync.heard)."""
        for s in heard:
            step, now = song.phrases[s.phrase][s.phrase_step], self.tracks[s.track]
            now.once = []
            if step.note != NOTE_NONE:
                now.held = {}
            for f in step.fx:
                if not f:
                    continue
                if f[0] in NOTE_LONG:
                    now.held[f[0]] = f[1]
                elif f[0] in LEVELS:
                    now.levels[f[0]] = f[1]
                else:
                    now.once.append((f[0], f[1]))
            if step.note == NOTE_OFF:
                now.note = None
            elif step.note != NOTE_NONE:
                transpose = song.chains[s.chain][s.chain_step][1] if s.chain < len(song.chains) else 0
                now.note = step.note + transpose
                if step.inst is not None:
                    now.inst = step.inst
