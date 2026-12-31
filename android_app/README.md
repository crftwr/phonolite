# Phonolite on Android

The same `phonolite` package the desktop runs, on CPython (Chaquopy) and PuiKit's Android backend. The design and the scripts follow XeFM's `android_app/`, cut down to what Phonolite needs.

```
puikit-ui thread (Python)              phono-draw thread          audio thread (C)
 Tracker, TopView, BottomView ─ JSON ─▶ PhonoView ×2 (Canvas)      libphono.so ─▶ AAudio
      ▲                                                                ▲
      └── py-input thread ◀── keys, gamepad, touch (main thread)       └── ctypes, from puikit-ui
```

- **Top screen**: `MainActivity`'s own view. It keeps the keys and the gamepad.
- **Bottom screen**: a `Presentation` on the second display, touch only. With one screen it is docked under the top one, and the text gets small.
- **Font**: fitted to the top screen (`App.fit_font`). The bottom view is scaled so that it holds its 24 rows (`PhonoView.heightDp`), and its columns spread over the width.
- **Sound visualizer** (L1 + SELECT, or start with `--es visual tunnel`): PuiKit sends the render graph and, each frame, its parameters. `SceneLayer` runs it with OpenGL ES 3 on a thread of its own, into a layer under the top view, which then paints no black. `RenderGraph.kt` is XeFM's. The device cannot compile shaders, so `build.sh` puts them in the APK translated.
- **Out of sight** (Home, Back, another app): the song is saved, playback stops and the audio device is let go. Coming back opens the device again, stopped.
- **Songs**: chosen on the SONGS screen (L2 + START), or with `--es song <name>`. A sample song is copied to `files/songs/` when first opened, and edits are saved to the copy; new songs go there too. `files/song.phonolite.json` is the demo song at first. The app starts with the song that was open last (`files/last_song`).

## Scripts

Everything installs under `$ANDROID_DEV_ROOT` (default `~/android-dev`), the directory XeFM uses too. macOS on Apple Silicon only.

| Script | Does |
|---|---|
| `install_toolchain.sh` | JDK, SDK, NDK, emulator and build Python; safe to re-run. It accepts the Android SDK licenses for you |
| `make_avd.sh` | Creates the emulator `phonolite-duo`: 1920x1080 over 1280x960. Running it again wipes the emulator's data |
| `run_emulator.sh [args]` | Boots it. `-no-window` keeps it off the desktop, and your typing out of it |
| `build.sh [debug\|release]` | Builds `libphono.so` with the NDK, stages the Python packages and runs Gradle. A release APK is signed if there is a key (below) |
| `release_apk.sh` | Builds the signed APK a release attaches (`make android-apk`) |
| `make_shader_bundle.py <out>` | Translates the visualizer's shaders to GLSL ES; `build.sh` runs it. Needs `brew install glslang spirv-cross` |
| `run_app.sh [song] [wait_s]` | Installs the debug APK, starts it and prints its log. With several devices attached, set `ANDROID_SERIAL`. `AM_EXTRA="--ez single true"` tries the one-screen layout |
| `screenshot.sh <name>` | Both screens, to `build/shots/` (`adb screencap` cannot reach the second one) |

PuiKit comes from `.venv`; `PUIKIT_SRC` names another package directory.

## Release

1. Set the version in `pyproject.toml` and in `docs/_config.yml` (the product page's download buttons), and commit.
2. `make test`, then `make android-apk`: `build/Phonolite-<version>-android.apk`, with PuiKit from PyPI, and `build/THIRD_PARTY_NOTICES.txt`, the licenses of what it bundles (also inside the APK).
3. Try the APK, then tag `v<version>`, push, and attach both files: `gh release create v<version> android_app/build/Phonolite-<version>-android.apk android_app/build/THIRD_PARTY_NOTICES.txt`.

The signing key is named in `android_app/keystore.properties` (gitignored), or in the file `PHONO_KEYSTORE_PROPERTIES` points at:

```properties
storeFile=/Users/you/keys/phonolite-android.jks
storePassword=...
keyAlias=phonolite
keyPassword=...
```

Android installs an update only over an app signed with the same key, so keep a backup of the `.jks` and its passwords outside this machine.

## Google Play

`make android-aab` builds what Play takes. `play/listing/` has the store's texts, English and Japanese; `play/graphics/` (not in git) the icon, the feature graphic and the screenshots. A new personal developer account needs a closed test with 12 testers, opted in for 14 days in a row, before production.

Before the first upload, make the app's signing key the one in `keystore.properties` (**App integrity > App signing > Change app signing key**, with the `pepk.jar` and the `.pem` the page gives), so that the APK from GitHub and the app from Play update each other:

```sh
java -jar pepk.jar --keystore=$HOME/keys/phonolite-android.jks --alias=phonolite \
    --output=phonolite-play-key.zip --include-cert --rsa-aes-encryption --encryption-key-path=encryption_public_key.pem
```

The forms: no login, no ads, no advertising ID, no data collected or shared, no permissions. Category Music & Audio, privacy policy https://crftwr.github.io/phonolite/privacy.html (keep it true when a permission is added). Target age 18 and over only. Content rating: "All other app types", every question No. AI asset declaration: no labels (the pictures are a photo and real screenshots, none generated). The store's contact is the developer's email and the product page.

The closed test is the Alpha track, in every country. Its testers are the Google Group `phonolite-testers@googlegroups.com`, which anyone can join and whose members only the owner sees. `docs/test.md` and `docs/test.ja.md` tell testers how to join.

## Driving it from a shell

```sh
source android_app/env.sh
adb shell input gamepad keyevent KEYCODE_BUTTON_START                      # play
adb shell input gamepad keycombination KEYCODE_BUTTON_R1 KEYCODE_DPAD_UP   # R1 + up
adb shell input -d 2 tap 90 420                                            # touch the bottom screen
adb shell setprop log.tag.PhonoPerf DEBUG                                  # log frames a second
adb emu screenrecord start --time-limit 10 "$PWD/rec.webm"                 # video, with the sound
```

## Not done yet

- On a Retroid Pocket Duo (Android 16) 1.0.1 starts, with the top view on the top screen and the editor on the bottom one. Sound, touch and the buttons are still to be checked there.
- Songs cannot be renamed or deleted on the device.
- The emulator's audio latency (about 115 ms) says nothing about the device's.
