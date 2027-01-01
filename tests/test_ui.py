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

from phonolite import live, scenes, shell, visual  # noqa: E402
from phonolite.app import BOTTOM_SIZE, PRIVACY_URL, TOP_SIZE, App, Tracker, first_song  # noqa: E402
from phonolite.app import logical as app_logical  # noqa: E402
from phonolite.engine import FX, FX_ORDER, INST_PARAMS, INST_TYPES, Engine  # noqa: E402
from phonolite.library import Library  # noqa: E402
from phonolite.now import NowPlaying  # noqa: E402
from phonolite.model import Song, Step, demo_song, inst_fields, new_song, note_name  # noqa: E402
from phonolite.ui import DIM, EDIT, GLASS, LIVE, ROWS_Y, TEXT, WINDOW, TopView, chain_columns, list_rows, phrase_columns, scope_line, song_columns  # noqa: E402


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
    rows = list_rows(BOTTOM_SIZE[1])
    for row in (0, 7, rows - 1):
        for part in (0.05, 0.95):
            t.view = "list"
            t.screen = "SONG"
            touch(app, (20.0, ROWS_Y + row + part))
            assert t.song_row == row
    assert ROWS_Y + rows <= BOTTOM_SIZE[1] - shell.ACT_H        # and it is above the bar of buttons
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
    step("screen", lambda: setattr(t, "screen", "PHRASE"), differs=False)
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


def touch(app, *places):
    """A finger down at the first place, over the others, and up."""
    kinds = [EventType.MOUSE_DOWN] + [EventType.MOUSE_DRAG] * (len(places) - 1)
    for kind, (x, y) in zip(kinds, places):
        app._on_bottom_event(Event(type=kind, x=x, y=y, button="left"))
    app._on_bottom_event(Event(type=EventType.MOUSE_UP, x=places[-1][0], y=places[-1][1], button="left"))


def spot(app, zone, u, v):
    x, y, w, h = app.t.pads.zones(app.t.pads.which())[zone]
    return x + u * w, y + v * h


def test_the_edit_screens_become_touch_pads():
    e, b, app = setup()
    t, s = app.t, app.t.song
    before = s.to_json()
    screens(b, app)
    app.on_event(key("l2"))                                     # the trigger, pressed and let go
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
    assert [st.vel for st in s.phrases[5]] == [st.vel for st in demo_song().phrases[5]]
    # effects: the brush picked, then rubbed out
    t.phrase_col = 6
    touch(app, spot(app, "brush", 3.5 / (len(FX_ORDER) + 1), 0.5))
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
    t.screen = "PHRASE"
    app.on_event(key(","))
    assert t.pads.which() is None
    while s.undo():
        pass
    assert s.to_json() == before
    e.close()


def test_keys_and_mix():
    e, b, app = setup()
    t = app.t
    t.track = 0
    app.on_event(key("r2"))
    screens(b, app)
    assert t.screen == "KEYS" and t.last_inst == 0              # the instrument that track plays
    touch(app, spot(app, "tracks", 5.5 / 8, 0.5))
    assert t.track == 5 and t.last_inst == 5
    # a finger holds its note for as long as it is down
    sent = []
    on, off = e.note_on, e.note_off
    e.note_on = lambda *a, **k: sent.append(("on", a[1])) or on(*a, **k)
    e.note_off = lambda *a, **k: sent.append(("off",)) or off(*a, **k)
    touch(app, spot(app, "keys", 0.5 / 15, 0.9), spot(app, "keys", 0.6 / 15, 0.9), spot(app, "keys", 1 / 15, 0.2))
    assert sent == [("on", 60), ("on", 61), ("off",)], sent
    # another screen with the finger still down ends it too
    sent.clear()
    app._on_bottom_event(Event(type=EventType.MOUSE_DOWN, button="left", **dict(zip("xy", spot(app, "keys", 0.01, 0.9)))))
    app.on_event(key("r2"))
    assert sent == [("on", 60), ("off",)] and t.screen == "PHRASE"
    # booked ahead (FIXED), a short touch still starts before it ends
    app.on_event(key("5"))
    t.live_mode, t.fixed_ms, ends = "FIXED", 200.0, []
    e.note_on = lambda *a, **k: ends.append(k["at_frame"]) or on(*a, **k)
    e.note_off = lambda *a, **k: ends.append(k["at_frame"]) or off(*a, **k)
    touch(app, spot(app, "keys", 0.01, 0.9))
    assert 0 < ends[0] < ends[1]
    # mix
    t.on_go("MIX")
    screens(b, app)
    touch(app, spot(app, "mutes", 0.5 / 8, 0.5), spot(app, "mutes", 2.5 / 8, 0.5))
    assert t.muted == [True, False, True] + [False] * 5
    touch(app, spot(app, "mutes", 0.5 / 8, 0.5), spot(app, "mutes", 1.5 / 8, 0.5), spot(app, "mutes", 2.5 / 8, 0.5))
    assert not any(t.muted)
    touch(app, spot(app, "faders", 3.5 / 8, 0.5), spot(app, "faders", 6.5 / 8, 0.99))       # stays on the one it took
    assert t.live.volume[3] == 0 and t.live.volume[6] == 0.8 and t.track == 3
    touch(app, spot(app, "solos", 1.5 / 8, 0.5))
    assert t.muted == [i != 1 for i in range(8)]
    e.close()


def test_keys_and_fx_show_what_plays():
    e, b, app = setup()
    t, s = app.t, app.t.song
    # track 3 a held minor chord on C-4, track 4 a note above the two octaves
    s.insts[1].params[3] = s.insts[2].params[3] = 1.0           # they sustain
    s.set_inst(1, s.insts[1]), s.set_inst(2, s.insts[2])
    s.insts[1].type = s.insts[2].type = 0
    for ph, note, inst, fx in ((0xF0, 60, 1, ["H", 0x37]), (0xF1, 96, 2, None)):
        s.set_step(ph, 0, Step(note, 0x7F, inst, [fx, None]))
        s.set_chain(ph - 0x80, 0, ph, 0)
    for k in range(8):
        s.set_song(0, k, {2: 0x70, 3: 0x71}.get(k))
    s.push_all()
    t.track, t.octave = 2, 3
    t.on_go("KEYS")
    t.octave = 3
    assert t.pads.sounding(2) == set() and t.pads.heard_step(2) is None
    app.on_event(key("space"))
    for _ in range(40):
        time.sleep(1 / 120)
        t.frame()
    assert t.pads.sounding(2) == {60, 63, 67} and t.pads.sounding(3) == {96}, (t.pads.sounding(2), t.pads.sounding(3))
    assert t.pads.heard_step(2) is not None and t.frame()[1], "it moves with the sound"
    for t.screen in ("KEYS", "FX"):
        screens(b, app)
    t.track, t.pads.bar = 3, 5                                  # a bar chosen on DRUMS is not KEYS' and FX's
    screens(b, app)
    assert t.pads.place(3) == (0, 0)
    t.set_mutes([k == 2 for k in range(8)])
    for _ in range(60):
        time.sleep(1 / 120)
        t.frame()
    assert t.pads.sounding(2) == set(), "a muted track plays nothing"
    app.on_event(key("space"))
    for _ in range(300):
        time.sleep(1 / 120)
        t.frame()
        if max(t.pads.loud) == 0:
            break
    assert max(t.pads.loud) == 0
    e.close()


def test_the_way_down_and_back():
    """SONG, CHAIN, PHRASE, INST by touch: again on a value goes inside, the
    bar at the top back up."""
    e, b, app = setup()
    t = app.t

    def nav(what):
        x, w, _ = next(k for k in t.shell.nav(BOTTOM_SIZE[0]) if k[2] == what)
        touch(app, (x + w / 2, 1.0))
    screens(b, app)
    nav("SONG")
    assert t.screen == "SONG"
    cell = song_columns(64.0)[5] + 1, ROWS_Y + 2.5
    touch(app, cell)
    assert (t.screen, t.song_row, t.track) == ("SONG", 2, 5) and t.trail() == (2, 5, 8, 5)
    assert "OPEN CHAIN 05" in shell.actions(t)[0].label
    touch(app, cell)
    assert t.screen == "CHAIN" and t.chain == 5
    cell = chain_columns(64.0)[0][0] + 1, ROWS_Y + 2.5
    touch(app, cell)
    touch(app, cell)
    assert t.screen == "PHRASE" and (t.phrase, t.chain_step) == (8, 2)
    nav("INST")
    assert t.screen == "INST" and t.inst == 5
    nav("CHAIN")
    assert t.screen == "CHAIN" and t.chain_step == 2
    nav("SONG")
    # where there is nothing, what puts something there
    cell = song_columns(64.0)[6] + 1, ROWS_Y + 2.5
    touch(app, cell)
    nav("PHRASE")
    assert t.screen == "SONG" and "NO CHAIN" in t.message
    touch(app, cell)
    assert t.view == "draw" and t.pads.which() == "chains"
    app.on_event(key("l2"))
    # another track, from inside: the same place in the song, past the ones that rest
    touch(app, (song_columns(64.0)[3] + 1, ROWS_Y + 0.5))
    nav("PHRASE")
    app.on_event(key("l1"))
    assert (t.track, t.chain, t.phrase) == (2, 2, 4)
    app.on_event(key("l1"))
    assert (t.track, t.chain, t.phrase) == (0, 0, 0)            # no SNARE in row 0
    # and a list goes with the finger
    nav("SONG")
    touch(app, (20.0, ROWS_Y + 10.5), (20.0, ROWS_Y + 4.5))
    assert t._song_top == 6 and t.song_row >= 6 and t.screen == "SONG" and t.view == "list"
    e.close()


def test_b_goes_back_and_never_clears():
    e, b, app = setup()
    t = app.t
    before = t.song.to_json()
    for back in (lambda: pad(app, "b"), lambda: app.on_event(key("escape"))):
        t.on_go("INST")
        seen = []
        for _ in range(4):
            back()
            seen.append(t.screen)
        assert seen == ["PHRASE", "CHAIN", "SONG", "SONG"], seen
        t.on_go("PHRASE")
        for opened in (t.on_songs, t.on_lat, t.on_menu, t.on_more, t.on_help):
            opened(None)
            back()
            assert (t.screen, t.sheet) == ("PHRASE", None), opened
    assert t.song.to_json() == before
    for clear in (lambda: pad(app, "r1+b"), lambda: app.on_event(key("backspace"))):
        t.phrase_step, t.phrase_col = 0, 0
        assert t.song.phrases[5][0].note
        clear()
        assert t.screen == "PHRASE" and not t.song.phrases[5][0].note
        t.on_undo(None)
    e.close()


def test_everything_is_a_touch_away():
    """Every action a key has is a button on some screen's bar, in MORE, MENU
    or the bar at the top - and each of the buttons works."""
    e, b, app = setup()
    t = app.t
    found, original = set(), demo_song()
    with tempfile.TemporaryDirectory() as d:
        t.library = Library(Path(d))
        t.path = Path(d) / "a.json"
        t.export_to = Path(d) / "out"
        t.on_save(None)
        for source in ("pad", "keys"):
            for screen in (*EDIT, *LIVE, "SONGS", "LAT"):
                for sheet in (None, "more", "menu"):
                    def there():
                        t.input_source, t.sheet, t.view = source, None, "list"
                        {"SONGS": lambda: t.screen == "SONGS" or t.on_songs(None),
                         "LAT": lambda: t.screen == "LAT" or t.on_lat(None)}.get(screen, lambda: t.on_go(screen))()
                        t.sheet = sheet
                        assert t.screen == screen, (t.screen, screen, t.message)
                    there()
                    screens(b, app)
                    places = [(x + w / 2, BOTTOM_SIZE[1] - 1.2, a) for x, w, a in t.shell.bar(BOTTOM_SIZE[0])] if not sheet \
                        else [(x + w / 2, y + h / 2, a) for x, y, w, h, a in t.shell.sheet(*BOTTOM_SIZE)]
                    for x, y, act in places:
                        assert 0 < x < BOTTOM_SIZE[0] and 0 < y < BOTTOM_SIZE[1]
                        found.add((act.name, act.arg))
                        if act.shortcut(source):        # what it says is what the key does
                            assert shortcut_does(act.shortcut(source), source) == (act.name, act.arg) or act.key, act
                        there()
                        called = []
                        t.act = lambda name, arg, t_in: called.append((name, arg)) or type(t).act(t, name, arg, t_in)
                        touch(app, (x, y))
                        del t.act
                        assert called == [(act.name, act.arg)], (screen, sheet, act, called)
                        app.render(True, True)
                        if t.export:
                            t.export.cancelled = True
                            t.export.join()
                            t.frame()
                        while t.song.undo():        # leave the song for the next one
                            pass
                        t.on_unmute(None)
                        if t.song.song != original.song:        # another was opened
                            assert t._switch(lambda: (demo_song(), Path(d) / "a.json"))
                        if t.screen not in EDIT + LIVE:
                            t.screen = "SONG"
                        t.edit_screen, t.song_row, t.track, t.phrase_step = "SONG", 0, 3, 0
                        t.chain, t.chain_step, t.phrase, t.inst = 3, 0, 5, 3
                        t.path = Path(d) / "a.json"
    for layer in ("l2", "r2"):
        t.on_go("PHRASE")
        t.hold(layer)
        assert {(a.name, a.arg) for a in shell.actions(t)} <= set(shell.KEYS)
    missing = {k for k in shell.KEYS if k not in found} - {("view", None), ("live", None), ("menu", None), ("play", None)}
    assert not missing - {("jump", 1)}, missing
    t.hold(None)
    e.close()


def test_the_privacy_policy_opens_or_says_where_it_is():
    e, b, app = setup()
    t, opened = app.t, []
    for there in (True, False):
        t.open_url = lambda url: opened.append(url) or there
        t.message = ""
        t.on_menu(None)
        x, y, w, h, _ = next(s for s in t.shell.sheet(*BOTTOM_SIZE) if s[4].name == "privacy")
        touch(app, (x + w / 2, y + h / 2))
        assert t.sheet is None and bool(t.message) != there
        screens(b, app)
    assert opened == [PRIVACY_URL] * 2 and t.message in PRIVACY_URL
    e.close()


def test_export_goes_on_while_the_song_plays():
    e, b, app = setup()
    t = app.t
    with tempfile.TemporaryDirectory() as d:
        t.export_to, t.path = Path(d) / "out", Path(d) / "tune.phonolite.json"

        def export():
            t.on_menu(None)
            x, y, w, h, _ = next(s for s in t.shell.sheet(*BOTTOM_SIZE) if s[4].name == "export")
            touch(app, (x + w / 2, y + h / 2))
            assert t.sheet is None and t.export and t.message.startswith("EXPORTING")
            t.on_export(None)                           # again: it only says how far it is
            end = time.monotonic() + 30
            while t.export and time.monotonic() < end:
                app.t.frame()
                time.sleep(0.005)
            screens(b, app)
        e.play_song(0)
        export()
        assert t.message == "EXPORTED TO out/tune.wav" and e.clock().playing == 1
        export()
        assert sorted(p.name for p in t.export_to.iterdir()) == ["tune 2.wav", "tune.wav"]
        # Android: the file is handed over, and the answer comes later
        got = []
        t.hand_over = lambda path, name: got.append((Path(path).stat().st_size > 1e6, name))
        export()
        assert got == [(True, "tune.wav")]
        t.handed = "EXPORTED"
        t.frame()
        assert t.message == "EXPORTED"
        (Path(tempfile.gettempdir()) / "export.wav").unlink()
        t._take(Song(e), None)
        t.on_export(None)
        assert t.export is None and "EMPTY" in t.message
    e.close()


def shortcut_does(text, source):
    """The (action, argument) of a shortcut as it is written on a button."""
    if source == "pad":
        *held, k = [{"SEL": "select", "ST": "start", "START": "start", "SELECT": "select", "A": "confirm", "B": "cancel", "X": "west", "Y": "north",
                     "↑": "dpad_up", "↓": "dpad_down", "←": "dpad_left", "→": "dpad_right"}.get(w, w.lower())
                    for w in text.split("+")]
        return app_logical(key(k, *held))
    mods = {"⌥": "alt", "⇧": "shift", "⌘": "cmd"}
    held = [mods[c] for c in text if c in mods]
    k = "".join(c for c in text if c not in mods)
    k = {"⏎": "enter", "⌫": "backspace", "Esc": "escape", "Space": "space", "Tab": "tab", "↑": "up", "↓": "down", "←": "left", "→": "right"}.get(k, k.lower())
    return app_logical(key(k, *held))


def test_a_held_trigger_shows_its_shortcuts_and_a_short_press_switches():
    e, b, app = setup()
    t = app.t
    for trigger, word in (("l2", "CLONE"), ("r2", "FOLLOW")):
        b.gamepad.press(trigger)
        app.frame()
        assert t.layer is None                                  # it may be a short press
        time.sleep(0.22)
        app.frame()
        assert t.layer == trigger and t.screen == "PHRASE"
        assert word in screens(b, app)[1][-2] + screens(b, app)[1][-3]
        b.gamepad.release(trigger)
        app.frame()
        assert t.layer is None
    app.on_event(key("r2"))
    assert t.screen == "KEYS"
    app.on_event(key("dpad_right", "l1"))
    assert t.screen == "DRUMS"
    app.on_event(key("r2"))
    assert t.screen == "PHRASE" and (t.track, t.phrase) == (3, 5)
    app.on_event(key("r2"))
    assert t.screen == "DRUMS"
    # the menu, by the buttons
    app.on_event(key("select"))
    assert t.sheet == "menu"
    app.on_event(key("dpad_down"))
    app.on_event(key("confirm"))
    assert t.sheet == "help"
    for _ in range(3):
        app.on_event(key("confirm"))
    assert t.sheet is None and t.screen == "DRUMS"
    e.close()


def test_a_button_held_repeats():
    e, b, app = setup()
    t = app.t
    screens(b, app)
    x, w, act = next(k for k in t.shell.bar(BOTTOM_SIZE[0]) if k[2].label == "+")
    note = t.song.phrases[5][0].note
    app._on_bottom_event(Event(type=EventType.MOUSE_DOWN, x=x + 1, y=22.0, button="left"))
    assert t.song.phrases[5][0].note == note + 1
    for _ in range(20):
        time.sleep(0.04)
        t.frame()
    app._on_bottom_event(Event(type=EventType.MOUSE_UP, x=x + 1, y=22.0, button="left"))
    after = t.song.phrases[5][0].note
    assert note + 3 <= after <= note + 8, after
    time.sleep(0.15)
    t.frame()
    assert t.song.phrases[5][0].note == after
    t.on_undo(None)
    assert t.song.phrases[5][0].note == note                    # one press, one step
    e.close()


def test_drums_write_only_their_own():
    e, b, app = setup()
    t, s = app.t, app.t.song
    assert [x[:2] for x in live.drum_lanes(s)] == [(0, 0), (1, 1), (2, 2), (2, 6)]
    app.t.pads.steps = True
    for row in range(4):                                        # as many songs do: one empty chain for all that rest
        for k in range(8):
            if s.song[row][k] is None:
                s.set_song(row, k, 9)
    for i in range(4):
        s.set_chain(9, i, 9, 0)
    s.mark()
    before = s.to_json()
    t.on_go("DRUMS")
    screens(b, app)
    cell = lambda lane, step, v=0.1: spot(app, "cells", (step + 0.5) / 16, (lane + v) / 4)      # noqa: E731
    touch(app, cell(1, 4))                                      # SNARE, which rests in row 0
    chain = s.song[0][1]
    assert chain not in (9, 1) and s.song[0][4] == 9 and all(st.empty() for st in s.phrases[9])
    assert len({ph for ph, _ in s.chains[chain][:4]}) == 1 and s.chains[chain][4][0] is None
    hit = s.phrases[s.chains[chain][0][0]][4]
    assert (hit.note, hit.vel, hit.inst) == (50, 0x7F, 1)
    t.on_undo(None)
    assert s.to_json() == before                                # one touch, one step
    # a stroke paints its lane, softer the lower; from a hit it takes them out
    touch(app, cell(0, 1, 0.9), cell(1, 3, 0.9))
    kick = s.phrases[0]
    assert [kick[i].vel for i in (1, 3)] == [0x38, 0x38] and kick[2].empty()
    touch(app, cell(0, 0), cell(0, 1), cell(0, 3), cell(0, 4))
    assert all(kick.empty() for kick in s.phrases[0][:5])
    # another bar of the chain has a phrase of its own
    touch(app, spot(app, "bars_", 4.5 / 5, 0.5))
    assert t.pads.bar == 3
    touch(app, cell(0, 1))
    assert s.phrases[1][1].inst == 0 and s.phrases[0][1].empty()
    # with the buttons
    app.on_event(key("dpad_down"))
    assert t.track == 1
    t.pads.step = 8
    app.on_event(key("confirm"))
    assert t.pads.cell(1, 8).vel == 0x7F
    app.on_event(key("dpad_down", "r1"))
    assert t.pads.cell(1, 8).vel == 0x7E
    app.on_event(key("cancel"))
    assert t.pads.cell(1, 8) is None
    screens(b, app)
    # a new song has nothing: every kind of drum gets a free track
    new = Song()
    new.insts = demo_song().insts
    lanes = live.drum_lanes(new)
    assert len(lanes) == 4 and len({k for k, _, _ in lanes}) == 3       # the open hat beside the hat
    e.close()


def test_playing_live_is_recorded_where_it_is_heard():
    e, b, app = setup()
    t, s = app.t, app.t.song
    s.set_chain(3, 0, 5, 2)                                     # BASS plays two semitones up
    t.on_go("KEYS")
    t.recording = True
    screens(b, app)
    app.on_event(key("space"))
    time.sleep(0.25)
    t.frame()
    assert e.clock().playing == 1
    before = [st for st in s.phrases[5]]
    t.track, t.octave = 3, 4
    app.on_event(key("a", char="a"))
    run(t, 0.15)                                                # written once its step is past
    new = [st for st, old in zip(s.phrases[5], before) if st != old]
    assert [st.note for st in new] == [58]                      # so that C-4 is what is heard again
    app.on_event(key("space"))
    e.close()


def test_the_buttons_are_asked_for():
    """However the pad names its buttons, the one chosen as OK confirms, with a
    trigger too, and the screen names them as they are printed."""
    for bottom, right, printed, confirm in (("a", "b", "right", "right"), ("b", "a", "right", "right"),
                                            ("a", "b", "bottom", "bottom"), ("b", "a", "right", "bottom")):
        e, b, app = setup()
        t = app.t
        with tempfile.TemporaryDirectory() as d:
            t._buttons_file = Path(d) / "buttons.json"
            t.ask_buttons = True
            sent = {"bottom": bottom, "right": right}

            def press(where, held=None):
                g = b.gamepad
                if held:
                    g.press(held)
                k, mods = g.press(sent[where])
                app.on_event(Event(type=EventType.KEY, key=k, modifiers=mods,
                                   hints={"gamepad": g.position(sent[where]), "gamepad_button": sent[where]}))
                if held:
                    g.release(held)
            before = t.song.to_json()
            press("right")                                      # only opens the questions
            assert t.sheet == "buttons" and t.song.to_json() == before
            for where in ("bottom", printed, confirm):
                screens(b, app)
                press(where)
            assert t.sheet is None and t.buttons.settled
            other = "bottom" if confirm == "right" else "right"
            t.screen, t.phrase_step, t.phrase_col = "PHRASE", 1, 0
            press(confirm)
            assert t.song.phrases[5][1].note
            press(confirm, "l2")
            assert t.clipboard and t.message == "COPIED"
            press(other, "r1")                                  # clear
            assert not t.song.phrases[5][1].note and t.screen == "PHRASE"
            press(other)                                        # back
            assert t.screen == "CHAIN"
            t.input_source = "pad"
            ok = "A" if printed == confirm else "B"
            assert t.shell.shortcut(shell.Act("", "copy")) == f"L2+{ok}"
            assert type(t.buttons).load(t._buttons_file) == t.buttons
        e.close()


def run(t, seconds):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        time.sleep(0.008)
        t.frame()


def test_a_rhythm_is_tapped():
    """A new song: REC gets the row going round, taps go on their steps, and
    the engine plays none of them twice."""
    e, b, app = setup()
    t = app.t
    song = Song(e)
    song.insts = demo_song().insts
    assert t._switch(lambda: (song, Path(tempfile.gettempdir()) / "unused.json"))
    s = t.song
    s.set_tempo(150)                                            # a step is 100 ms
    t.on_go("DRUMS")
    screens(b, app)
    assert t.pads.which() == "drums" and len(t.pads.lanes) == 4
    app.on_event(key("r"))
    assert t.recording and t.live.loop
    run(t, 0.25)
    assert e.clock().playing == 1 and t.sync.clock.playing == 1
    notes = []
    on = e.note_on
    e.note_on = lambda *a, **k: notes.append((a, k)) or on(*a, **k)
    pos = t.sync.pos[0]
    # a tap a little before a step: it belongs to that step, and is written after it
    while (t.sync.frame_at(e.now_ns()) - pos.frame) / t.step_frames() < 0.6 or pos.phrase_step in (15, 0):
        run(t, 0.004)
    step = pos.phrase_step + 1
    touch(app, spot(app, "hits", 0.25, 0.45))
    assert len(notes) == 1 and t.pads.cell(0, step) is None and 0 in t.pads._struck
    run(t, 0.2)
    assert t.pads.cell(0, step).vel == 0x7F and not t.pads._struck
    phrase = t.pads.shown_phrase(0)
    assert sum(not st.empty() for st in s.phrases[phrase]) == 1
    assert len({ph for ph, _ in s.chains[s.song[0][0]][:4]}) == 1       # the same in every bar
    run(t, 0.5)
    assert any(a[3] == 31 for a, _ in notes)                    # and the beat clicks
    t.on_undo(None)
    assert t.pads.cell(0, step) is None
    # the buttons and the letters are pads too, and mute nothing
    notes.clear()
    t.click = False
    for k in ("confirm", "cancel", "west", "north", "a", "s", "d", "f"):
        app.on_event(key(k))
    assert [a[3] for a, _ in notes] == [0, 1, 2, 6] * 2 and not any(t.muted)
    # held, one is still one hit; elsewhere the D-pad goes on moving
    def held(app, button):
        k, mods = b.gamepad.press(button)
        app.on_event(Event(type=EventType.KEY, key=k, modifiers=mods, hints={"gamepad": k, "gamepad_button": button}))
    notes.clear()
    app.set_gamepad()
    t.pads.lanes = t.pads.lanes + [t.pads.lanes[0]] * 2          # six pads: ← and → have one
    for button in ("dpad_left", "dpad_left_repeat", "dpad_left_repeat", "dpad_down", "dpad_down_repeat"):
        held(app, button)
    assert len(notes) == 1 and t.pads.roll == 0
    held(app, "dpad_up")
    held(app, "dpad_up_repeat")
    assert t.pads.roll == 1
    t.pads.roll, t.pads.lanes = 0, t.pads.lanes[:4]
    touch(app, *[spot(app, "hits", 0.25, 0.45)] * 5)             # nor does a resting finger repeat
    run(t, 0.3)
    assert len(notes) == 2
    row = t.song_row
    t.on_go("SONG")
    held(app, "dpad_down")
    held(app, "dpad_down_repeat")
    assert t.song_row == row + 2
    t.song_row = row
    t.on_go("DRUMS")
    screens(b, app)
    # a pad held rolls in time, half steps as RET
    run(t, 0.15)
    touch(app, spot(app, "rolls", 3.5 / 4, 0.5))
    notes.clear()
    app._on_bottom_event(Event(type=EventType.MOUSE_DOWN, button="left", **dict(zip("xy", spot(app, "hits", 0.25, 0.9)))))
    run(t, 0.5)
    app._on_bottom_event(Event(type=EventType.MOUSE_UP, x=1, y=10, button="left"))
    count = len(notes)
    assert 8 <= count <= 13, count
    booked = [k["at_frame"] for _, k in notes[1:]]
    assert all(abs(y - x - t.step_frames() / 2) <= 1 for x, y in zip(booked, booked[1:]))
    run(t, 0.25)
    assert len(notes) == count
    assert sum(st.fx[0] == ["R", 3] for st in s.phrases[t.pads.shown_phrase(2)]) >= 3
    app.on_event(key("r"))
    assert not t.recording and not t.live.loop
    app.on_event(key("space"))
    e.close()


def test_effects_follow_the_finger():
    e, b, app = setup()
    t = app.t
    sent = []
    real = e.live_fx
    e.live_fx = lambda *a: sent.append(a) or real(*a)
    t.on_go("FX")
    screens(b, app)
    touch(app, spot(app, "effects", 4.5 / 5, 0.5))
    assert t.live.chosen == "ECHO" and not sent
    touch(app, spot(app, "xy", 0.03, 0.96), spot(app, "xy", 0.99, 0.01))
    assert [a[:2] for a in sent] == [("ECHO", True), ("ECHO", True), ("ECHO", False)] and sent[1][2:] == (1.0, 1.0)
    assert sent[0][2] < 0.01 and sent[0][3] < 0.01
    # HOLD: it stays, and another can come on top
    app.on_event(key("north"))
    touch(app, spot(app, "xy", 0.5, 0.5))
    touch(app, spot(app, "effects", 1.5 / 5, 0.5))
    touch(app, spot(app, "xy", 0.2, 0.5))
    assert t.live.on == {"ECHO", "FILTER"}
    top, _ = screens(b, app)
    assert "ECHO" in top[0] + top[1] and "FILTER" in top[0] + top[1]
    touch(app, spot(app, "effects", 4.5 / 5, 0.5))              # one that is on is let go
    assert t.live.on == {"FILTER"}
    app.on_event(key("cancel"))
    assert not t.live.on
    masks = []
    e.fx_mask = lambda tracks: masks.append(list(tracks))
    touch(app, spot(app, "through", 0.2, 0.1), spot(app, "through", 0.8, 0.1))
    assert masks[-1] == [2, 3, 4, 5, 6, 7]
    # taps give the tempo
    now = e.now_ns
    for i in range(5):
        e.now_ns = lambda i=i: 10 ** 12 + i * 400_000_000
        t.on_tap_tempo(None)
    e.now_ns = now
    assert t.song.bpm == 150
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
    s.phrases[0][:2] = [Step(60, None, 1, [["V", 0x80], ["E", 0x90]]), Step(62, None, 1, [["E", 0], None])]     # levels hold too
    for i in range(2):
        now.update(s, [SimpleNamespace(track=4, phrase=0, phrase_step=i, chain=0, chain_step=0)])
    assert now.tracks[4].fx() == [("V", 0x80), ("E", 0)], now.tracks[4].fx()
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
    t.view = "draw"
    seen = set()
    for t.screen, cols in (("SONG", 1), ("CHAIN", 2), ("PHRASE", 7), ("INST", 1), *((x, 1) for x in LIVE)):
        for col in range(cols):
            t.chain_col = min(col, 1)
            t.phrase_col = col
            seen.add(t.pads.which())
            screens(b, app)
            for x, y, w, h in t.pads.zones(t.pads.which()).values():
                assert x >= 0 and y >= shell.TOP_Y and x + w <= BOTTOM_SIZE[0] and y + h <= BOTTOM_SIZE[1] - shell.ACT_H
    assert len(seen) == 12, seen
    t.screen, t.pads.steps = "DRUMS", True
    screens(b, app)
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


def test_a_broken_song_does_not_keep_the_app_from_starting():
    samples = Path(__file__).resolve().parent.parent / "songs"
    name = "17_lantern_river.json"
    whole = (samples / name).read_bytes()
    e = Engine(period=128, periods=2)
    for file, content, again in ((name, b"", True), (name, whole[:5000], False), ("mine.json", b"", False), ("mine.json", b"[]", False),
                                 ("mine.json", b"\xff\x00", False), ("mine.json", b'{"format": "phonolite/1", "song": 5}', False),
                                 ("mine.json", b'{"format": "phonolite/1", "insts": [{"type": 99, "params": ["x"]}]}', False)):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            (d / "songs").mkdir()
            broken, own = d / "songs" / file, d / "song.phonolite.json"
            broken.write_bytes(content)
            demo_song().save(own)
            kept = own.read_bytes()
            library = Library(d / "songs", bundled=samples, extra=own, last=d / "last_song")
            library.opened(broken)
            song, path, wrong = first_song(library.last_opened(), e, library)
            assert wrong and len(song.insts) == 32, content
            if again:
                assert path == broken and song.bpm == Song.load(samples / name).bpm and path.read_bytes() == whole
                continue
            # it is saved somewhere else, and the next start finds that
            assert path.parent == library.folder and not path.exists()
            library.opened(path)
            song.save(path)
            assert broken.read_bytes() == content and own.read_bytes() == kept
            assert first_song(library.last_opened(), e, library)[1:] == (path, "")
    # a good one, one that is not there yet, and none
    assert first_song(samples / name, e, library)[1:] == (samples / name, "")
    assert first_song(Path("nowhere.json"), e, library)[1:] == (Path("nowhere.json"), "")
    assert first_song(None, e, library)[1:] == (None, "")
    e.close()


def test_names_are_typed():
    """By finger, by the pad and on a keyboard: a track, an instrument, a song."""
    e, b, app = setup()
    t = app.t

    def press(label):
        places = [(x + w / 2, BOTTOM_SIZE[1] - 1.2, a) for x, w, a in t.shell.bar(BOTTOM_SIZE[0])] + \
            [(x + w / 2, y + h / 2, a) for x, y, w, h, a in t.shell.sheet(*BOTTOM_SIZE)]
        touch(app, next((x, y) for x, y, a in places if a.label == label))

    def menu(label):
        t.sheet = None
        t.on_menu(None)
        press(label)
        assert t.sheet == "name"

    # a finger
    before = t.song.to_json()
    menu("NAME TRACK 4")
    press("CLEAR")
    for c in ("S", "U", "B", "SPACE", "2"):
        press(c)
    press("←")
    press("DEL")
    _, bottom = screens(b, app)
    print("\n".join(bottom))
    assert any("NAME OF TRACK 4" in r for r in bottom) and any("Q" in r and "P" in r for r in bottom), bottom
    for x, y, w, h, _ in t.shell.sheet(*BOTTOM_SIZE):
        assert x >= 0 and x + w <= BOTTOM_SIZE[0] and y + h <= BOTTOM_SIZE[1] - shell.ACT_H
    press("OK")
    assert t.sheet is None and t.song.track_names[3] == "SUB2"
    assert Song.from_json(t.song.to_json()).track_names[3] == "SUB2"
    t.on_undo(None)
    assert t.song.to_json() == before and t.message == "UNDO TRACK 4"
    menu("NAME TRACK 4")                                        # nothing: the number again
    press("CLEAR")
    press("OK")
    assert t.song.track_names[3] == "T4"
    # the pad: DELETE, letters by the D-pad, SPACE, the caret, and B that goes back
    t.on_go("INST")
    inst, screen = t.inst, t.screen
    sound = t.song.insts[inst]
    press("NAME")
    for _ in sound.name:
        pad(app, "x")
    t.shell.cursor = 0
    for k in ("a", "dpad_down", "dpad_right", "a", "y", "a", "l1", "l1", "x", "start"):       # 1 W _ W
        app.on_event(key(k)) if k == "l1" else pad(app, k)      # l1 comes when it is let go
    assert t.sheet is None and t.song.insts[inst].name == "1 W", t.song.insts[inst].name
    assert (t.song.insts[inst].type, t.song.insts[inst].params) == (sound.type, sound.params)
    press("NAME")
    pad(app, "a")
    pad(app, "b")
    assert t.sheet is None and t.screen == screen and t.song.insts[inst].name == "1 W"
    # down to SPACE and up again is the same key; an end of a row is an end
    press("NAME")
    at = lambda: t.shell.sheet(*BOTTOM_SIZE)[t.shell.cursor][4].label
    for k, label in (("dpad_left", "Q"), ("dpad_right", "W"), ("dpad_down", "S"), ("dpad_down", "Z"), ("dpad_down", "SPACE"),
                     ("dpad_down", "SPACE"), ("dpad_up", "Z"), ("dpad_up", "S"), ("dpad_up", "W"), ("dpad_up", "2")):
        pad(app, k)
        assert at() == label, (k, at(), label)
    # Shift: once for a letter, twice to stay, again to end it
    press("CLEAR")
    press("CAPS")
    for k in ("a", "⇧", "3", "B", "c"):
        press(k)
    press("⇧")
    press("⇧")
    for k in ("D", "E", "CAPS", "f"):
        press(k)
    assert t.naming.text == "a3BcDEf", t.naming.text
    press("CANCEL")
    # a keyboard: its letters are letters, not shortcuts
    press("NAME")
    for _ in range(3):
        app.on_event(key("backspace"))
    for c in "xzrv1,ww[wwwww":
        app.on_event(key(c, char=c))
    app.on_event(key("space", char=" "))
    app.on_event(key("s", "cmd", char="s"))
    assert t.naming.text == "XZRV1WWW", t.naming.text
    assert (e.clock().playing, t.recording, t.path) == (0, False, None)
    app.on_event(key("left"))
    app.on_event(key("backspace"))
    app.on_event(key("enter"))
    assert t.song.insts[inst].name == "XZRV1WW" and t.sheet is None
    # the song's file
    samples = Path(__file__).resolve().parent.parent / "songs"
    with tempfile.TemporaryDirectory() as d:
        d = Path(d)
        own = d / "song.phonolite.json"
        t.library = Library(d / "songs", bundled=samples, extra=own, last=d / "last_song")

        def rename(text, where="NAME SONG"):
            menu(where) if where == "NAME SONG" else press(where)
            press("CLEAR")
            for c in text:
                app.on_event(key("space" if c == " " else c.lower(), char=c))
            app.on_event(key("enter"))

        rename("First one")                                     # never saved: now it is
        assert t.path == d / "songs" / "First one.json" and Song.load(t.path).song == t.song.song and not t.edited()
        t.path = own
        t.on_save(None)
        t.song.set_tempo(99)
        rename("")
        assert t.sheet == "name" and t.message == "TYPE A NAME"
        for taken in ("first ONE", "01_night_drive"):
            rename(taken)
            assert t.sheet == "name" and "TAKEN" in t.message and t.path == own and own.exists()
        rename("Mine")
        assert t.path == d / "songs" / "Mine.json" and not own.exists() and t.edited() and Song.load(t.path).bpm == 124
        assert t.library.last_opened() == t.path
        rename("mine")                                          # only other capitals
        assert [p.name for p in (d / "songs").iterdir() if p.name.lower() == "mine.json"] == ["mine.json"]
        # on SONGS, the one the cursor is on
        t.on_songs(None)
        t.file_row = [p.name for p in t.files].index("First one.json")
        rename("second", "RENAME")
        assert t.screen == "SONGS" and t.files[t.file_row].name == "second.json" and t.path.name == "mine.json"
        t.file_row = [p.name for p in t.files].index("02_pixel_quest.json")
        press("RENAME")
        assert t.sheet is None and "SAMPLE" in t.message
        assert (samples / "02_pixel_quest.json").exists()
    e.close()


def test_the_sample_songs_can_be_made_on_the_screens():
    """Every sound in songs/ has values that INST's steps lead to, from an
    instrument of a new song. Notes, chains and effects are within their ranges."""
    ranges = {}                         # a parameter's (lo, hi, step), in any type: the type can be changed on the way
    for kind in range(len(INST_TYPES)):
        for i, _, lo, hi, step in inst_fields(kind):
            ranges.setdefault(i, set()).add((lo, hi, step))
    known = {}

    def reached(i, start):
        if (i, start) not in known:
            seen, todo = {start}, [start]
            while todo:
                v = todo.pop()
                for lo, hi, step in ranges[i]:
                    for d in (1, -1, 10, -10):      # as Tracker._edit_inst
                        new = round(max(lo, min(hi, v + d * step)), 4)
                        if new not in seen:
                            seen.add(new)
                            todo.append(new)
            known[i, start] = seen
        return known[i, start]

    starts = new_song().insts[:-1]
    wrong = []
    for path in sorted((Path(__file__).resolve().parent.parent / "songs").glob("*.json")):
        song = Song.load(path)
        assert song.bpm == int(song.bpm) and 20 <= song.bpm <= 400, path.name
        assert all(-48 <= up <= 48 and (ph is not None or not up) for c in song.chains for ph, up in c), path.name
        for st in (st for p in song.phrases for st in p):
            assert 0 <= st.note <= 128 and (st.vel is None or 0 <= st.vel <= 0x7F), (path.name, st)
            assert st.inst is None or 0 <= st.inst < len(starts), (path.name, st)
            assert all(f is None or (f[0] in FX and 0 <= f[1] <= 0xFF) for f in st.fx), (path.name, st)
        for inst in song.insts[:-1]:
            for i, name, lo, hi, _ in inst_fields(inst.type):
                assert lo <= inst.params[i] <= hi, (path.name, inst.name, name, inst.params[i])
            off = min(([(INST_PARAMS[i], v) for i, v in enumerate(inst.params) if v not in reached(i, s.params[i])]
                       for s in starts), key=len)
            if off:
                wrong.append((path.name, inst.name, off))
    assert not wrong, "\n".join(map(str, wrong))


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
