package ai.kylinlab.kylinkeystore

/**
 * JNI surface implemented by `core/src/jni_bridge.rs`.
 *
 * Keep the class, package and method names in sync with the exported symbols:
 * `Java_ai_kylinlab_kylinkeystore_NativeBridge_<method>`.
 */
internal object NativeBridge {
    init {
        System.loadLibrary("kylinkeystore")
    }

    external fun backendName(): String

    external fun set(name: String, value: String)

    external fun get(name: String): String?

    external fun delete(name: String)

    external fun exists(name: String): Boolean
}
