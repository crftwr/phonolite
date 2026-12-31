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
from phonolite.library import Library  # noqa: E402
from phonolite.now import NowPlaying  # noqa: E402
from phonolite.model import Song, Step, demo_song, note_name  # noqa: E402
from phonolite.ui import DIM, GLASS, ROWS_Y, TEXT, WINDOW, TopView, chain_columns, hint_keys, phrase_columns, scope_line, song_columns  # noqa: E402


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
    # through the view: a tap anywhere in a row's height, on the last row too
    t.song_row = t._song_top = 0
    app.render(True, True)
    rows = app.bottom_view._song_rows
    for row in (0, 7, rows - 1):
        for part in (0.05, 0.95):
            app.bottom_view.handle_event(Event(type=EventType.MOUSE_CLICK, x=20.0, y=ROWS_Y + row + part))
            assert t.song_row == row
    assert ROWS_Y + rows <= BOTTOM_SIZE[1] - 1        # and it is above the hint bar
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


def pad(app, combo):
    """Press a combination as the pad does ("l2+a"), through PuiKit's own map."""
    *held, button = combo.split("+")
    g = app.backend.gamepad
    for b in held:
        assert g.press(b) is None, b
    k, mods = g.press(button)
    app.on_event(Event(type=EventType.KEY, key=k, modifiers=mods, hints={"gamepad": g.position(button)}))
    for b in held:
        g.release(b)


def test_l2_edits_and_every_step_can_be_undone():
    e, b, app = setup()
    t, s = app.t, app.t.song
    before = s.to_json()
    src = s.phrases[5][0]
    pad(app, "l2+a")                              # copy step 0, put it on step 4
    pad(app, "l2+dpad_down")
    assert t.phrase_step == 4
    pad(app, "l2+y")
    assert s.phrases[5][4] == src and s.phrases[5][4] is not src
    pad(app, "l2+b")
    assert s.phrases[5][4].empty()
    pad(app, "l2+dpad_left")
    assert s.phrases[5][4] == src
    pad(app, "l2+dpad_right")
    assert s.phrases[5][4].empty()
    pad(app, "l2+dpad_left")
    # clone the phrase: only this chain step uses the copy
    old = [Step(**vars(x)) for x in s.phrases[5]]
    pad(app, "l2+x")
    new = t.phrase
    assert new != 5 and s.chains[3][0][0] == new and s.chains[3][2][0] == 5 and s.phrases[new] == old
    pad(app, "r1+dpad_up")
    assert s.phrases[5] == old and s.phrases[new] != old
    # what was copied goes only where it fits
    t.screen = "CHAIN"
    pad(app, "l2+y")
    assert "PHRASE" in t.message
    t.screen = "SONG"
    pad(app, "l2+x")
    assert s.song[0][3] not in (3, None) and s.song[1][3] == 3
    assert s.chains[s.song[0][3]] == s.chains[3]
    t.screen = "INST"
    was = t.inst
    pad(app, "l2+x")
    assert t.inst != was and s.insts[t.inst] == s.insts[was]
    pad(app, "l1+dpad_up")                        # INST: the instrument, not the track
    assert t.track == 3
    pad(app, "r2+dpad_up")
    assert s.bpm == 125
    for _ in range(20):
        app.on_event(key("z", "cmd"))
    assert s.to_json() == before and "NOTHING" in t.message
    e.close()


def test_r2_plays():
    e, b, app = setup()
    t = app.t
    pad(app, "r2+a")
    pad(app, "r2+b")
    assert t.recording and t.follow
    pad(app, "r2+dpad_right")
    assert t.octave == 5
    pad(app, "x")
    pad(app, "r2+x")
    assert t.muted == [i != 3 for i in range(8)]
    pad(app, "r2+x")
    assert not any(t.muted)
    pad(app, "x")
    pad(app, "r2+y")
    assert not any(t.muted)
    for _ in range(2):                            # also over what plays already
        pad(app, "r2+start")
        time.sleep(0.05)
        assert e.clock().playing == 1
    # a trigger and a button with no function there does not do the plain one
    app.on_event(key("space"))
    pad(app, "l2+start")
    time.sleep(0.05)
    assert not e.clock().playing
    e.close()


def test_the_hints_follow_the_held_trigger_and_fit():
    e, b, app = setup()
    t = app.t
    for trigger, word in (("l2", "CLONE"), ("r2", "SOLO")):
        b.gamepad.press(trigger)
        app.frame()
        assert word in t.hint()
        line = screens(b, app)[1][-1]             # every one of them, in the one line
        assert all(does in line for _, does in hint_keys(t.hint())), line
        b.gamepad.release(trigger)
        app.frame()
        assert word not in t.hint()
    for t.input_source in ("pad", "keys"):
        for t.screen in ("SONG", "CHAIN", "PHRASE", "INST", "LAT", "SONGS"):
            assert len(t.hint()) <= BOTTOM_SIZE[0] - 2, t.hint()
            assert all(r.isascii() or not any("\u3040" <= c <= "\u9fff" for c in r) for r in screens(b, app)[1])
    e.close()


def touch(app, *places):
    """A finger down at the first place, over the others, and up."""
    kinds = [EventType.MOUSE_DOWN] + [EventType.MOUSE_DRAG] * (len(places) - 1)
    for kind, (x, y) in zip(kinds, places):
        app._on_bottom_event(Event(type=kind, x=x, y=y, button="left"))
    app._on_bottom_event(Event(type=EventType.MOUSE_UP, x=places[-1][0], y=places[-1][1], button="left"))


def spot(app, zone, u, v):
    x, y, w, h = app.t.pads.zones(app.t.pads.which())[zone]
    return x + u * w, y + v * h


def test_l2_turns_the_bottom_screen_into_what_the_cursor_is_on():
    e, b, app = setup()
    t, s = app.t, app.t.song
    before = s.to_json()
    screens(b, app)
    b.gamepad.press("l2")
    app.frame()
    # notes: draw a step, rub it out again
    t.phrase_step, t.phrase_col = 0, 0
    screens(b, app)
    assert t.octave == 2                                        # where the phrase's notes are
    row = lambda r: (r + 0.5) / 14                              # noqa: E731
    assert t.pads.which() == "roll"
    touch(app, spot(app, "roll", 1.5 / 16, row(0)))
    assert s.phrases[5][1].note == (t.octave + 2) * 12 and t.phrase_step == 1
    touch(app, spot(app, "roll", 1.5 / 16, row(0)))
    assert s.phrases[5][1].note == 0
    touch(app, spot(app, "roll", 1.5 / 16, row(13)))
    assert s.phrases[5][1].note == 128
    touch(app, spot(app, "octave", 0.9, 0.5))
    assert t.octave == 3
    screens(b, app)
    assert t.octave == 3                                        # and then where it was put
    # velocities: one stroke over all of them, steps without a note left alone
    t.phrase_col = 1
    touch(app, spot(app, "bars", 0.01, 0.05), spot(app, "bars", 0.99, 0.95))
    vels = [st.vel for st in s.phrases[5] if st.note not in (0, 128)]
    assert vels[0] == 0x7F and vels == sorted(vels, reverse=True) and vels[-1] < 0x20, vels
    assert s.phrases[5][1].vel is None
    # one stroke is one step to undo
    pad(app, "l2+dpad_left")
    b.gamepad.press("l2")
    assert [st.vel for st in s.phrases[5]] == [st.vel for st in demo_song().phrases[5]]
    # effects: the brush picked, then rubbed out
    t.phrase_col = 6
    touch(app, spot(app, "brush", 3.5 / 8, 0.5))
    assert t.pads.brush == "C"
    touch(app, spot(app, "bars", 0.5 / 16, 0.05), spot(app, "bars", 3.5 / 16, 0.05))
    assert all(s.phrases[5][i].fx[1] == ["C", 255] for i in range(4)) and s.phrases[5][4].fx[1] is None
    touch(app, spot(app, "brush", 0.01, 0.5))
    touch(app, spot(app, "bars", 0.5 / 16, 0.5), spot(app, "bars", 3.5 / 16, 0.5))
    assert all(s.phrases[5][i].fx[1] is None for i in range(4))
    # instruments, chains, phrases, transposes
    t.phrase_col = 2
    touch(app, spot(app, "steps", 0.01, 0.5))
    touch(app, spot(app, "grid", 2.5 / 8, 0.1))
    assert s.phrases[5][0].inst == 2
    t.screen = "SONG"
    touch(app, spot(app, "grid", 9.5 / 16, 1.5 / 8))
    assert s.song[t.song_row][t.track] == 0x19
    t.screen, t.chain = "CHAIN", 3
    touch(app, spot(app, "page", 0.5, 0.5))
    touch(app, spot(app, "grid", 0.01, 0.01))
    assert s.chains[3][0][0] == 0x80
    touch(app, spot(app, "grid", 0.999, 0.999))                 # there is no phrase FF
    assert s.chains[3][0][0] == 0x80
    t.chain_col = 1
    touch(app, spot(app, "bars", 0.01, 0.05))
    assert s.chains[3][0][1] == 24
    # the instrument's sliders
    t.screen, t.inst = "INST", 3
    touch(app, spot(app, "sliders", 0.25, 0.01), spot(app, "sliders", 0.9, 0.9))
    assert s.insts[3].params[0] == 1.0 and s.insts[3].params[1:] == demo_song().insts[3].params[1:]
    touch(app, spot(app, "type", 0.01, 0.5))
    assert s.insts[3].type == 0
    b.gamepad.release("l2")
    app.frame()
    assert t.pads.which() is None
    while s.undo():
        pass
    assert s.to_json() == before
    e.close()


def test_r2_gives_a_keyboard_tracks_and_mutes():
    e, b, app = setup()
    t = app.t
    t.track = 0
    b.gamepad.press("r2")
    app.frame()
    screens(b, app)
    assert t.last_inst == 0                                     # the instrument that track plays
    touch(app, spot(app, "tracks", 5.5 / 8, 0.5))
    assert t.track == 5 and t.last_inst == 5
    touch(app, spot(app, "mutes", 0.5 / 8, 0.5), spot(app, "mutes", 2.5 / 8, 0.5))
    assert t.muted == [True, False, True] + [False] * 5
    touch(app, spot(app, "mutes", 0.5 / 8, 0.5), spot(app, "mutes", 1.5 / 8, 0.5), spot(app, "mutes", 2.5 / 8, 0.5))
    assert not any(t.muted)
    # a finger holds its note for as long as it is down
    sent = []
    on, off = e.note_on, e.note_off
    e.note_on = lambda *a, **k: sent.append(("on", a[1])) or on(*a, **k)
    e.note_off = lambda *a, **k: sent.append(("off",)) or off(*a, **k)
    touch(app, spot(app, "keys", 0.5 / 15, 0.9), spot(app, "keys", 0.6 / 15, 0.9), spot(app, "keys", 1 / 15, 0.2))
    assert sent == [("on", 60), ("on", 61), ("off",)], sent
    # the trigger let go with the finger still down ends it too
    sent.clear()
    app._on_bottom_event(Event(type=EventType.MOUSE_DOWN, button="left", **dict(zip("xy", spot(app, "keys", 0.01, 0.9)))))
    b.gamepad.release("r2")
    app.frame()
    assert sent == [("on", 60), ("off",)]
    # booked ahead (FIXED), a short touch still starts before it ends
    app.on_event(key("."))
    assert t.pads.which() == "play"
    t.live_mode, t.fixed_ms, ends = "FIXED", 200.0, []
    e.note_on = lambda *a, **k: ends.append(k["at_frame"]) or on(*a, **k)
    e.note_off = lambda *a, **k: ends.append(k["at_frame"]) or off(*a, **k)
    touch(app, spot(app, "keys", 0.01, 0.9))
    assert 0 < ends[0] < ends[1]
    app.on_event(key("."))
    assert t.pads.which() is None
    e.close()


def test_the_tracks_window_tells_what_is_heard():
    now, s = NowPlaying(), demo_song()
    s.chains[0][0] = [0, 5]
    s.phrases[0][:4] = [Step(60, None, 1, [["H", 0x37], ["C", 0x40]]), Step(fx=[["R", 2], None]), Step(62, None, None), Step(128)]
    told = []
    for i in range(4):
        now.update(s, [SimpleNamespace(track=2, phrase=0, phrase_step=i, chain=0, chain_step=0)])
        told.append((now.tracks[2].note, now.tracks[2].fx()))
    assert told == [(65, [("H", 0x37), ("C", 0x40)]), (65, [("R", 2), ("H", 0x37), ("C", 0x40)]),
                    (67, [("C", 0x40)]), (None, [("C", 0x40)])], told
    e, b, app = setup()
    t = app.t
    app.on_event(key("space"))
    for _ in range(40):
        time.sleep(1 / 120)
        t.frame()
    top, _ = screens(b, app)                                    # with or without the visualizer
    assert any("TRACKS" in r for r in top) and any("8 T8" in r for r in top), top
    assert t.now.tracks[3].note is not None or t.now.tracks[3].inst is not None
    app.on_event(key("space"))
    time.sleep(0.05)
    t.frame()
    assert t.now.tracks[3].inst is None
    e.close()


def test_every_pad_draws_inside_the_screen():
    e, b, app = setup()
    t = app.t
    t.pinned = "l2"
    seen = set()
    for t.screen, cols in (("SONG", 1), ("CHAIN", 2), ("PHRASE", 7), ("INST", 1)):
        for col in range(cols):
            t.chain_col = min(col, 1)
            t.phrase_col = col
            seen.add(t.pads.which())
            _, bottom = screens(b, app)
            assert "CLOSE" in bottom[-1], bottom
            for x, y, w, h in t.pads.zones(t.pads.which()).values():
                assert x >= 0 and y >= 0 and x + w <= BOTTOM_SIZE[0] and y + h <= BOTTOM_SIZE[1] - 1
    assert len(seen) == 8, seen
    t.pinned = "r2"
    print("\n".join(screens(b, app)[1]))
    t.screen = "SONGS"
    assert t.pads.which() is None
    e.close()


def test_songs_are_opened_made_and_copied():
    e, b, app = setup()
    t = app.t
    samples = Path(__file__).resolve().parent.parent / "songs"
    with tempfile.TemporaryDirectory() as d:
        d = Path(d)
        own = d / "song.phonolite.json"
        t.library = Library(d / "songs", bundled=samples, extra=own, last=d / "last_song")
        t.path = own
        t.on_save(None)
        t.song.set_tempo(99)                      # an edit nobody saved
        t.muted[1] = True
        pad(app, "l2+start")
        assert t.screen == "SONGS" and t.is_open(t.files[t.file_row])
        _, bottom = screens(b, app)
        assert any("01_night_drive" in r and "sample" in r for r in bottom), bottom
        pad(app, "dpad_down")
        app.on_event(key("space"))                # it may be playing
        time.sleep(0.05)
        pad(app, "a")
        time.sleep(0.05)
        assert Song.load(own).bpm == 99 and not e.clock().playing and not any(t.muted)
        assert t.screen == "SONG" and t.path == d / "songs" / "01_night_drive.json" and t.song.bpm == 100
        assert t.library.last_opened() == t.path and t.song.undo() is None
        assert not t.edited()
        app.on_event(key("space"))                # the engine has the new song
        time.sleep(0.05)
        assert e.clock().playing and abs(e.clock().bpm - 100) < 0.01
        # a copy: the file it was keeps what it had
        t.song.set_tempo(111)
        app.on_event(key("o", "cmd"))
        pad(app, "x")
        assert t.path.name == "01_night_drive_01.json" and Song.load(t.path).bpm == 111
        assert Song.load(d / "songs" / "01_night_drive.json").bpm == 100
        pad(app, "x")
        assert t.path.name == "01_night_drive_02.json"
        # a new one
        pad(app, "y")
        assert t.path.name == "song_01.json" and t.path.exists() and all(c is None for c in t.song.song[0])
        # a copy that was cut short is made again
        cut = d / "songs" / "04_amen_rush.json"
        cut.touch()
        assert samples / cut.name in t.library.songs()
        assert t.library.own(samples / cut.name) == cut and Song.load(cut).bpm == 172
        # what is no song leaves everything as it is
        (d / "songs" / "00.json").write_text("{}")
        song = t.song
        pad(app, "l2+start")
        t.file_row = [p.name for p in t.files].index("00.json")
        pad(app, "a")
        assert t.song is song and "CANNOT" in t.message and t.screen == "SONGS"
        pad(app, "b")
        assert t.screen == "SONG"
    e.close()


def test_glass_keeps_text_readable():
    """Over the brightest picture there can be, a window's text still has the
    contrast WCAG asks for: 4.5 for what is read, 3 for labels."""
    def light(c):
        s = [v / 255 / 12.92 if v / 255 <= 0.03928 else ((v / 255 + 0.055) / 1.055) ** 2.4 for v in c]
        return 0.2126 * s[0] + 0.7152 * s[1] + 0.0722 * s[2]
    *rgb, alpha = GLASS[WINDOW]
    behind = light([v * alpha / 255 + 255 * (1 - alpha / 255) for v in rgb])
    for color, least in ((TEXT, 4.5), (DIM, 3.0)):
        assert (light(color) + 0.05) / (behind + 0.05) >= least, color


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
