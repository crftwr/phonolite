"""The two screens on the memory backend, with the engine on a real-time null device."""

import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from puikit.backends.memory_backend import MemoryBackend  # noqa: E402
from puikit.event import Event, EventType  # noqa: E402

from phonolite.app import BOTTOM_SIZE, TOP_SIZE, App, Tracker  # noqa: E402
from phonolite.engine import Engine  # noqa: E402
from phonolite.model import Song, demo_song, note_name  # noqa: E402


def key(k, *mods, char=None):
    return Event(type=EventType.KEY, key=k, char=char, modifiers=frozenset(mods))


def setup():
    e = Engine(period=128, periods=2)
    song = demo_song(e)
    e.start("null")
    b = MemoryBackend(width=TOP_SIZE[0], height=TOP_SIZE[1])
    b.open()
    app = App(b, Tracker(e, song), fps=120)
    return e, b, app


def screens(b, app):
    app.render(True, True)
    top = b.snapshot()
    bottom = app.bottom_window.snapshot() if hasattr(app.bottom_window, "snapshot") else []
    return top, ["".join(r) if isinstance(r, list) else r for r in bottom]


def test_edit_play_and_follow():
    e, b, app = setup()
    t = app.t
    assert t.screen == "PHRASE" and t.phrase == 5
    # put a note on an empty step, raise it an octave, then a semitone
    t.phrase_step = 1
    app.on_event(key("enter"))
    assert t.song.phrases[5][1].note == t.last_note
    app.on_event(key("right", "alt"))
    app.on_event(key("up", "alt"))
    assert t.song.phrases[5][1].note == 60 + 12 + 1
    # the same through a pad: R1 + D-pad down
    app.on_event(key("dpad_down", "r1"))
    assert t.song.phrases[5][1].note == 72
    # loop the phrase; the heard step moves on its own
    app.on_event(key("space"))
    seen = set()
    for _ in range(60):
        time.sleep(1 / 120)
        app.frame_once = t.frame()
        seen.add(t.sync.pos[3].phrase_step)
    assert t.sync.clock.playing == 2
    assert len(seen) >= 4, seen
    top, bottom = screens(b, app)
    print("\n".join(top))
    print("-" * 64)
    print("\n".join(bottom))
    assert any("PHRASE 05" in r for r in bottom)
    assert any(note_name(72) in r for r in bottom)
    assert any("SCOPE" in r for r in top)
    # navigate: L1+left to CHAIN, Shift+left to SONG
    app.on_event(key("dpad_left", "l1"))
    assert t.screen == "CHAIN"
    app.on_event(key("left", "shift"))
    assert t.screen == "SONG"
    app.on_event(key("space"))
    e.close()


def test_live_note_latency_and_fixed_mode():
    e, b, app = setup()
    t = app.t
    for _ in range(15):
        app.on_event(key("a", char="a"))
        time.sleep(0.03)
        t.frame()
    time.sleep(0.05)
    t.frame()
    asap = t.sync.latency.summary()
    t.sync.latency.samples.clear()
    t.live_mode, t.fixed_ms = "FIXED", 25.0
    for _ in range(15):
        app.on_event(key("a", char="a"))
        time.sleep(0.03)
        t.frame()
    time.sleep(0.08)
    t.frame()
    fixed = t.sync.latency.summary()
    jit = t.sync.jitter.summary()
    print(f"ASAP  in->sound {asap[0]:.1f} ms ({asap[1]:.1f}..{asap[2]:.1f})")
    print(f"FIXED in->sound {fixed[0]:.1f} ms ({fixed[1]:.1f}..{fixed[2]:.1f}), booking error max {jit[2]:.3f} ms")
    assert jit[2] < 0.05            # every note started on its booked frame
    assert fixed[2] - fixed[1] < 1.0   # fixed latency: the spread collapses
    e.close()


def test_record_quantizes_by_press_time():
    e, b, app = setup()
    t = app.t
    t.phrase = 9                       # an empty phrase, looped on its own
    t.recording = True
    app.on_event(key("space"))
    time.sleep(0.3)
    t.frame()
    app.on_event(key("a", char="a"))
    pressed_pos = t.sync.pos[3].phrase_step
    time.sleep(0.05)
    t.frame()
    steps = [i for i, s in enumerate(t.song.phrases[9]) if not s.empty()]
    assert len(steps) == 1 and abs(steps[0] - pressed_pos) % 16 in (0, 1, 15), (steps, pressed_pos)
    app.on_event(key("space"))
    e.close()


def test_suspend_saves_and_resume_plays_on():
    e, b, app = setup()
    t = app.t
    with tempfile.TemporaryDirectory() as d:
        t.path = Path(d) / "song.json"
        app.on_event(key("space"))
        time.sleep(0.05)
        app.suspend()
        assert Song.load(t.path).phrases == t.song.phrases
        assert [p.name for p in Path(d).iterdir()] == ["song.json"]
        frame = e.clock().frame
        time.sleep(0.05)
        assert e.clock().frame == frame      # the device is let go
        app.frame()                          # the memory backend's window is visible
        assert not app.suspended
        time.sleep(0.1)
        assert e.clock().frame > frame and not e.clock().playing
        app.on_event(key("space"))
        time.sleep(0.05)
        t.frame()
        assert t.sync.clock.playing
    e.close()


def test_a_very_wide_top_screen_draws():
    # wider than the engine's scope has samples for (one screen, docked)
    e = Engine(period=128, periods=2)
    song = demo_song(e)
    e.start("null")
    b = MemoryBackend(width=240, height=TOP_SIZE[1])
    b.open()
    App(b, Tracker(e, song)).render(True, True)
    e.close()


def test_every_screen_draws():
    e, b, app = setup()
    t = app.t
    for scr in ("SONG", "CHAIN", "PHRASE", "INST", "LAT"):
        t.screen = scr
        for k in (key("down"), key("right"), key("up", "alt"), key("enter"), key("backspace"), key("z")):
            app.on_event(k)
        top, bottom = screens(b, app)
        assert any(scr[:4] in r for r in bottom + top), scr
    t.screen = "LAT"
    app.on_event(key("space"))        # calibration clicks
    for _ in range(80):
        time.sleep(1 / 120)
        t.frame()
    assert t._calib_beats
    _, bottom = screens(b, app)
    print("\n".join(bottom[:18]))
    e.close()


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
