# sampleLinuxJavaTest

Thin CLI client for the KylinKeystore Java wrapper on Linux.

Shared contract, exit codes and self-test cases: see `../README.md`.

**Status: source delivered, deferred verification.** This host is macOS x86_64;
there is no Linux JVM/runner and no Linux core slice. No result is claimed.
The class files themselves are platform-independent, but execution needs the
Linux `.so`.

## Environment

```sh
export KYLINKEYSTORE_LIB=/tmp/kylinkeystore/phase2/core/lib/libkylinkeystore.so
```

## Build (on a Linux host)

```sh
JNA="${KYLINKEYSTORE_EXTRA_JARS:-$HOME/.m2/repository/net/java/dev/jna/jna/5.14.0/jna-5.14.0.jar}"
OUT=/tmp/kylinkeystore/phase2/sampleLinuxJavaTest/classes
mkdir -p "$OUT"
javac -encoding UTF-8 -cp "$JNA" -d "$OUT" \
  wrappers/java/src/main/java/ai/kylinlab/kylinkeystore/KylinKeystore.java \
  examples/samples/sampleLinuxJavaTest/Sample.java
```

## Run (on a Linux host)

```sh
CP="$OUT:$JNA"
java -cp "$CP" Sample --self-test
printf 'demo-value' | java -cp "$CP" Sample --set kylinkeystore.sample.demo
java -cp "$CP" Sample --get kylinkeystore.sample.demo
java -cp "$CP" Sample --exists kylinkeystore.sample.demo
java -cp "$CP" Sample --delete kylinkeystore.sample.demo
java -cp "$CP" Sample --backend
```

## Missing toolchain for verification

* A Linux JDK 17+ and a Linux runner with a Secret Service provider or the
  file backend.
* `scripts/build.py package --platform linux-x64` output to load.

Expected once run: `--self-test` exit `0` (13 pass, 3 skip); a wrong
`KYLINKEYSTORE_LIB` exit `2`.
