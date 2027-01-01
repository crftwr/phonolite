# CLAUDE.md

Phonolite is a two-screen tracker (LSDj/M8 style) for the Retroid Pocket Duo: a Python UI on PuiKit, and a C audio engine loaded through ctypes. It is developed on macOS, where two windows stand in for the two screens, and runs on Android (`android_app/`). See [README.md](README.md) for controls, the architecture diagram and what the Duo port still needs.

## Commands

```sh
make venv          # once: .venv, PuiKit, phonolite (editable), engine
make run           # SONG=songs/01_night_drive.json, ARGS="--period 64"
make run-null      # no sound, real-time clock
make test          # everything; or make test-engine / make test-ui
make engine        # rebuild the C library if its source changed
make android-apk   # the signed APK of a release (android_app/README.md, "Release")
make android-aab   # the same build for Google Play
make android       # the APK; then make android-emulator, make android-run (android_app/README.md)
```

- Make targets always use `.venv/bin/python`; there is no fallback to the system Python.
- The tests are plain scripts, not pytest: each file's `__main__` runs every `test_*` function in it. To run one test: `.venv/bin/python -c "import sys; sys.path.insert(0, 'tests'); import test_ui as t; t.test_every_screen_draws()"`.
- The tests need no display or sound card (memory backend, null audio device). Some run in real time and assert on latency. `test_realtime_null_device_clock` fails now and then (its minimum latency can come out slightly below 0), so rerun it before suspecting a change.
- To work against a local PuiKit checkout, set `PUIKIT_DIR` in `Makefile.local` (gitignored).

## Layout

| Path | Role |
|---|---|
| `engine/phono_engine.{c,h}` | Synth, sequencer, command queue, clock. Runs on the audio thread |
| `phonolite/engine.py` | ctypes bridge; also builds the library |
| `phonolite/model.py` | `Song`, `Step`, `Instrument`, JSON load/save, demo song |
| `phonolite/library.py` | `Library`: the song files the SONGS screen lists, bundled ones included |
| `phonolite/export.py` | `Export`: the song as a WAV file, by an engine and a thread of its own; `bars_once` follows `advance` and `join_tracks` in the engine, so change both together |
| `phonolite/sync.py` | `AVSync`: which audio frame is heard when a video frame is seen |
| `phonolite/app.py` | `Tracker` (state and input actions), `App` (windows, frame pump), `main` |
| `phonolite/ui.py` | `TopView` (display only) and `BottomView` (editor) |
| `phonolite/shell.py` | `Shell`: the bars around the bottom screen, the MORE / MENU / HELP sheets, and `KEYS`, the shortcut shown for each action |
| `phonolite/naming.py` | `Naming`: a name being typed (track, instrument, song), on the "name" sheet of `shell.py`. Not the system's keyboard: the Duo's bottom window takes no focus |
| `phonolite/buttons.py` | `Buttons`: where the pad's A sits and which button is OK, asked once by pressing |
| `phonolite/pads.py` | `Pads`: the touch pads of the edit screens (PICK / DRAW, INST's sliders) |
| `phonolite/live.py` | `LivePads`: the KEYS, DRUMS, FX and MIX screens; `Live`: the effects and faders set there |
| `phonolite/now.py` | `NowPlaying`: each track's note and effects as heard; follows `trigger_step` in the engine, so change both together |
| `phonolite/visual.py` | The sound visualizer behind the top screen: what its pictures are told each frame |
| `phonolite/scenes.py` | Its pictures: a PuiKit render graph each, all fed by the same block (`FRAME`) |
| `android_app/` | Android: Kotlin shell (`MainActivity`, `PhonoView`), Python entry point, build scripts. Runs the same `phonolite` package |
| `docs/` | The product page, https://crftwr.github.io/phonolite/, in English and Japanese; change both together. Films stay out of git: the English one is on YouTube, the Japanese one (`docs/video/`) a file of a GitHub Release, which `.github/workflows/pages.yml` fetches |

## Rules that keep the timing right

- **Never call Python from the audio thread.** In the callback path, do not allocate, lock or do I/O either.
- **Commands have one producer.** Only the UI thread may call the setters and `phono_send()`.
- **The audio clock is the master.** Do not derive the play position from a UI timer; use the engine's frame-stamped steps through `AVSync`.
- **Take input time first.** `Tracker.handle` reads `engine.now_ns()` before anything else, and notes are queued before drawing. Do not use `time.monotonic_ns()` for input.
- **Edit songs through `Song.set_*`**, which also updates the engine. Writing to `song.phrases` and the like directly leaves the engine out of date until `push_all()`.

## Things to keep in step

- The structs, constants, command numbers and function signatures in `phono_engine.h` are repeated by hand in `phonolite/engine.py`. A mismatch corrupts data silently, so change both together.
- Everything must be reachable by touch: a new `Tracker.on_*` action needs a button in `shell.py`, and its shortcut both in `app.logical` and in `shell.KEYS` (`test_everything_is_a_touch_away` compares them).
- The note lengths of REPEAT, GATE and ECHO are `*_STEPS` in `phono_engine.c` and named in `live.FX_AXES`.
- `PhonoView.kt` draws only the PuiKit ops Phonolite uses. A widget that draws others logs `op not drawn` on Android; add the op there.
- On Android a shader comes only from the bundle `android_app/make_shader_bundle.py` makes from `scenes.SCENES`; a graph kept elsewhere must be compiled there too. Shader function names must not be Metal's (`level` is). `SceneLayer.kt` draws only when a parameter changes, so a graph's built-in `time` stays 0.
- `songs/*.json` is generated. Edit `songs/make_songs.py` and rerun it with `.venv/bin/python` instead of editing the JSON.
- Do not modify `engine/miniaudio.h`; it is vendored.

## Naming

The project and package are `phonolite`. "Duo" in the docs and comments means the device. The C engine uses the short prefix `phono_` / `PHONO_` / `Phono`, and its library is `libphono`.
