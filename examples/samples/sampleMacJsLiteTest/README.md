# sampleMacJsLiteTest

Thin CLI client for the KylinKeystore Web/WASM wrapper (`wrappers/js-lite`).

Shared contract, exit codes and self-test cases: see `../README.md`.

The Web binding has no keystore of its own: the host imports supply storage.
This sample binds them to the repo's native Node addon (`wrappers/node`), the
same adapter `wrappers/js-lite/tool/conformance-runner.js` uses. The sample
itself is only argv parsing, stdin, and the CLI contract.

## Build the two runtime pieces

1. The WASM core (once, from the repo root):

```sh
python3 scripts/build.py build --platform any --lang js-lite
python3 scripts/build.py package --platform any
mkdir -p "$TMPDIR/kylinkeystore/phase2/jslite"
tar -xzf build/dist/kylinkeystore-v0.1.0-jslite-any.tar.gz -C "$TMPDIR/kylinkeystore/phase2/jslite"
```

2. The native host adapter (`wrappers/node`, git-ignored `build/`):

```sh
cd wrappers/node
NODE_GYP=$(node -e "const p=require('path');console.log(p.join(p.dirname(process.execPath),'../lib/node_modules/npm/node_modules/node-gyp/bin/node-gyp.js'))")
node "$NODE_GYP" rebuild
```

## Environment

```sh
export KYLINKEYSTORE_WASM="$TMPDIR/kylinkeystore/phase2/jslite/kylinkeystore.wasm"
export KYLINKEYSTORE_LIB="$TMPDIR/kylinkeystore/phase2/core/lib/libkylinkeystore.dylib"
```

## Run

```sh
node examples/samples/sampleMacJsLiteTest/main.js --self-test
printf 'demo-value' | node examples/samples/sampleMacJsLiteTest/main.js --set kylinkeystore.sample.demo
node examples/samples/sampleMacJsLiteTest/main.js --get kylinkeystore.sample.demo
node examples/samples/sampleMacJsLiteTest/main.js --exists kylinkeystore.sample.demo
node examples/samples/sampleMacJsLiteTest/main.js --delete kylinkeystore.sample.demo
node examples/samples/sampleMacJsLiteTest/main.js --backend
```

## Verification on this host

* WASM package + addon built; sample load OK (Node 22.22)
* `--self-test` exit `0` — 12 pass, 4 skip (`E2E-13`, `E2E-16`, `E2E-17`,
  `E2E-18`)
* `KYLINKEYSTORE_LIB=/nonexistent/libkylinkeystore.dylib --self-test` exit `2`
  — js-lite only carries the stable code, so the sample keeps the underlying
  host error (`op == "load"`) to tell a load failure from a missing backend
* `KYLINKEYSTORE_WASM=/nonexistent/kylinkeystore.wasm` is a core-load failure:
  the CLI prints `error: backend_unavailable (op=load)` and exits `2`, and
  `--self-test` reports `backend_unavailable` for every keystore case and
  exits `2`
* `--set <name> value-on-argv` exit `1` without touching the keystore

## Notes

js-lite renders secrets as `[REDACTED]` (not `****`) and returns `null` for
a missing entry. `E2E-14` therefore asserts the `[REDACTED]` token and the
absence of the value across `String()`, interpolation, `JSON.stringify` and
`util.inspect`; `E2E-05` treats `null` as the not_found surface. `E2E-16`
skips with `no_thread_api` because the binding runs on the host's single JS
thread.
