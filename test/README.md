# test/

Centralized cross-language conformance suite for KylinKeystore wrappers.

The suite exists to prove the SDK plan's cross-language invariant: the same
`name` stored through any wrapper is readable through any other wrapper, with
identical behaviour on the success and error paths. There is **one** fixture
(`fixtures/cases.json`) and **one** orchestrator (`runners/conformance.py`);
each language contributes only a thin JSON-lines RPC process.

## Layout

```text
test/
  fixtures/cases.json          stateful conformance cases (single source of truth)
  runners/conformance.py       orchestrator (builds core + per-language deps, drives runners)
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

The orchestrator resolves the core library in this order: `KYLINKEYSTORE_LIB`,
then `build/<platform>/<config>/obj/cargo/<triple>/{release,debug}/<lib>` inside
the repo (the layout `scripts/build.py` produces; legacy `target/` walk-ups stay
as a harmless fallback). It exports the resolved absolute path as
`KYLINKEYSTORE_LIB` for every runner.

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
