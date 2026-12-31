package io.github.crftwr.phonolite

import android.graphics.PixelFormat
import android.graphics.Rect
import android.opengl.EGL14
import android.opengl.EGLConfig
import android.opengl.EGLContext
import android.opengl.EGLDisplay
import android.opengl.EGLSurface
import android.opengl.GLES30
import android.os.Handler
import android.os.HandlerThread
import android.os.SystemClock
import android.util.Log
import android.view.Choreographer
import android.view.Surface
import android.view.SurfaceControl
import org.json.JSONArray
import org.json.JSONObject

/**
 * A shader scene under a PhonoView: PuiKit's set_background(Scene(graph=)),
 * run by RenderGraph on a thread and a GL context of its own, into a
 * SurfaceControl below the view's drawing, which the compositor stretches over
 * the view. XeFM's GLLayer and SceneLayer, cut down to one render graph.
 *
 * A frame is drawn when a parameter changes and while one eases, at most one a
 * display refresh; with nothing changing, nothing is drawn. So a graph moves
 * by its parameters only: the built-in time and seed stay 0.
 *
 * The public functions may be called from any thread.
 */
class SceneLayer(private val displayDensity: Float) {
    private val thread = HandlerThread("phono-scene").apply { start() }
    private val gl = Handler(thread.looper)

    // All of the below: the GL thread only.
    private var parent: SurfaceControl? = null      // the view's surface, while it has one
    private var viewW = 0
    private var viewH = 0
    private var message: JSONObject? = null         // the scene, or none
    private var backdrop = floatArrayOf(0f, 0f, 0f, 1f)
    private var opacity = 1f
    private var scale = 1f                          // the scene's pixels a screen pixel

    private var control: SurfaceControl? = null
    private var surface: Surface? = null
    private var bufferW = 0
    private var bufferH = 0
    private var display: EGLDisplay = EGL14.EGL_NO_DISPLAY
    private var config: EGLConfig? = null
    private var context: EGLContext = EGL14.EGL_NO_CONTEXT
    private var window: EGLSurface = EGL14.EGL_NO_SURFACE
    private var graph: RenderGraph? = null
    private var waiting = false                     // a frame is due at the next refresh

    // --- what the view tells it ---------------------------------------------------

    /** The "background" message. A kind that is not a render graph is none. */
    fun set(msg: JSONObject) { gl.post {
        message = msg.takeIf { it.optString("kind") == "rgraph" }
        graph?.release(); graph = null
        if (message == null) { detach(); freeContext(); return@post }
        msg.optJSONArray("backdrop")?.let { a -> backdrop = rgba(a) }
        opacity = msg.optDouble("opacity", 1.0).toFloat()
        val asked = msg.optDouble("pixel_density", 0.0).toFloat()
        scale = (if (asked > 0) asked / displayDensity else msg.optDouble("resolution_scale", 1.0).toFloat())
            .coerceIn(0.1f, 1f)
        attach()
    } }

    /** The "scene_params" message. */
    fun setParams(msg: JSONObject) { gl.post {
        val values = msg.optJSONObject("values") ?: return@post
        val g = graph
        if (g != null) g.setParams(values, if (msg.isNull("transition")) null else msg.optDouble("transition"), false)
        else message?.optJSONObject("graph")?.let { wire ->     // built later: it starts there
            val into = wire.optJSONObject("values") ?: JSONObject().also { wire.put("values", it) }
            for (k in values.keys()) into.put(k, values.get(k))
        }
        requestFrame()
    } }

    /** The view's surface and its size, or null when it is about to go. The
     *  context and its programs stay, for a quick return. */
    fun host(sc: SurfaceControl?, w: Int, h: Int) { gl.post {
        parent = sc; viewW = w; viewH = h
        if (sc == null) detach() else attach()
    } }

    /** The view is gone for good. */
    fun release() {
        gl.post { graph?.release(); graph = null; detach(); freeContext() }
        thread.quitSafely()
    }

    private fun rgba(a: JSONArray) = FloatArray(4) { a.optDouble(it, 1.0).toFloat() }

    // --- the layer ------------------------------------------------------------------

    private fun attach() {
        val host = parent ?: return
        if (message == null || viewW <= 0 || viewH <= 0 || !host.isValid) return
        val w = Math.round(viewW * scale).coerceAtLeast(1)
        val h = Math.round(viewH * scale).coerceAtLeast(1)
        // EGL takes a window surface's size when it is made: a new size is a new layer.
        if (control != null && (w != bufferW || h != bufferH)) detach()
        if (!ensureContext()) return
        val sc = control ?: SurfaceControl.Builder().setName("phono-scene").setParent(host)
            .setBufferSize(w, h).setFormat(PixelFormat.RGBA_8888).build().also {
                control = it; bufferW = w; bufferH = h
                val s = Surface(it)
                surface = s
                window = EGL14.eglCreateWindowSurface(display, config, s, intArrayOf(EGL14.EGL_NONE), 0)
                if (window == EGL14.EGL_NO_SURFACE) Log.w(TAG, "no window surface: ${EGL14.eglGetError()}")
                else EGL14.eglMakeCurrent(display, window, window, context)
            }
        @Suppress("DEPRECATION")
        SurfaceControl.Transaction()
            .setLayer(sc, -1)                    // under what the view draws
            .setGeometry(sc, Rect(0, 0, w, h), Rect(0, 0, viewW, viewH), 0)
            .setVisibility(sc, true)
            .apply()
        requestFrame()
    }

    private fun detach() {
        if (window != EGL14.EGL_NO_SURFACE) {
            EGL14.eglMakeCurrent(display, EGL14.EGL_NO_SURFACE, EGL14.EGL_NO_SURFACE, context)
            EGL14.eglDestroySurface(display, window)
            window = EGL14.EGL_NO_SURFACE
        }
        surface?.release(); surface = null
        control?.let { SurfaceControl.Transaction().reparent(it, null).apply(); it.release() }
        control = null
    }

    private fun ensureContext(): Boolean {
        if (context != EGL14.EGL_NO_CONTEXT) return true
        display = EGL14.eglGetDisplay(EGL14.EGL_DEFAULT_DISPLAY)
        val version = IntArray(2)
        val configs = arrayOfNulls<EGLConfig>(1)
        val n = IntArray(1)
        if (!EGL14.eglInitialize(display, version, 0, version, 1) || !EGL14.eglChooseConfig(display, intArrayOf(
                EGL14.EGL_RED_SIZE, 8, EGL14.EGL_GREEN_SIZE, 8, EGL14.EGL_BLUE_SIZE, 8, EGL14.EGL_ALPHA_SIZE, 8,
                EGL14.EGL_RENDERABLE_TYPE, 0x40 /* EGL_OPENGL_ES3_BIT */,
                EGL14.EGL_SURFACE_TYPE, EGL14.EGL_WINDOW_BIT, EGL14.EGL_NONE), 0, configs, 0, 1, n, 0) || n[0] == 0) {
            Log.w(TAG, "no EGL config for OpenGL ES 3")
            return false
        }
        config = configs[0]
        context = EGL14.eglCreateContext(display, config, EGL14.EGL_NO_CONTEXT,
            intArrayOf(EGL14.EGL_CONTEXT_CLIENT_VERSION, 3, EGL14.EGL_NONE), 0)
        // Programs can be made and freed while there is no surface.
        if (context != EGL14.EGL_NO_CONTEXT)
            EGL14.eglMakeCurrent(display, EGL14.EGL_NO_SURFACE, EGL14.EGL_NO_SURFACE, context)
        return context != EGL14.EGL_NO_CONTEXT
    }

    private fun freeContext() {
        if (context == EGL14.EGL_NO_CONTEXT) return
        EGL14.eglMakeCurrent(display, EGL14.EGL_NO_SURFACE, EGL14.EGL_NO_SURFACE, EGL14.EGL_NO_CONTEXT)
        EGL14.eglDestroyContext(display, context)
        context = EGL14.EGL_NO_CONTEXT
    }

    // --- a frame ----------------------------------------------------------------------

    private fun requestFrame() {
        if (waiting || window == EGL14.EGL_NO_SURFACE) return
        waiting = true
        Choreographer.getInstance().postFrameCallback(refresh)
    }

    private val refresh = Choreographer.FrameCallback { waiting = false; draw() }

    private fun draw() {
        val msg = message ?: return
        if (window == EGL14.EGL_NO_SURFACE) return
        val t0 = System.nanoTime()
        val g = graph ?: RenderGraph(msg.getJSONObject("graph"), transparent = false).also {
            graph = it
            it.build()                           // failed: logged there, and it draws a clear
        }
        g.draw(bufferW, bufferH, RenderGraph.Uniforms(0f, opacity, backdrop, 0f, 0f, 1f,
            displayDensity * scale), 0)
        val timed = Log.isLoggable("PhonoPerf", Log.DEBUG)
        if (timed) GLES30.glFinish()             // count the GPU's time too
        val ms = (System.nanoTime() - t0) / 1e6
        EGL14.eglSwapBuffers(display, window)
        if (timed) count(ms)
        if (!g.settled) requestFrame()
    }

    private var perfSince = 0L
    private var perfFrames = 0
    private var perfMs = 0.0

    /** As PhonoView's: frames a second, and the time one takes to its end on the GPU. */
    private fun count(ms: Double) {
        perfFrames++; perfMs += ms
        val now = SystemClock.uptimeMillis()
        if (now - perfSince < 3000) return
        if (perfSince != 0L) Log.d("PhonoPerf", "[scene ${bufferW}x$bufferH] %.1f fps, %.1f ms to draw"
            .format(perfFrames * 1000.0 / (now - perfSince), perfMs / perfFrames))
        perfSince = now; perfFrames = 0; perfMs = 0.0
    }

    companion object { const val TAG = "PhonoScene" }
}
