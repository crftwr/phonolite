#!/bin/bash
# Install the built debug APK on the running emulator or device, start it and
# print its log:
#   bash android_app/run_app.sh [song] [wait_s]
# song: a bundled one by file name (01_night_drive.json); without it the app
# opens the song it autosaves. ANDROID_SERIAL picks the device when several are attached.
# More `am start` options in AM_EXTRA, e.g.
# AM_EXTRA="--ez single true" lays out as if there were no second screen.
set -uo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
source "$HERE/env.sh"

SONG="$(basename "${1:-}")"
WAIT="${2:-6}"
PKG=io.github.crftwr.phonolite.debug
APK="$HERE/build/outputs/apk/debug/Phonolite-debug.apk"
[ -f "$APK" ] || { echo "no APK: run android_app/build.sh first" >&2; exit 1; }

if [ -z "${ANDROID_SERIAL:-}" ] && [ "$(adb devices | grep -c 'device$')" -gt 1 ]; then
    echo "several devices: set ANDROID_SERIAL to one of these" >&2
    adb devices -l | tail -n +2 >&2
    exit 1
fi
adb install -r "$APK" | tail -1 || exit 1
adb shell am force-stop "$PKG"
adb logcat -c
# shellcheck disable=SC2086
adb shell am start -W -n "$PKG/io.github.crftwr.phonolite.MainActivity" ${SONG:+--es song "$SONG"} ${AM_EXTRA:-} | grep -E 'TotalTime|Error'
sleep "$WAIT"
adb logcat -d -s 'Phonolite:*' 'AndroidRuntime:E' 'python.stderr:*' 'python.stdout:*' | grep -v beginning | cut -c34-
