"""Engine timing: steps land on their exact sample, notes on their booked frame."""

import math
import struct
import sys
import time
import wave
from array import array
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from phonolite.engine import INST_PARAMS, TICKS, Engine  # noqa: E402
from phonolite.model import Instrument, Song, Step, demo_song  # noqa: E402
from phonolite.sync import AVSync  # noqa: E402

SR = 48000


def offline():
    e = Engine(period=128, periods=2, sample_rate=SR)
    song = demo_song(e)
    return e, song


def test_steps_are_sample_exact():
    e, song = offline()
    e.play_song(0)
    for _ in range(SR * 4 // 128):
        e.render(128)
    steps = e.poll_steps()
    kick = [s.frame for s in steps if s.track == 0]
    step_len = SR * 60.0 / (song.bpm * 4)
    tick_len = step_len / TICKS
    # The tick counter adds one frame at a time, so a step lands on the first
    # frame at or after its exact time: never early, at most one frame late.
    for i, f in enumerate(kick):
        exact = i * TICKS * tick_len
        assert 0 <= f - exact < 1.0 + 1e-6 * i, (i, f, exact)
    assert len(kick) >= 30
    e.close()


def test_all_tracks_share_frames():
    e, _ = offline()
    e.play_song(0)
    for _ in range(SR * 8 // 128):
        e.render(128)
    by_frame = {}
    for s in e.poll_steps():
        by_frame.setdefault(s.frame, set()).add(s.track)
    # once the snare (row 1) has joined, every step frame has kick and snare together
    joined = [f for f, ts in by_frame.items() if 1 in ts]
    assert joined, "the snare never joined"
    for f in joined:
        assert 0 in by_frame[f]
    e.close()


def test_booked_note_lands_on_its_frame():
    e, _ = offline()
    target = 10_000
    nid = e.note_on(4, 72, at_frame=target)
    for _ in range(200):
        e.render(128)
    lats = e.poll_latency()
    assert [(l.id, l.frame) for l in lats] == [(nid, target)]
    e.close()


def test_asap_note_waits_at_most_one_period():
    e, _ = offline()
    for _ in range(10):
        e.render(128)
    before = e.clock().frame + 128          # frames rendered so far
    e.note_on(4, 72)
    e.render(128)
    (lat,) = e.poll_latency()
    assert lat.frame == before
    e.close()


def _ring(note=84, fx=None, seconds=3.0, **over):
    """One FM note alone, rendered as interleaved stereo floats at 48 kHz."""
    p = dict(volume=0.3, attack=0.002, decay=0.5, sustain=0.0, release=0.5, cutoff=1.0, reso=0.0,
             p1=3.5, p2=0.8, pan=0.0, detune=0.0, reverb=0.0)
    p.update(over)
    e = Engine(period=128, periods=2, sample_rate=SR)
    s = Song(e)
    s.insts[0] = Instrument("BELL", 2, [p[k] for k in INST_PARAMS])
    s.phrases[0][0] = Step(note, 0x7F, 0, [fx, None])
    s.chains[0][0] = [0, 0]
    s.song[0][0] = 0
    s.bpm = 60.0                    # the phrase outlasts the listening
    s.push_all()
    e.play_phrase(0, 0)
    out = array("f")
    for _ in range(int(seconds * SR / 1024)):
        out.extend(array("f", e.render(1024)))
    e.close()
    return out


def _rms(a):
    return (sum(x * x for x in a) / len(a)) ** 0.5


def test_reverb_rings_on_and_dies_away():
    dry, wet, wide = _ring(decay=0.05), _ring(decay=0.05, reverb=0.5), slice(48000, 58000)
    assert _rms(dry[wide]) < 1e-4 < _rms(wet[wide])       # half a second on
    assert _rms(wet[-10000:]) < 0.02 * _rms(wet[wide]) + 1e-5
    assert max(map(abs, wet)) < 1.0
    assert any(abs(a - b) > 1e-4 for a, b in zip(wet[::2], wet[1::2])), "the room is stereo"


def test_chord_and_detune_add_oscillators():
    one, chord, pair = _ring(60, p2=0.0), _ring(60, ("H", 0x47), p2=0.0), _ring(60, p2=0.0, detune=0.5)

    def tone(a, hz):
        x = a[4800:28800:2]
        c = sum(v * math.cos(math.tau * hz * i / SR) for i, v in enumerate(x))
        s = sum(v * math.sin(math.tau * hz * i / SR) for i, v in enumerate(x))
        return math.hypot(c, s) / len(x)
    for hz in (329.63, 392.0):
        assert tone(chord, hz) > 20 * tone(one, hz)
    assert _rms(pair) > 0 and pair != one


def test_a_cut_does_not_outlast_the_playing():
    e = Engine(period=128, periods=2, sample_rate=SR)
    s = Song(e)
    s.insts[0] = Instrument("SAW", 1, [0.5, 0.002, 0.3, 1.0, 0.01, 1.0, 0.0, 0.5, 0.0, 0.0])
    s.phrases[0][0] = Step(60, 0x7F, 0, [["C", 0x10], None])
    s.phrases[1][0] = Step(60, 0x7F, 0)
    s.push_all()

    def play(phrase):
        e.play_phrase(0, phrase)
        out = _rms(array("f", e.render(9600)))
        e.stop()
        e.render(9600)
        return out
    clear, cut, after = play(1), play(0), play(1)
    assert cut < 0.3 * clear and abs(after - clear) < 0.05 * clear, (clear, cut, after)
    e.close()


def test_old_instruments_get_the_new_params():
    assert Instrument("OLD", 0, [0.5] * 10).params == [0.5] * 10 + [0.0, 0.0]


def test_realtime_null_device_clock():
    """The null backend runs in real time: the smoothed frame<->time mapping
    must track the monotonic clock to within a period."""
    e = Engine(period=128, periods=2)
    e.start("null")
    time.sleep(0.6)
    sync = AVSync(e)
    sync.update()
    now = e.now_ns()
    c = sync.clock
    rendered_by = c.map_ns + (c.frame + c.period - c.map_frame) / c.sample_rate * 1e9
    assert abs(rendered_by - now) < 80e6, (rendered_by - now) / 1e6
    # input -> sound latency of an ASAP note, end to end through the device thread
    for _ in range(20):
        e.note_on(4, 72, t_ns=e.now_ns())
        time.sleep(0.023)
    time.sleep(0.1)
    sync.update()
    mean, lo, hi = sync.latency.summary()
    print(f"null device: {e.info}; ASAP input->sound mean {mean:.1f} ms, {lo:.1f}..{hi:.1f}")
    assert 0 < lo and hi < 60
    e.close()


def write_demo_wav(path: Path, seconds: float = 16.0) -> None:
    e, _ = offline()
    e.play_song(0)
    frames = []
    for _ in range(int(SR * seconds) // 512):
        frames.extend(e.render(512))
    with wave.open(str(path), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(b"".join(struct.pack("<h", int(max(-1, min(1, x)) * 32000)) for x in frames))
    peak = max(abs(x) for x in frames)
    rms = math.sqrt(sum(x * x for x in frames) / len(frames))
    print(f"wrote {path}: peak {peak:.2f}, rms {rms:.3f}")
    e.close()


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
    write_demo_wav(Path(sys.argv[1] if len(sys.argv) > 1 else "demo.wav"))
