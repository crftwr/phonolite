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

import math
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
from PIL import Image, ImageChops, ImageDraw, ImageFilter
from puikit import Font, gpu
from puikit.backends import macos_backend
from puikit.event import Event, EventType

import phonolite.app as app_module
from phonolite.app import BOTTOM_SIZE, TOP_SIZE, App
from phonolite.engine import Engine

RATE, PERIOD, PERIODS, FPS = 48000, 128, 2, 60
SIZE = (1920, 1080)
GAIN_DB = 3.5
DIP, LIFT = 0.8, 1.1             # seconds from shot to shot, and from the photo to the layout
AMBER, CYAN, TEXT, DIM = (255, 184, 92), (98, 200, 255), (236, 240, 247), (150, 158, 173)

#: Where the two screens are in the picture: (x, y, width) of each, and the caption's x, y.
LAYOUTS = {
    "stack": ((530, 40, 860), (660, 578, 600), (60, 640)),
    "work": ((40, 110, 800), (890, 110, 990), (50, 625)),
    "play": ((40, 70, 1200), (1290, 180, 590), (50, 800)),
}
#: The screens' shapes on the Duo, and the rows they show with the font fitted to them.
SHAPES = {"top": (16 / 9, TOP_SIZE[1]), "bottom": (4 / 3, BOTTOM_SIZE[1])}

#: Photos of the device: the corners of its two screens in them (top left, top right, bottom right, bottom
#: left), and where they are put in the picture: scale, x, y.
PHOTOS = {
    "angle": {"top": ((1011, 105), (2048, 302), (1863, 929), (879, 670)),
              "bottom": ((910, 887), (1659, 1112), (1458, 1710), (580, 1381)), "at": (0.562, 618, -3)},
    "front": {"top": ((744, 171), (1844, 176), (1827, 797), (755, 791)),
              "bottom": ((882, 1020), (1700, 1025), (1767, 1667), (806, 1665)), "at": (0.56, 239, -1)},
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

    def wide(self, screen: str) -> float:
        """How many units wide a screen of its shape is."""
        shape, rows = SHAPES[screen]
        return rows * self._base_h * shape / self._base_w

    def open(self) -> None:
        self._init_fonts()
        self._initial_size = self.wide("top"), TOP_SIZE[1]
        super().open()

    def create_window(self, width, height, *args, **kw):
        return super().create_window(self.wide("bottom"), height, *args, **{**kw, "start_hidden": True})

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


def grown(corners, px):
    """A four-cornered shape with its corners further out."""
    cx, cy = (sum(c[i] for c in corners) / 4 for i in (0, 1))
    return [(x + (x - cx) / math.hypot(x - cx, y - cy) * px, y + (y - cy) / math.hypot(x - cx, y - cy) * px) for x, y in corners]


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
        self.shot, self.shot_was, self.shot_at = None, None, -9.0       # a photo of the device, instead of the layout
        self.title: tuple = ()              # beside the device on "angle"
        self.labels: tuple = ()             # on "front": (side, y, the place in the photo, name, text)

    # --- the picture ------------------------------------------------------------

    def look(self, layout: str) -> None:
        self.was, self.layout, self.since = self.layout, layout, self.clock.now

    def show(self, shot: str | None) -> None:
        self.shot_was, self.shot, self.shot_at = self.shot, shot, self.clock.now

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

    def __init__(self, make_tracker):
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
        self.photos = {name: self._photo(name) for name in PHOTOS}
        self.ci = Quartz.CIContext.contextWithOptions_({Quartz.kCIContextWorkingColorSpace: None})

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

    def text(self, x, y, s, size, c=TEXT, bold=False, alpha=1.0, middle=False, right=False) -> float:
        name = "HiraginoSans-W6" if bold else "HiraginoSans-W3"
        font = NSFont.fontWithName_size_(name, size) or NSFont.systemFontOfSize_(size)
        a = NSAttributedString.alloc().initWithString_attributes_(
            s, {NSFontAttributeName: font, NSForegroundColorAttributeName: color(c, alpha)})
        w = a.size().width
        a.drawAtPoint_(NSMakePoint(x - w / 2 if middle else x - w if right else x, y))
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

    def frame(self, place, size, alpha=1.0) -> None:
        """The edge around a screen."""
        x, y, w = place
        self.box(x - 14, y - 14, w + 28, w * size[1] / size[0] + 28, 22, (30, 33, 41), alpha, edge=(62, 68, 82))

    def screen(self, cg, place, size, window) -> None:
        """What a screen shows, drawn into a context at its size there."""
        x, y, w = place
        k = w / size[0]
        h = size[1] * k
        Quartz.CGContextSaveGState(cg)
        Quartz.CGContextClipToRect(cg, Quartz.CGRectMake(x, y, w, h))
        scene = self.backend.scene if window is None else None
        if scene:
            pw, ph = round(w), round(h)
            pixels = scene.render(pw, ph, time=self.clock.now, scale=k * 2, clear=(8 / 255, 10 / 255, 14 / 255, 1.0))
            self.image(cg, self._from_pixels(pixels, pw, ph, Quartz.kCGImageAlphaNoneSkipLast), x, y, w, h)
            Quartz.CGContextBeginTransparencyLayerWithRect(cg, Quartz.CGRectMake(x, y, w, h), None)
        Quartz.CGContextTranslateCTM(cg, x, y)
        Quartz.CGContextScaleCTM(cg, k, k)
        self.backend.paint(window)
        if scene:
            Quartz.CGContextEndTransparencyLayer(cg)
        Quartz.CGContextRestoreGState(cg)

    def _from_pixels(self, pixels, w, h, alpha):
        return Quartz.CGImageCreate(w, h, 8, 32, w * 4, self.space, alpha, Quartz.CGDataProviderCreateWithCFData(pixels),
                                    None, True, Quartz.kCGRenderingIntentDefault)

    @staticmethod
    def image(cg, image, x, y, w, h, alpha=1.0) -> None:
        Quartz.CGContextSaveGState(cg)              # images are drawn bottom up
        Quartz.CGContextSetAlpha(cg, alpha)
        Quartz.CGContextSetInterpolationQuality(cg, Quartz.kCGInterpolationHigh)
        Quartz.CGContextTranslateCTM(cg, x, y + h)
        Quartz.CGContextScaleCTM(cg, 1, -1)
        Quartz.CGContextDrawImage(cg, Quartz.CGRectMake(0, 0, w, h), image)
        Quartz.CGContextRestoreGState(cg)

    # the device ---------------------------------------------------------------------

    def _photo(self, name):
        """A photo, its edges fading out and the glow of its screens taken off
        the black glass around them."""
        photo = PHOTOS[name]
        im = Image.open(Path(__file__).with_name("photo") / f"{name}.jpg").convert("RGB")
        ring = Image.new("L", im.size, 0)
        draw = ImageDraw.Draw(ring)
        for grow, fill in ((16, 255), (0, 0)):
            for part in ("top", "bottom"):
                draw.polygon(grown(photo[part], grow), fill=fill)
        im.paste(ImageChops.darker(im, Image.new("RGB", im.size, (26, 25, 26))), mask=ring.filter(ImageFilter.GaussianBlur(2)))
        edge = Image.new("L", im.size, 0)
        ImageDraw.Draw(edge).rectangle((190, -400, im.width - 190, im.height + 400), fill=255)
        edge = edge.filter(ImageFilter.GaussianBlur(75))
        out = Image.merge("RGBA", (*(ImageChops.multiply(c, edge) for c in im.split()), edge))
        return self._from_pixels(out.tobytes(), *im.size, Quartz.kCGImageAlphaPremultipliedLast), im.size

    def corners(self, name, part, zoom=1.0):
        """A photographed screen's corners in the picture."""
        return [self.spot(name, c, zoom) for c in grown(PHOTOS[name][part], 2.5)]

    def spot(self, name, point, zoom=1.0):
        k, x, y = PHOTOS[name]["at"]
        cx, cy = SIZE[0] * 0.68, SIZE[1] / 2            # what a zoom goes towards
        return cx + (x + point[0] * k - cx) * zoom, cy + (y + point[1] * k - cy) * zoom

    def warped(self, size, window, corners, sheen=0.0) -> None:
        """A screen as seen at an angle, its corners at these places."""
        w = 1440 if window is None else 1200
        h = round(w * size[1] / size[0])
        cg = Quartz.CGBitmapContextCreate(None, w, h, 8, 0, self.space, Quartz.kCGImageAlphaPremultipliedFirst
                                          | Quartz.kCGBitmapByteOrder32Little)
        Quartz.CGContextTranslateCTM(cg, 0, h)
        Quartz.CGContextScaleCTM(cg, 1, -1)
        NSGraphicsContext.saveGraphicsState()
        NSGraphicsContext.setCurrentContext_(NSGraphicsContext.graphicsContextWithCGContext_flipped_(cg, True))
        self.screen(cg, (0, 0, w), size, window)
        if sheen:                           # the light on the glass
            NSGradient.alloc().initWithStartingColor_endingColor_(color((255, 236, 205), 0.10 * sheen), color((255, 236, 205), 0.0)
                                                                  ).drawInRect_angle_(NSMakeRect(0, 0, w, h), 50)
        NSGraphicsContext.restoreGraphicsState()
        flat = Quartz.CIImage.imageWithCGImage_(Quartz.CGBitmapContextCreateImage(cg))
        turn = Quartz.CIFilter.filterWithName_("CIPerspectiveTransform")
        turn.setValue_forKey_(flat.imageBySamplingLinear(), "inputImage")
        for key, (x, y) in zip(("inputTopLeft", "inputTopRight", "inputBottomRight", "inputBottomLeft"), corners):
            turn.setValue_forKey_(Quartz.CIVector.vectorWithX_Y_(x, SIZE[1] - y), key)
        out = turn.valueForKey_("outputImage")
        box = Quartz.CGRectIntegral(out.extent())
        image = self.ci.createCGImage_fromRect_format_colorSpace_(out, box, Quartz.kCIFormatBGRA8, self.space)
        self.image(self.cg, image, box.origin.x, SIZE[1] - box.origin.y - box.size.height, box.size.width, box.size.height)

    def _device(self, name, seconds) -> None:
        """The photo with the app on its screens, and the words that go with it."""
        p = self.player
        zoom = 1.0 + 0.006 * min(seconds, 6.0) if name == "angle" else 1.0
        image, (w, h) = self.photos[name]
        x, y = self.spot(name, (0, 0), zoom)
        k = PHOTOS[name]["at"][0] * zoom
        self.image(self.cg, image, x, y, w * k, h * k)
        for part, size, window in self._screens():
            self.warped(size, window, self.corners(name, part, zoom), sheen=1.0)
        if name == "angle" and p.title:
            title, lead, *rest = p.title
            alpha = ease((seconds - 0.25) / 0.6)
            self.text(72, 330, title, 96, AMBER, True, alpha)
            for i, line in enumerate(lead.split("\n")):
                self.text(76, 470 + i * 52, line, 36, TEXT, True, alpha)
            for i, line in enumerate(rest):
                self.text(76, 610 + i * 44, line, 27, (188, 196, 210), False, ease((seconds - 0.7) / 0.6))
        if name == "front":
            for i, (side, y, point, head, text) in enumerate(p.labels):
                self._label(side, y, self.spot(name, point), head, text, ease((seconds - 0.45 - i * 0.55) / 0.45))

    def _label(self, side, y, to, head, text, k) -> None:
        if k <= 0:
            return
        left = side == "left"
        x = 60 if left else SIZE[0] - 60
        wide = self.text(x, y, head, 34, AMBER, True, k, right=not left) + 24
        from_x = x + wide if left else x - wide
        line = NSBezierPath.bezierPath()
        line.moveToPoint_(NSMakePoint(from_x, y + 22))
        line.lineToPoint_(NSMakePoint(from_x + (to[0] - from_x) * k, y + 22 + (to[1] - y - 22) * k))
        line.setLineWidth_(3)
        color(AMBER, k).setStroke()
        line.stroke()
        self.dot(from_x + (to[0] - from_x) * k, y + 22 + (to[1] - y - 22) * k, 8, AMBER, k)
        for i, row in enumerate(text.split("\n")):
            self.text(x, y + 52 + i * 36, row, 24, TEXT, False, k, right=not left)

    def _screens(self):
        return ("top", self.sizes[0], None), ("bottom", self.sizes[1], self.app.bottom_window)

    def _lift(self, k) -> None:
        """The screens on their way from the photo to their places."""
        image, (w, h) = self.photos["front"]
        x, y = self.spot("front", (0, 0))
        scale = PHOTOS["front"]["at"][0]
        self.image(self.cg, image, x, y, w * scale, h * scale, alpha=max(0.0, 1 - 1.7 * k))
        for (part, size, window), place in zip(self._screens(), self.places()):
            self.frame(place, size, max(0.0, 3 * k - 2))
            x, y, w = place
            h = w * size[1] / size[0]
            flat = ((x, y), (x + w, y), (x + w, y + h), (x, y + h))
            self.warped(size, window, [tuple(a + (b - a) * k for a, b in zip(c, f))
                                       for c, f in zip(self.corners("front", part), flat)], sheen=1 - k)

    def compose(self) -> None:
        now, p = self.clock.now, self.player
        NSGraphicsContext.saveGraphicsState()
        NSGraphicsContext.setCurrentContext_(self.ns)
        try:
            NSGradient.alloc().initWithStartingColor_endingColor_(color((17, 20, 28)), color((5, 6, 10))).drawInRect_angle_(
                NSMakeRect(0, 0, *SIZE), 60)
            seconds = now - p.shot_at
            if p.shot_was == "front" and p.shot is None and seconds < LIFT:
                self._lift(ease(seconds / LIFT))
                return
            # from one shot to another through the dark
            half = DIP / 2
            turning = p.shot_was != p.shot and seconds < DIP and p.shot_at > 0 and p.shot is not None
            shot = p.shot_was if turning and seconds < half else p.shot
            if shot:
                self._device(shot, seconds - half if shot == p.shot and p.shot_at > 0 else now if p.shot_at <= 0 or p.shot == "front"
                             else 0.0)
            else:
                self._layout()
            dark = 1 - abs(seconds - half) / half if turning else 0.0
            dark = max(dark, 1 - now / 0.5)                     # the film starts in the dark
            if dark > 0:
                color((5, 6, 10), ease(dark)).setFill()
                NSBezierPath.fillRect_(NSMakeRect(0, 0, *SIZE))
        finally:
            NSGraphicsContext.restoreGraphicsState()

    def _layout(self) -> None:
        top, bottom, words = self.places()
        for place, (_, size, window) in zip((top, bottom), self._screens()):
            self.frame(place, size)
            self.screen(self.cg, place, size, window)
        self._finger(bottom)
        self._caption(words)
        self._chips(bottom)

    def _finger(self, place) -> None:
        p, now = self.player, self.clock.now
        x, y, w = place
        unit = w / self.app.t.pads.size[0]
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
