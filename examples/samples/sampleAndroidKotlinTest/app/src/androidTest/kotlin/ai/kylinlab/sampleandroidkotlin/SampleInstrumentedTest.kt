package ai.kylinlab.sampleandroidkotlin

import ai.kylinlab.kylinkeystore.initialize
import androidx.test.platform.app.InstrumentationRegistry
import org.junit.Assert.assertEquals
import org.junit.Test

/**
 * E2E-23 on an emulator/device: the APK carries the staged
 * `libkylinkeystore.so` and the shared self-test runs against the real
 * Android Keystore.
 */
class SampleInstrumentedTest {
    @Test
    fun mobileSmoke() {
        initialize(InstrumentationRegistry.getInstrumentation().targetContext)
        val report = SelfTest.run(prefix = "sample-android-kotlin-instrumented")
        report.lines.forEach { println(it) }
        if (report.failed == 0) {
            println("case=E2E-23 result=pass reason=ok")
        } else {
            val firstFailure = report.lines.firstOrNull { it.startsWith("FAIL") } ?: "unknown"
            println("case=E2E-23 result=fail reason=${firstFailure.replace(' ', '_')}")
        }
        assertEquals("reported failures", 0, report.failed)
        assertEquals("case count", 7, report.total)
    }
}
