"""The Android entry point: MainActivity calls run() on a Python thread of its
own, and deliver() with each input message. Everything else is the same
phonolite.app the desktop runs, on PuiKit's Android backend.
"""

import os
import shutil
from pathlib import Path

from puikit.backends import android_backend

_app = None


def deliver(window, text):
    android_backend.deliver(text, None if window == "main" else window)


def quit():
    if _app is not None:
        _app.backend.quit()


def run(bridge, home, libdir, song=None, fps=60.0, visual=None):
    """``song``: a bundled song by file name. Without one, the song that is
    saved whenever the app goes out of sight (the demo, the first time).
    ``visual``: a picture of the sound visualizer to start with ("tunnel")."""
    os.environ["PHONO_ENGINE_LIB"] = os.path.join(libdir, "libphono.so")
    os.environ["HOME"] = home
    os.chdir(home)
    android_backend.set_bridge(bridge)
    from phonolite import app

    def started(a):
        global _app
        _app = a

    path = _song_path(Path(home) / "songs", song) if song else Path(home) / "song.phonolite.json"
    args = [str(path), "--backend", "android", "--fps", str(fps)]
    app.main(args + (["--visual", visual] if visual else []), on_start=started)


def _song_path(folder, name):
    """The user's copy of a bundled song: edits are saved there."""
    import phonolite_songs
    folder.mkdir(exist_ok=True)
    path = folder / Path(name).name
    bundled = Path(phonolite_songs.__file__).parent / path.name
    if not path.exists() and bundled.exists():
        shutil.copy(bundled, path)
    return path
