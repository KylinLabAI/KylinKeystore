# test/

Centralized cross-language conformance suite for KylinKeystore wrappers.

The suite exists to prove the SDK plan's cross-language invariant: the same
`name` stored through any wrapper is readable through any other wrapper, with
identical behaviour on the success and error paths. There is **one** fixture
(`fixtures/cases.json`) and **one** conformance orchestrator
(`runners/conformance.py`); each language contributes only a thin JSON-lines
RPC process. `runners/e2e.py` is the sibling E2E orchestrator: it reuses the
same runners and fixture, then adds the interop matrix, masking, ABI, artifact
and host-boundary cases the plan's §4 defines (E2E-01…E2E-23).

## Layout

`test/` is a fixed top-level tree of **peer suites** (test-automation-guide.md
§2). Each suite owns its own runner; `fixtures/` and `tools/` are shared. This
file is the suite map — what each folder covers, how to run it, and any
deliberately omitted suites.

| Suite | Covers | Runner |
|-------|--------|--------|
| `test/unit/` | offline contract tests for the E2E case set, canonical JSON, byte-identical comparison and the TODO-027 hermetic bootstrap gate (`test/unit/test_non_interactive_git_env.py`) | `python3 scripts/build.py test` (discovery owned by the build entry; the hermetic gate is mandatory) |
| `test/integration/` | build-entry wiring: `--e2e` placement and thin CI orchestration | same |
| `test/e2e/` | **strict external consumer** of published bytes; 11-app / 6-platform N+M matrix | `python3 scripts/build.py test --e2e --strict` |
| `test/runners/` | in-repo smoke + cross-language conformance + the retired plan's E2E-01…23 harness | `test/runners/conformance.py`, `test/runners/e2e.py` |
| `test/fixtures/` | shared `cases.json` for the in-repo conformance layer | consumed by `test/runners/` |
| `test/tools/` | shared helpers (`canonical_json.py`) used by every suite | imported, never a standalone entry |
| `test/performance/` | **omitted**: no load/soak SLO is defined for the secret-storage contract, so no empty suite is created | — |

`test/e2e/` is designed to stay isolated from `core/`, `wrappers/` and
`build/`: it declares the SDK through a committed declaration + lock and its
helpers refuse a run when the published-bytes resolver is unavailable. Actual
resolution through `kyart install --frozen` is delegated to the store CLI at CI
time and is **not** implemented by this contract skeleton. The matrix, case
contract, exit codes and justified omissions live in
[`e2e/README.md`](e2e/README.md). `examples/samples/` remains a set of
developer examples, not release evidence.

```text
test/
  unit/                        offline contract tests (peer suite)
  integration/                 build-entry wiring tests (peer suite)
  e2e/                         external-consumer sample-app matrix (peer suite)
  tools/canonical_json.py      shared canonical JSON encoding
  fixtures/cases.json          stateful conformance cases (single source of truth)
  runners/conformance.py       orchestrator (builds core + per-language deps, drives runners)
  runners/e2e.py               cross-language E2E harness (plan §4, E2E-01…E2E-23)
  runners/rust_runner/         Rust RPC process over wrappers/rust
```

Every other language ships its RPC process next to its wrapper; the
orchestrator builds it into the system temp dir (or the wrapper's gitignored
build dir) before starting it:

| Language | Runner | Build by the orchestrator |
|----------|--------|---------------------------|
| go | `wrappers/go/cmd/conformance-runner/` | `go run` |
| python | `wrappers/python/conformance_runner.py` | — (stdlib) |
| dart | `wrappers/dart/tool/conformance_runner.dart` | `dart run` |
| cpp | `wrappers/cpp/src/conformance_runner.cpp` | MSVC → temp (via vcvars) |
| java | `wrappers/java/.../ConformanceRunner.java` | `javac` → temp (JNA/gson jars) |
| kotlin | `wrappers/kotlin/.../ConformanceRunner.kt` | `kotlin-compiler-embeddable` → temp |
| node | `wrappers/node/tool/conformance-runner.js` | node-gyp → `wrappers/node/build/` |
| js-lite | `wrappers/js-lite/tool/conformance-runner.js` | builds the wasm module (needs `KYLINKEYSTORE_WASM`); the Node addon it binds as host → `wrappers/node/build/` |
| swift | `wrappers/swift/Sources/KylinKeystoreConformanceRunner/` | `swift build -c release --product` → `wrappers/swift/.build/release/` |

The js-lite runner is the Web row: it loads the core compiled to
`wasm32-unknown-unknown` and binds the module's five host imports to the repo's
native Node addon, so the shared fixture proves the Web path reaches a real OS
keystore rather than a mock. `scripts/build.py test --lang js-lite` builds both
halves and exports `KYLINKEYSTORE_WASM`; a direct invocation needs that variable
set to the built module (the runner falls back to the `build/…/wasm32-unknown-unknown/`
layout).

The Swift row builds the executable **first** and then runs the built binary:
`swift run` would put SwiftPM's build log on the same stdout the JSON-lines
protocol uses. A host without `swift` normally never reaches this runner —
`build test` probes the toolchain, so `--lang swift` is skipped loudly there. A
direct `conformance.py --lang swift` on such a host reports
`FAIL: cannot start runner` for that language and counts its steps as failed
(the factory call is inside the same guard as `start()`).

Dependency resolution notes: Java/Kotlin jars come from the offline
gradle/maven caches (`KYLINKEYSTORE_EXTRA_JARS` overrides, jar paths joined
with the platform path separator); the Node addon builds with the
npm-bundled node-gyp (`NODE_GYP_JS` overrides the script path).

## Run

```bash
# js-lite loads the core compiled to wasm32 instead of a native library — build it
# once (or just use `scripts/build.py test --lang js-lite`, which builds both halves).
python scripts/build.py build --platform any --lang js-lite

# Build the core library, then run every registered language.
python test/runners/conformance.py --lang rust --lang go --lang python \
    --lang dart --lang cpp --lang java --lang kotlin --lang node --lang js-lite --lang swift

# Skip the build when build/<platform>/<config>/ is already fresh (scripts/build.py
# redirects cargo output there via CARGO_TARGET_DIR — never a second target/ root).
python test/runners/conformance.py --lang rust --no-build

# A single language (`--lang` choices are data-driven from the RUNNERS table).
python test/runners/conformance.py --lang python
```

The orchestrator accepts an explicit `--library <path>` (used by CI for the
packaged slice), stages it into the app-owned bundle at
`build/<platform>/<config>/{lib,bin}`, and launches every runner with a clean
module environment. Without `--library` it resolves the core from that bundle
only; legacy `target/` walk-ups and bare-name loader search are not used.

## Cross-language E2E harness (plan §4)

`runners/e2e.py` is the Phase 3 gate. It starts one conformance runner per
requested language and drives the plan's case list:

| Case | What it proves | Evidence source |
|------|----------------|-----------------|
| E2E-01 | the packaged slice loads; an explicit missing-library path fails closed | runner start + `backend`, Python `set_library_path` probe |
| E2E-02 | every wrapper reports the same backend id | shared `backend_name` fixture |
| E2E-03…E2E-10 | round trip, overwrite, missing, delete-missing, empty, unicode, long | shared fixture, one run per language |
| E2E-07 | `exists` is true/false for present/absent entries | direct exists probe |
| E2E-11 | embedded NUL is rejected | shared `embedded_nul_rejected` fixture |
| E2E-12 | a lone surrogate is rejected before the keystore is touched | Python wrapper probe (other languages: Phase 2 sample self-test) |
| E2E-13 | write in A, read in B for every ordered pair | interop matrix report |
| E2E-14 | `str`/`repr`/format never render a value | Python wrapper probe |
| E2E-15 | error text names the entry/kind, never the value | RPC `invalid_arg` message check |
| E2E-16 | `last_error` is thread-local | direct C ABI probe in two threads |
| E2E-17 | no Secret Service and no `pass` fails closed | Linux-only `dbus-run-session` probe |
| E2E-18 | two processes do not interfere | two runner processes, 6 interleaved rounds |
| E2E-19 | exactly the six C ABI symbols; header contract | `dumpbin`/`nm` + `cargo test --test abi_header_contract` |
| E2E-20 | sidecar digest + in-package metadata match the asset | `build/dist/*.tar.gz` |
| E2E-21 | Go `CGO_ENABLED=0` fails closed (no pure-Go fallback) | throwaway module calling `Get`, expects `backend_unavailable` |
| E2E-22 | Credential Manager size boundary is stable | Windows-only 1024/1200/2048 probe |
| E2E-23 | mobile samples pass their in-app self-test against the real OS keystore | each sample's `run.sh` on an iOS simulator / Android emulator |

```bash
# Build/package a slice, then run every language this host supports.
python scripts/build.py build --platform windows-x64 --lang rust
python scripts/build.py package --platform windows-x64
python test/runners/e2e.py --lang python,node,cpp,go,rust --strict --real-os

# Test a published artifact instead of the repo build (requires build/dist).
python test/runners/e2e.py --lang python,node --mode packaged --no-build --real-os

# A single case, with the repo's in-process build.
python test/runners/e2e.py --lang python --case E2E-19 --real-os

# E2E-23: all four mobile samples, reusing prebuilt slices on a macOS host
# (the simulator/emulator must be booted; adb must be on PATH).
KYLINKEYSTORE_IOS_SLICE=build/ios-arm64/release/stage/core \
KYLINKEYSTORE_ANDROID_LIB=/path/to/x86_64-android/lib \
KYLINKEYSTORE_ANDROID_ABI=x86_64 \
  python test/runners/e2e.py --lang rust --case E2E-23 --no-build --real-os
```

Real-OS validation is **opt-in**. Without `--real-os` (or
`KYLINKEYSTORE_RUN_REAL_OS=1`) the harness neither resolves nor loads the core
and records every store-touching case as a documented skip, so a local run
cannot pop a system authorization dialog; only E2E-20 (artifact integrity) and
E2E-21 (Go no-CGO fail-closed) run unconditionally. CI passes the opt-in
(`--real-os` in the Woodpecker steps, `KYLINKEYSTORE_RUN_REAL_OS=1` on the
GitHub test jobs) so the real backend stays covered. The Rust wrapper's
real-store round trip uses the same variable:
`KYLINKEYSTORE_RUN_REAL_OS=1 cargo test --workspace`.

`E2E-23` builds nothing itself: each sample's `run.sh` stages the slice named by
`KYLINKEYSTORE_IOS_SLICE` / `KYLINKEYSTORE_ANDROID_LIB` (with
`KYLINKEYSTORE_ANDROID_ABI` selecting the ABI directory) and drives the in-app
self-test. The case reports `skip` when the iOS toolchain is absent or no Android
device is attached; `KYLINKEYSTORE_SKIP_MOBILE_E2E=1` force-skips it.

`--mode` selects the core under test: `auto` prefers the newest
`build/dist/kylinkeystore-<version>-<host>.tar.gz`, falls back to the repo
build; `packaged` requires the artifact; `in-process` uses the repo build.
`--strict` fails on any case that is skipped for a reason that is not one of
the documented host deferrals above. Documented deferrals currently are:
E2E-17 outside Linux (or when `pass` is installed), E2E-21 on Windows or
without a `go` toolchain (R5 changes Unix only), E2E-22 outside Windows,
E2E-20 with an empty `build/dist`, E2E-19 when the symbol tool is absent, and
E2E-13 on macOS (the Keychain is per-app, plan §7 R9, until a shared access
group is verified), and E2E-23 when the host has no iOS toolchain or no attached
Android device (or `KYLINKEYSTORE_SKIP_MOBILE_E2E` is set). The harness prints
byte lengths, hashes, case ids and language names only — never a stored value.

CI wiring: each desktop `test` row runs the harness after the script-owned
suite; `e2e-core` loads the packaged slice through Python plus one native
binding per platform (JNA on Windows, Node on macOS, C++ on Linux, plan R12).

## Fixture schema

```jsonc
{
  "namespace": "kylinkeystore.conformance",
  "cases": [
    {
      "name": "round_trip",
      "vars": { "value": "..." },
      "steps": [
        { "op": "delete", "name": "$ns.$run.$case" },
        { "op": "exists", "name": "$ns.$run.$case", "expect": { "exists": false } },
        { "op": "set",    "name": "$ns.$run.$case", "value": "$value" },
        { "op": "get",    "name": "$ns.$run.$case", "expect": { "value": "$value" } }
      ]
    }
  ]
}
```

- `$ns`, `$run`, and `$case` are provided by the orchestrator. `$run` is unique
  per invocation, so concurrent runs never collide.
- `vars` are expanded once per case (a var may reference the built-ins).
- A value may be `{"repeat": {"text": "k", "count": 1200}}` to generate a long
  fixture without a 1200-character JSON literal.
- A step without `expect` expects success (`{"ok": true}`).
- `expect` is exactly one of `{"ok": true}`, `{"error": "<code>"}`,
  `{"value": "<string>"}`, `{"exists": true|false}`, or
  `{"backend": "os-keystore"}`.
- `Template` rules apply: write a literal `$` as `$$`.

## Runner protocol

One JSON object per line on stdin, one per line on stdout:

| Request | Success response | Failure response |
|---------|------------------|------------------|
| `{"op":"set","name":...,"value":...}` | `{"ok":true}` | `{"ok":false,"error":"<code>","message":"..."}` |
| `{"op":"get","name":...}` | `{"ok":true,"value":"..."}` | same |
| `{"op":"delete","name":...}` | `{"ok":true}` | same |
| `{"op":"exists","name":...}` | `{"ok":true,"exists":true}` | same |
| `{"op":"backend"}` | `{"ok":true,"backend":"os-keystore"}` | same |

Stable error codes: `invalid_arg`, `invalid_utf8`, `not_found`,
`buffer_too_small`, `backend_unavailable`, `access_denied`, `not_utf8`, `other`.

## Security

- Fixture values are test data, not real secrets.
- On a mismatch the orchestrator prints only the UTF-8 byte length and a
  SHA-256 prefix — never the value.
- Every case is cleaned up with best-effort deletes after it runs, including on
  failure.

## Platform note

The long-value case is 1200 bytes because Windows Credential Manager rejects
secrets around 1400+ bytes. It still exercises the wrappers' buffer-doubling
path, which starts at 1024 bytes.
