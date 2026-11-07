package ai.kylinlab.sampleandroidkotlin

import ai.kylinlab.kylinkeystore.KylinKeystoreException
import ai.kylinlab.kylinkeystore.backendName
import ai.kylinlab.kylinkeystore.delete
import ai.kylinlab.kylinkeystore.exists
import ai.kylinlab.kylinkeystore.get
import ai.kylinlab.kylinkeystore.set
import java.util.UUID

/**
 * In-process E2E-23 smoke shared by the GUI and the instrumented test.
 *
 * The screen and the automated run therefore exercise the identical sequence
 * against the real Android Keystore. Only `expose()` reads a value; nothing is
 * logged or rendered beyond the entry name and pass/fail labels.
 */
object SelfTest {
    data class Report(val lines: List<String>, val passed: Int, val total: Int) {
        val failed: Int get() = total - passed
    }

    fun run(prefix: String = "sample-android-kotlin"): Report {
        val lines = mutableListOf<String>()
        val name = "$prefix/self-test/${UUID.randomUUID()}"
        val value = "value-${UUID.randomUUID()}"
        var passed = 0
        var total = 0

        fun check(label: String, block: () -> Unit) {
            total += 1
            try {
                block()
                passed += 1
                lines += "PASS $label"
            } catch (failure: Throwable) {
                lines += "FAIL $label: ${failure.message}"
            }
        }

        check("set/get round trip") {
            set(name, value)
            check(get(name).expose() == value) { "value mismatch" }
            check(get(name).toString() == "****") { "Secret.toString leaked" }
        }
        check("overwrite") {
            set(name, "second")
            check(get(name).expose() == "second") { "overwrite failed" }
        }
        check("exists") { check(exists(name)) { "exists false after set" } }
        check("missing get is not_found") {
            try {
                get("$name-missing")
                throw IllegalStateException("missing lookup succeeded")
            } catch (failure: KylinKeystoreException) {
                check(failure.code == "not_found") { "code was ${failure.code}" }
            }
        }
        check("delete") {
            delete(name)
            check(!exists(name)) { "entry survived delete" }
        }
        check("delete missing is ok") { delete(name) }
        check("backend") { check(backendName() == "os-keystore") { "backend ${backendName()}" } }

        lines += if (passed == total) {
            "E2E-23 PASS $passed/$total"
        } else {
            "E2E-23 FAIL ${total - passed}/$total"
        }
        return Report(lines, passed, total)
    }
}
