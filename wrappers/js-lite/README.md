# wrappers/js-lite/ — Web (WASM) binding

Status: **implemented and verified on the Windows x64 dev host** (Node 22,
`wasm32-unknown-unknown`); a real browser host is deferred (see *Deferred
verification*). This file is both the R2 design record and the implementation
note the SDK wrapper & E2E plan asks for in Phase 1.

## The gap

Every native wrapper loads a core slice through the C ABI. That shape cannot run
where a native addon cannot be loaded — a browser renderer or a sandboxed
Electron renderer — so "Web" has no row in the language matrix without it.
js-lite is that row: one JavaScript package with the same storage rules and the
same error codes as every other wrapper.

## Decision

**Compile the Rust core to `wasm32-unknown-unknown` and inject the keystore
through host imports.** The core keeps every storage rule; the host supplies
only the platform verbs the Web cannot have.

```
JS  ──► kylinkeystore.wasm (the core, unmodified ABI: set/get/delete/exists/
        backend_name/last_error) ──► host imports ──► the host's keystore
```

Why this shape:

- **One implementation of the rules.** Input guards (embedded NUL, lone
  surrogate), buffer-size semantics, error-code mapping, redaction and "delete
  missing is not an error" stay in `core/src`, so js-lite cannot drift from the
  other nine wrappers.
- **The platform half is explicitly the host's job.** Web platforms have no OS
  keystore, so a host *must* own storage. Making that an import boundary keeps
  the trust boundary visible instead of hiding it in a JS reimplementation.
- **The same `cases.json` drives it.** Because the error codes are
  byte-identical, js-lite runs the one cross-language conformance gate.

The wrappers/README "thin glue only" rule still holds: js-lite ships no storage
logic, only marshalling plus the host contract.

## Interface

Imports the module requires (all lengths in bytes; all pointers are offsets into
the module's exported `memory`; return codes are the C ABI's stable numbers —
`0` ok, `1` null_arg, `2` invalid_utf8, `3` not_found, `4` buffer_too_small,
`5` backend_unavailable, `6` access_denied, `7` not_utf8, `8` other):

```
kylinkeystore_host_set(name_ptr, name_len, value_ptr, value_len)          -> i32
kylinkeystore_host_get(name_ptr, name_len, out_ptr, out_cap, out_len_ptr) -> i32
kylinkeystore_host_delete(name_ptr, name_len)                            -> i32
kylinkeystore_host_exists(name_ptr, name_len)                            -> i32  (1 / 0 / code)
kylinkeystore_host_backend_name(out_ptr, out_cap, out_len_ptr)            -> i32
```

`kylinkeystore_host_get` returns `4` when `out_cap` is too small and writes
nothing else — exactly what the native stores do: the C ABI's own `write_out`
(`core/src/ffi.rs`) returns `BUFFER_TOO_SMALL` without a required length, and
buffer doubling is the wrapper's job (1 KiB start, ×2 up to 16 MiB).

`host` is the JavaScript-side twin of those imports — a synchronous object with
`set(name, value)`, `get(name) -> string | null`, `delete(name)`,
`exists(name) -> boolean` and `backendName() -> string`. A host may throw an
error carrying `error.code` (one of the shared code names); anything else is
reported as `other`. A `get` result that is neither a string nor `null` is
rejected as `other` — never coerced, because `String(secret)` would return the
redacted form and silently corrupt the read.

## Implementation

| Piece | What it does |
|---|---|
| `core/src/backend.rs` | Adds `Backend::Host` (`cfg(target_arch = "wasm32")`) and makes `resolve()` choose it on wasm; the `keyring` path stays compiled but unreachable there. |
| `core/src/wasm_host.rs` | The five `env` imports (`#[link(wasm_import_module = "env")]` — a wasm link fails on undefined externs without it), the host-code → `SecretError` mapping (`3` → `Other` for `get`, `Ok(())` for `delete`), `get` doubling, `exists` sign handling, and backend-name retrieval. |
| `core/src/lib.rs` | `cfg(wasm32)` trace clock: `Instant` does not exist on this target, so `trace_start()` returns `None` and `duration_ms` is `0` instead of trapping; the four storage ops dispatch `Backend::Host`; `backend_name()` forwards to the host once (`OnceLock<String>`), so a browser store never claims `os-keystore`. |
| `core/src/ffi.rs` | `kylinkeystore_wasm_alloc` / `kylinkeystore_wasm_free` (wasm32-only, 8-byte aligned so JS can write the `out_len` `u32` word) — the module exports no other allocator, so JS cannot otherwise place NUL-terminated arguments. Native exports are unchanged; `kylinkeystore_backend_name` now writes `crate::backend_name()`. |
| `wrappers/js-lite/index.js` | Marshalling only: validates the host surface, instantiates the module, translates strings ⇄ linear memory, applies the shared guards (type, embedded NUL → `invalid_arg`, lone surrogate → `invalid_utf8`), doubles `get`'s buffer, and returns a redacted `Secret` (`expose()` is the only reader; `toString`/`toJSON`/`inspect` render `[REDACTED]`). |
| `wrappers/js-lite/tool/conformance-runner.js` | The JSON-lines runner over the shared fixture. Its host adapter is the repo's native Node addon, so the run reaches a real `os-keystore`, not a mock. |
| `wrappers/js-lite/test/kylinkeystore.test.js` | 16 `node:test` cases over an in-memory host (marshalling, guards, doubling, code pass-through, backend name, host-surface validation). |
| `scripts/build.py` | `js-lite` in `LANGS` / `CONFORMANCE_LANGS`, token `jslite`, slot `jslite-any`; `WASM_TRIPLE` + `build_wasm_core()`; `stage_wrapper_any` copies the module into the package; `test_js_lite()` builds both halves and exports `KYLINKEYSTORE_WASM`. |
| `test/runners/conformance.py` | `js-lite` runner: resolves the built module (`KYLINKEYSTORE_WASM`, then the `build/…/wasm32-unknown-unknown/` layout), ensures the host addon, then drives the shared fixture. |

## Rejected alternatives

| Option | Why not |
|---|---|
| Pure-JS reimplementation (WebCrypto + IndexedDB) | Forks every storage rule and every error code; parity with the other wrappers can never be proven by the shared fixture, and `backend_name` would become a Web-only label. |
| N-API addon only (i.e. keep only `wrappers/node`) | Needs a native addon load in the process; that is the exact environment js-lite exists to cover. |
| WASI + file storage | No OS keystore, plaintext on disk — violates the core's "no plaintext fallback" invariant. |

## Verification (Windows x64 dev host, 2026-11-07)

Build (`cargo build -p kylinkeystore --release --locked --target wasm32-unknown-unknown`):
**55 181-byte** `kylinkeystore.wasm`.

```text
exports: memory, kylinkeystore_backend_name, kylinkeystore_delete,
         kylinkeystore_exists, kylinkeystore_get, kylinkeystore_last_error,
         kylinkeystore_set, kylinkeystore_wasm_alloc, kylinkeystore_wasm_free
imports: env.kylinkeystore_host_backend_name, env.kylinkeystore_host_get,
         env.kylinkeystore_host_set, env.kylinkeystore_host_delete,
         env.kylinkeystore_host_exists
```

- `python scripts/build.py test --lang js-lite --strict` — **16/16** unit tests
  and **44/44** conformance steps (the 10 shared fixture cases) against the
  native Node host adapter, loading the debug `windows-x64` core slice.
- `python scripts/build.py test --lang rust --strict` — `cargo fmt --check`,
  `cargo clippy -D warnings`, `cargo test --workspace` green (the wasm-only code
  is `cfg`-gated, but `cargo test` compiles `wasm_host` on the host for its
  code-mapping unit test).
- `python scripts/build.py test --lang python --strict` — 44/44 conformance
  steps, so the shared oracle is unchanged for a native wrapper.
- `python scripts/build.py build --platform any --lang js-lite --strict` then
  `package --platform any --strict` stages
  `kylinkeystore-v0.1.0-jslite-any.tar.gz` (31 961 bytes; members `README.md`,
  `include/kylinkeystore.h`, `index.js`, `kylinkeystore.json`,
  `kylinkeystore.wasm`, `package.json`, `test/kylinkeystore.test.js`,
  `tool/conformance-runner.js`; no native core library). `scripts/inventory.py`
  reports slot `jslite-any` present, and `_assert_thin` accepts the `.wasm`.

## Deferred verification

- **A real browser host.** The module and binding are exercised in Node/V8 only;
  no browser run, no browser store adapter (IndexedDB/WebCrypto or a service),
  so "works in a browser renderer" is unproven. The in-repo contract is a
  synchronous host object; a browser host must supply one out of band.
- **macOS/Linux.** `build.py test --lang all --strict` (Phase 1 acceptance) needs
  a macOS and a Linux runner; only the `windows-x64` row ran here, with
  `swift` deferred (no Swift toolchain on this host).

## Remaining work

1. `sampleMacJsLiteTest` (Phase 2) — a CLI host-runtime sample over the packaged
   `jslite-any` package; on this host it runs with the Node host adapter.
2. A browser host adapter + browser E2E row (Phase 3/6), which is what turns
   "browser host" from a written contract into evidence.
