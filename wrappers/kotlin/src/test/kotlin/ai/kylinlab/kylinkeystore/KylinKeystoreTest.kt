package ai.kylinlab.kylinkeystore

import kotlin.system.exitProcess

/**
 * End-to-end tests for the Kotlin wrapper against the real OS keystore.
 *
 * Compiled with the offline kotlin-compiler-embeddable and run with
 * `java -cp <classes>;<stdlib>;<jna>;<gson> ai.kylinlab.kylinkeystore.KylinKeystoreTestKt`
 * — the file-facade class of this file — no test framework on purpose: the
 * wrapper must build offline with only JNA. Every test uses a unique secret
 * name and deletes it afterwards.
 */
private var failures = 0
private var counter = 0L

private fun check(condition: Boolean, what: String) {
    if (!condition) {
        failures++
        println("FAIL: $what")
    }
}

private fun uniqueName(label: String): String =
    "kylinkeystore.wrapper-kotlin.test.$label.${System.nanoTime()}.${++counter}"

private fun expectCode(what: String, expected: String, op: () -> Unit) {
    try {
        op()
        failures++
        println("FAIL: $what did not throw")
    } catch (error: KylinKeystoreException) {
        if (error.code != expected) {
            failures++
            println("FAIL: $what -> code '${error.code}' != '$expected'")
        }
    }
}

private fun roundTrip() {
    val name = uniqueName("round-trip")
    val value = "correct horse battery staple"

    check(!exists(name), "exists before set is false")
    set(name, value)
    check(exists(name), "exists after set is true")
    check(get(name).expose() == value, "get returns the stored value")

    delete(name)
    check(!exists(name), "exists after delete is false")
    expectCode("get after delete", CODE_NOT_FOUND) { get(name) }
}

private fun overwrite() {
    val name = uniqueName("overwrite")
    set(name, "first")
    set(name, "second")
    check(get(name).expose() == "second", "overwrite replaces the previous value")
    delete(name)
}

private fun missingGet() {
    val name = uniqueName("missing")
    expectCode("get missing", CODE_NOT_FOUND) { get(name) }
    check(!exists(name), "missing secret does not exist")
}

private fun deleteMissingIsOk() {
    val name = uniqueName("delete-missing")
    delete(name)
    delete(name)
}

private fun emptyValue() {
    val name = uniqueName("empty")
    set(name, "")
    val secret = get(name)
    check(secret.expose().isEmpty(), "empty value round trips")
    check(secret.isEmpty(), "Secret.isEmpty for empty value")
    delete(name)
}

private fun unicodeValue() {
    val name = uniqueName("unicode")
    val value = "密钥-🔑-café-ß-日本語"
    set(name, value)
    check(get(name).expose() == value, "unicode value round trips")
    delete(name)
}

private fun longValue() {
    val name = uniqueName("long")
    // Windows Credential Manager rejects secrets around 1400+ bytes, so the
    // cross-language fixture (and this test) stay at 1200. This size forces
    // the get() buffer past its 1024-byte start.
    val value = "k".repeat(1200)
    set(name, value)
    check(get(name).expose() == value, "1200-byte value round trips")
    delete(name)
}

private fun embeddedNulRejected() {
    expectCode("set with NUL", CODE_INVALID_ARG) {
        set("kylinkeystore.test.nul", "a\u0000b")
    }
    expectCode("get with NUL", CODE_INVALID_ARG) { get("a\u0000b") }
    expectCode("delete with NUL", CODE_INVALID_ARG) { delete("a\u0000b") }
    expectCode("exists with NUL", CODE_INVALID_ARG) { exists("a\u0000b") }

    // The failure message must not contain the attempted value.
    try {
        set("kylinkeystore.test.nul", "s3cr3t-value\u0000")
        check(false, "set with trailing NUL throws")
    } catch (error: KylinKeystoreException) {
        check("s3cr3t-value" !in error.message.orEmpty(),
            "error message masks the value")
    }
}

private fun loneSurrogateRejected() {
    // String.toByteArray(UTF_8) would silently replace a lone surrogate; the
    // wrapper must reject it instead of corrupting the stored value.
    expectCode("set with lone surrogate", CODE_INVALID_UTF8) {
        set("kylinkeystore.test.surrogate", "bad\uD800tail")
    }
}

private fun redaction() {
    val name = uniqueName("redaction")
    val value = "hunter2-do-not-print"
    set(name, value)
    val secret = get(name)
    check("value" !in secret.toString() && value !in secret.toString(),
        "toString never contains value")
    check(secret.toString() == "****", "toString renders ****")
    check(secret.expose() == value, "expose returns the value")
    delete(name)
}

private fun backendNameWorks() {
    check(backendName() == "os-keystore", "backend name is os-keystore")
}

fun main() {
    roundTrip()
    overwrite()
    missingGet()
    deleteMissingIsOk()
    emptyValue()
    unicodeValue()
    longValue()
    embeddedNulRejected()
    loneSurrogateRejected()
    redaction()
    backendNameWorks()
    if (failures == 0) {
        println("all tests passed")
        exitProcess(0)
    }
    println("$failures check(s) failed")
    exitProcess(1)
}
