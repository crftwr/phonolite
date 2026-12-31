#!/bin/bash
# Create an AVD shaped like the Retroid Pocket Duo, as Phonolite sees it:
#   display 0 (top):    1920x1080 (16:9), 400 dpi
#   display 1 (bottom): 1280x960 (4:3), 400 dpi
#   bash android_app/make_avd.sh        (recreates it: its data is wiped)
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
source "$HERE/env.sh"

API="${PHONO_API:-36}"
NAME="${PHONO_AVD:-phonolite-duo}"

# medium_tablet: a base profile without a camera cutout; its size is overridden.
echo no | avdmanager create avd --force -n "$NAME" \
    -k "system-images;android-$API;google_apis;arm64-v8a" -d medium_tablet

CFG="$ANDROID_AVD_HOME/$NAME.avd/config.ini"
python3 - "$CFG" <<'PY'
import sys
path = sys.argv[1]
want = {
    "hw.lcd.width": "1920", "hw.lcd.height": "1080", "hw.lcd.density": "400",
    "hw.initialOrientation": "landscape",
    "hw.display1.width": "1280", "hw.display1.height": "960",
    "hw.display1.density": "400", "hw.display1.flag": "0",
    "hw.display1.xOffset": "-1", "hw.display1.yOffset": "-1",
    "hw.keyboard": "yes", "hw.gpu.enabled": "yes", "hw.gpu.mode": "host",
    "hw.audioOutput": "yes", "hw.ramSize": "4096",
    "skin.dynamic": "yes", "showDeviceFrame": "no",
}
lines = [l for l in open(path).read().splitlines()
         if l.split("=", 1)[0].strip() not in want
         and not l.startswith(("skin.name", "skin.path"))]
lines += [f"{k}={v}" for k, v in want.items()]
open(path, "w").write("\n".join(lines) + "\n")
PY
echo "AVD $NAME at $ANDROID_AVD_HOME/$NAME.avd"
