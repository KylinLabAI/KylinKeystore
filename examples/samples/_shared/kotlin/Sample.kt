package ai.kylinlab.samples

import ai.kylinlab.kylinkeystore.CODE_BACKEND_UNAVAILABLE
import ai.kylinlab.kylinkeystore.CODE_INVALID_ARG
import ai.kylinlab.kylinkeystore.CODE_INVALID_UTF8
import ai.kylinlab.kylinkeystore.CODE_NOT_FOUND
import ai.kylinlab.kylinkeystore.KylinKeystoreException
import ai.kylinlab.kylinkeystore.Secret
import ai.kylinlab.kylinkeystore.backendName
import ai.kylinlab.kylinkeystore.delete
import ai.kylinlab.kylinkeystore.exists
import ai.kylinlab.kylinkeystore.get
import ai.kylinlab.kylinkeystore.set
import java.nio.charset.StandardCharsets
import java.security.MessageDigest
import java.util.UUID

/**
 * KylinKeystore desktop sample — CLI + in-process self-test (Kotlin).
 *
 * Shared by [sampleLinuxKotlinTest] and [sampleMacKotlinTest]; each sample
 * folder carries a thin `Main.kt` (see examples/samples/README.md).
 *
 * CLI contract (plan §3.1/§3.2): `--self-test`, `--backend`, `--set <name>`
 * (value on stdin), `--get <name>` (size + SHA-256 only), `--delete <name>`,
 * `--exists <name>`. Exit codes: 0 pass, 1 assertion/operation failure,
 * 2 core library not loadable, 3 backend unavailable.
 *
 * Build input: the packaged core slice + the Kotlin wrapper source
 * (`wrappers/kotlin`), never the repo's `core/src`.
 */
object Sample {
    private const val MASK = "****"
    private const val SENTINEL = "sentinel-do-not-print-7f3a"
    private val LONG_VALUE = "k".repeat(1200)
    private const val UNICODE_VALUE = "\u5bc6\u94a5-\ud83d\udd11-caf\u00e9-\u00df-\u65e5\u672c\u8a9e"

    private const val USAGE =
        "usage: sample --self-test | --backend | --set <name> (value on stdin) | " +
            "--get <name> | --delete <name> | --exists <name>"

    /** A case this single-process CLI cannot run; [reason] names its owner. */
    private class Skip(val reason: String) : Exception(reason)

    /** A failed sample assertion. */
    private class Assertion(val reason: String) : Exception(reason)

    private fun emit(caseId: String, result: String, reason: String) {
        println("case=$caseId result=$result reason=$reason")
    }

    private fun check(condition: Boolean, reason: String) {
        if (!condition) throw Assertion(reason)
    }

    private fun runCase(caseId: String, body: () -> Unit): Boolean {
        try {
            body()
        } catch (skip: Skip) {
            emit(caseId, "skip", skip.reason)
            return true
        } catch (failure: Assertion) {
            emit(caseId, "fail", failure.reason)
            return false
        } catch (error: KylinKeystoreException) {
            emit(caseId, "fail", error.code)
            return false
        } catch (unexpected: Throwable) {
            emit(caseId, "fail", "unexpected_error")
            return false
        }
        emit(caseId, "pass", "ok")
        return true
    }

    private fun readStdinValue(): String {
        val text = String(System.`in`.readAllBytes(), StandardCharsets.UTF_8)
        return when {
            text.endsWith("\r\n") -> text.dropLast(2)
            text.endsWith("\n") -> text.dropLast(1)
            else -> text
        }
    }

    private fun sha256Prefix(value: String): String {
        val digest = MessageDigest.getInstance("SHA-256")
        val sum = digest.digest(value.toByteArray(StandardCharsets.UTF_8))
        return sum.joinToString("") { "%02x".format(it) }.take(16)
    }

    private fun selfTest(): Int {
        val namespace = "kylinkeystore-sample-kotlin-" + UUID.randomUUID().toString().replace("-", "").take(16)
        val created = mutableListOf<String>()
        val outcomes = mutableListOf<Boolean>()

        outcomes += runCase("E2E-01") {
            check(backendName().isNotEmpty(), "backend name is empty")
        }
        outcomes += runCase("E2E-02") {
            check(backendName() == "os-keystore", "unexpected backend")
        }
        outcomes += runCase("E2E-03") {
            val entry = "$namespace.round-trip".also { created += it }
            delete(entry)
            check(!exists(entry), "entry must not exist before set")
            set(entry, "correct horse battery staple")
            check(exists(entry), "entry must exist after set")
            check(get(entry).expose() == "correct horse battery staple", "round trip value mismatch")
            delete(entry)
            check(!exists(entry), "entry must be gone after delete")
        }
        outcomes += runCase("E2E-04") {
            val entry = "$namespace.overwrite".also { created += it }
            set(entry, "first")
            set(entry, "second")
            check(get(entry).expose() == "second", "overwrite did not take effect")
        }
        outcomes += runCase("E2E-05") {
            val entry = "$namespace.missing".also { created += it }
            delete(entry)
            try {
                get(entry)
                throw Assertion("get of a missing entry must fail")
            } catch (error: KylinKeystoreException) {
                check(error.code == CODE_NOT_FOUND, "expected not_found")
            }
            set(entry, "usable")
            check(get(entry).expose() == "usable", "entry unusable after not_found")
        }
        outcomes += runCase("E2E-06") {
            val entry = "$namespace.delete-idempotent".also { created += it }
            delete(entry)
            delete(entry)
            check(!exists(entry), "entry must not exist")
        }
        outcomes += runCase("E2E-07") {
            val present = "$namespace.exists-present".also { created += it }
            val absent = "$namespace.exists-absent".also { created += it }
            set(present, "v")
            delete(absent)
            check(exists(present), "present entry reports exists=false")
            check(!exists(absent), "absent entry reports exists=true")
        }
        outcomes += runCase("E2E-08") {
            val entry = "$namespace.empty".also { created += it }
            set(entry, "")
            val secret = get(entry)
            check(secret.expose() == "", "empty value mismatch")
            check(secret.isEmpty(), "isEmpty must be true")
            check(exists(entry), "empty value must still exist")
        }
        outcomes += runCase("E2E-09") {
            val entry = "$namespace.unicode".also { created += it }
            set(entry, UNICODE_VALUE)
            check(get(entry).expose() == UNICODE_VALUE, "unicode round trip mismatch")
        }
        outcomes += runCase("E2E-10") {
            val entry = "$namespace.long".also { created += it }
            set(entry, LONG_VALUE)
            check(get(entry).expose() == LONG_VALUE, "long value mismatch")
        }
        outcomes += runCase("E2E-11") {
            val entry = "$namespace.embedded-nul".also { created += it }
            try {
                set(entry, "a\u0000b")
                throw Assertion("an embedded NUL must be rejected")
            } catch (error: KylinKeystoreException) {
                check(error.code == CODE_INVALID_ARG, "expected invalid_arg")
            }
            check(!exists(entry), "rejected value must not be stored")
        }
        outcomes += runCase("E2E-12") {
            val entry = "$namespace.invalid-utf8".also { created += it }
            try {
                set(entry, "\ud800")
                throw Assertion("a lone surrogate must be rejected")
            } catch (error: KylinKeystoreException) {
                check(error.code == CODE_INVALID_UTF8, "expected invalid_utf8")
            }
            check(!exists(entry), "rejected value must not be stored")
        }
        outcomes += runCase("E2E-13") {
            throw Skip("cross_language_harness")
        }
        outcomes += runCase("E2E-14") {
            val entry = "$namespace.masking".also { created += it }
            set(entry, SENTINEL)
            val secret: Secret = get(entry)
            check(secret.expose() == SENTINEL, "expose must return the value")
            check(secret.toString() == MASK, "toString must be masked")
            for (rendering in listOf("$secret", secret.toString(), "${secret}")) {
                check(!rendering.contains(SENTINEL), "rendering leaked the value")
            }
        }
        outcomes += runCase("E2E-15") {
            val entry = "$namespace.error-text".also { created += it }
            set(entry, SENTINEL)
            val missing = "$namespace.error-text-missing".also { created += it }
            delete(missing)
            try {
                get(missing)
                throw Assertion("a missing entry must report an error")
            } catch (error: KylinKeystoreException) {
                check(error.code == CODE_NOT_FOUND, "expected not_found")
                check(!error.message.orEmpty().contains(SENTINEL), "error text leaked the value")
            }
            try {
                set(missing, SENTINEL + "\u0000")
                throw Assertion("an embedded NUL must report an error")
            } catch (error: KylinKeystoreException) {
                check(!error.message.orEmpty().contains(SENTINEL), "error text leaked the value")
            }
        }

        emit("E2E-16", "skip", "thread_harness")
        emit("E2E-17", "skip", "requires_no_dbus_session")
        emit("E2E-18", "skip", "multi_process_harness")

        for (entry in created) {
            try {
                delete(entry)
            } catch (ignored: KylinKeystoreException) {
                // best-effort cleanup
            }
        }
        return if (outcomes.all { it }) 0 else 1
    }

    private fun loadFailureExit(error: KylinKeystoreException): Int =
        if (error.code == CODE_BACKEND_UNAVAILABLE && error.op != "load") 3 else 2

    /** Runs the CLI contract and returns the process exit code. */
    fun run(args: Array<String>): Int {
        if (args.isEmpty() || args[0] == "-h" || args[0] == "--help") {
            println(USAGE)
            return 0
        }
        val op = args[0]

        try {
            backendName()
        } catch (error: KylinKeystoreException) {
            System.err.println("kylinkeystore: ${error.code}")
            return loadFailureExit(error)
        }

        try {
            when (op) {
                "--self-test" -> return selfTest()
                "--backend" -> {
                    println(backendName())
                    return 0
                }
                "--set" -> {
                    if (args.size != 2) {
                        System.err.println(USAGE)
                        return 1
                    }
                    set(args[1], readStdinValue())
                    println("ok")
                    return 0
                }
                "--get" -> {
                    if (args.size != 2) {
                        System.err.println(USAGE)
                        return 1
                    }
                    val value = get(args[1]).expose()
                    println("size=${value.toByteArray(StandardCharsets.UTF_8).size} sha256=${sha256Prefix(value)}")
                    return 0
                }
                "--delete" -> {
                    if (args.size != 2) {
                        System.err.println(USAGE)
                        return 1
                    }
                    delete(args[1])
                    println("ok")
                    return 0
                }
                "--exists" -> {
                    if (args.size != 2) {
                        System.err.println(USAGE)
                        return 1
                    }
                    println("exists=${exists(args[1])}")
                    return 0
                }
                else -> {
                    System.err.println(USAGE)
                    return 1
                }
            }
        } catch (error: KylinKeystoreException) {
            System.err.println("kylinkeystore $op: ${error.code}")
            return if (error.code == CODE_BACKEND_UNAVAILABLE) 3 else 1
        }
    }
}
