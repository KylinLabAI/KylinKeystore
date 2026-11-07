#!/bin/sh
# Run the Android Kotlin sample's E2E-23 instrumented test.
#
#   KYLINKEYSTORE_ANDROID_LIB  directory holding libkylinkeystore.so
#                              (default: the build.py android-arm64 stage)
#   KYLINKEYSTORE_ANDROID_ABI  ABI folder inside the APK (default arm64-v8a;
#                              pass x86_64 when the attached emulator is x86_64)
#
# Requires an attached device/emulator (`adb devices`), JDK 17 and Gradle.
set -eu

HERE=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
REPO=$(CDPATH= cd -- "$HERE/../../.." && pwd)
SLICE=${KYLINKEYSTORE_ANDROID_LIB:-$REPO/build/android-arm64/release/stage/core/lib}

if [ ! -f "$SLICE/libkylinkeystore.so" ]; then
  echo "missing $SLICE/libkylinkeystore.so" >&2
  echo "run: python3 scripts/build.py build --platform android-arm64 --lang rust" >&2
  exit 2
fi

if ! adb devices | grep -q "device$"; then
  echo "no Android device/emulator attached (adb devices)" >&2
  exit 2
fi

cd "$HERE"
KYLINKEYSTORE_ANDROID_LIB="$SLICE" ./gradlew --no-daemon \
  :app:assembleDebug :app:assembleDebugAndroidTest

adb install -r app/build/outputs/apk/debug/app-debug.apk
adb install -r app/build/outputs/apk/androidTest/debug/app-debug-androidTest.apk

LOG_DIR=${TMPDIR:-/tmp}/kylinkeystore
LOG=$LOG_DIR/android-kotlin-instrumentation.log
mkdir -p "$LOG_DIR"

# System.out from the instrumentation goes to logcat (tag `System.out`), not
# to `am instrument`'s status stream, so collect it explicitly. logcat flushes
# asynchronously, so poll briefly instead of reading it once.
adb logcat -c
adb shell am instrument -w -r \
  ai.kylinlab.sampleandroidkotlin.test/androidx.test.runner.AndroidJUnitRunner \
  > "$LOG" 2>&1 || true

attempt=0
while [ "$attempt" -lt 15 ]; do
  adb logcat -d -v brief | grep -a "E2E-23" >> "$LOG" || true
  if grep -q "case=E2E-23 result=pass reason=ok" "$LOG"; then
    break
  fi
  attempt=$((attempt + 1))
  sleep 1
done

# A run that reports FAILURES!!! (or never reaches `OK (1 test)`) is a real
# failure even if the case line was printed before a later assertion.
grep -q "OK (1 test)" "$LOG"
grep -q "case=E2E-23 result=pass reason=ok" "$LOG"
# Surface the result line once (the log can hold it twice: instrument stream
# plus logcat dump); `test/runners/e2e.py` parses the subprocess stdout.
grep -a -m1 "case=E2E-23" "$LOG"
