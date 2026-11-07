# sampleMacNodeTest

Thin CLI client for the KylinKeystore Node.js wrapper (`wrappers/node`), a
native N-API addon over the packaged core library.

Shared contract, exit codes and self-test cases: see `../README.md`.

## Build the addon

The addon must exist before the sample runs. It is built into the wrapper's
git-ignored `build/` directory with the toolchain's bundled node-gyp, offline
(the Node headers are already in the local node-gyp cache):

```sh
cd wrappers/node
NODE_GYP=$(node -e "const p=require('path');console.log(p.join(p.dirname(process.execPath),'../lib/node_modules/npm/node_modules/node-gyp/bin/node-gyp.js'))")
node "$NODE_GYP" rebuild
```

The sample itself needs no build step.

## Environment

```sh
export KYLINKEYSTORE_LIB="$TMPDIR/kylinkeystore/phase2/core/lib/libkylinkeystore.dylib"
```

## Run

```sh
node examples/samples/sampleMacNodeTest/main.js --self-test
printf 'demo-value' | node examples/samples/sampleMacNodeTest/main.js --set kylinkeystore.sample.demo
node examples/samples/sampleMacNodeTest/main.js --get kylinkeystore.sample.demo
node examples/samples/sampleMacNodeTest/main.js --exists kylinkeystore.sample.demo
node examples/samples/sampleMacNodeTest/main.js --delete kylinkeystore.sample.demo
node examples/samples/sampleMacNodeTest/main.js --backend
```

## Verification on this host

* addon build OK; sample load OK (Node 22.22)
* `--self-test` exit `0` — 12 pass, 4 skip (`E2E-13`, `E2E-16`, `E2E-17`,
  `E2E-18`)
* `KYLINKEYSTORE_LIB=/nonexistent/libkylinkeystore.dylib --self-test` exit `2`
  (`op=load` distinguishes a load failure from a missing backend)
* `--set <name> value-on-argv` exit `1` without touching the keystore

## Notes

`E2E-16` skips with `no_thread_api`: the CLI is single-threaded and the addon
is bound to this thread's core state. `E2E-14` checks `String(secret)`,
interpolation, `JSON.stringify` and `util.inspect` — all `****`.
