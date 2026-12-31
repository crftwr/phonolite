"""Films Phonolite being used, without a screen or a sound card.

The real app runs on a clock of its own: one loop moves it on from one audio
callback, video frame or act of the player to the next, whatever takes how long
to draw. So no frame is dropped, the sound is the engine's own output, and the
two keep together to the sample. Latencies are as on a device with 128 × 2
frames of buffer and one frame of display latency.

The player is a generator (make_demo.py) that touches the bottom screen and
presses buttons through the app's own event handler, and yields the seconds
until it goes on. macOS only: the pictures are drawn by PuiKit's macOS backend,
as vectors, into the video's frame.
"""

from __future__ import annotations

import subprocess
import sys
import time as real_time
import wave
from array import array
from pathlib import Path
from types import SimpleNamespace

import Quartz
from AppKit import (NSApplication, NSAttributedString, NSBezierPath, NSColor, NSFont, NSFontAttributeName,
                    NSForegroundColorAttributeName, NSGradient, NSGraphicsContext, NSMakePoint, NSMakeRect)
from puikit import Font, gpu
from puikit.backends import macos_backend
from puikit.event import Event, EventType

import phonolite.app as app_module
from phonolite.app import BOTTOM_SIZE, TOP_SIZE, App
from phonolite.engine import Engine

RATE, PERIOD, PERIODS, FPS = 48000, 128, 2, 60
SIZE = (1920, 1080)
GAIN_DB = 3.5
AMBER, CYAN, TEXT, DIM = (255, 184, 92), (98, 200, 255), (236, 240, 247), (150, 158, 173)

#: Where the two screens are in the picture: (x, y, width) of each, and the caption's x, y.
LAYOUTS = {
    "stack": ((575, 34, 770), (701, 580, 518), (60, 640)),
    "work": ((40, 60, 790), (880, 60, 1000), (50, 620)),
    "play": ((40, 50, 1160), (1250, 150, 630), (50, 850)),
}


class Clock:
    """The time in the film, in seconds. Stands in for the time module too."""

    def __init__(self):
        self.now = 0.0

    def monotonic(self) -> float:
        return self.now + 1000.0

    def __getattr__(self, name):
        return getattr(real_time, name)


class StudioEngine(Engine):
    """Renders offline, a callback at a time, by the film's clock."""

    def __init__(self, clock: Clock):
        super().__init__(period=PERIOD, periods=PERIODS, sample_rate=RATE)
        self.film, self.sound, self.load = clock, array("f"), 0.0

    def now_ns(self) -> int:
        return int(self.film.now * 1e9)

    def callback(self) -> None:
        t0 = real_time.perf_counter()
        buf = self.render(PERIOD)
        self.load += ((real_time.perf_counter() - t0) / (PERIOD / RATE) - self.load) * 0.02
        self.sound.frombytes(memoryview(buf).cast("B"))

    def clock(self):
        c = super().clock()
        c.periods, c.cpu = PERIODS, self.load
        return c


class StudioBackend(macos_backend.MacOSBackend):
    """The macOS backend with its windows never shown: it keeps what a frame
    draws, for Film to put in the picture."""

    scene = None            # the visualizer's picture: a gpu.Offscreen

    def create_window(self, *args, **kw):
        return super().create_window(*args, **{**kw, "start_hidden": True})

    def input_pending(self) -> bool:
        return False

    def present(self) -> None:
        self._front, self._back = self._back, []
        self._swap_widgets()

    def set_background(self, background) -> None:
        self._background = background
        self.scene = gpu.Offscreen(background.graph, params=background.params) if background else None
        self._metal_layer = self.scene      # set: the view leaves its ground clear

    def set_scene_params(self, layer, transition=None, **values) -> None:
        if self.scene:
            self.scene.set_params(transition, **values)

    def paint(self, window) -> None:
        """Draw a screen's last frame into the current context."""
        with self._window_scope(window):
            self._render_into_view()


class StudioApp(App):
    """Draws once a video frame, however many events came."""

    pending = (True, True)

    def render(self, top, bottom):
        self.pending = self.pending[0] or top, self.pending[1] or bottom

    def video_frame(self) -> None:
        self.render(*self.t.frame())
        self.visualize()
        top, bottom = self.pending
        self.pending = False, False
        App.render(self, top or self.visualizer is not None, bottom)


def ease(k: float) -> float:
    k = max(0.0, min(1.0, k))
    return k * k * (3 - 2 * k)


def color(c, alpha=1.0):
    return NSColor.colorWithSRGBRed_green_blue_alpha_(c[0] / 255, c[1] / 255, c[2] / 255, alpha)


class Player:
    """The hands: a finger on the bottom screen, and the gamepad's buttons.
    What takes time is a generator, for `yield from`."""

    def __init__(self, clock: Clock, app: StudioApp):
        self.clock, self.app, self.t = clock, app, app.t
        self.x, self.y, self.touching = 48.0, 30.0, False
        self.lifted, self.landed = -9.0, -9.0
        self.moved = 0.0                    # when the finger last did something
        self.chips: list[tuple[float, str]] = []
        self.layout, self.was, self.since = "stack", "stack", -9.0
        self.caption, self.caption_at = ("", "", ""), 0.0
        self.old_caption = ("", "", "")
        self.said: list[tuple[float, str]] = []
        self.card, self.card_at, self.card_end = None, 0.0, -9.0

    # --- the picture ------------------------------------------------------------

    def look(self, layout: str) -> None:
        self.was, self.layout, self.since = self.layout, layout, self.clock.now

    def say(self, head: str, title: str, text: str) -> None:
        self.old_caption, self.caption, self.caption_at = self.caption, (head, title, text), self.clock.now
        self.said.append((self.clock.now, title))

    # --- time -------------------------------------------------------------------

    def until(self, when: float):
        if when > self.clock.now:
            yield when - self.clock.now

    def heard_at(self, step: int, after: float = 0.0, bar: int | None = None) -> float:
        """When a step of the bar (of any, or that one of the chain) is next
        heard, at least `after` seconds from now."""
        sync = self.t.sync
        pos = next(p for p in sync.pos if p.phrase >= 0)
        each = self.t.step_frames()
        cycle = 16 if bar is None else 64
        here = pos.phrase_step + (0 if bar is None else 16 * (pos.chain_step % 4))
        ahead = (step + (0 if bar is None else 16 * bar) - here) % cycle
        when = sync.heard_ns(pos.frame + ahead * each) / 1e9
        while when < self.clock.now + after:
            when += cycle * each / RATE
        return when

    # --- the finger -------------------------------------------------------------

    def _event(self, kind) -> None:
        self.moved = self.clock.now
        self.app.on_event(Event(type=kind, x=self.x, y=self.y, button="left"))

    def go(self, x: float, y: float, seconds: float):
        """The finger moves, on the glass or above it."""
        x0, y0, t0 = self.x, self.y, self.clock.now
        if seconds <= 0:
            self.x, self.y = x, y
        while self.clock.now < t0 + seconds - 1e-9:
            yield min(1 / 120, t0 + seconds - self.clock.now)
            k = ease((self.clock.now - t0) / seconds)
            self.x, self.y = x0 + (x - x0) * k, y0 + (y - y0) * k
            self.moved = self.clock.now
            if self.touching:
                self._event(EventType.MOUSE_DRAG)

    def down(self):
        self.touching, self.landed = True, self.clock.now
        self._event(EventType.MOUSE_DOWN)

    def up(self):
        self.touching, self.lifted = False, self.clock.now
        self._event(EventType.MOUSE_UP)

    def tap(self, spot, move=0.28, hold=0.07, rest=0.12):
        yield from self.go(*spot, move)
        self.down()
        yield hold
        self.up()
        yield rest

    def tap_at(self, spot, when: float, hold=0.07, move=0.2):
        """A tap that lands at a time."""
        yield from self.until(when - move)
        yield from self.go(*spot, max(0.0, when - self.clock.now))
        self.down()
        yield hold
        self.up()

    def stroke(self, spots, seconds: float, move=0.28, rest=0.12):
        """Down on the first spot, through the others, and up."""
        yield from self.go(*spots[0], move)
        self.down()
        yield 0.05
        for spot in spots[1:]:
            yield from self.go(*spot, seconds / max(1, len(spots) - 1))
        yield 0.05
        self.up()
        yield rest

    # --- the buttons --------------------------------------------------------------

    NAMES = {"confirm": "A", "cancel": "B", "west": "X", "north": "Y", "dpad_up": "↑", "dpad_down": "↓",
             "dpad_left": "←", "dpad_right": "→", "start": "START", "select": "SELECT"}

    def press(self, key: str, *held: str, rest=0.08):
        self.chips = [*self.chips[-5:], (self.clock.now, " + ".join([*(h.upper() for h in held), self.NAMES[key]]))]
        self.app.on_event(Event(type=EventType.KEY, key=key, modifiers=frozenset(held)))
        yield rest

    # --- where things are ---------------------------------------------------------

    def nav(self, what: str):
        x, w, _ = next(z for z in self.t.shell.nav(self.t.pads.size[0]) if z[2] == what)
        return x + w / 2, 1.0

    def bar(self, label: str):
        """A button of the bottom bar, by how its label starts."""
        w, h = self.t.pads.size
        x, wide, _ = next(z for z in self.t.shell.bar(w) if z[2].label.startswith(label))
        return x + wide / 2, h - 1.1

    def sheet(self, label: str):
        x, y, w, h, _ = next(z for z in self.t.shell.sheet(*self.t.pads.size) if z[4].label.startswith(label))
        return x + w / 2, y + h / 2

    def zone(self, name: str, u: float, v: float):
        """A place (0..1 each way) in a zone of the pad that is up."""
        x, y, w, h = self.t.pads.zones(self.t.pads.which())[name]
        return x + w * u, y + h * v


class Film:
    """Runs the player against the app, and writes down what is seen and heard."""

    def __init__(self, make_tracker, *, title=""):
        self.clock = Clock()
        app_module.time = macos_backend.time = self.clock
        sys.modules["puikit.panel"].time = self.clock
        self.engine = StudioEngine(self.clock)
        NSApplication.sharedApplication()
        self.backend = StudioBackend(width=TOP_SIZE[0], height=TOP_SIZE[1], title="Phonolite", start_hidden=True,
                                     activation_policy="accessory", base_font=Font(size=15.0, monospace=True))
        self.backend.open()
        self.app = StudioApp(self.backend, make_tracker(self.engine), fps=FPS)
        self.app.t.input_source = "pad"
        self.player = Player(self.clock, self.app)
        self.sizes = [tuple(v.bounds().size) for v in (self.backend._view, self.app.bottom_window.view)]
        space = Quartz.CGColorSpaceCreateWithName(Quartz.kCGColorSpaceSRGB)
        self.space = space
        self.data = bytearray(SIZE[0] * SIZE[1] * 4)
        self.cg = Quartz.CGBitmapContextCreate(self.data, *SIZE, 8, SIZE[0] * 4, space,
                                               Quartz.kCGImageAlphaPremultipliedFirst | Quartz.kCGBitmapByteOrder32Little)
        Quartz.CGContextTranslateCTM(self.cg, 0, SIZE[1])
        Quartz.CGContextScaleCTM(self.cg, 1, -1)
        self.ns = NSGraphicsContext.graphicsContextWithCGContext_flipped_(self.cg, True)

    # --- running ------------------------------------------------------------------

    def run(self, script, *, start=0.0, end=0.0, frame=None, stills=(), still_dir: Path | None = None) -> None:
        """script(player): the generator. The frames from start to end are
        drawn and given to frame(); stills: times to keep as .png."""
        stills = sorted(stills)
        only = bool(stills) or end > start             # nothing is needed after the last picture
        last = max([end, *stills])
        clock, hands = self.clock, script(self.player)
        blocks = frames = 0
        act = 0.0
        while True:
            audio, video = blocks * PERIOD / RATE, frames / FPS
            clock.now = max(clock.now, min(audio, video, act))
            if act <= min(audio, video):
                try:
                    act = clock.now + max(0.0, next(hands))
                except StopIteration:
                    break
            elif audio <= video:
                self.engine.callback()
                blocks += 1
            else:
                if only and video >= last and not stills:
                    break
                self.app.video_frame()
                frames += 1
                drawn = start - 1e-6 <= video < end - 1e-6
                still = bool(stills) and video >= stills[0]
                if drawn or still:
                    self.compose()
                    if drawn:
                        frame(self.data)
                    if still:
                        self.still(still_dir / f"{stills.pop(0):07.2f}.png")
        self.length = clock.now

    def draw_part(self, script, out: Path, start: float, end: float) -> None:
        """The pictures from start to end, as a film without sound."""
        encoder = subprocess.Popen(
            ["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "bgra", "-s", f"{SIZE[0]}x{SIZE[1]}",
             "-r", str(FPS), "-i", "-", "-vf", "scale=out_color_matrix=bt709:out_range=tv", "-c:v", "libx264",
             "-preset", "fast", "-crf", "17", "-pix_fmt", "yuv420p", "-colorspace", "bt709",
             "-color_primaries", "bt709", "-color_trc", "bt709", str(out)], stdin=subprocess.PIPE)
        self.run(script, start=start, end=end, frame=encoder.stdin.write)
        encoder.stdin.close()
        if encoder.wait():
            raise SystemExit("ffmpeg failed")

    def write_sound(self, path: Path) -> None:
        pcm = array("h", (int(max(-1.0, min(1.0, v)) * 32767) for v in self.engine.sound))
        with wave.open(str(path), "wb") as f:
            f.setnchannels(2)
            f.setsampwidth(2)
            f.setframerate(RATE)
            f.writeframes(pcm.tobytes())

    def join(self, parts: list[Path], out: Path) -> None:
        """The parts one after the other, with the sound. A frame is seen a
        display latency after it is drawn, a sample heard two buffers after its
        callback: the difference goes from the sound."""
        sound, names = out.with_suffix(".sound.wav"), out.with_suffix(".parts.txt")
        self.write_sound(sound)
        names.write_text("".join(f"file '{f.resolve()}'\n" for f in parts))
        ahead = self.app.t.sync.display_latency_ms / 1000 - PERIOD * PERIODS / RATE
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(names),
                        "-ss", f"{ahead:.5f}", "-i", str(sound), "-map", "0:v", "-map", "1:a",
                        "-af", f"volume={GAIN_DB}dB,alimiter=limit=0.89:level=false,afade=t=out:st={self.length - 1.5:.3f}:d=1.5",
                        "-c:v", "copy", "-c:a", "aac", "-b:a", "256k", "-movflags", "+faststart", str(out)], check=True)
        for f in (*parts, sound, names):
            f.unlink()

    # --- drawing the picture ------------------------------------------------------

    def still(self, path: Path) -> None:
        image = Quartz.CGBitmapContextCreateImage(self.cg)
        url = Quartz.CFURLCreateWithFileSystemPath(None, str(path), Quartz.kCFURLPOSIXPathStyle, False)
        dest = Quartz.CGImageDestinationCreateWithURL(url, "public.png", 1, None)
        Quartz.CGImageDestinationAddImage(dest, image, None)
        Quartz.CGImageDestinationFinalize(dest)

    def text(self, x, y, s, size, c=TEXT, bold=False, alpha=1.0, middle=False) -> float:
        name = "HiraginoSans-W6" if bold else "HiraginoSans-W3"
        font = NSFont.fontWithName_size_(name, size) or NSFont.systemFontOfSize_(size)
        a = NSAttributedString.alloc().initWithString_attributes_(
            s, {NSFontAttributeName: font, NSForegroundColorAttributeName: color(c, alpha)})
        w = a.size().width
        a.drawAtPoint_(NSMakePoint(x - w / 2 if middle else x, y))
        return w

    def box(self, x, y, w, h, r, c, alpha=1.0, edge=None):
        path = NSBezierPath.bezierPathWithRoundedRect_xRadius_yRadius_(NSMakeRect(x, y, w, h), r, r)
        color(c, alpha).setFill()
        path.fill()
        if edge:
            color(edge, alpha).setStroke()
            path.setLineWidth_(1.5)
            path.stroke()

    def dot(self, x, y, r, c, alpha, ring=0.0):
        path = NSBezierPath.bezierPathWithOvalInRect_(NSMakeRect(x - r, y - r, 2 * r, 2 * r))
        if ring:
            color(c, alpha).setStroke()
            path.setLineWidth_(ring)
            path.stroke()
        else:
            color(c, alpha).setFill()
            path.fill()

    def places(self):
        """The screens and the caption now: on their way when the layout changes."""
        p = self.player
        k = ease((self.clock.now - p.since) / 0.9)
        return [tuple(a + (b - a) * k for a, b in zip(old, new)) for old, new in zip(LAYOUTS[p.was], LAYOUTS[p.layout])]

    def screen(self, place, size, window) -> None:
        x, y, w = place
        k = w / size[0]
        h = size[1] * k
        self.box(x - 14, y - 14, w + 28, h + 28, 22, (30, 33, 41), edge=(62, 68, 82))
        cg = self.cg
        Quartz.CGContextSaveGState(cg)
        Quartz.CGContextClipToRect(cg, Quartz.CGRectMake(x, y, w, h))
        scene = self.backend.scene if window is None else None
        if scene:
            pw, ph = round(w), round(h)
            pixels = scene.render(pw, ph, time=self.clock.now, scale=k * 2, clear=(8 / 255, 10 / 255, 14 / 255, 1.0))
            image = Quartz.CGImageCreate(pw, ph, 8, 32, pw * 4, self.space, Quartz.kCGImageAlphaNoneSkipLast,
                                         Quartz.CGDataProviderCreateWithCFData(pixels), None, False,
                                         Quartz.kCGRenderingIntentDefault)
            Quartz.CGContextSaveGState(cg)          # images are drawn bottom up
            Quartz.CGContextTranslateCTM(cg, x, y + h)
            Quartz.CGContextScaleCTM(cg, 1, -1)
            Quartz.CGContextDrawImage(cg, Quartz.CGRectMake(0, 0, w, h), image)
            Quartz.CGContextRestoreGState(cg)
            Quartz.CGContextBeginTransparencyLayerWithRect(cg, Quartz.CGRectMake(x, y, w, h), None)
        Quartz.CGContextTranslateCTM(cg, x, y)
        Quartz.CGContextScaleCTM(cg, k, k)
        self.backend.paint(window)
        if scene:
            Quartz.CGContextEndTransparencyLayer(cg)
        Quartz.CGContextRestoreGState(cg)

    def compose(self) -> None:
        now, p = self.clock.now, self.player
        NSGraphicsContext.saveGraphicsState()
        NSGraphicsContext.setCurrentContext_(self.ns)
        try:
            NSGradient.alloc().initWithStartingColor_endingColor_(color((17, 20, 28)), color((5, 6, 10))).drawInRect_angle_(
                NSMakeRect(0, 0, *SIZE), 60)
            top, bottom, words = self.places()
            self.screen(top, self.sizes[0], None)
            self.screen(bottom, self.sizes[1], self.app.bottom_window)
            self._finger(bottom)
            self._caption(words)
            self._chips(bottom)
            self._card()
        finally:
            NSGraphicsContext.restoreGraphicsState()

    def _finger(self, place) -> None:
        p, now = self.player, self.clock.now
        x, y, w = place
        unit = w / BOTTOM_SIZE[0]
        high = self.sizes[1][1] / BOTTOM_SIZE[1] * w / self.sizes[1][0]
        fx, fy, r = x + p.x * unit, y + p.y * high, unit * 1.5
        shown = 1.0 if p.touching else ease(1 - (now - p.moved - 0.7) / 0.4)
        if now - p.landed < 0.45:
            k = (now - p.landed) / 0.45
            self.dot(fx, fy, r * (1 + 1.6 * k), AMBER, 0.8 * (1 - k), ring=3)
        if shown <= 0:
            return
        self.dot(fx, fy + 3, r * 1.08, (0, 0, 0), 0.25 * shown)
        self.dot(fx, fy, r * (0.86 if p.touching else 1.0), AMBER if p.touching else (255, 255, 255),
                 (0.6 if p.touching else 0.35) * shown)
        self.dot(fx, fy, r * (0.86 if p.touching else 1.0), (255, 255, 255), 0.95 * shown, ring=2.5)

    def _caption(self, place) -> None:
        p, now = self.player, self.clock.now
        x, y = place
        for (head, title, text), alpha, slide in (
                (p.old_caption, 1 - ease((now - p.caption_at) / 0.2), 0.0),
                (p.caption, ease((now - p.caption_at - 0.15) / 0.35), 1 - ease((now - p.caption_at - 0.15) / 0.35))):
            if alpha <= 0 or not title:
                continue
            x0 = x + 24 * slide
            self.text(x0, y, head, 21, AMBER, True, alpha)
            self.text(x0, y + 32, title, 44, TEXT, True, alpha)
            for i, line in enumerate(text.split("\n")):
                self.text(x0, y + 100 + i * 37, line, 24, (188, 196, 210), False, alpha)

    def _chips(self, place) -> None:
        """The buttons just pressed, under the bottom screen."""
        p, now = self.player, self.clock.now
        x, y, w = place
        y += w * self.sizes[1][1] / self.sizes[1][0] + 34
        for t, name in reversed(p.chips):
            alpha = 1 - ease((now - t - 0.7) / 0.3)
            if alpha <= 0:
                continue
            wide = 30 + 13.5 * len(name)
            self.box(x, y, wide, 44, 12, (52, 59, 74), alpha, edge=AMBER if now - t < 0.12 else (96, 106, 126))
            self.text(x + wide / 2, y + 9, name, 21, TEXT, True, alpha, middle=True)
            x += wide + 10
            if x > 1800:
                break

    def _card(self) -> None:
        """A title over everything."""
        p, now = self.player, self.clock.now
        if not p.card:
            return
        alpha = min(ease((now - p.card_at) / 0.5) if p.card_at else 1.0, 1 - ease((now - p.card_end) / 0.6))
        if alpha <= 0:
            return
        color((6, 7, 11), 0.86 * alpha).setFill()
        NSBezierPath.fillRect_(NSMakeRect(0, 0, *SIZE))
        title, *lines = p.card
        self.text(SIZE[0] / 2, 395, title, 104, AMBER, True, alpha, middle=True)
        for i, line in enumerate(lines):
            self.text(SIZE[0] / 2, 560 + i * 54, line, 32, TEXT, False, alpha, middle=True)
