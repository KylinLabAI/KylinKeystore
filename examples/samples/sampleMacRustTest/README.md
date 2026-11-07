# sampleMacRustTest

Thin CLI client for the KylinKeystore Rust wrapper (`wrappers/rust`).

Shared contract, exit codes and self-test cases: see `../README.md`.

This is the one sample whose wrapper is a **link-time path dependency** on the
core crate (by design, as the plan allows). There is no runtime library load
step: `KYLINKEYSTORE_LIB` is not consulted and exit code `2` is unreachable.
This is recorded as an accepted exception in `../README.md`
§ Phase-2 acceptance exceptions. The `[workspace]` table keeps the sample out
of the repo workspace.

## Environment

None required. The sample builds and runs with no SDK environment variables.

## Build (offline, artifacts outside the repo)

```sh
cd examples/samples/sampleMacRustTest
CARGO_TARGET_DIR="$TMPDIR/kylinkeystore/phase2/sampleMacRustTest/target" \
  cargo build --release --offline
```

## Run

```sh
SAMPLE="$TMPDIR/kylinkeystore/phase2/sampleMacRustTest/target/release/sample"
"$SAMPLE" --self-test
printf 'demo-value' | "$SAMPLE" --set kylinkeystore.sample.demo
"$SAMPLE" --get kylinkeystore.sample.demo
"$SAMPLE" --exists kylinkeystore.sample.demo
"$SAMPLE" --delete kylinkeystore.sample.demo
"$SAMPLE" --backend
```

## Verification on this host

* build OK (`cargo build --release --offline`)
* `--self-test` exit `0` — 12 pass, 4 skip (`E2E-13`, `E2E-16`, `E2E-17`,
  `E2E-18`)
* `KYLINKEYSTORE_LIB=/nonexistent/libkylinkeystore.dylib --backend` still exit
  `0`, because nothing is loaded at run time
* `--set <name> value-on-argv` exit `1` without touching the keystore

## Notes

* A missing entry is `Ok(None)` rather than a `not_found` error, so `E2E-05`
  passes with reason `not_found_is_none` and `--get` on a missing name prints
  `error: not_found` and exits `1`.
* The facade exposes no thread-local last-error text, so `E2E-16` skips with
  `no_last_error_api`.
* `RedactedSecret` renders `****` for both `Display` and `Debug`, which
  `E2E-14` asserts together with `expose()`.
