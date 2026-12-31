package io.github.crftwr.phonolite

import android.content.Context
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Paint
import android.graphics.Path
import android.graphics.Picture
import android.graphics.PixelFormat
import android.graphics.PorterDuff
import android.graphics.Rect
import android.graphics.RectF
import android.graphics.Typeface
import android.graphics.fonts.Font
import android.graphics.fonts.FontFamily
import android.os.Handler
import android.os.HandlerThread
import android.os.SystemClock
import android.util.Base64
import android.util.Log
import android.view.Choreographer
import android.view.InputDevice
import android.view.KeyEvent
import android.view.MotionEvent
import android.view.SurfaceHolder
import android.view.SurfaceView
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.nio.ByteBuffer
import java.nio.ByteOrder
import java.util.concurrent.ConcurrentLinkedQueue
import java.util.concurrent.atomic.AtomicBoolean
import java.util.concurrent.atomic.AtomicReference

/**
 * One screen: replays PuiKit's frames (the web backend's ops, in dp) on a
 * Canvas, and reports input back as the messages AndroidBackend reads. It
 * knows nothing about what Phonolite draws. The part of XeFM's PocketView
 * Phonolite needs.
 *
 * A frame is parsed and drawn on the phono-draw thread as it arrives, at most
 * one a display refresh; a frame replaced before it was drawn is never parsed.
 * That thread alone touches the drawing state.
 */
class PhonoView(context: Context, private val windowName: String,
                /** Whether a shader scene can go under this view (SceneLayer). */
                shaders: Boolean = false) : SurfaceView(context) {

    /** Sends one input message to Python (set by the activity). */
    var deliver: ((String) -> Unit)? = null

    /** Runs before this view first reports its size, which Python waits for. */
    var beforeFirstResize: (() -> Unit)? = null

    /** How tall this view counts as, in dp, whatever its screen: PuiKit has one
     *  font size for every window, and the two screens differ in size and
     *  density. Null: the screen's own density. */
    var heightDp: Double? = null

    /** Pixels a dp, as Python and the drawing see it. */
    private val density: Float get() =
        heightDp?.takeIf { height > 0 }?.let { (height / it).toFloat() } ?: resources.displayMetrics.density
    @Volatile private var fontDir: String? = null

    private val scene = if (shaders) SceneLayer(resources.displayMetrics.density) else null
    /** A scene shows wherever the frame paints nothing. */
    @Volatile private var overScene = false

    init {
        if (shaders) holder.setFormat(PixelFormat.TRANSLUCENT)
        isFocusable = true
        isFocusableInTouchMode = true
        defaultFocusHighlightEnabled = false     // Android's grey veil over a focused view
        holder.addCallback(object : SurfaceHolder.Callback {
            override fun surfaceCreated(h: SurfaceHolder) = redraw()
            override fun surfaceChanged(h: SurfaceHolder, format: Int, w: Int, hh: Int) {
                scene?.host(surfaceControl, w, hh)
                redraw()
            }
            override fun surfaceDestroyed(h: SurfaceHolder) {
                // Not before the draw thread has let go of the surface.
                synchronized(surfaceLock) { surfaceReady = false }
                scene?.host(null, 0, 0)
            }
        })
    }

    // --- messages from Python (any thread) ---------------------------------------

    fun onHello(dir: String) {
        fontDir = dir
        post { beforeFirstResize?.invoke(); sendResize() }
    }

    /** Pieces of frames to come: in order, never dropped. */
    fun onDefs(text: String) { pendingDefs.add(text) }

    fun onFrame(text: String) { pendingFrame.set(text); queueDraw() }

    /** A shader scene under this view, or none. */
    fun onBackground(msg: JSONObject) {
        val s = scene ?: return
        overScene = msg.optString("kind") == "rgraph"
        s.set(msg)
        redrawWanted.set(true)
        queueDraw()
    }

    fun onSceneParams(msg: JSONObject) { scene?.setParams(msg) }

    fun releaseScene() { scene?.release() }

    private fun redraw() {
        synchronized(surfaceLock) { surfaceReady = true }
        redrawWanted.set(true)
        queueDraw()
    }

    private fun sendResize() {
        if (width <= 0 || height <= 0 || fontDir == null) return
        send(JSONObject().put("type", "resize")
            .put("w", width / density.toDouble()).put("h", height / density.toDouble())
            // Turns on PuiKit's scene_graph: this view runs render graphs.
            .apply { if (scene != null) put("features", JSONArray().put("rgraph")) })
    }

    override fun onSizeChanged(w: Int, h: Int, oldw: Int, oldh: Int) {
        super.onSizeChanged(w, h, oldw, oldh)
        sendResize()
    }

    private fun send(msg: JSONObject) { deliver?.invoke(msg.toString()) }

    // --- the draw thread -----------------------------------------------------------

    private val surfaceLock = Any()
    private var surfaceReady = false
    private val pendingDefs = ConcurrentLinkedQueue<String>()
    private val pendingFrame = AtomicReference<String?>(null)
    private val drawQueued = AtomicBoolean(false)
    private val redrawWanted = AtomicBoolean(false)
    private var frame: JSONObject? = null

    private fun queueDraw() {
        if (drawQueued.compareAndSet(false, true)) drawHandler.post { drawNow() }
    }

    // A second frame posted within one refresh would wait in the surface's
    // queue for a refresh of its own and make every later one late: it is held
    // back, and drawn at the refresh as the newest.
    private var postedThisRefresh = false
    private var drawAtRefresh = false
    private val refresh = Choreographer.FrameCallback {
        postedThisRefresh = false
        if (drawAtRefresh) { drawAtRefresh = false; drawNow() }
    }

    private fun drawNow() {
        drawQueued.set(false)
        if (postedThisRefresh) { drawAtRefresh = true; return }
        val again = redrawWanted.getAndSet(false)
        val text = pendingFrame.getAndSet(null)
        takeDefs()
        if (text != null) {
            val msg = JSONObject(text)
            // No changed rows: sent only to time a key; the screen shows it already.
            val same = frame != null && msg.optJSONArray("dirty")?.length() == 0
            if (!same) frame = msg else if (!again) return
        } else if (!again) return
        val f = frame ?: return
        synchronized(surfaceLock) {
            if (!surfaceReady) return
            val t0 = System.nanoTime()
            val canvas = holder.surface.takeIf { it.isValid }?.lockHardwareCanvas() ?: return
            try { drawFrame(canvas, f) } finally { holder.surface.unlockCanvasAndPost(canvas) }
            count((System.nanoTime() - t0) / 1e6)
        }
        postedThisRefresh = true
        Choreographer.getInstance().postFrameCallback(refresh)
    }

    /** A debug aid: `adb shell setprop log.tag.PhonoPerf DEBUG` logs the frames
     *  a second each screen draws, and the time one takes. */
    private var perfSince = 0L
    private var perfFrames = 0
    private var perfMs = 0.0
    private fun count(ms: Double) {
        if (!Log.isLoggable("PhonoPerf", Log.DEBUG)) return
        perfFrames++; perfMs += ms
        val now = SystemClock.uptimeMillis()
        if (now - perfSince < 3000) return
        if (perfSince != 0L) Log.d("PhonoPerf", "[$windowName] %.1f fps, %.1f ms to draw"
            .format(perfFrames * 1000.0 / (now - perfSince), perfMs / perfFrames))
        perfSince = now; perfFrames = 0; perfMs = 0.0
    }

    // --- frames ----------------------------------------------------------------------

    /** Every piece held, by id; a frame is a list of them. */
    private val pieces = HashMap<Int, JSONArray>()
    /** Each piece's drawing, recorded once (null: has a clip, which spans pieces). */
    private val pictures = HashMap<Int, Picture?>()

    private fun takeDefs() {
        while (true) {
            val msg = JSONObject(pendingDefs.poll() ?: return)
            if (msg.optBoolean("reset")) { pieces.clear(); pictures.clear() }
            val defs = msg.optJSONArray("defs") ?: continue
            for (i in 0 until defs.length()) {
                val def = defs.getJSONArray(i)
                pieces[def.getInt(0)] = def.getJSONArray(1)
                pictures.remove(def.getInt(0))
            }
        }
    }

    private fun drawFrame(c: Canvas, f: JSONObject) {
        if (overScene) c.drawColor(Color.TRANSPARENT, PorterDuff.Mode.CLEAR) else c.drawColor(Color.BLACK)
        val list = f.optJSONArray("list") ?: return
        val own = HashMap<Int, JSONArray>()
        f.optJSONArray("tdefs")?.let { t ->
            for (i in 0 until t.length()) { val def = t.getJSONArray(i); own[def.getInt(0)] = def.getJSONArray(1) }
        }
        c.save()
        c.scale(density, density)
        clipDepth = 0
        var missing = false
        for (i in 0 until list.length()) {
            val entry = list.get(i)        // id, or [id, dy]: drawn moved down dy
            val id = if (entry is JSONArray) entry.getInt(0) else (entry as Number).toInt()
            val dy = if (entry is JSONArray) entry.getDouble(1).toFloat() else 0f
            val ops = if (id < 0) own[id] else pieces[id]
            if (ops == null) { missing = true; continue }
            val picture = if (id > 0) pictureOf(id, ops) else null
            if (picture != null) {
                c.translate(0f, dy); c.drawPicture(picture); c.translate(0f, -dy)
            } else for (k in 0 until ops.length()) paint(c, ops.getJSONArray(k), dy)
        }
        while (clipDepth > 0) { c.restore(); clipDepth-- }
        c.restore()
        if (missing) send(JSONObject().put("type", "defs_missing"))   // Python sends them all again
        if (f.has("key_t")) {
            Log.d(MainActivity.TAG, "[$windowName] key to draw: ${SystemClock.uptimeMillis() - f.getDouble("key_t").toLong()} ms")
            f.remove("key_t")
        }
    }

    private fun pictureOf(id: Int, ops: JSONArray): Picture? = pictures.getOrPut(id) {
        for (k in 0 until ops.length())
            if (ops.getJSONArray(k).getString(0) in CLIPS) return@getOrPut null
        Picture().apply {
            val rc = beginRecording((width / density).toInt() + 1, (height / density).toInt() + 1)
            try { for (k in 0 until ops.length()) paint(rc, ops.getJSONArray(k), 0f) } finally { endRecording() }
        }
    }

    private var clipDepth = 0
    private val fill = Paint().apply { isAntiAlias = true }
    private val stroke = Paint().apply { style = Paint.Style.STROKE; isAntiAlias = true }
    private val line = Paint().apply {
        style = Paint.Style.STROKE; isAntiAlias = true
        strokeJoin = Paint.Join.ROUND; strokeCap = Paint.Cap.ROUND
    }
    private val path = Path()
    private val text = Paint().apply {
        isAntiAlias = true
        isSubpixelText = true
        // As Python measured them: unhinted advances, no kerning or ligatures.
        isLinearText = true
        fontFeatureSettings = "'kern' 0, 'liga' 0, 'clig' 0, 'calt' 0"
    }
    private val rectF = RectF()
    private val bounds = Rect()
    private val colors = HashMap<String, Int>()
    private val fonts = HashMap<String, Pair<Typeface, Float>>()     // css -> (face, px)
    private val unknown = HashSet<String>()

    private fun d(a: JSONArray, i: Int) = a.getDouble(i).toFloat()

    private fun color(css: Any?): Int? {
        if (css == null || css == JSONObject.NULL) return null
        return colors.getOrPut(css as String) {        // rgba(r,g,b,a)
            val p = css.substring(css.indexOf('(') + 1, css.indexOf(')')).split(',').map { it.trim() }
            val a = if (p.size > 3) (p[3].toFloat() * 255f).toInt() else 255
            Color.argb(a, p[0].toInt(), p[1].toInt(), p[2].toInt())
        }
    }

    private fun paint(c: Canvas, op: JSONArray, dy: Float) {
        when (val name = op.getString(0)) {
            "fill" -> {
                fill.color = color(op.get(5)) ?: return
                val x = d(op, 1); val y = d(op, 2) + dy
                c.drawRect(x, y, x + d(op, 3), y + d(op, 4), fill)
            }
            "box", "rrect" -> {
                // box: stroke, fill, width; rrect: radius, stroke, fill, width
                val k = if (name == "box") 5 else 6
                val x = d(op, 1); val y = d(op, 2) + dy; val w = d(op, 3); val h = d(op, 4)
                val r = when {
                    name == "box" -> 0f
                    op.isNull(5) -> minOf(w, h) / 2
                    else -> d(op, 5).coerceIn(0f, minOf(w, h) / 2)
                }
                rectF.set(x, y, x + w, y + h)
                color(op.opt(k + 1))?.let { fill.color = it; c.drawRoundRect(rectF, r, r, fill) }
                color(op.opt(k))?.let {
                    stroke.color = it; stroke.strokeWidth = d(op, k + 2)
                    rectF.inset(stroke.strokeWidth / 2, stroke.strokeWidth / 2)
                    c.drawRoundRect(rectF, r, r, stroke)
                }
            }
            "polyline" -> {
                // x, y, colour, width, then the points: base64 of
                // little-endian float32 pairs, dp from (x, y).
                line.color = color(op.get(3)) ?: return
                line.strokeWidth = d(op, 4)
                val x = d(op, 1); val y = d(op, 2) + dy
                val pts = ByteBuffer.wrap(Base64.decode(op.getString(5), Base64.DEFAULT))
                    .order(ByteOrder.LITTLE_ENDIAN).asFloatBuffer()
                path.rewind()
                path.moveTo(x + pts.get(), y + pts.get())
                while (pts.remaining() >= 2) path.lineTo(x + pts.get(), y + pts.get())
                c.drawPath(path, line)
            }
            "text" -> {
                text.color = color(op.get(5)) ?: return
                setFont(op.getString(4))
                c.drawText(op.getString(3), d(op, 1), d(op, 2) + dy, text)
            }
            "gtext" -> {
                text.color = color(op.get(2)) ?: return
                setFont(op.getString(1))
                val baseline = d(op, 3) + dy
                val cells = op.getJSONArray(8)
                for (i in 0 until cells.length()) {
                    val cell = cells.getJSONArray(i)
                    if (cell.length() > 2) seat(c, cell.getString(0), d(cell, 1), baseline, d(cell, 2))
                    else c.drawText(cell.getString(0), d(cell, 1), baseline, text)
                }
            }
            "clip" -> {
                c.save(); clipDepth++
                val x = d(op, 1); val y = d(op, 2) + dy
                c.clipRect(x, y, x + d(op, 3), y + d(op, 4))
            }
            "unclip" -> if (clipDepth > 0) { c.restore(); clipDepth-- }
            else -> if (unknown.add(name)) Log.w(MainActivity.TAG, "op not drawn: $name")
        }
    }

    /** One glyph in its grid cell: ink that would cross into the neighbour is
     *  squeezed or nudged back (PuiKit's client.js seatGridCell). */
    private fun seat(c: Canvas, s: String, x: Float, baseline: Float, cellW: Float) {
        text.getTextBounds(s, 0, s.length, bounds)
        val ink = bounds.width().toFloat()
        val scale = if (ink > cellW) cellW / ink else 1f
        val left = scale * bounds.left
        var shift = 0f
        if (left + scale * ink > cellW) shift = cellW - (left + scale * ink)
        if (left + shift < 0) shift = -left
        c.save()
        c.translate(x + shift, 0f)
        c.scale(scale, 1f)
        c.drawText(s, 0f, baseline, text)
        c.restore()
    }

    /** A CSS font from the backend: `[italic ]<weight> <px>px <families>`. */
    private fun setFont(css: String) {
        val (face, px) = fonts.getOrPut(css) {
            val rest = css.removePrefix("italic ")
            val weight = rest.substringBefore(' ').toInt()
            val px = rest.substringAfter(' ').substringBefore("px ").toFloat()
            val families = rest.substringAfter("px ")
            Pair(typeface(families.contains("PuiMono"), weight >= 600, families.contains("CJK")), px)
        }
        text.typeface = face
        text.textSize = px
        text.textSkewX = if (css.startsWith("italic ")) -0.2f else 0f
    }

    /** PuiKit's bundled Noto face, its CJK face the first fallback: the files
     *  and the order Python measures with. */
    private fun typeface(mono: Boolean, bold: Boolean, cjk: Boolean): Typeface {
        val dir = fontDir ?: return Typeface.MONOSPACE
        val base = if (mono) "NotoSansMono" else "NotoSans"
        fun family(file: String) = FontFamily.Builder(Font.Builder(File(dir, file)).build()).build()
        val builder = Typeface.CustomFallbackBuilder(family("$base-${if (bold) "Bold" else "Regular"}.ttf"))
        if (cjk) builder.addCustomFallback(family("${base}CJKjp-Regular.otf"))
        return builder.setSystemFallback(if (mono) "monospace" else "sans-serif").build()
    }

    // --- keys and the gamepad ---------------------------------------------------------

    override fun onKeyDown(keyCode: Int, event: KeyEvent): Boolean {
        val button = gamepadButton(keyCode, event)
        if (button != null) {
            // Only its name: PuiKit's gamepad tables say where it sits and what
            // it means. The D-pad repeats, as an arrow key does, under a name
            // that tells (buttons.py): a drum pad must not. No other does.
            val again = event.repeatCount > 0
            if (!again || button.startsWith("dpad_"))
                send(JSONObject().put("type", "gamepad").put("button", if (again) button + "_repeat" else button)
                    .put("mods", mods(event)).put("t", event.eventTime))
            return true
        }
        val key = keyName(keyCode, event) ?: return super.onKeyDown(keyCode, event)
        send(JSONObject().put("type", "key").put("key", key).put("mods", mods(event)).put("t", event.eventTime))
        return true
    }

    override fun onKeyUp(keyCode: Int, event: KeyEvent): Boolean {
        val button = gamepadButton(keyCode, event) ?: return super.onKeyUp(keyCode, event)
        send(JSONObject().put("type", "gamepad").put("button", button).put("up", true).put("mods", mods(event)))
        return true
    }

    private fun mods(e: KeyEvent) = JSONObject()
        .put("shift", e.isShiftPressed).put("ctrl", e.isCtrlPressed)
        .put("alt", e.isAltPressed).put("meta", e.isMetaPressed)

    /** "a", "l1", "start" ..., or "dpad_up" from a pad's D-pad (a keyboard's
     *  arrows stay arrow keys); null for anything else. An analog hat or stick
     *  arrives here too: Android turns it into D-pad keys when no view takes
     *  its motion. */
    private fun gamepadButton(keyCode: Int, e: KeyEvent): String? {
        if (KeyEvent.isGamepadButton(keyCode))
            return KeyEvent.keyCodeToString(keyCode).removePrefix("KEYCODE_BUTTON_").lowercase()
        val fromPad = e.isFromSource(InputDevice.SOURCE_GAMEPAD) || e.isFromSource(InputDevice.SOURCE_JOYSTICK) ||
            (e.isFromSource(InputDevice.SOURCE_DPAD) && !e.isFromSource(InputDevice.SOURCE_KEYBOARD))
        return if (!fromPad) null else when (keyCode) {
            KeyEvent.KEYCODE_DPAD_UP -> "dpad_up"
            KeyEvent.KEYCODE_DPAD_DOWN -> "dpad_down"
            KeyEvent.KEYCODE_DPAD_LEFT -> "dpad_left"
            KeyEvent.KEYCODE_DPAD_RIGHT -> "dpad_right"
            else -> null
        }
    }

    /** The browser's KeyboardEvent.key name, which the backend translates. */
    private fun keyName(keyCode: Int, e: KeyEvent): String? = when (keyCode) {
        KeyEvent.KEYCODE_DPAD_UP -> "ArrowUp"
        KeyEvent.KEYCODE_DPAD_DOWN -> "ArrowDown"
        KeyEvent.KEYCODE_DPAD_LEFT -> "ArrowLeft"
        KeyEvent.KEYCODE_DPAD_RIGHT -> "ArrowRight"
        KeyEvent.KEYCODE_ENTER, KeyEvent.KEYCODE_NUMPAD_ENTER -> "Enter"
        KeyEvent.KEYCODE_TAB -> "Tab"
        KeyEvent.KEYCODE_ESCAPE -> "Escape"
        KeyEvent.KEYCODE_DEL -> "Backspace"
        KeyEvent.KEYCODE_FORWARD_DEL -> "Delete"
        KeyEvent.KEYCODE_PAGE_UP -> "PageUp"
        KeyEvent.KEYCODE_PAGE_DOWN -> "PageDown"
        else -> {
            // Chords by their base letter, as a browser reports them.
            val ch = e.getUnicodeChar(e.metaState and (KeyEvent.META_CTRL_MASK or KeyEvent.META_ALT_MASK).inv())
            if (ch > 0 && !Character.isISOControl(ch)) String(Character.toChars(ch)) else null
        }
    }

    // --- touch: the left mouse button -------------------------------------------------

    /** The finger that is the mouse: the newest. Two thumbs playing in turn
     *  overlap, and the second must not wait for the first to lift. */
    private var finger = -1

    override fun onTouchEvent(e: MotionEvent): Boolean {
        val id = e.getPointerId(e.actionIndex)
        when (e.actionMasked) {
            MotionEvent.ACTION_DOWN, MotionEvent.ACTION_POINTER_DOWN -> {
                val old = e.findPointerIndex(finger)
                if (old >= 0) touch("up", e, old)
                finger = id
                touch("down", e, e.actionIndex)
            }
            MotionEvent.ACTION_MOVE -> {
                val i = e.findPointerIndex(finger)
                if (i >= 0) touch("move", e, i)
            }
            MotionEvent.ACTION_UP, MotionEvent.ACTION_POINTER_UP -> if (id == finger) {
                touch("up", e, e.actionIndex)
                finger = -1
            }
            MotionEvent.ACTION_CANCEL -> {
                if (finger >= 0) touch("cancel", e, 0)
                finger = -1
            }
        }
        return true
    }

    private fun touch(kind: String, e: MotionEvent, i: Int) {
        send(JSONObject().put("type", "mouse").put("kind", kind)
            .put("x", e.getX(i) / density.toDouble()).put("y", e.getY(i) / density.toDouble())
            .put("button", "left").put("mods", JSONObject()))
    }

    companion object {
        private val CLIPS = setOf("clip", "unclip")
        /** Where both screens' frames are parsed and drawn, in turn. */
        private val drawHandler by lazy { Handler(HandlerThread("phono-draw").apply { start() }.looper) }
    }
}
