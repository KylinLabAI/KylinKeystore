# sampleMacKotlinTest

Thin CLI client for the KylinKeystore Kotlin wrapper
(`ai.kylinlab.kylinkeystore`), JNA over the packaged core library.

Shared contract, exit codes and self-test cases: see `../README.md`.

## Environment

```sh
export KYLINKEYSTORE_LIB="$TMPDIR/kylinkeystore/phase2/core/lib/libkylinkeystore.dylib"
```

## Build

JNA and the Kotlin standard library are resolved from the local offline
installation (`kotlinc` on `PATH`; JNA from the Gradle/Maven cache — the same
recipe `test/runners/conformance.py` uses).

```sh
JNA="${KYLINKEYSTORE_EXTRA_JARS:-$HOME/.m2/repository/net/java/dev/jna/jna/5.14.0/jna-5.14.0.jar}"
OUT="$TMPDIR/kylinkeystore/phase2/sampleMacKotlinTest/classes"
mkdir -p "$OUT"
kotlinc -cp "$JNA" -d "$OUT" \
  wrappers/kotlin/src/main/kotlin/ai/kylinlab/kylinkeystore/KylinKeystore.kt \
  examples/samples/sampleMacKotlinTest/Sample.kt
```

## Run

`KOTLIN_LIB` is the `lib` directory of your kotlinc installation (it holds
`kotlin-stdlib.jar`):

```sh
KOTLIN_LIB=/path/to/kotlinc/lib
```

```sh
CP="$OUT:$JNA:$KOTLIN_LIB/kotlin-stdlib.jar"
java -cp "$CP" sample.SampleKt --self-test
printf 'demo-value' | java -cp "$CP" sample.SampleKt --set kylinkeystore.sample.demo
java -cp "$CP" sample.SampleKt --get kylinkeystore.sample.demo
java -cp "$CP" sample.SampleKt --exists kylinkeystore.sample.demo
java -cp "$CP" sample.SampleKt --delete kylinkeystore.sample.demo
java -cp "$CP" sample.SampleKt --backend
```

## Verification on this host

* build OK (`kotlinc` on JDK 21)
* `--self-test` exit `0` — 13 pass, 3 skip (`E2E-13`, `E2E-17`, `E2E-18`)
* `KYLINKEYSTORE_LIB=/nonexistent/libkylinkeystore.dylib --self-test` exit `2`
* `--set <name> value-on-argv` exit `1` without touching the keystore

## Notes

The sample lives in package `sample` and imports the wrapper's public top-level
functions, so no wrapper internals are reachable. `E2E-16` uses two `Thread`s
and compares the thread-local last-error text embedded in each exception.
