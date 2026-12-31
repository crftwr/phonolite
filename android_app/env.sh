# Source this file (do not run it): the self-contained Android dev environment.
#   source android_app/env.sh
# Everything lives under $ANDROID_DEV_ROOT, the same directory and layout XeFM's
# android_app/ uses, so the two projects share one toolchain.

export ANDROID_DEV_ROOT="${ANDROID_DEV_ROOT:-$HOME/android-dev}"

export JAVA_HOME="$ANDROID_DEV_ROOT/jdk/Contents/Home"
export ANDROID_HOME="$ANDROID_DEV_ROOT/sdk"
export ANDROID_SDK_ROOT="$ANDROID_HOME"
export ANDROID_USER_HOME="$ANDROID_DEV_ROOT/user"
export ANDROID_EMULATOR_HOME="$ANDROID_USER_HOME"
export ANDROID_AVD_HOME="$ANDROID_USER_HOME/avd"
export GRADLE_USER_HOME="$ANDROID_DEV_ROOT/gradle"

export PATH="$JAVA_HOME/bin:$ANDROID_HOME/cmdline-tools/latest/bin:$ANDROID_HOME/platform-tools:$ANDROID_HOME/emulator:$PATH"

export PHONO_NDK_VERSION="${PHONO_NDK_VERSION:-29.0.14206865}"
export ANDROID_NDK_HOME="$ANDROID_HOME/ndk/$PHONO_NDK_VERSION"
# Build-time Python for Chaquopy (must match the app's Python minor version)
export PHONO_BUILD_PYTHON="${PHONO_BUILD_PYTHON:-$ANDROID_DEV_ROOT/python313/bin/python3.13}"
