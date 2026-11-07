#!/usr/bin/env bash
# Stage the iOS slice next to the Xcode project, then generate and build the app.
#
# Run on macOS with Xcode installed:
#   bash stage.sh
#   open sampleIOSSwiftTest.xcodeproj   # or:
#   xcodebuild -project sampleIOSSwiftTest.xcodeproj -scheme sampleIOSSwiftTest \
#              -sdk iphonesimulator -destination 'platform=iOS Simulator,name=iPhone 17' build
#
# `run.sh` does the same staging and then executes the E2E-23 XCTest.
set -euo pipefail

here="$(cd "$(dirname "$0")" && pwd)"
root="$here/../../.."
slice="${KYLINKEYSTORE_IOS_SLICE:-$root/build/ios-arm64/release/stage/core}"

if [[ ! -f "$slice/lib/KylinKeystore.xcframework/Info.plist" ]]; then
  echo "missing $slice/lib/KylinKeystore.xcframework" >&2
  echo "run: python3 scripts/build.py build --platform ios-arm64 --lang rust" >&2
  exit 2
fi

# project.yml links the xcframework, so it must carry a simulator slice; an
# archive-only slice would fail late with "build input not found".
if ! plutil -p "$slice/lib/KylinKeystore.xcframework/Info.plist" \
    | grep -q "simulator"; then
  echo "xcframework has no simulator slice: $slice/lib/KylinKeystore.xcframework" >&2
  echo "rebuild on macOS with Xcode so both simulator slices are produced" >&2
  exit 2
fi

rm -rf "$here/vendor"
mkdir -p "$here/vendor/include" "$here/vendor/lib"
cp "$slice/include/kylinkeystore.h" "$here/vendor/include/"
# The xcframework carries a device slice and a lipo'd simulator slice, so the
# project builds for the simulator and for a device without editing settings.
cp -R "$slice/lib/KylinKeystore.xcframework" "$here/vendor/lib/"

if command -v xcodegen >/dev/null 2>&1; then
  xcodegen generate --spec "$here/project.yml"
else
  echo "xcodegen not installed: create the Xcode project once from project.yml" >&2
  exit 2
fi
