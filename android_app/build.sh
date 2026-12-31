#!/bin/bash
# Build the Android app: bash android_app/build.sh [debug|release|bundle]
#   -> android_app/build/outputs/apk/<variant>/, or for bundle, the AAB Google
#   Play takes, build/outputs/bundle/release/ (release and bundle are signed with
#   the key keystore.properties names; without one they come out unsigned)
# Stages into android_app/build/stage/ what the Gradle build reads, then runs it:
#   jniLibs/<abi>/libphono.so   engine/phono_engine.c, built with the NDK
#   python/                     phonolite, PuiKit (PUIKIT_SRC; default: the one
#                               .venv imports) and songs/*.json (phonolite_songs),
#                               and phonolite/THIRD_PARTY_NOTICES.txt, the
#                               licenses of all the APK bundles
# Needs install_toolchain.sh and `make venv` first.
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$HERE/.." && pwd)"
source "$HERE/env.sh"

VARIANT="${1:-debug}"
case "$VARIANT" in
    debug) TASK=assembleDebug ;;
    release) TASK=assembleRelease ;;
    bundle) TASK=bundleRelease ;;
    *) echo "usage: build.sh [debug|release|bundle]" >&2; exit 2 ;;
esac

STAGE="$HERE/build/stage"
TC="$(echo "$ANDROID_NDK_HOME"/toolchains/llvm/prebuilt/*/bin)"
[ -x "$TC/clang" ] || { echo "no NDK at $ANDROID_NDK_HOME: run android_app/install_toolchain.sh" >&2; exit 1; }

# The engine. miniaudio opens AAudio at run time; the engine's own calls (its
# buffer size and timestamps) link it. 16 KB-aligned segments: Android's page-size rule since API 35.
rm -rf "$STAGE"
for abi in arm64-v8a:aarch64 x86_64:x86_64; do
    out="$STAGE/jniLibs/${abi%%:*}"
    mkdir -p "$out"
    "$TC/clang" --target="${abi##*:}-linux-android29" -O2 -std=gnu11 -fPIC -fvisibility=hidden \
        -shared -Wl,-soname,libphono.so -Wl,-z,max-page-size=16384 -Wl,--no-undefined -s \
        -o "$out/libphono.so" "$ROOT/engine/phono_engine.c" -laaudio -lm -ldl
done

if [ -z "${PUIKIT_SRC:-}" ]; then
    PUIKIT_SRC="$("$ROOT/.venv/bin/python" -c 'import os, puikit; print(os.path.dirname(puikit.__file__))')" \
        || { echo "no puikit in .venv: run make venv, or set PUIKIT_SRC to a puikit package directory" >&2; exit 1; }
fi
[ -f "$PUIKIT_SRC/__init__.py" ] || { echo "PUIKIT_SRC is not a puikit package: $PUIKIT_SRC" >&2; exit 1; }

PY="$STAGE/python"
mkdir -p "$PY/phonolite_songs"
rsync -a --exclude __pycache__ "$ROOT/phonolite/" "$PY/phonolite/"
rsync -a --exclude __pycache__ "$PUIKIT_SRC/" "$PY/puikit/"
# The visualizer's shader, translated to GL ES: the device has no shader tools.
PYTHONPATH="$(dirname "$PUIKIT_SRC")" "$ROOT/.venv/bin/python" "$HERE/make_shader_bundle.py" "$PY/phonolite/shaders.zip"
cp "$ROOT"/songs/*.json "$PY/phonolite_songs/"
touch "$PY/phonolite_songs/__init__.py"

# The licenses of what the APK bundles. A component added to it needs a line here.
LICENSES="$HERE/licenses"
MINIAUDIO_LICENSE="$STAGE/miniaudio-LICENSE.txt"
sed -n '/^This software is available as a choice of the following licenses/,/^\*\/$/p' "$ROOT/engine/miniaudio.h" | sed '$d' > "$MINIAUDIO_LICENSE"
NOTICES="$PY/phonolite/THIRD_PARTY_NOTICES.txt"
echo "Phonolite for Android bundles the components below, each under its own license." > "$NOTICES"
notice() {   # <name (license)> <file>
    [ -s "$2" ] || { echo "no license text for $1: $2" >&2; exit 1; }
    printf '\n%s\n%s\n%s\n\n' "$(printf '=%.0s' {1..78})" "$1" "$(printf '=%.0s' {1..78})" >> "$NOTICES"
    cat "$2" >> "$NOTICES"
}
notice "Phonolite (MIT License)" "$ROOT/LICENSE"
notice "PuiKit (MIT License)" "$(dirname "$PUIKIT_SRC")/LICENSE"
notice "Noto Sans and Noto Sans Mono, PuiKit's fonts (SIL Open Font License 1.1)" "$PUIKIT_SRC/fonts/OFL.txt"
notice "Noto Sans CJK, PuiKit's fonts (SIL Open Font License 1.1)" "$PUIKIT_SRC/fonts/OFL-CJK.txt"
notice "miniaudio (public domain or MIT No Attribution)" "$MINIAUDIO_LICENSE"
notice "Python 3.13 interpreter and standard library (Python Software Foundation License)" "$ANDROID_DEV_ROOT/python313/lib/python3.13/LICENSE.txt"
notice "Chaquopy runtime (MIT License)" "$LICENSES/chaquopy-LICENSE.txt"
notice "Kotlin standard library (Apache License 2.0)" "$LICENSES/kotlin-LICENSE.txt"
notice "OpenSSL, in Python's ssl and hashlib (Apache License 2.0)" "$LICENSES/openssl-LICENSE.txt"
notice "libffi, in Python's ctypes (MIT License)" "$LICENSES/libffi-LICENSE.txt"
notice "liblzma (XZ Utils), in Python's lzma (0BSD)" "$LICENSES/xz-COPYING.txt"
notice "libbzip2, in Python's bz2 (bzip2 License)" "$LICENSES/bzip2-LICENSE.txt"
notice "SQLite, in Python's sqlite3 (public domain)" "$LICENSES/sqlite-NOTICE.txt"
echo "staged: libphono, phonolite, songs, puikit ($PUIKIT_SRC)"

cd "$HERE"
./gradlew "$TASK" --console=plain -q
if [ "$VARIANT" = bundle ]; then
    ls "$HERE/build/outputs/bundle/release/"*.aab
else
    ls "$HERE/build/outputs/apk/$VARIANT/"*.apk
fi
