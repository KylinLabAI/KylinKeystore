package ai.kylinlab.kylinkeystore

import com.sun.jna.Library
import com.sun.jna.Native
import com.sun.jna.ptr.LongByReference
import java.io.File
import java.nio.charset.CharacterCodingException
import java.nio.charset.CodingErrorAction
import java.nio.charset.StandardCharsets

/**
 * KylinKeystore Kotlin binding (JNA over the C-ABI core).
 *
 * Thin glue only: load the prebuilt core library, call the C ABI declared in
 * `core/include/kylinkeystore.h`, and copy the caller-owned output buffer into
 * a Kotlin value. No storage logic, no rules — the Rust core is the only layer
 * that talks to the OS keystore.
 *
 * Library resolution uses only app-owned bundle paths relative to the wrapper
 * code source, the executable and their ancestors:
 * `build/<platform>/<config>/{lib,bin}`, `lib/`, `bin/` and `stage/core/lib`.
 * An explicit call-site path passed to `setLibraryPath` is exclusive. No
 * module-location environment variable, bare name or global system-library
 * search path is consulted.
 *
 * Secret values are returned as a redacted [Secret] whose [Secret.expose] is
 * the only reader; `toString()` renders `****`.
 */

/** Stable error codes shared with every KylinKeystore wrapper. */
const val CODE_INVALID_ARG = "invalid_arg"
const val CODE_INVALID_UTF8 = "invalid_utf8"
const val CODE_NOT_FOUND = "not_found"
const val CODE_BUFFER_TOO_SMALL = "buffer_too_small"
const val CODE_BACKEND_UNAVAILABLE = "backend_unavailable"
const val CODE_ACCESS_DENIED = "access_denied"
const val CODE_NOT_UTF8 = "not_utf8"
const val CODE_OTHER = "other"

// C-ABI return codes (core/include/kylinkeystore.h).
private const val C_OK = 0
private const val C_ERR_NULL_ARG = 1
private const val C_ERR_INVALID_UTF8 = 2
private const val C_ERR_NOT_FOUND = 3
private const val C_ERR_BUFFER_TOO_SMALL = 4
private const val C_ERR_BACKEND_UNAVAILABLE = 5
private const val C_ERR_ACCESS_DENIED = 6
private const val C_ERR_NOT_UTF8 = 7
private const val C_ERR_OTHER = 8

// The get() output buffer starts here and doubles up to MAX_BYTES when the
// core reports KYLINKEYSTORE_ERR_BUFFER_TOO_SMALL. No real secret is 16 MiB.
private const val INITIAL_BUFFER = 1024
private const val MAX_BYTES = 16 shl 20

/** A wrapper-level failure with a stable, language-neutral [code]. */
class KylinKeystoreException(
    val code: String,
    val op: String,
    detail: String,
) : RuntimeException(buildMessage(code, op, detail)) {
    companion object {
        private fun buildMessage(code: String, op: String, detail: String): String {
            val message = "kylinkeystore $op: $code"
            return if (detail.isEmpty()) message else "$message: $detail"
        }
    }
}

/**
 * A secret value read from the OS keystore. The value has no accessor other
 * than [expose], `toString()` masks it, and the class implements no
 * serialization surface.
 */
class Secret internal constructor(private val value: String) {
    /** The secret value. Never log, serialize, or print it. */
    fun expose(): String = value

    fun isEmpty(): Boolean = value.isEmpty()

    override fun toString(): String = "****"
}

/**
 * The C ABI, loaded from the resolved library path.
 *
 * The C `size_t` parameters map to Kotlin `Long` (always 8 bytes) — NOT to
 * JNA's `NativeLong`, which follows the platform C `long` and is only 4
 * bytes on 64-bit Windows (LLP64). Using `NativeLong` for a `size_t`
 * out-parameter truncates the write of the 8-byte length the core performs.
 */
internal interface Lib : Library {
    fun kylinkeystore_set(name: ByteArray, value: ByteArray): Int

    fun kylinkeystore_get(
        name: ByteArray,
        outBuf: ByteArray,
        outCap: Long,
        outLen: LongByReference,
    ): Int

    fun kylinkeystore_delete(name: ByteArray): Int

    fun kylinkeystore_exists(name: ByteArray): Int

    fun kylinkeystore_backend_name(outBuf: ByteArray, outCap: Long): Int

    fun kylinkeystore_last_error(outBuf: ByteArray, outCap: Long): Int
}

private val lock = Object()
private var lib: Lib? = null
private var loadError: String? = null
private var explicitLibraryPath: String? = null

/** Set an exclusive call-site path; a wrong path never falls back. */
fun setLibraryPath(path: String) {
    synchronized(lock) {
        explicitLibraryPath = path
        lib = null
        loadError = null
    }
}

private fun libraryFileName(): String = when {
    System.getProperty("os.name", "").lowercase().contains("win") -> "kylinkeystore.dll"
    System.getProperty("os.name", "").lowercase().let { it.contains("mac") || it.contains("darwin") } ->
        "libkylinkeystore.dylib"
    else -> "libkylinkeystore.so"
}

private fun addAncestors(start: File, roots: MutableList<File>) {
    var current = start.absoluteFile
    repeat(8) {
        if (current !in roots) roots.add(current)
        current = current.parentFile ?: return
    }
}

private fun bundleRoots(): List<File> {
    val roots = mutableListOf<File>()
    try {
        val codeSource = File(KylinKeystoreException::class.java.protectionDomain.codeSource.location.toURI())
        addAncestors(if (codeSource.isFile) codeSource.parentFile ?: codeSource else codeSource, roots)
    } catch (_: Exception) {
        // The working directory below remains an app-owned anchor.
    }
    addAncestors(File(System.getProperty("user.dir", ".")), roots)
    return roots
}

private fun bundleCandidates(name: String): List<File> {
    val candidates = mutableListOf<File>()
    for (root in bundleRoots()) {
        val build = File(root, "build")
        for (platform in build.listFiles()?.filter { it.isDirectory }.orEmpty()) {
            for (config in platform.listFiles()?.filter { it.isDirectory }.orEmpty()) {
                candidates.add(File(File(config, "lib"), name))
                candidates.add(File(File(config, "bin"), name))
            }
        }
        candidates.add(File(File(root, "lib"), name))
        candidates.add(File(File(root, "bin"), name))
        candidates.add(File(File(File(File(root, "stage"), "core"), "lib"), name))
    }
    return candidates
}

private fun resolvePath(): String {
    val name = libraryFileName()
    explicitLibraryPath?.takeIf { it.isNotEmpty() }?.let { explicit ->
        val path = File(explicit).absoluteFile
        if (!path.isFile) {
            throw KylinKeystoreException(
                CODE_BACKEND_UNAVAILABLE, "load",
                "native module kylinkeystore-core ($name) not found at explicit path $path; " +
                    "no fallback is attempted")
        }
        return path.path
    }
    val searched = bundleCandidates(name)
    for (candidate in searched) {
        if (candidate.isFile) return candidate.path
    }
    throw KylinKeystoreException(
        CODE_BACKEND_UNAVAILABLE, "load",
        "native module kylinkeystore-core ($name) is missing from the app-owned bundle. " +
            "Stage it with 'python scripts/build.py build' or pass an explicit path to " +
            "setLibraryPath; no environment or global system-library fallback is attempted. " +
            "Searched: $searched")
}

private fun require(): Lib {
    synchronized(lock) {
        lib?.let { return it }
        if (loadError == null) {
            val path = resolvePath()
            try {
                // Only an absolute app-owned path reaches this call; no JNA
                // search path or system-library fallback is permitted.
                lib = Native.load(path, Lib::class.java)
            } catch (failure: Throwable) { // UnsatisfiedLinkError et al.
                loadError = "load $path: ${failure.message}"
            }
        }
    }
    return lib ?: throw KylinKeystoreException(
        CODE_BACKEND_UNAVAILABLE, "load", loadError.orEmpty()
    )
}

private fun codeName(code: Int): String = when (code) {
    C_ERR_NULL_ARG -> CODE_INVALID_ARG
    C_ERR_INVALID_UTF8 -> CODE_INVALID_UTF8
    C_ERR_NOT_FOUND -> CODE_NOT_FOUND
    C_ERR_BUFFER_TOO_SMALL -> CODE_BUFFER_TOO_SMALL
    C_ERR_BACKEND_UNAVAILABLE -> CODE_BACKEND_UNAVAILABLE
    C_ERR_ACCESS_DENIED -> CODE_ACCESS_DENIED
    C_ERR_NOT_UTF8 -> CODE_NOT_UTF8
    C_ERR_OTHER -> CODE_OTHER
    else -> CODE_OTHER
}

// Fetch the thread-local detail text after a failed call on this thread.
// The text never contains a secret value (core contract).
private fun lastError(lib: Lib): String {
    val buf = ByteArray(512)
    if (lib.kylinkeystore_last_error(buf, buf.size.toLong()) != C_OK) return ""
    val end = buf.indexOfFirst { it == 0.toByte() }.let { if (it < 0) buf.size else it }
    return String(buf, 0, end, StandardCharsets.UTF_8)
}

private fun error(lib: Lib, op: String, code: Int): KylinKeystoreException =
    KylinKeystoreException(codeName(code), op, lastError(lib))

/**
 * Encode an argument the C ABI can carry.
 *
 * `String.toByteArray(UTF_8)` silently replaces malformed input, so unpaired
 * surrogates are rejected explicitly (matching the `invalid_utf8` code every
 * other wrapper uses); an embedded NUL would truncate the NUL-terminated C
 * string and is rejected as `invalid_arg`.
 */
private fun encode(text: String, op: String): ByteArray {
    if (text.contains('\u0000')) {
        throw KylinKeystoreException(CODE_INVALID_ARG, op, "embedded NUL byte")
    }
    val encoder = StandardCharsets.UTF_8.newEncoder()
        .onMalformedInput(CodingErrorAction.REPORT)
        .onUnmappableCharacter(CodingErrorAction.REPORT)
    try {
        val bytes = encoder.encode(java.nio.CharBuffer.wrap(text))
        // JNA passes ByteArray to char* WITHOUT a NUL terminator (only String
        // arguments get one), so the C side would read past the array into
        // whatever the heap holds next. Append it explicitly.
        val out = ByteArray(bytes.remaining() + 1)
        bytes.get(out, 0, bytes.remaining())
        return out
    } catch (failure: CharacterCodingException) {
        throw KylinKeystoreException(
            CODE_INVALID_UTF8, op, "input is not valid UTF-8: ${failure.message}"
        )
    }
}

/** Store (or overwrite) [value] under [name]. */
fun set(name: String, value: String) {
    val n = encode(name, "set")
    val v = encode(value, "set")
    val l = require()
    val code = l.kylinkeystore_set(n, v)
    if (code != C_OK) throw error(l, "set", code)
}

/**
 * Read the secret stored under [name].
 *
 * @throws KylinKeystoreException with `code == codeNotFound` when the entry
 *         does not exist
 */
fun get(name: String): Secret {
    val n = encode(name, "get")
    val l = require()
    var cap = INITIAL_BUFFER
    var buf = ByteArray(cap)
    while (true) {
        val outLen = LongByReference(0)
        val code = l.kylinkeystore_get(n, buf, cap.toLong(), outLen)
        if (code == C_OK) {
            val written = outLen.getValue()
            val len = if (written > Int.MAX_VALUE) Int.MAX_VALUE else written.toInt()
            val value = String(buf, 0, len, StandardCharsets.UTF_8)
            buf.fill(0)
            return Secret(value)
        }
        if (code != C_ERR_BUFFER_TOO_SMALL || cap >= MAX_BYTES) {
            buf.fill(0)
            throw error(l, "get", code)
        }
        buf.fill(0)
        cap = if (cap * 2 > MAX_BYTES) MAX_BYTES else cap * 2
        buf = ByteArray(cap)
    }
}

/** Delete the secret stored under [name]. A missing entry is not an error. */
fun delete(name: String) {
    val n = encode(name, "delete")
    val l = require()
    val code = l.kylinkeystore_delete(n)
    if (code != C_OK) throw error(l, "delete", code)
}

/** Whether [name] is stored in the keystore. */
fun exists(name: String): Boolean {
    val n = encode(name, "exists")
    val l = require()
    val result = l.kylinkeystore_exists(n)
    if (result == 1) return true
    if (result == 0) return false
    // The core returns a NEGATED error code for keystore failures.
    throw error(l, "exists", -result)
}

/** The backend identifier, e.g. `"os-keystore"`. */
fun backendName(): String {
    val l = require()
    var cap = 64
    var buf = ByteArray(cap)
    while (true) {
        val code = l.kylinkeystore_backend_name(buf, cap.toLong())
        if (code == C_OK) {
            val end = buf.indexOfFirst { it == 0.toByte() }.let { if (it < 0) buf.size else it }
            val value = String(buf, 0, end, StandardCharsets.UTF_8)
            buf.fill(0)
            return value
        }
        if (code != C_ERR_BUFFER_TOO_SMALL || cap >= MAX_BYTES) {
            buf.fill(0)
            throw error(l, "backend_name", code)
        }
        buf.fill(0)
        cap *= 2
        buf = ByteArray(cap)
    }
}
