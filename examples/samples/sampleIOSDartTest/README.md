# sample_ios_dart_test

Flutter + Dart FFI sample for KylinKeystore on iOS. The UI stores a value in the
iOS Keychain through the `kylinkeystore_flutter` plugin, and the "Run self-test
(E2E-23)" button executes the plan's mobile smoke checks (set/get/exists/delete,
missing-key error, name/backend parity). Results show only name, byte length and
a SHA-256 prefix — never the secret.

## Build and run

```bash
python3 scripts/build.py build --platform ios-arm64 --lang rust
cp -R build/ios-arm64/release/stage/core/lib/KylinKeystore.xcframework \
  ../../wrappers/dart/flutter/ios/Frameworks/
flutter pub get
(cd ios && pod install)
flutter test integration_test -d "iPhone 17"
```

The integration test drives the real app on the simulator and asserts the
self-test line is `E2E-23 PASS n/n`. Verified on macOS (iPhone 17 simulator,
iOS 26.5 SDK).
