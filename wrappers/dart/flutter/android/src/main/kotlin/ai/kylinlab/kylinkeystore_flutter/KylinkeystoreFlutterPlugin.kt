package ai.kylinlab.kylinkeystore_flutter

import android.util.Log
import io.flutter.embedding.engine.plugins.FlutterPlugin

/**
 * Initialises the Android Keystore context required by
 * `android-native-keyring-store` before the Dart FFI binding performs its first
 * call.
 *
 * The plugin is invisible to Dart: the Dart API is the `kylinkeystore`
 * package. A failure here is logged and left to surface as
 * `backend_unavailable` on the first operation instead of crashing startup —
 * there is no plaintext fallback.
 */
class KylinkeystoreFlutterPlugin : FlutterPlugin {
    override fun onAttachedToEngine(binding: FlutterPlugin.FlutterPluginBinding) {
        try {
            io.crates.keyring.Keyring.initializeNdkContext(binding.applicationContext)
        } catch (failure: Throwable) {
            Log.e("KylinKeystore", "Android Keystore context initialisation failed", failure)
        }
    }

    override fun onDetachedFromEngine(binding: FlutterPlugin.FlutterPluginBinding) = Unit
}
