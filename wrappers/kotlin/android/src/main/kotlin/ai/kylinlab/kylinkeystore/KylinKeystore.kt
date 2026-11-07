// Android facade over the C ABI through the JNI bridge in `core/src/jni_bridge.rs`.
//
// Thin glue only: the Rust core owns every storage rule. A secret value is
// wrapped in [Secret]; its `toString()` is masked and [Secret.expose] is the
// only reader.
//
// The native library is `libkylinkeystore.so` from the `android-arm64` slice,
// placed in the app's `jniLibs/arm64-v8a/`. The caller must invoke
// [initialize] with an application context BEFORE any other call: the Android
// Keystore store needs it (see `io.crates.keyring.Keyring`).

package ai.kylinlab.kylinkeystore

import android.content.Context

/** Stable error codes shared with every KylinKeystore wrapper. */
const val CODE_INVALID_ARG = "invalid_arg"
const val CODE_INVALID_UTF8 = "invalid_utf8"
const val CODE_NOT_FOUND = "not_found"
const val CODE_BUFFER_TOO_SMALL = "buffer_too_small"
const val CODE_BACKEND_UNAVAILABLE = "backend_unavailable"
const val CODE_ACCESS_DENIED = "access_denied"
const val CODE_NOT_UTF8 = "not_utf8"
const val CODE_OTHER = "other"

private val CODE_NAMES = mapOf(
    1 to CODE_INVALID_ARG,
    2 to CODE_INVALID_UTF8,
    3 to CODE_NOT_FOUND,
    4 to CODE_BUFFER_TOO_SMALL,
    5 to CODE_BACKEND_UNAVAILABLE,
    6 to CODE_ACCESS_DENIED,
    7 to CODE_NOT_UTF8,
    8 to CODE_OTHER,
)

/**
 * A wrapper-level failure with the stable, language-neutral [code].
 *
 * [detail] is the core's message for this call; it names the entry and the
 * failure kind, never a secret value.
 */
class KylinKeystoreException(
    val numericCode: Int,
    val op: String,
    val detail: String,
) : RuntimeException(
    "kylinkeystore $op: ${CODE_NAMES[numericCode] ?: CODE_OTHER}" +
        (if (detail.isEmpty()) "" else ": $detail")
) {
    val code: String get() = CODE_NAMES[numericCode] ?: CODE_OTHER
}

/** A secret value read from the platform keystore. */
class Secret internal constructor(private val value: String) {
    /** The secret value. Never log, serialize, or print it. */
    fun expose(): String = value

    fun isEmpty(): Boolean = value.isEmpty()

    override fun toString(): String = "****"
}

/**
 * Prepare the platform keystore. Call once with an application context.
 *
 * Throws [KylinKeystoreException] when the Android Keystore store cannot be
 * initialised; there is no plaintext fallback.
 */
fun initialize(context: Context) {
    try {
        io.crates.keyring.Keyring.initializeNdkContext(context)
    } catch (failure: Throwable) {
        throw KylinKeystoreException(
            /* numericCode = */ 5, "initialize",
            failure.message ?: failure.javaClass.name,
        )
    }
}

/** Store (or overwrite) [value] under [name]. */
fun set(name: String, value: String) {
    NativeBridge.set(name, value)
}

/**
 * Read the secret stored under [name].
 *
 * @throws KylinKeystoreException with `code == CODE_NOT_FOUND` when missing.
 */
fun get(name: String): Secret {
    val value = NativeBridge.get(name)
        ?: throw KylinKeystoreException(3, "get", "no entry")
    return Secret(value)
}

/** Delete the secret stored under [name]. A missing entry is not an error. */
fun delete(name: String) {
    NativeBridge.delete(name)
}

/** Whether [name] is stored in the keystore. */
fun exists(name: String): Boolean = NativeBridge.exists(name)

/** The backend identifier, e.g. `"os-keystore"`. */
fun backendName(): String = NativeBridge.backendName()
