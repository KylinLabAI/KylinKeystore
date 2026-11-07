# sampleLinuxCppTest

Thin CLI client for the KylinKeystore C++ wrapper on Linux. Same source and
contract as `sampleMacCppTest`; only the namespace constant and this README
differ.

Shared contract, exit codes and self-test cases: see `../README.md`.

**Status: source delivered, deferred verification.** This host is macOS x86_64
and has no Linux toolchain or runner, so the sample cannot be compiled or run
here. No result is claimed.

## Environment

```sh
export KYLINKEYSTORE_LIB=/tmp/kylinkeystore/phase2/core/lib/libkylinkeystore.so
```

## Build (on a Linux host)

```sh
mkdir -p /tmp/kylinkeystore/phase2/sampleLinuxCppTest
clang++ -std=c++17 -O2 -Wall -Wextra \
  -I/tmp/kylinkeystore/phase2/core/include \
  -I wrappers/cpp/include \
  examples/samples/sampleLinuxCppTest/main.cpp \
  -o /tmp/kylinkeystore/phase2/sampleLinuxCppTest/sample -ldl
```

`-ldl` is required on glibc older than 2.34, where `dlopen` lives in libdl.

## Run (on a Linux host)

```sh
SAMPLE=/tmp/kylinkeystore/phase2/sampleLinuxCppTest/sample
"$SAMPLE" --self-test
printf 'demo-value' | "$SAMPLE" --set kylinkeystore.sample.demo
"$SAMPLE" --get kylinkeystore.sample.demo
"$SAMPLE" --exists kylinkeystore.sample.demo
"$SAMPLE" --delete kylinkeystore.sample.demo
"$SAMPLE" --backend
```

## Missing toolchain for verification

* A Linux host (glibc) with a Secret Service provider or the file backend —
  the sample itself only needs the packaged `.so`, not dev headers — absent.
* `scripts/build.py package --platform linux-x64` output to load.

Expected once built: `--self-test` exit `0` (13 pass, 3 skip); a wrong
`KYLINKEYSTORE_LIB` exit `2`.
