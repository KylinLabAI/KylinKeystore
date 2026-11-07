#!/bin/sh
# Run the Android Dart (Flutter) sample's E2E-23 integration test on a device.
#
# Stage the `libkylinkeystore.so` slice where the plugin's stageCore task
# expects it (`KYLINKEYSTORE_ANDROID_LIB`), then drive the real app with
# `flutter test integration_test` against the attached emulator/device.
set -eu

HERE=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
REPO=$(CDPATH= cd -- "$HERE/../../.." && pwd)
SLICE=${KYLINKEYSTORE_ANDROID_LIB:-$REPO/build/android-arm64/release/stage/core/lib}

if [ ! -f "$SLICE/libkylinkeystore.so" ]; then
  echo "missing $SLICE/libkylinkeystore.so" >&2
  echo "run: python3 scripts/build.py build --platform android-arm64 --lang rust" >&2
  exit 2
fi

DEVICE=$(adb devices | awk '/\tdevice$/ {print $1; exit}')
if [ "${DEVICE:-}" = "" ]; then
  echo "no Android device/emulator attached (adb devices)" >&2
  exit 2
fi

cd "$HERE"
flutter pub get
# Pass the file explicitly: `flutter test integration_test` (directory form)
# reports "No tests were found" on Flutter 3.44. The test asserts the rendered
# `E2E-23 PASS 7/7` line and prints it, so `test/runners/e2e.py` reads the exact
# case count; a non-zero exit fails the case.
KYLINKEYSTORE_ANDROID_LIB="$SLICE" flutter test integration_test/mobile_smoke_test.dart -d "$DEVICE"
