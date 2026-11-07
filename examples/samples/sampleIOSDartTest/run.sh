#!/bin/sh
# Run the iOS Dart (Flutter) sample's E2E-23 integration test on a simulator.
#
# The core is statically linked: stage the `.xcframework` where the plugin
# podspec expects it (`wrappers/dart/flutter/ios/Frameworks/`, git-ignored),
# then drive the real app with `flutter test integration_test`.
set -eu

HERE=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
REPO=$(CDPATH= cd -- "$HERE/../../.." && pwd)
PLUGIN="$REPO/wrappers/dart/flutter"
SLICE="${KYLINKEYSTORE_IOS_SLICE:-$REPO/build/ios-arm64/release/stage/core}"
SIM=${KYLINKEYSTORE_IOS_SIM:-"iPhone 17"}

if [ ! -f "$SLICE/lib/KylinKeystore.xcframework/Info.plist" ]; then
  echo "missing $SLICE/lib/KylinKeystore.xcframework" >&2
  echo "run: python3 scripts/build.py build --platform ios-arm64 --lang rust" >&2
  exit 2
fi

for tool in xcrun xcodebuild pod flutter; do
  if ! command -v "$tool" >/dev/null 2>&1; then
    echo "missing tool: $tool" >&2
    exit 2
  fi
done

rm -rf "$PLUGIN/ios/Frameworks"
mkdir -p "$PLUGIN/ios/Frameworks"
cp -R "$SLICE/lib/KylinKeystore.xcframework" "$PLUGIN/ios/Frameworks/"

UDID=$(xcrun simctl list devices available \
  | grep -E "^    $SIM \(" \
  | head -1 \
  | sed -E 's/.*\(([0-9A-F-]{36})\).*/\1/')
if [ "${UDID:-}" = "" ]; then
  echo "simulator '$SIM' not found (xcrun simctl list devices available)" >&2
  exit 2
fi
xcrun simctl boot "$UDID" 2>/dev/null || true
xcrun simctl bootstatus "$UDID" -b

cd "$HERE"
flutter pub get
# `pod install` must re-run whenever the podspec or the staged xcframework
# changes; Flutter only re-installs when its own inputs differ.
(cd ios && pod install)
# Pass the file explicitly: `flutter test integration_test` (directory form)
# reports "No tests were found" on Flutter 3.44. The test asserts the rendered
# `E2E-23 PASS 7/7` line and prints it, so `test/runners/e2e.py` reads the exact
# case count; a non-zero exit fails the case.
flutter test integration_test/mobile_smoke_test.dart -d "$UDID"
