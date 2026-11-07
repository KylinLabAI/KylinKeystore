#!/usr/bin/env bash
# Run the iOS Swift sample's E2E-23 smoke on a simulator.
#
#   1. stage the packaged iOS slice (device + simulator xcframework) into vendor/;
#   2. generate the Xcode project from project.yml;
#   3. run the XCTest that drives the same in-process self-test as the GUI button.
#
# KYLINKEYSTORE_IOS_SLICE overrides the slice directory; the default is the
# `build.py` output for ios-arm64. Both the log and the derived data go to the
# system temp folder (the log lives outside DerivedData, which xcodebuild may
# purge and rewrite).
set -euo pipefail

HERE=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
SIM=${KYLINKEYSTORE_IOS_SIM:-"iPhone 17"}
TMP=${TMPDIR:-/tmp}
DERIVED=$TMP/kylinkeystore/ios-swift-derived
LOG_DIR=$TMP/kylinkeystore/logs
LOG=$LOG_DIR/ios-swift-e2e23.log
mkdir -p "$DERIVED" "$LOG_DIR"

# A missing simulator is a host-provisioning gap, not a test failure: exit 2 so
# `test/runners/e2e.py` records the case as skipped.
if ! xcrun simctl list devices available | grep -qE "^    $SIM \("; then
  echo "simulator '$SIM' not found (xcrun simctl list devices available)" >&2
  exit 2
fi

bash "$HERE/stage.sh"

xcodebuild test \
  -project "$HERE/sampleIOSSwiftTest.xcodeproj" \
  -scheme sampleIOSSwiftTest \
  -destination "platform=iOS Simulator,name=$SIM" \
  -derivedDataPath "$DERIVED" \
  2>&1 | tee "$LOG"

grep -q "case=E2E-23 result=pass reason=ok" "$LOG"
