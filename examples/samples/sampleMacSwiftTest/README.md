# sampleMacSwiftTest

Thin CLI client for the KylinKeystore Swift wrapper (`wrappers/swift`), pure
Swift `dlopen`/`dlsym` over the packaged core library.

Shared contract, exit codes and self-test cases: see `../README.md`.

## Environment

```sh
export KYLINKEYSTORE_LIB="$TMPDIR/kylinkeystore/phase2/core/lib/libkylinkeystore.dylib"
```

## Build

SwiftPM with a path dependency on `../../../wrappers/swift`; the scratch path
keeps `.build` out of the repository:

```sh
cd examples/samples/sampleMacSwiftTest
swift build -c release \
  --scratch-path "$TMPDIR/kylinkeystore/phase2/sampleMacSwiftTest/build"
```

The package declares `platforms: [.macOS(.v12)]` because the CLI digest uses
CryptoKit's SHA-256.

## Run

```sh
SAMPLE="$TMPDIR/kylinkeystore/phase2/sampleMacSwiftTest/build/release/sample"
"$SAMPLE" --self-test
printf 'demo-value' | "$SAMPLE" --set kylinkeystore.sample.demo
"$SAMPLE" --get kylinkeystore.sample.demo
"$SAMPLE" --exists kylinkeystore.sample.demo
"$SAMPLE" --delete kylinkeystore.sample.demo
"$SAMPLE" --backend
```

## Verification on this host

* build OK (Swift 6.3.2, tools-version 5.9)
* `--self-test` exit `0` — 13 pass, 3 skip (`E2E-13`, `E2E-17`, `E2E-18`)
* `KYLINKEYSTORE_LIB=/nonexistent/libkylinkeystore.dylib --self-test` exit `2`
* `--set <name> value-on-argv` exit `1` without touching the keystore

## Notes

`description`, `debugDescription`, interpolation, `String(describing:)` and
`String(reflecting:)` all render `****` (`E2E-14`). `E2E-16` dispatches the two
failing reads on separate global-queue tasks and compares each task's
`KylinKeystoreError.detail`.
