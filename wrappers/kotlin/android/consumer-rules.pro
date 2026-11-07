# Do not strip the JNI bridge: the app is the only consumer and proguard
# rewrites the native method names.
-keepclasseswithmembernames class ai.kylinlab.kylinkeystore.NativeBridge {
    native <methods>;
}
-keep class io.crates.keyring.Keyring { *; }
