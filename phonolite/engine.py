"""ctypes bridge to the C engine (engine/phono_engine.c).

Nothing here runs on the audio thread. Edits are single atomic stores into the
engine's tables; transport and live notes go through a lock-free queue; what
the engine did comes back stamped with the audio frame it happened on.
"""

from __future__ import annotations

import ctypes as C
import itertools
import os
import subprocess
import sys
from pathlib import Path

TRACKS = 8
SONG_ROWS = 256
CHAINS = 128
PHRASES = 255
STEPS = 16
INSTS = 32
TICKS = 6
EMPTY = 0xFF
NOTE_NONE = 0
NOTE_OFF = 128

INST_TYPES = ("PULSE", "SAW", "FM", "KICK", "SNARE", "HAT", "SUPER", "VOX")
INST_PARAMS = ("volume", "attack", "decay", "sustain", "release", "cutoff", "reso", "p1", "p2", "pan",
               "detune", "reverb", "vibrato")

(CMD_PLAY_SONG, CMD_PLAY_PHRASE, CMD_STOP, CMD_TEMPO, CMD_NOTE_ON, CMD_NOTE_OFF, CMD_MUTE,
 CMD_FX, CMD_FX_MASK, CMD_LOOP_ROW) = range(1, 11)

#: The performance effects, as FXB_* numbers them: the order they come in.
LIVE_FX = ("REPEAT", "FILTER", "CRUSH", "GATE", "ECHO")

#: Effect commands: the letter the engine reads, and the three letters shown.
FX = {"A": "ARP", "R": "RET", "C": "CUT", "D": "DLY", "K": "KIL", "S": "SLD", "H": "CHD", "V": "RVB", "E": "ECH"}
FX_ORDER = list(FX)


class PhonoCmd(C.Structure):
    _fields_ = [("type", C.c_uint32), ("a", C.c_int32), ("b", C.c_int32), ("c", C.c_int32),
                ("t_ns", C.c_int64), ("at_frame", C.c_uint64), ("id", C.c_uint32)]


class PhonoClock(C.Structure):
    _fields_ = [("frame", C.c_uint64), ("cb_ns", C.c_int64),
                ("map_frame", C.c_double), ("map_ns", C.c_double),
                ("sample_rate", C.c_double), ("period", C.c_uint32), ("periods", C.c_uint32),
                ("playing", C.c_int32), ("bpm", C.c_double), ("cpu", C.c_double),
                ("xruns", C.c_uint32), ("out_ns", C.c_double)]


class PhonoStep(C.Structure):
    _fields_ = [("frame", C.c_uint64), ("track", C.c_uint8), ("chain_step", C.c_uint8),
                ("phrase_step", C.c_uint8), ("phrase", C.c_uint8),
                ("song_row", C.c_uint16), ("chain", C.c_uint16)]


class PhonoLatency(C.Structure):
    _fields_ = [("id", C.c_uint32), ("t_ns", C.c_int64), ("frame", C.c_uint64)]


ENGINE_DIR = Path(__file__).resolve().parent.parent / "engine"


def _lib_name() -> str:
    if sys.platform == "darwin":
        return "libphono.dylib"
    if sys.platform == "win32":
        return "phono.dll"
    return "libphono.so"


def build_command() -> list[str]:
    """The compiler command that builds the engine for this platform."""
    cc = os.environ.get("CC", "cc")
    out = ENGINE_DIR / _lib_name()
    cmd = [cc, "-O2", "-std=gnu11", "-fPIC", "-fvisibility=hidden", "-o", str(out),
           str(ENGINE_DIR / "phono_engine.c")]
    if sys.platform == "darwin":
        cmd += ["-dynamiclib", "-framework", "CoreAudio", "-framework", "AudioToolbox",
                "-framework", "CoreFoundation"]
    else:
        cmd += ["-shared", "-lm", "-lpthread", "-ldl"]
    return cmd


def build(quiet: bool = True) -> Path:
    """Build the engine (about 5 s): `python -m phonolite.engine` does it by hand."""
    cmd = build_command()
    if not quiet:
        print(" ".join(cmd))
    out = subprocess.run(cmd, capture_output=quiet, text=True)
    if out.returncode != 0:
        raise RuntimeError("building the audio engine failed:\n" + (out.stderr or out.stdout or ""))
    return ENGINE_DIR / _lib_name()


def load_library() -> C.CDLL:
    path = Path(os.environ.get("PHONO_ENGINE_LIB", ENGINE_DIR / _lib_name()))
    src = ENGINE_DIR / "phono_engine.c"
    hdr = ENGINE_DIR / "phono_engine.h"
    if not path.exists() or any(f.exists() and f.stat().st_mtime > path.stat().st_mtime for f in (src, hdr)):
        path = build()
    lib = C.CDLL(str(path))
    P = C.c_void_p
    sig = {
        "phono_create": (P, [C.c_uint32, C.c_uint32, C.c_uint32]),
        "phono_start": (C.c_int, [P, C.c_char_p]),
        "phono_stop_device": (None, [P]),
        "phono_destroy": (None, [P]),
        "phono_device_info": (C.c_char_p, [P]),
        "phono_render": (None, [P, C.POINTER(C.c_float), C.c_uint32]),
        "phono_render_s16": (C.c_float, [P, C.POINTER(C.c_int16), C.c_uint32]),
        "phono_now_ns": (C.c_int64, []),
        "phono_send": (C.c_int, [P, C.POINTER(PhonoCmd)]),
        "phono_clock": (None, [P, C.POINTER(PhonoClock)]),
        "phono_poll_steps": (C.c_uint32, [P, C.POINTER(C.c_uint64), C.POINTER(PhonoStep), C.c_uint32]),
        "phono_poll_latency": (C.c_uint32, [P, C.POINTER(C.c_uint64), C.POINTER(PhonoLatency), C.c_uint32]),
        "phono_scope": (C.c_uint32, [P, C.c_uint64, C.POINTER(C.c_float), C.c_uint32]),
        "phono_levels": (None, [P, C.POINTER(C.c_float)]),
        "phono_set_song": (None, [P, C.c_int, C.c_int, C.c_int]),
        "phono_set_chain": (None, [P, C.c_int, C.c_int, C.c_int, C.c_int]),
        "phono_set_step": (None, [P, C.c_int, C.c_int, C.c_uint64]),
        "phono_set_inst": (None, [P, C.c_int, C.c_int, C.POINTER(C.c_float)]),
        "phono_set_track": (None, [P, C.c_int, C.c_float, C.c_float]),
    }
    for name, (res, args) in sig.items():
        fn = getattr(lib, name)
        fn.restype, fn.argtypes = res, args
    return lib


def pack_step(note: int = 0, vel: int = 0, inst: int = EMPTY,
              fx: tuple = ((0, 0), (0, 0))) -> int:
    (f1, v1), (f2, v2) = fx
    f1 = ord(f1) if isinstance(f1, str) else f1
    f2 = ord(f2) if isinstance(f2, str) else f2
    return (note & 0xff) | (vel & 0xff) << 8 | (inst & 0xff) << 16 | (f1 & 0xff) << 24 \
        | (v1 & 0xff) << 32 | (f2 & 0xff) << 40 | (v2 & 0xff) << 48


class Engine:
    """One audio engine: a device (or offline rendering) and its tables."""

    def __init__(self, period: int = 128, periods: int = 2, sample_rate: int = 0):
        self.lib = load_library()
        self.h = self.lib.phono_create(sample_rate, period, periods)
        if not self.h:
            raise MemoryError("phono_create")
        self._ids = itertools.count(1)
        self._step_cursor = C.c_uint64(0)
        self._lat_cursor = C.c_uint64(0)
        self._steps = (PhonoStep * 512)()
        self._lats = (PhonoLatency * 64)()
        self._levels = (C.c_float * (TRACKS + 2))()
        self._scope = (C.c_float * 2048)()
        self.started = False
        self.backend: str | None = None       # what start() was given

    # --- device ---------------------------------------------------------------

    def start(self, backend: str | None = None) -> None:
        r = self.lib.phono_start(self.h, backend.encode() if backend else None)
        if r != 0:
            raise RuntimeError(f"audio device failed to start ({r})")
        self.started = True
        self.backend = backend

    def stop_device(self) -> None:
        """Let go of the audio device; start() takes it again. The tables and
        the frame count stay."""
        self.lib.phono_stop_device(self.h)
        self.started = False

    def close(self) -> None:
        if self.h:
            self.lib.phono_destroy(self.h)
            self.h = None

    @property
    def info(self) -> str:
        return self.lib.phono_device_info(self.h).decode("utf-8", "replace")

    def now_ns(self) -> int:
        """The engine's clock: stamp input with this, not time.monotonic_ns()."""
        return self.lib.phono_now_ns()

    def render(self, frames: int):
        """Offline: the next `frames` of stereo audio, as a flat float array."""
        buf = (C.c_float * (frames * 2))()
        self.lib.phono_render(self.h, buf, frames)
        return buf

    def render_s16(self, frames: int):
        """The same as 16-bit samples, and their peak (0..1)."""
        buf = (C.c_int16 * (frames * 2))()
        peak = self.lib.phono_render_s16(self.h, buf, frames)
        return bytes(buf), peak

    # --- commands -------------------------------------------------------------

    def _send(self, type_: int, a: int = 0, b: int = 0, c: int = 0,
              t_ns: int = 0, at_frame: int = 0) -> int:
        cid = next(self._ids) & 0xFFFFFFFF
        cmd = PhonoCmd(type_, a, b, c, t_ns or self.now_ns(), at_frame, cid)
        if self.lib.phono_send(self.h, C.byref(cmd)) != 0:
            raise RuntimeError("engine command queue full")
        return cid

    def play_song(self, row: int = 0) -> None:
        self._send(CMD_PLAY_SONG, row)

    def play_phrase(self, track: int, phrase: int) -> None:
        self._send(CMD_PLAY_PHRASE, track, phrase)

    def stop(self) -> None:
        self._send(CMD_STOP)

    def tempo(self, bpm: float) -> None:
        self._send(CMD_TEMPO, int(round(bpm * 100)))

    def note_on(self, track: int, note: int, vel: int = 0x7F, inst: int = EMPTY,
                t_ns: int = 0, at_frame: int = 0) -> int:
        return self._send(CMD_NOTE_ON, track, note, (vel & 0xff) | (inst & 0xff) << 8, t_ns, at_frame)

    def note_off(self, track: int, at_frame: int = 0) -> None:
        self._send(CMD_NOTE_OFF, track, at_frame=at_frame)

    def mute(self, track: int, muted: bool) -> None:
        self._send(CMD_MUTE, track, int(muted))

    def live_fx(self, which: str, on: bool, x: float, y: float) -> None:
        """A performance effect on or off, with x and y in 0..1."""
        self._send(CMD_FX, LIVE_FX.index(which) | int(on) << 8, int(x * 65535), int(y * 65535))

    def fx_mask(self, tracks) -> None:
        """The tracks that go through the performance effects."""
        self._send(CMD_FX_MASK, sum(1 << t for t in tracks))

    def loop_row(self, on: bool) -> None:
        self._send(CMD_LOOP_ROW, int(on))

    # --- tables ---------------------------------------------------------------

    def set_song(self, row: int, track: int, chain: int | None) -> None:
        self.lib.phono_set_song(self.h, row, track, EMPTY if chain is None else chain)

    def set_chain(self, chain: int, step: int, phrase: int | None, transpose: int = 0) -> None:
        self.lib.phono_set_chain(self.h, chain, step, EMPTY if phrase is None else phrase, transpose)

    def set_step(self, phrase: int, step: int, packed: int) -> None:
        self.lib.phono_set_step(self.h, phrase, step, packed)

    def set_inst(self, inst: int, type_: int, params) -> None:
        arr = (C.c_float * len(INST_PARAMS))(*params)
        self.lib.phono_set_inst(self.h, inst, type_, arr)

    def set_track(self, track: int, volume: float, pan: float) -> None:
        self.lib.phono_set_track(self.h, track, volume, pan)

    # --- what came back -------------------------------------------------------

    def clock(self) -> PhonoClock:
        c = PhonoClock()
        self.lib.phono_clock(self.h, C.byref(c))
        return c

    def poll_steps(self) -> list[PhonoStep]:
        out = []
        while True:
            n = self.lib.phono_poll_steps(self.h, C.byref(self._step_cursor), self._steps, 512)
            out.extend(PhonoStep.from_buffer_copy(self._steps[i]) for i in range(n))
            if n < 512:
                return out

    def poll_latency(self) -> list[PhonoLatency]:
        n = self.lib.phono_poll_latency(self.h, C.byref(self._lat_cursor), self._lats, 64)
        return [PhonoLatency.from_buffer_copy(self._lats[i]) for i in range(n)]

    def scope(self, upto_frame: int, n: int) -> list[float]:
        n = min(n, 2048)
        self.lib.phono_scope(self.h, upto_frame, self._scope, n)
        return self._scope[:n]

    def levels(self) -> list[float]:
        self.lib.phono_levels(self.h, self._levels)
        return list(self._levels)


if __name__ == "__main__":
    print(build(quiet=False))
