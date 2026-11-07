# sampleMacJavaTest

Thin CLI client for the KylinKeystore Java wrapper
(`ai.kylinlab.kylinkeystore.KylinKeystore`), JNA over the packaged core library.

Shared contract, exit codes and self-test cases: see `../README.md`.

## Environment

```sh
export KYLINKEYSTORE_LIB="$TMPDIR/kylinkeystore/phase2/core/lib/libkylinkeystore.dylib"
```

## Build

JNA is resolved offline from the local Gradle/Maven cache (the same recipe
`test/runners/conformance.py` uses). Set `KYLINKEYSTORE_EXTRA_JARS` if your
cache lives elsewhere.

```sh
JNA="${KYLINKEYSTORE_EXTRA_JARS:-$HOME/.m2/repository/net/java/dev/jna/jna/5.14.0/jna-5.14.0.jar}"
OUT="$TMPDIR/kylinkeystore/phase2/sampleMacJavaTest/classes"
mkdir -p "$OUT"
javac -encoding UTF-8 -cp "$JNA" -d "$OUT" \
  wrappers/java/src/main/java/ai/kylinlab/kylinkeystore/KylinKeystore.java \
  examples/samples/sampleMacJavaTest/Sample.java
```

## Run

```sh
CP="$OUT:$JNA"
java -cp "$CP" Sample --self-test
printf 'demo-value' | java -cp "$CP" Sample --set kylinkeystore.sample.demo
java -cp "$CP" Sample --get kylinkeystore.sample.demo
java -cp "$CP" Sample --exists kylinkeystore.sample.demo
java -cp "$CP" Sample --delete kylinkeystore.sample.demo
java -cp "$CP" Sample --backend
```

## Verification on this host

* build OK (`javac` 21)
* `--self-test` exit `0` — 13 pass, 3 skip (`E2E-13`, `E2E-17`, `E2E-18`)
* `KYLINKEYSTORE_LIB=/nonexistent/libkylinkeystore.dylib --self-test` exit `2`
* `--set <name> value-on-argv` exit `1` without touching the keystore
* `--get` digest cross-checked against the Python sample's SHA-256 for the
  same value (`len` and digest match)

## Notes

`Secret.toString()` renders `****` and the type has no serializer (`E2E-14`).
`E2E-16` starts two `Thread`s: the wrapper embeds the core's thread-local
last-error text into the exception message, so each thread must see only its
own name.
