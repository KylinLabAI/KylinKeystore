package ai.kylinlab.samples

import ai.kylinlab.samples.Sample
import kotlin.system.exitProcess

/** Thin entry point for `sampleLinuxKotlinTest`. */
fun main(args: Array<String>) {
    exitProcess(Sample.run(args))
}
