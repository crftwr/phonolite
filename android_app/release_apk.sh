#!/bin/bash
# The APK a GitHub Release attaches: bash android_app/release_apk.sh [aab]
#   -> android_app/build/Phonolite-<version>-android.apk (with aab: .aab, the
#      same build for Google Play) and
#      android_app/build/THIRD_PARTY_NOTICES.txt
# What it adds to `build.sh release`:
#   - PuiKit from PyPI, at the version .venv imports: a local checkout may
#     carry unreleased changes.
#   - A signed file or nothing, its certificate's digest printed.
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$HERE/.." && pwd)"
source "$HERE/env.sh"
PYTHON="$ROOT/.venv/bin/python"
KIND="${1:-apk}"
case "$KIND" in apk|aab) ;; *) echo "usage: release_apk.sh [aab]" >&2; exit 2 ;; esac

KEYS="${PHONO_KEYSTORE_PROPERTIES:-$HERE/keystore.properties}"
[ -f "$KEYS" ] || { echo "no signing key: $KEYS is missing (android_app/README.md, \"Release\")" >&2; exit 1; }

VERSION="$(sed -n 's/^version = "\(.*\)"/\1/p' "$ROOT/pyproject.toml")"
PUIKIT_VERSION="$("$PYTHON" -c 'import puikit; print(puikit.__version__)')"
WORK="$HERE/build/release-puikit"
rm -rf "$WORK"
mkdir -p "$WORK/src"
"$PYTHON" -m pip download --quiet --no-deps --only-binary :all: --dest "$WORK" "puikit==$PUIKIT_VERSION"
"$PYTHON" -m zipfile -e "$WORK"/puikit-"$PUIKIT_VERSION"-*.whl "$WORK/src"
cp "$WORK/src/puikit-$PUIKIT_VERSION.dist-info/licenses/LICENSE" "$WORK/src/LICENSE"   # where build.sh looks

if [ "$KIND" = aab ]; then
    PUIKIT_SRC="$WORK/src/puikit" bash "$HERE/build.sh" bundle
    BUILT="$HERE/build/outputs/bundle/release/Phonolite-release.aab"
    keytool -printcert -jarfile "$BUILT" | grep -E '^[[:space:]]*(Owner|SHA256):' \
        || { echo "$BUILT is not signed" >&2; exit 1; }
else
    PUIKIT_SRC="$WORK/src/puikit" bash "$HERE/build.sh" release
    BUILT="$HERE/build/outputs/apk/release/Phonolite-release.apk"
    [ -f "$BUILT" ] || { echo "no signed APK at $BUILT" >&2; exit 1; }
    BUILD_TOOLS="$(ls -d "$ANDROID_HOME"/build-tools/* | sort -V | tail -1)"
    "$BUILD_TOOLS/apksigner" verify --print-certs "$BUILT" | grep -E 'Signer #1 certificate (DN|SHA-256)'
fi

OUT="$HERE/build/Phonolite-$VERSION-android.$KIND"
cp "$BUILT" "$OUT"
cp "$HERE/build/stage/python/phonolite/THIRD_PARTY_NOTICES.txt" "$HERE/build/THIRD_PARTY_NOTICES.txt"
echo "$OUT ($(du -h "$OUT" | cut -f1 | tr -d ' '), PuiKit $PUIKIT_VERSION)"
