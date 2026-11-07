# kylinkeystore_flutter

Flutter packaging for the [`kylinkeystore`](../README.md) Dart FFI binding.

The Dart API is the desktop package; this package only adds the mobile native
packaging and the Android Keystore-context initialisation:

- **Android** — the plugin calls `io.crates.keyring.Keyring.initializeNdkContext`
  from `onAttachedToEngine`. `libkylinkeystore.so` must be staged into
  `android/build/jniLibs/arm64-v8a/` (the `stageCore` task does this when
  `KYLINKEYSTORE_ANDROID_LIB` points at the slice's `lib/` directory).
- **iOS** — the static slice is linked into Runner with `-force_load`; the
  binding resolves its symbols through `DynamicLibrary.process()`.

## Build the native sides

```bash
# Android (Linux/macOS/Windows host with NDK + rust target)
python3 scripts/build.py build --platform android-arm64 --allow-cross
KYLINKEYSTORE_ANDROID_LIB=build/android-arm64/release/stage/core/lib \
  flutter build apk --target-platform android-arm64

# iOS (macOS host with Xcode)
python3 scripts/build.py build --platform ios-arm64 --lang rust
cp build/ios-arm64/release/stage/core/lib/libkylinkeystore.a ios/Frameworks/
flutter build ios
```

Both steps are unverified on the Windows x64 development host: it has no Xcode
and no iOS SDK, and no Android emulator is booted for this repository's
verification. See the sample READMEs for the exact deferred items.
