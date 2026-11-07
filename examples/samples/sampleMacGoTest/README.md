# sampleMacGoTest

Thin CLI client for the KylinKeystore Go wrapper (`wrappers/go/kylinkeystore`).
cgo is enabled, so the wrapper loads the packaged core library at run time.

Shared contract, exit codes and self-test cases: see `../README.md`.

## Environment

```sh
export KYLINKEYSTORE_LIB="$TMPDIR/kylinkeystore/phase2/core/lib/libkylinkeystore.dylib"
```

## Build (offline)

```sh
mkdir -p "$TMPDIR/kylinkeystore/phase2/sampleMacGoTest"
cd examples/samples/sampleMacGoTest
GOFLAGS=-mod=mod GOPROXY=off \
  go build -o "$TMPDIR/kylinkeystore/phase2/sampleMacGoTest/sample" .
```

The module uses a `replace` to `../../../wrappers/go` and ships the wrapper's
`go.sum`, so `GOPROXY=off` resolves everything from the local module cache.

## Run

```sh
SAMPLE="$TMPDIR/kylinkeystore/phase2/sampleMacGoTest/sample"
"$SAMPLE" --self-test
printf 'demo-value' | "$SAMPLE" --set kylinkeystore.sample.demo
"$SAMPLE" --get kylinkeystore.sample.demo
"$SAMPLE" --exists kylinkeystore.sample.demo
"$SAMPLE" --delete kylinkeystore.sample.demo
"$SAMPLE" --backend
```

## Verification on this host

* build OK (`go1.27.3`, cgo enabled)
* `--self-test` exit `0` — 12 pass, 4 skip (`E2E-13`, `E2E-16`, `E2E-17`,
  `E2E-18`)
* `KYLINKEYSTORE_LIB=/nonexistent/libkylinkeystore.dylib --backend` exit `0`
  and prints `os-keystore`: the wrapper falls back to its pure-Go keystore
  (`abi_purego.go`), so this sample does **not** fail closed. This is an
  accepted exception recorded in `../README.md`
  § Phase-2 acceptance exceptions, not forced to exit `2`.
* `--set <name> value-on-argv` exit `1` without touching the keystore

## Notes

* `E2E-16` skips with `no_last_error_api`: the wrapper deliberately does not
  surface the core's thread-local last-error text, because a goroutine may
  migrate between OS threads.
* Because load failures and a missing keystore share the
  `backend_unavailable` code, this sample maps that code to exit `3`; there is
  no `op == "load"` case to distinguish.
* `Secret.String()` / `%v` / `%#v` all render `****` (`E2E-14`).
