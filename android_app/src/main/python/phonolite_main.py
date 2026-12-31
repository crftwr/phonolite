"""The Android entry point: MainActivity calls run() on a Python thread of its
own, and deliver() with each input message. Everything else is the same
phonolite.app the desktop runs, on PuiKit's Android backend.
"""

import os
from pathlib import Path

from puikit.backends import android_backend

_app = None


def deliver(window, text):
    android_backend.deliver(text, None if window == "main" else window)


def quit():
    if _app is not None:
        _app.backend.quit()


def run(bridge, home, libdir, song=None, fps=60.0, visual=None):
    """``song``: a bundled song by file name. Without one, the song that was
    open last (the demo, the first time).
    ``visual``: a picture of the sound visualizer to start with ("tunnel")."""
    os.environ["PHONO_ENGINE_LIB"] = os.path.join(libdir, "libphono.so")
    os.environ["HOME"] = home
    os.chdir(home)
    android_backend.set_bridge(bridge)
    import phonolite_songs
    from phonolite import app
    from phonolite.library import Library

    def started(a):
        global _app
        _app = a

    home = Path(home)
    own = home / "song.phonolite.json"
    library = Library(home / "songs", bundled=Path(phonolite_songs.__file__).parent, extra=own, last=home / "last_song")
    if song:
        path = library.folder / Path(song).name
        if (library.bundled / path.name).exists():
            path = library.own(library.bundled / path.name)     # the user's copy: edits are saved there
    else:
        path = library.last_opened() or own
    args = [str(path), "--backend", "android", "--fps", str(fps)]
    app.main(args + (["--visual", visual] if visual else []), on_start=started, library=library,
             open_url=bridge.openUrl, hand_over=bridge.saveAs)


def saved(what):
    """What came of Bridge.saveAs, for the user to read."""
    if _app is not None:
        _app.t.handed = what
