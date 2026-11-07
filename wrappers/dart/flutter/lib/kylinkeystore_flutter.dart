/// Flutter packaging for the KylinKeystore Dart binding.
///
/// The Dart API is the desktop binding itself — this package adds the mobile
/// native packaging (the `libkylinkeystore.so` for Android's `jniLibs` and the
/// static `libkylinkeystore.a` for the iOS link step) plus the Android
/// initialisation of the Keystore context.
///
/// Android: the plugin calls `io.crates.keyring.Keyring.initializeNdkContext`
/// from `onAttachedToEngine`, so no Dart-side init is required. iOS: the static
/// slice is linked into Runner and the binding resolves its symbols through
/// `DynamicLibrary.process()`.
library;

export 'package:kylinkeystore/kylinkeystore.dart';
