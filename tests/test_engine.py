"""Engine timing: steps land on their exact sample, notes on their booked frame."""

import math
import struct
import sys
import time
import wave
from array import array
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from phonolite.engine import INST_PARAMS, LIVE_FX, TICKS, Engine  # noqa: E402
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


def test_rvb_and_ech_ride_and_are_forgotten():
    plain, room, echo = (_ring(decay=0.05, fx=fx) for fx in (None, ("V", 0x80), ("E", 0xC0)))
    # at 60 BPM a dotted eighth is 0.75 s, there and back in 1.5
    at = lambda a, s: _rms(a[int(s * SR) * 2:int((s + 0.1) * SR) * 2])      # noqa: E731
    assert at(plain, 0.5) < 1e-4 < at(room, 0.5)
    assert at(plain, 0.76) < 1e-4 and at(echo, 0.6) < 1e-4
    assert at(echo, 0.76) > 1.5 * at(echo, 1.51) > 1e-4, "each turn is softer"
    assert _ring(decay=0.05, fx=("E", 0)) == plain, "at 0 it is not there"
    assert at(_ring(decay=0.05, reverb=0.5, fx=("V", 0)), 0.5) < at(room, 0.5) / 5, "RVB goes over the instrument's"

    e = Engine(period=128, periods=2, sample_rate=SR)
    s = Song(e)
    s.insts[0] = Instrument("BLIP", 2, [0.3, 0.002, 0.05, 0.0, 0.01, 1.0, 0.0, 3.5, 0.8, 0.0])
    s.phrases[0][0] = Step(84, 0x7F, 0, [["E", 0xFF], ["V", 0xFF]])
    s.phrases[1][0] = Step(84, 0x7F, 0)
    s.push_all()

    def tail(phrase):
        e.play_phrase(0, phrase)
        e.render(24000)
        out = _rms(array("f", e.render(12000)))
        e.stop()
        for _ in range(15):
            e.render(48000)
        return out
    before, wet, after = tail(1), tail(0), tail(1)
    assert wet > 1e-3 and after < 1e-4 and before < 1e-4, (before, wet, after)
    e.close()


def _tone_through(fx=None, x=0.0, y=0.0, release=0.0, inst=None, mask=range(8), seconds=1.0):
    """A saw on track 0, a note a beat at 120 BPM, through one performance effect:
    the left channel."""
    e = Engine(period=128, periods=2, sample_rate=SR)
    s = Song(e)
    s.insts[0] = inst or Instrument("SAW", 1, [0.3, 0.001, 0.05, 0.0, 0.01, 1.0, 0.0, 0.5, 0.0, 0.0])
    for i in range(0, 16, 4):
        s.phrases[0][i] = Step(48, 0x7F, 0)
    s.bpm = 120.0
    s.push_all()
    e.fx_mask(mask)
    if fx:
        e.live_fx(fx, True, x, y)
    e.play_phrase(0, 0)
    out = array("f")
    for i in range(int(seconds * SR / 480)):
        if fx and release and i == int(release * 100):
            e.live_fx(fx, False, x, y)
        out.extend(array("f", e.render(480)))
    e.close()
    return out[::2]


def test_performance_effects():
    long = Instrument("SAW", 1, [0.3, 0.001, 0.3, 1.0, 0.01, 1.0, 0.0, 0.5, 0.0, 0.0])
    dry, steady = _tone_through(), _tone_through(inst=long)
    beat, step = SR // 2, SR // 8
    # filter: nothing in the middle, dark on the left, thin on the right
    mid, low, high = (_rms(_tone_through("FILTER", x, 0.0, inst=long)) for x in (0.5, 0.0, 1.0))
    assert abs(mid - _rms(steady)) < 0.1 * _rms(steady) and low < 0.6 * mid and high < 0.2 * mid, (mid, low, high)
    # gate: each step open, then shut
    gated = _tone_through("GATE", 0.6, 0.5, inst=long)              # a step long
    for k in range(1, 7):
        part = gated[k * step:(k + 1) * step]
        assert _rms(part[step // 8:step // 3]) > 20 * _rms(part[step * 3 // 4:step * 15 // 16]), k
    # repeat: a slice of two steps, over and over
    again = _tone_through("REPEAT", 0.4, 0.0)
    assert _rms(again[2 * step:2 * step + 2000]) > 0.5 * _rms(dry[:2000]) > 20 * _rms(dry[2 * step:2 * step + 2000])
    assert max(abs(a - b) for a, b in zip(again[2 * step + 900:4 * step], again[4 * step + 900:6 * step])) < 1e-3
    # echo: sounds between the notes, and rings on once let go
    wet = _tone_through("ECHO", 0.3, 0.5)
    assert _rms(wet[2 * step:3 * step]) > 0.05 * _rms(wet[:step]) and _rms(dry[2 * step:3 * step]) < 1e-3
    tail = _tone_through("ECHO", 0.3, 0.5, release=0.1, seconds=8.0)
    assert _rms(tail[2 * step:3 * step]) > 0.003
    plain = _tone_through(seconds=8.0)
    assert max(abs(a - b) for a, b in zip(tail[-beat:], plain[-beat:])) < 2e-3
    assert _tone_through("CRUSH", 0.6, 0.6) != dry
    # a track out of the mask does not go through
    assert max(abs(a - b) for a, b in zip(_tone_through("FILTER", 0.0, 0.0, mask=range(1, 8))[4000:], dry[4000:])) < 1e-4
    # let go, all of it is as it was
    after = _tone_through("CRUSH", 0.6, 0.6, release=0.1)
    assert max(abs(a - b) for a, b in zip(after[beat:], dry[beat:])) < 1e-6


def test_effects_stay_in_bounds():
    e, _ = offline()
    e.play_song(2)
    for name in LIVE_FX:
        for x, y in ((0, 0), (1, 1), (0.02, 1), (0.98, 1)):
            e.live_fx(name, True, x, y)
            assert all(abs(v) <= 1.0 for v in e.render(9600)), (name, x, y)
    for i in range(400):                        # all at once, moved all the time
        e.live_fx(LIVE_FX[i % 5], i % 7 != 0, i % 11 / 10, i % 13 / 12)
        assert all(abs(v) <= 1.0 for v in e.render(256)), i
    e.close()


def test_a_row_loops_until_let_go():
    e, song = offline()
    song.set_tempo(400)
    e.loop_row(True)
    e.play_song(1)
    def rows(seconds):
        e.render(int(SR * seconds))
        return [s.song_row for s in e.poll_steps() if s.track == 0]
    assert set(rows(6)) == {1}                  # its chains are 2.4 s long
    e.loop_row(False)
    assert 2 in rows(4)
    e.close()


def test_faders_and_mutes_do_not_click():
    e = Engine(period=128, periods=2, sample_rate=SR)
    s = Song(e)
    s.insts[0] = Instrument("SINE", 2, [0.4, 0.001, 0.3, 1.0, 0.01, 1.0, 0.0, 1.0, 0.0, 0.0])
    s.phrases[0][0] = Step(45, 0x7F, 0)
    s.bpm = 60.0
    s.push_all()
    e.play_phrase(0, 0)
    out = array("f", e.render(9600))
    steepest = max(abs(a - b) for a, b in zip(out[2000::2], out[2002::2]))
    for do in (lambda: e.set_track(0, 0.1, 0.0), lambda: e.mute(0, True), lambda: e.mute(0, False), lambda: e.set_track(0, 1.0, 0.0)):
        do()
        out = array("f", e.render(4800))
        assert max(abs(a - b) for a, b in zip(out[::2], out[2::2])) < 2 * steepest
    e.mute(0, True)
    e.render(9600)
    assert max(map(abs, e.render(4800))) < 1e-6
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
