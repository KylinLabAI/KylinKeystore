# sampleLinuxGoTest

Thin CLI client for the KylinKeystore Go wrapper on Linux.

Shared contract, exit codes and self-test cases: see `../README.md`.

**Status: source delivered, deferred verification.** This host is macOS x86_64;
there is no Linux runner and no Linux core slice. No result is claimed.

## Environment

```sh
export KYLINKEYSTORE_LIB=/tmp/kylinkeystore/phase2/core/lib/libkylinkeystore.so
```

## Build (on a Linux host, offline)

```sh
mkdir -p /tmp/kylinkeystore/phase2/sampleLinuxGoTest
cd examples/samples/sampleLinuxGoTest
GOFLAGS=-mod=mod GOPROXY=off \
  go build -o /tmp/kylinkeystore/phase2/sampleLinuxGoTest/sample .
```

The module `replace`s `../../../wrappers/go` and ships the wrapper's `go.sum`.
The godbus dependency is pure Go: no `libdbus` headers and no cgo are needed.

## Run (on a Linux host)

```sh
SAMPLE=/tmp/kylinkeystore/phase2/sampleLinuxGoTest/sample
"$SAMPLE" --self-test
printf 'demo-value' | "$SAMPLE" --set kylinkeystore.sample.demo
"$SAMPLE" --get kylinkeystore.sample.demo
"$SAMPLE" --exists kylinkeystore.sample.demo
"$SAMPLE" --delete kylinkeystore.sample.demo
"$SAMPLE" --backend
```

## Missing toolchain for verification

* A Linux host with the Secret Service provider or the file backend.
* `scripts/build.py package --platform linux-x64` output to load.

Expected once run: `--self-test` exit `0` (12 pass, 4 skip); the Go wrapper's
pure-Go fallback means a wrong `KYLINKEYSTORE_LIB` still succeeds (see
`../README.md` § Phase-2 acceptance exceptions).
