package dev.phonolite.app

import android.app.Activity
import android.app.Presentation
import android.content.ActivityNotFoundException
import android.content.Context
import android.content.Intent
import android.hardware.display.DisplayManager
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.provider.DocumentsContract
import android.util.DisplayMetrics
import android.util.Log
import android.view.Display
import android.view.Window
import android.view.WindowInsets
import android.view.WindowInsetsController
import android.view.WindowManager
import android.widget.LinearLayout
import com.chaquo.python.Python
import com.chaquo.python.android.AndroidPlatform
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.util.concurrent.CountDownLatch
import java.util.concurrent.Executors
import java.util.concurrent.RejectedExecutionException

/** One per window: what PuiKit's AndroidBackend calls, on the Python UI thread. */
class Bridge(private val activity: MainActivity, private val view: PhonoView,
             private val onClose: () -> Unit = {},
             private val onResize: (Double) -> Unit = {}) {
    fun onMessage(text: String) {
        // Frames and their pieces go on unparsed: the draw thread parses them,
        // so Python does not wait.
        if (text.startsWith("{\"type\":\"frame\"")) { view.onFrame(text); return }
        if (text.startsWith("{\"type\":\"defs\"")) { view.onDefs(text); return }
        val msg = JSONObject(text)
        when (msg.optString("type")) {
            "hello" -> view.onHello(msg.getString("font_dir"))
            "background" -> view.onBackground(msg)
            "scene_params" -> view.onSceneParams(msg)
            "close" -> activity.runOnUiThread(onClose)
            "hide" -> activity.runOnUiThread { activity.moveTaskToBack(true) }
            "resize_to" -> activity.runOnUiThread { onResize(msg.optDouble("h", 0.0)) }
        }
    }

    fun openWindow(windowId: String, spec: String): Bridge? =
        activity.openWindow(windowId, JSONObject(spec))

    /** A web page, in the browser: no permission is needed. False: there is none. */
    fun openUrl(url: String): Boolean = try {
        activity.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(url)).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
        true
    } catch (e: ActivityNotFoundException) {
        Log.w(MainActivity.TAG, "no app opens $url")
        false
    }

    /** Asks where to put a finished file, copies it there and deletes it. */
    fun saveAs(path: String, name: String) = activity.runOnUiThread { activity.saveAs(File(path), name) }
}

/**
 * The top screen, and the host of the bottom one: a Presentation on the second
 * display, or a view docked under the top one on a device with one screen.
 * Python (phonolite_main.py) runs on a thread of its own and draws both.
 */
class MainActivity : Activity() {
    private lateinit var root: LinearLayout
    private lateinit var top: PhonoView
    private val presentations = mutableListOf<Presentation>()
    private var quitting = false

    /** Input goes to Python on this thread, never on the main one: the main
     *  thread must not wait for the GIL, nor for Python while Python waits for
     *  it to open a window. */
    private val pyInput = Executors.newSingleThreadExecutor { r -> Thread(r, "py-input") }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        top = PhonoView(this, "top", shaders = true)
        root = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        root.addView(top, LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, 0, 1f))
        setContentView(root)
        fullscreen(window)
        top.requestFocus()
        // Back leaves the app, which keeps its state, as Home does.
        if (Build.VERSION.SDK_INT >= 33) {
            onBackInvokedDispatcher.registerOnBackInvokedCallback(
                android.window.OnBackInvokedDispatcher.PRIORITY_DEFAULT) { moveTaskToBack(true) }
        }

        if (!Python.isStarted()) Python.start(AndroidPlatform(this))
        val main = Python.getInstance().getModule("phonolite_main")
        deliverTo(top, "main")
        top.beforeFirstResize = { reportScreens() }
        val song = intent.getStringExtra("song")
        val visual = intent.getStringExtra("visual")
        val fps = here().refreshRate
        Thread({
            try {
                main.callAttr("run", Bridge(this, top), filesDir.absolutePath,
                    applicationInfo.nativeLibraryDir, song, fps, visual)
            } catch (e: Throwable) {
                Log.e(TAG, "the Python app died", e)
            }
            runOnUiThread { quitting = true; finishAndRemoveTask() }
        }, "puikit-ui").start()
    }

    private fun deliverTo(view: PhonoView, windowId: String) {
        val main = Python.getInstance().getModule("phonolite_main")
        view.deliver = { msg ->
            try {
                pyInput.execute { main.callAttr("deliver", windowId, msg) }
            } catch (e: RejectedExecutionException) { /* the activity is gone */ }
        }
    }

    // --- an exported song ---------------------------------------------------------

    private var toSave: File? = null

    /** The system's own screen gives a place to write to, so no permission is
     *  needed. onStop comes in between: the song is saved, the sound stops. */
    fun saveAs(file: File, name: String) {
        toSave = file
        try {
            @Suppress("DEPRECATION")
            startActivityForResult(Intent(Intent.ACTION_CREATE_DOCUMENT).addCategory(Intent.CATEGORY_OPENABLE)
                .setType("audio/x-wav").putExtra(Intent.EXTRA_TITLE, name), SAVE_AS)
        } catch (e: ActivityNotFoundException) {
            saved(file, "NO APP HERE CAN SAVE FILES")
        }
    }

    @Deprecated("the replacement needs androidx")
    override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        @Suppress("DEPRECATION") super.onActivityResult(requestCode, resultCode, data)
        val file = toSave
        if (requestCode != SAVE_AS || file == null) return
        toSave = null
        val to = data?.data
        if (resultCode != RESULT_OK || to == null) { saved(file, "NOT EXPORTED"); return }
        Thread({
            val what = try {
                contentResolver.openOutputStream(to, "wt")!!.use { out -> file.inputStream().use { it.copyTo(out) } }
                "EXPORTED"
            } catch (e: Exception) {
                Log.e(TAG, "the export was not written", e)
                try { DocumentsContract.deleteDocument(contentResolver, to) } catch (e: Exception) { /* it stays, cut short */ }
                "NOT EXPORTED: COULD NOT WRITE THERE"
            }
            saved(file, what)
        }, "save-as").start()
    }

    private fun saved(file: File, what: String) {
        file.delete()
        try {
            pyInput.execute { Python.getInstance().getModule("phonolite_main").callAttr("saved", what) }
        } catch (e: RejectedExecutionException) { /* the activity is gone */ }
    }

    // --- the bottom screen -------------------------------------------------------

    /** Called on the Python UI thread; the window is made on the main thread. */
    fun openWindow(windowId: String, spec: JSONObject): Bridge? {
        var result: Bridge? = null
        val done = CountDownLatch(1)
        runOnUiThread {
            try { result = openOnMain(windowId, spec) } finally { done.countDown() }
        }
        done.await()
        return result
    }

    private fun openOnMain(windowId: String, spec: JSONObject): Bridge {
        val display = if (spec.optString("display") == "main") null else secondDisplay()
        if (display != null) {
            try {
                return present(windowId, display, spec.optDouble("h", 0.0))
            } catch (e: WindowManager.InvalidDisplayException) {
                Log.w(TAG, "display ${display.displayId} takes no window: ${e.message}")
            }
        }
        val view = PhonoView(this, windowId)
        touchOnly(view, windowId)
        root.addView(view, LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT,
            px(spec.optDouble("h", 200.0))))
        Log.i(TAG, "window $windowId docked under the main one")
        return Bridge(this, view, onClose = { root.removeView(view) }, onResize = { h ->
            view.layoutParams = view.layoutParams.apply { height = px(h) }
        })
    }

    private fun present(windowId: String, display: Display, h: Double): Bridge {
        val p = Presentation(this, display)
        // Keys and the gamepad stay with the top screen's window, whichever
        // screen was touched last.
        p.window?.addFlags(WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE)
        val view = PhonoView(p.context, windowId)
        if (h > 0) view.heightDp = h * 1.001      // the rows asked for, not one less by rounding
        touchOnly(view, windowId)
        p.setContentView(view)
        p.show()
        p.window?.let { fullscreen(it) }
        presentations += p
        Log.i(TAG, "window $windowId on display ${display.displayId} (${display.name})")
        return Bridge(this, view, onClose = { p.dismiss(); presentations -= p })
    }

    private fun touchOnly(view: PhonoView, windowId: String) {
        view.isFocusable = false
        view.isFocusableInTouchMode = false
        deliverTo(view, windowId)
    }

    private fun px(dp: Double) = kotlin.math.ceil(dp * resources.displayMetrics.density).toInt().coerceAtLeast(1)

    private fun here(): Display =
        (if (Build.VERSION.SDK_INT >= 30) display else null)
            ?: getSystemService(DisplayManager::class.java).getDisplay(Display.DEFAULT_DISPLAY)

    /** The other screen, or null: none, or `--ez single true` (to try the
     *  one-screen layout on a two-screen device). */
    private fun secondDisplay(): Display? {
        if (intent.getBooleanExtra("single", false)) return null
        val dm = getSystemService(Context.DISPLAY_SERVICE) as DisplayManager
        return dm.getDisplays(DisplayManager.DISPLAY_CATEGORY_PRESENTATION)
            .firstOrNull { it.displayId != here().displayId }
    }

    /** PuiKit's screen_frames(): each screen's size in dp, this one first. */
    private fun reportScreens() {
        val screens = JSONArray()
        for (d in listOfNotNull(here(), secondDisplay())) {
            val m = DisplayMetrics()
            @Suppress("DEPRECATION") d.getRealMetrics(m)
            screens.put(JSONArray().put(m.widthPixels / m.density.toDouble()).put(m.heightPixels / m.density.toDouble()))
        }
        top.deliver?.invoke(JSONObject().put("type", "displays").put("screens", screens).toString())
    }

    private fun fullscreen(w: Window) {
        w.setDecorFitsSystemWindows(false)
        w.insetsController?.let {
            it.hide(WindowInsets.Type.systemBars())
            it.systemBarsBehavior = WindowInsetsController.BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE
        }
    }

    // --- lifecycle ---------------------------------------------------------------

    @Deprecated("API < 33 path; 33+ uses OnBackInvokedDispatcher")
    override fun onBackPressed() { moveTaskToBack(true) }

    override fun onWindowFocusChanged(hasFocus: Boolean) {
        super.onWindowFocusChanged(hasFocus)
        if (hasFocus) fullscreen(window)
    }

    override fun onStart() {
        super.onStart()
        top.deliver?.invoke("""{"type":"visibility","visible":true}""")
        presentations.forEach { it.show() }
    }

    /** Out of sight: Python saves the song and stops the sound, and the other
     *  screen is Android's meanwhile. */
    override fun onStop() {
        top.deliver?.invoke("""{"type":"visibility","visible":false}""")
        presentations.forEach { it.hide() }
        super.onStop()
    }

    override fun onDestroy() {
        presentations.forEach { it.dismiss() }
        top.releaseScene()
        Python.getInstance().getModule("phonolite_main").callAttr("quit")
        pyInput.shutdown()
        super.onDestroy()
        // main() has returned: end the process too, or the next launch would
        // run it again in an interpreter holding the last run's state.
        if (quitting) android.os.Process.killProcess(android.os.Process.myPid())
    }

    companion object {
        const val TAG = "Phonolite"
        private const val SAVE_AS = 1
    }
}
