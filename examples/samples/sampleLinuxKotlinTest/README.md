# sampleLinuxKotlinTest

Thin CLI client for the KylinKeystore Kotlin wrapper on Linux.

Shared contract, exit codes and self-test cases: see `../README.md`.

**Status: source delivered, deferred verification.** This host is macOS x86_64;
there is no Linux JVM/runner and no Linux core slice. No result is claimed.

## Environment

```sh
export KYLINKEYSTORE_LIB=/tmp/kylinkeystore/phase2/core/lib/libkylinkeystore.so
```

## Build (on a Linux host)

```sh
JNA="${KYLINKEYSTORE_EXTRA_JARS:-$HOME/.m2/repository/net/java/dev/jna/jna/5.14.0/jna-5.14.0.jar}"
OUT=/tmp/kylinkeystore/phase2/sampleLinuxKotlinTest/classes
mkdir -p "$OUT"
kotlinc -cp "$JNA" -d "$OUT" \
  wrappers/kotlin/src/main/kotlin/ai/kylinlab/kylinkeystore/KylinKeystore.kt \
  examples/samples/sampleLinuxKotlinTest/Sample.kt
```

## Run (on a Linux host)

```sh
KOTLIN_LIB=/path/to/kotlinc/lib   # holds kotlin-stdlib.jar
CP="$OUT:$JNA:$KOTLIN_LIB/kotlin-stdlib.jar"
java -cp "$CP" sample.SampleKt --self-test
printf 'demo-value' | java -cp "$CP" sample.SampleKt --set kylinkeystore.sample.demo
java -cp "$CP" sample.SampleKt --get kylinkeystore.sample.demo
java -cp "$CP" sample.SampleKt --exists kylinkeystore.sample.demo
java -cp "$CP" sample.SampleKt --delete kylinkeystore.sample.demo
java -cp "$CP" sample.SampleKt --backend
```

## Missing toolchain for verification

* A Linux JDK 17+ with `kotlinc` and a Linux runner.
* `scripts/build.py package --platform linux-x64` output to load.

Expected once run: `--self-test` exit `0` (13 pass, 3 skip); a wrong
`KYLINKEYSTORE_LIB` exit `2`.
