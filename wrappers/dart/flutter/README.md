# kylinkeystore_flutter

Flutter packaging for the [`kylinkeystore`](../README.md) Dart FFI binding.

The Dart API is the desktop package; this package only adds the mobile native
packaging and the Android Keystore-context initialisation:

- **Android** — the plugin calls `io.crates.keyring.Keyring.initializeNdkContext`
  from `onAttachedToEngine`. `libkylinkeystore.so` must be staged into
  `android/build/jniLibs/arm64-v8a/` (the `stageCore` task does this when
  `KYLINKEYSTORE_ANDROID_LIB` points at the slice's `lib/` directory).
- **iOS** — the static `.xcframework` (device + simulator slices) is linked into
  Runner with `-force_load`; the binding resolves its symbols through
  `DynamicLibrary.process()`. The podspec uses `user_target_xcconfig` because a
  vendored static library's `pod_target_xcconfig` never reaches the app link.

## Build the native sides

```bash
# Android (macOS/Windows/Linux host with NDK + rust target; macOS needs no
# explicit cross flag, other hosts pass --allow-cross)
python3 scripts/build.py build --platform android-arm64
KYLINKEYSTORE_ANDROID_LIB=build/android-arm64/release/stage/core/lib \
  flutter build apk --target-platform android-arm64

# iOS (macOS host with Xcode; the slice carries a lipo'd simulator archive)
python3 scripts/build.py build --platform ios-arm64 --lang rust
cp -R build/ios-arm64/release/stage/core/lib/KylinKeystore.xcframework \
  ios/Frameworks/
(cd ../.. && flutter build ios)
```

The iOS simulator path is verified on macOS: `sampleIOSDartTest`'s
`integration_test/mobile_smoke_test.dart` drives the in-app E2E-23 self-test on
an iPhone simulator. Android runtime verification needs an arm64 device/emulator
(the shipped slice is arm64-v8a; an Intel emulator additionally needs an x86_64
core build, which `scripts/build.py` does not produce).
