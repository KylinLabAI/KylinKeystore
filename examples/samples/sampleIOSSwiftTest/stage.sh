#!/usr/bin/env bash
# Stage the iOS slice next to the Xcode project, then generate and build the app.
#
# Run on macOS with Xcode installed:
#   bash stage.sh
#   open sampleIOSSwiftTest.xcodeproj   # or:
#   xcodebuild -project sampleIOSSwiftTest.xcodeproj -scheme sampleIOSSwiftTest \
#              -sdk iphonesimulator -destination 'platform=iOS Simulator,name=iPhone 15' build
set -euo pipefail

here="$(cd "$(dirname "$0")" && pwd)"
root="$here/../../.."
slice="$root/build/ios-arm64/release/stage/core"

if [[ ! -f "$slice/lib/libkylinkeystore.a" ]]; then
  echo "missing $slice/lib/libkylinkeystore.a" >&2
  echo "run: python3 scripts/build.py build --platform ios-arm64 --lang rust" >&2
  exit 1
fi

# project.yml links the xcframework (its simulator slice is required for an
# `-sdk iphonesimulator` build), so an archive-only slice cannot produce a
# buildable project — fail here instead of at a late "build input not found".
if [[ ! -d "$slice/lib/KylinKeystore.xcframework" ]]; then
  echo "missing $slice/lib/KylinKeystore.xcframework (needed by project.yml)" >&2
  echo "rebuild on macOS with Xcode so both simulator slices are produced" >&2
  exit 1
fi

rm -rf "$here/vendor"
mkdir -p "$here/vendor/lib" "$here/vendor/include"
cp "$slice/lib/libkylinkeystore.a" "$here/vendor/lib/"
cp "$slice/include/kylinkeystore.h" "$here/vendor/include/"
cp -R "$slice/lib/KylinKeystore.xcframework" "$here/vendor/lib/"

if command -v xcodegen >/dev/null 2>&1; then
  xcodegen generate --spec "$here/project.yml"
else
  echo "xcodegen not installed: create the Xcode project once from project.yml" >&2
fi
