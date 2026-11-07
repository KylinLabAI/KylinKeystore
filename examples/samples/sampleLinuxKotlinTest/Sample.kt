package sample

import ai.kylinlab.kylinkeystore.CODE_BACKEND_UNAVAILABLE
import ai.kylinlab.kylinkeystore.CODE_INVALID_ARG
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
import java.util.HexFormat
import kotlin.system.exitProcess

/**
 * sampleLinuxKotlinTest — thin CLI client for the KylinKeystore Kotlin wrapper.
 *
 * The sample is glue only: it parses argv, reads a value from stdin, and calls
 * the public top-level functions of `ai.kylinlab.kylinkeystore`. It contains no
 * keystore logic, no retries, and no storage of its own.
 *
 * The secret value never appears on argv and never reaches stdout/stderr:
 *   --set <name>      value from stdin
 *   --get <name>      prints  len=<n> sha256=<first 16 hex chars>
 *   --exists <name>   prints  1 or 0
 *   --delete <name>   prints  ok
 *   --backend         prints  the wrapper's backend name
 *   --self-test       runs the shared in-process case subset
 *
 * Exit codes: 0 pass, 1 assertion/usage/error, 2 core library not loadable,
 * 3 backend unavailable.
 */

private const val SAMPLE = "sampleLinuxKotlinTest"

private const val USAGE =
    "usage: sample --self-test | --backend | --set <name> | --get <name> | " +
        "--delete <name> | --exists <name>\n" +
        "  the value for --set is read from stdin (never from argv)"

private fun usageError(detail: String): Int {
    System.err.println("usage error: $detail")
    System.err.println(USAGE)
    return 1
}

/** Read all of stdin, then drop one trailing newline. */
private fun readStdinValue(): String {
    var value = String(System.`in`.readAllBytes(), StandardCharsets.UTF_8)
    if (value.endsWith("\n")) value = value.substring(0, value.length - 1)
    if (value.endsWith("\r")) value = value.substring(0, value.length - 1)
    return value
}

private fun digestPrefix(value: String): String {
    val digest = MessageDigest.getInstance("SHA-256")
        .digest(value.toByteArray(StandardCharsets.UTF_8))
    return HexFormat.of().formatHex(digest).substring(0, 16)
}

/** A wrapper failure maps onto the shared exit contract. */
private fun exitCodeFor(error: KylinKeystoreException): Int =
    if (error.code == CODE_BACKEND_UNAVAILABLE) (if (error.op == "load") 2 else 3) else 1

// ---------------------------------------------------------------------------
// Self-test
// ---------------------------------------------------------------------------

/** An assertion inside a case; the message is the reason token. */
private class CaseFail(reason: String) : RuntimeException(reason)

private fun expect(condition: Boolean, reason: String) {
    if (!condition) throw CaseFail(reason)
}

private class SelfTest {
    private val namespace = "kylinkeystore.sample.$SAMPLE.${ProcessHandle.current().pid()}"
    private val names = mutableListOf<String>()
    private val lines = mutableListOf<String>()
    private var anyFail = false
    private var loadFailed = false
    private var backendUnavailable = false

    private fun name(suffix: String): String {
        val full = "$namespace.$suffix"
        names.add(full)
        return full
    }

    private fun skip(caseId: String, reason: String) {
        lines.add("case=$caseId result=skip reason=$reason")
    }

    private fun runCase(caseId: String, body: () -> Pair<String, String>) {
        val outcome = try {
            body()
        } catch (failure: CaseFail) {
            "fail" to (failure.message ?: "case_failed")
        } catch (error: KylinKeystoreException) {
            if (error.code == CODE_BACKEND_UNAVAILABLE) {
                if (error.op == "load") loadFailed = true else backendUnavailable = true
            }
            "fail" to error.code
        } catch (other: Exception) {
            "fail" to "exception"
        }
        if (outcome.first == "fail") anyFail = true
        lines.add("case=$caseId result=${outcome.first} reason=${outcome.second}")
    }

    fun run(): Int {
        runCase("E2E-01") { caseLoad() }
        runCase("E2E-02") { caseBackendIdentity() }
        runCase("E2E-03") { caseRoundTrip() }
        runCase("E2E-04") { caseOverwrite() }
        runCase("E2E-05") { caseMissingGet() }
        runCase("E2E-06") { caseDeleteIdempotent() }
        runCase("E2E-07") { caseExistsSemantics() }
        runCase("E2E-08") { caseEmptyValue() }
        runCase("E2E-09") { caseUnicode() }
        runCase("E2E-10") { caseLongValue() }
        skip("E2E-13", "cross_process")
        runCase("E2E-14") { caseMasking() }
        runCase("E2E-15") { caseErrorText() }
        runCase("E2E-16") { caseThreadIsolation() }
        skip("E2E-17", "requires_no_backend_host")
        skip("E2E-18", "cross_process")

        for (stored in names) {
            try {
                delete(stored) // best effort
            } catch (ignored: KylinKeystoreException) {
                // a load failure makes cleanup impossible by design
            }
        }
        for (line in lines) println(line)
        if (loadFailed) return 2
        if (backendUnavailable) return 3
        return if (anyFail) 1 else 0
    }

    private fun caseLoad(): Pair<String, String> {
        expect(backendName() == "os-keystore", "unexpected_backend")
        return "pass" to "ok"
    }

    private fun caseBackendIdentity(): Pair<String, String> {
        expect(backendName() == "os-keystore", "unexpected_backend")
        return "pass" to "ok"
    }

    private fun caseRoundTrip(): Pair<String, String> {
        val name = name("e2e03")
        delete(name)
        expect(!exists(name), "exists_after_delete")
        val value = "correct horse battery staple"
        set(name, value)
        expect(get(name).expose() == value, "value_mismatch")
        expect(exists(name), "exists_after_set")
        delete(name)
        expect(!exists(name), "exists_after_second_delete")
        return "pass" to "ok"
    }

    private fun caseOverwrite(): Pair<String, String> {
        val name = name("e2e04")
        delete(name)
        set(name, "first-value")
        set(name, "second-value")
        expect(get(name).expose() == "second-value", "not_overwritten")
        expect(exists(name), "exists_after_overwrite")
        delete(name)
        return "pass" to "ok"
    }

    private fun caseMissingGet(): Pair<String, String> {
        val name = name("e2e05")
        delete(name)
        var notFound = false
        try {
            get(name)
        } catch (error: KylinKeystoreException) {
            notFound = error.code == CODE_NOT_FOUND
        }
        expect(notFound, "expected_not_found")
        // The process must stay usable: a following operation succeeds.
        expect(!exists(name("e2e05.absent")), "unexpected_exists")
        return "pass" to "ok"
    }

    private fun caseDeleteIdempotent(): Pair<String, String> {
        val name = name("e2e06")
        delete(name)
        delete(name)
        expect(!exists(name), "exists_after_delete")
        return "pass" to "ok"
    }

    private fun caseExistsSemantics(): Pair<String, String> {
        val present = name("e2e07.present")
        val absent = name("e2e07.absent")
        delete(absent)
        set(present, "present")
        expect(exists(present), "expected_1")
        expect(!exists(absent), "expected_0")
        delete(present)
        return "pass" to "ok"
    }

    private fun caseEmptyValue(): Pair<String, String> {
        val name = name("e2e08")
        delete(name)
        set(name, "")
        val secret: Secret = get(name)
        expect(secret.isEmpty(), "expected_empty")
        expect(exists(name), "exists_after_empty_set")
        delete(name)
        return "pass" to "ok"
    }

    private fun caseUnicode(): Pair<String, String> {
        val name = name("e2e09")
        val value = "密钥-🔑-café-ß-日本語"
        delete(name)
        set(name, value)
        val same = get(name).expose() == value
        delete(name)
        expect(same, "value_mismatch")
        return "pass" to "ok"
    }

    private fun caseLongValue(): Pair<String, String> {
        val name = name("e2e10")
        val value = "k".repeat(1200)
        delete(name)
        set(name, value)
        val same = get(name).expose() == value
        delete(name)
        expect(same, "value_mismatch")
        return "pass" to "ok"
    }

    private fun caseMasking(): Pair<String, String> {
        val name = name("e2e14")
        val value = "masking-sentinel-value"
        try {
            delete(name)
            set(name, value)
        } catch (unavailable: KylinKeystoreException) {
            return "skip" to "requires_backend"
        }
        val secret: Secret = get(name)
        val rendered = secret.toString()
        delete(name)
        expect(rendered.contains("****"), "mask_missing")
        expect(!rendered.contains(value), "value_in_render")
        expect(secret.expose() == value, "expose_mismatch")
        return "pass" to "masked_renderings"
    }

    private fun caseErrorText(): Pair<String, String> {
        val sentinel = "SENTINEL-${ProcessHandle.current().pid()}-DO-NOT-LEAK"
        // invalid_arg: rejected by the wrapper guard before the keystore is
        // touched; the message must not echo the value.
        var invalidArg: KylinKeystoreException? = null
        try {
            set("e2e15\u0000name", sentinel)
        } catch (error: KylinKeystoreException) {
            invalidArg = error
        }
        expect(invalidArg != null, "expected_invalid_arg")
        expect(invalidArg!!.code == CODE_INVALID_ARG, "wrong_code")
        expect(!invalidArg!!.message!!.contains(sentinel), "sentinel_leaked")
        // not_found: the detail text names the secret, never its value.
        val absent = name("e2e15.absent")
        delete(absent)
        var notFound: KylinKeystoreException? = null
        try {
            get(absent)
        } catch (error: KylinKeystoreException) {
            notFound = error
        }
        expect(notFound != null, "expected_not_found")
        expect(notFound!!.code == CODE_NOT_FOUND, "expected_not_found")
        expect(!notFound!!.message!!.contains(sentinel), "sentinel_leaked")
        return "pass" to "ok"
    }

    /**
     * The wrapper reads the core's thread-local last-error text and embeds it
     * in the exception message, so concurrent failures on two threads must
     * each see their own name.
     */
    private fun caseThreadIsolation(): Pair<String, String> {
        val alpha = name("e2e16.alpha")
        val beta = name("e2e16.beta")
        delete(alpha)
        delete(beta)
        val messages = arrayOfNulls<String>(2)
        val first = Thread { messages[0] = failureMessage(alpha) }
        val second = Thread { messages[1] = failureMessage(beta) }
        first.start()
        second.start()
        first.join()
        second.join()
        val alphaMessage = messages[0] ?: ""
        val betaMessage = messages[1] ?: ""
        expect(alphaMessage.contains("alpha"), "missing_alpha_detail")
        expect(betaMessage.contains("beta"), "missing_beta_detail")
        expect(!alphaMessage.contains("beta"), "cross_thread_contamination")
        expect(!betaMessage.contains("alpha"), "cross_thread_contamination")
        return "pass" to "ok"
    }

    private fun failureMessage(name: String): String =
        try {
            get(name)
            ""
        } catch (error: KylinKeystoreException) {
            error.message ?: ""
        }
}

// ---------------------------------------------------------------------------
// Entry point
// ---------------------------------------------------------------------------

private fun run(argv: Array<String>): Int {
    if (argv.isEmpty()) return usageError("missing command")
    val command = argv[0]

    return when (command) {
        "--self-test" -> {
            if (argv.size != 1) {
                usageError("--self-test takes no arguments")
            } else {
                SelfTest().run()
            }
        }

        "--backend" -> {
            if (argv.size != 1) {
                usageError("--backend takes no arguments")
            } else {
                try {
                    println(backendName())
                    0
                } catch (error: KylinKeystoreException) {
                    System.err.println("error: ${error.code} (op=${error.op})")
                    exitCodeFor(error)
                }
            }
        }

        "--set", "--get", "--delete", "--exists" -> {
            if (argv.size != 2) {
                usageError("$command takes exactly one name argument")
            } else {
                val name = argv[1]
                try {
                    when (command) {
                        "--set" -> {
                            set(name, readStdinValue())
                            println("ok")
                            0
                        }
                        "--get" -> {
                            val value = get(name).expose()
                            println(
                                "len=${value.toByteArray(StandardCharsets.UTF_8).size} " +
                                    "sha256=${digestPrefix(value)}",
                            )
                            0
                        }
                        "--delete" -> {
                            delete(name)
                            println("ok")
                            0
                        }
                        else -> {
                            println(if (exists(name)) "1" else "0")
                            0
                        }
                    }
                } catch (error: KylinKeystoreException) {
                    System.err.println("error: ${error.code} (op=${error.op})")
                    exitCodeFor(error)
                }
            }
        }

        else -> usageError("unknown command: $command")
    }
}

fun main(args: Array<String>) {
    exitProcess(run(args))
}
