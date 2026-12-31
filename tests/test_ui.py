"""The two screens on the memory backend, with the engine on a real-time null device."""

import sys
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from puikit import Scene  # noqa: E402
from puikit.backends.memory_backend import MemoryBackend  # noqa: E402
from puikit.event import Event, EventType  # noqa: E402
from puikit.layout import Item, VSplit  # noqa: E402

from phonolite import scenes, visual  # noqa: E402
from phonolite.app import BOTTOM_SIZE, TOP_SIZE, App, Tracker  # noqa: E402
from phonolite.engine import Engine  # noqa: E402
from phonolite.model import Song, Step, demo_song, note_name  # noqa: E402
from phonolite.ui import TopView, chain_columns, phrase_columns, scope_line, song_columns  # noqa: E402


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
        t.frame()                            # as the pump: sees that it has stopped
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


def test_a_tap_finds_the_cell_drawn_there():
    e, b, app = setup()
    t = app.t
    for w in (64.0, 72.6):
        t.screen = "PHRASE"
        for col, x in enumerate(phrase_columns(w)[0]):
            t.tap(x + 1, 3, w, 21)
            assert (t.phrase_step, t.phrase_col) == (3, col)
        t.screen = "CHAIN"
        for col, x in enumerate(chain_columns(w)[0]):
            t.tap(x + 1, 4, w, 21)
            assert (t.chain_step, t.chain_col) == (4, col)
        t.screen = "SONG"
        for track, x in enumerate(song_columns(w)):
            t.tap(x + 1, 5, w, 21)
            assert (t.song_row, t.track) == (5, track)
    e.close()


def test_the_scope_line_keeps_every_peak_inside_its_box():
    n, cols, w, h = 1728, 216, 54.0, 7.0
    samples = [0.0] * n
    samples[803], samples[1207] = 1.0, -1.0         # one sample each
    line = scope_line(samples, cols, w, h)
    xs, ys = line[0::2], line[1::2]
    assert len(xs) == 2 * cols and xs == sorted(xs)
    assert 0 <= xs[0] and xs[-1] <= w
    assert min(ys) == 0 and max(ys) == h
    assert abs(xs[ys.index(0)] - w * 803 / n) < w / cols
    # rising and falling slopes do not zigzag
    up = scope_line([i / n for i in range(n)], cols, w, h)[1::2]
    assert up == sorted(up, reverse=True)
    down = scope_line([-i / n for i in range(n)], cols, w, h)[1::2]
    assert down == sorted(down)
    assert scope_line([], cols, w, h) == []
    assert len(scope_line([0.5] * 10, cols, w, h)) == 40     # fewer samples than columns


def test_the_kept_song_rows_show_every_change():
    """The top screen's song rows are kept from frame to frame: whatever
    changes, they must show what a tracker drawn for the first time shows."""
    e, b, app = setup()
    t = app.t
    t.screen = "SONG"

    def drawn(view):
        app.top.set_layout(VSplit(Item(view)))
        app.top.render()
        return [[(ch, b.style_at(x, y)) for x, ch in enumerate(row[:53])]
                for y, row in enumerate(b.snapshot()) if y >= 2]

    kept = TopView(t)
    drawn(kept)
    last = drawn(kept)
    pos = t.sync.pos

    def step(name, change, differs=True):
        nonlocal last
        change()
        now = drawn(kept)
        assert now == drawn(TopView(t)), name
        assert (now != last) == differs, name
        last = now

    step("nothing", lambda: None, differs=False)
    step("cursor row", lambda: setattr(t, "song_row", 3))
    step("cursor track", lambda: setattr(t, "track", 5))
    step("a cell", lambda: t.song.set_song(2, 1, 0x3C))
    step("mute", lambda: t.muted.__setitem__(2, True))
    step("track name", lambda: t.song.track_names.__setitem__(0, "ZZ"))
    step("screen", lambda: setattr(t, "screen", "PHRASE"))
    step("scroll", lambda: setattr(t, "song_row", 60))
    step("scroll back", lambda: setattr(t, "song_row", 3))
    t.sync.clock.playing = 1
    step("playing", lambda: [setattr(q, "song_row", 5) for q in pos])
    step("one track ahead", lambda: setattr(pos[2], "song_row", 6))
    e.close()


def test_the_visualizer_is_told_what_is_heard():
    e, b, app = setup()
    t = app.t
    sent = []
    b.set_background = lambda scene: sent.append(scene)
    b.set_scene_params = lambda layer, **values: sent.append(values)
    t.screen, t.song_row = "SONG", 0
    app.frame()
    assert sent == []                                   # off until asked for
    app.on_event(key("b", "ctrl"))
    app.frame()
    assert isinstance(sent[0], Scene) and set(sent[1]) == {*scenes.WALLS, "drums", "slot", "sparks"}
    app.frame()
    assert len(sent) == 2                               # all still: nothing to say, the scene can rest

    # a kick on track 1 alone: its hit is when the step is heard
    kick = next(i for i, inst in enumerate(t.song.insts) if inst.type == visual.KICK)
    v = app.visualizer
    step = SimpleNamespace(track=0, phrase=9, phrase_step=0, frame=e.clock().frame)
    t.song.set_step(9, 0, Step(60, 0x7F, kick))
    now = e.now_ns()
    t.sync.heard = [step]
    due = t.sync.heard_ns(step.frame)
    shown = due + 50e6                                  # looked at 50 ms after it is heard
    values = v.params(shown - (t.sync.display_ns(now) - now))
    assert abs(values["drums"][0] - 0.05) < 1e-3 and values["drums"][1] == scenes.LONG_AGO
    t.muted[0] = True
    v.params()
    t.sync.heard = [step]
    before = list(v.hit[visual.KICK])
    v.params()
    assert v.hit[visual.KICK] == before                 # a muted track moves nothing
    t.muted[0], t.sync.heard = False, []

    # playing moves it, and once stopped it comes to rest
    app.on_event(key("space"))
    for _ in range(30):
        time.sleep(1 / 60)
        app.frame()
    assert v.slot > scenes.SLOTS and max(v.level) > 0
    assert max(map(max, v.wall)) >= max(v.level) - 1e-3    # the wall keeps what was heard
    app.on_event(key("space"))
    end = time.time() + 12
    while time.time() < end:
        t.frame()
        n = v.params()
        if not n:
            break
        time.sleep(0.02)
    assert not n, n
    assert not any(map(any, v.wall)) and not any(v.level)    # and the picture is bare
    for name in list(scenes.SCENES)[1:]:                # the other pictures go on from there
        app.on_event(key("b", "ctrl"))
        sent.clear()
        app.visualize()
        assert sent[0].label.endswith(name) and sent[1]["slot"] == v.slot, sent
    app.on_event(key("b", "ctrl"))
    app.visualize()
    assert app.visualizer is None and sent[-1] is None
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
