#!/bin/bash
# Build the Android app: bash android_app/build.sh [debug|release]
#   -> android_app/build/outputs/apk/<variant>/ (a release APK comes out unsigned)
# Stages into android_app/build/stage/ what the Gradle build reads, then runs it:
#   jniLibs/<abi>/libphono.so   engine/phono_engine.c, built with the NDK
#   python/                     phonolite, PuiKit (PUIKIT_SRC; default: the one
#                               .venv imports) and songs/*.json (phonolite_songs)
# Needs install_toolchain.sh and `make venv` first.
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$HERE/.." && pwd)"
source "$HERE/env.sh"

VARIANT="${1:-debug}"
case "$VARIANT" in
    debug) TASK=assembleDebug ;;
    release) TASK=assembleRelease ;;
    *) echo "usage: build.sh [debug|release]" >&2; exit 2 ;;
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
echo "staged: libphono, phonolite, songs, puikit ($PUIKIT_SRC)"

cd "$HERE"
./gradlew "$TASK" --console=plain -q
ls "$HERE/build/outputs/apk/$VARIANT/"*.apk
