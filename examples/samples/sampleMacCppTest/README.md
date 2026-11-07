# sampleMacCppTest

Thin CLI client for the KylinKeystore C++ wrapper
(`wrappers/cpp/include/kylinkeystore.hpp`). Header-only wrapper; the core
library is loaded at run time through the shared wrapper contract.

Shared contract, exit codes and self-test cases: see `../README.md`.

## Environment

```sh
export KYLINKEYSTORE_LIB="$TMPDIR/kylinkeystore/phase2/core/lib/libkylinkeystore.dylib"
```

`KYLINKEYSTORE_DIR` may be used instead. No path is hardcoded in the source.

## Build

```sh
mkdir -p "$TMPDIR/kylinkeystore/phase2/sampleMacCppTest"
clang++ -std=c++17 -O2 -Wall -Wextra \
  -I"$TMPDIR/kylinkeystore/phase2/core/include" \
  -I wrappers/cpp/include \
  examples/samples/sampleMacCppTest/main.cpp \
  -o "$TMPDIR/kylinkeystore/phase2/sampleMacCppTest/sample"
```

## Run

```sh
SAMPLE="$TMPDIR/kylinkeystore/phase2/sampleMacCppTest/sample"
"$SAMPLE" --self-test
printf 'demo-value' | "$SAMPLE" --set kylinkeystore.sample.demo
"$SAMPLE" --get kylinkeystore.sample.demo     # len=10 sha256=<16 hex>
"$SAMPLE" --exists kylinkeystore.sample.demo  # 1
"$SAMPLE" --delete kylinkeystore.sample.demo  # ok
"$SAMPLE" --backend                           # os-keystore
```

## Verification on this host

* build OK (Apple clang, C++17)
* `--self-test` exit `0` — 13 pass, 3 skip (`E2E-13`, `E2E-17`, `E2E-18`)
* `KYLINKEYSTORE_LIB=/nonexistent/libkylinkeystore.dylib --self-test` exit `2`
  (no pure-language fallback exists)
* `--set <name> value-on-argv` exit `1` without touching the keystore

## Notes

`Secret` has no stream operator or conversion operator — a compile-time
`static_assert` in the sample rejects one — so `E2E-14` proves masking by the
absence of any rendering surface, plus `expose()` returning the exact value.
`E2E-16` runs two `std::thread`s and compares each thread's `Error::detail()`.
