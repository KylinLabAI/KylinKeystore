# sampleMacDartTest

Thin CLI client for the KylinKeystore Dart wrapper (`wrappers/dart`), `dart:ffi`
over the packaged core library.

Shared contract, exit codes and self-test cases: see `../README.md`.

## Environment

```sh
export KYLINKEYSTORE_LIB="$TMPDIR/kylinkeystore/phase2/core/lib/libkylinkeystore.dylib"
```

## Build

The sample is a Dart package whose only dependency is the wrapper path
dependency (which pulls `package:ffi` from the local pub cache):

```sh
cd examples/samples/sampleMacDartTest
dart pub get --offline
```

`pub get` writes `.dart_tool/` and `pubspec.lock` next to the package; both
are disposable build products. `pubspec.lock` is git-ignored under
`examples/samples/**` (repo-root `.gitignore`), so it can never be committed.

## Run

```sh
cd examples/samples/sampleMacDartTest
dart main.dart --self-test
printf 'demo-value' | dart main.dart --set kylinkeystore.sample.demo
dart main.dart --get kylinkeystore.sample.demo
dart main.dart --exists kylinkeystore.sample.demo
dart main.dart --delete kylinkeystore.sample.demo
dart main.dart --backend
```

## Verification on this host

* `dart pub get --offline` OK; run OK (Dart 3.12)
* `--self-test` exit `0` — 13 pass, 3 skip (`E2E-13`, `E2E-17`, `E2E-18`)
* `KYLINKEYSTORE_LIB=/nonexistent/libkylinkeystore.dylib --self-test` exit `2`
* `--set <name> value-on-argv` exit `1` without touching the keystore

## Notes

`Secret.toString()` renders `****` and there is no `toJson` (`E2E-14`).
`E2E-16` runs each failing read in its own `Isolate` (a separate OS thread with
its own library state) and returns each isolate's `detail` text for comparison.
