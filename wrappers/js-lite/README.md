# wrappers/js-lite/ — Web (WASM) binding: decision record

Status: **design decided, feasibility spike run, implementation outstanding**
(see *Remaining work*). This file is the R2 decision record the SDK wrapper &
E2E plan asks for in Phase 1; it is not yet a shippable wrapper.

## The gap

Every current wrapper loads a **native** core slice through the C ABI. That
shape cannot run where a native addon cannot be loaded — a browser renderer or
a sandboxed Electron renderer — so "Web" has no row in the language matrix
today. js-lite is the Web row: one JavaScript package that works with the same
storage rules and the same error codes as every other wrapper.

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
- **The platform half is explicitly the host's job.** Web platforms have no
  OS keystore, so a host *must* own storage. Making that an import boundary
  keeps the trust boundary visible instead of hiding it in a JS reimplementation.
- **The same `cases.json` can drive it.** Because the error codes are
  byte-identical, js-lite joins the one cross-language conformance gate.

The wrappers/README "thin glue only" rule still holds: js-lite ships no storage
logic, only marshalling plus the host contract.

## Blocked prerequisites (from the spike)

The spike proved the crate *compiles* for wasm32 with **zero imports** — which
is also the problem: nothing in the module can reach a keystore, and two of
`std`'s facilities the core relies on do not exist on this target. Four pieces
are therefore prerequisites of the implementation, not open questions:

1. **Host-import backend in the core.** A `#[cfg(target_arch = "wasm32")]`
   backend variant that forwards to the five imports below instead of `keyring`.
   Without it no store exists; `keyring_core::Entry::new` returns
   `Error::NoDefaultStore`, which the core's catch-all maps to
   `KYLINKEYSTORE_ERR_OTHER` (8) — **not** `backend_unavailable`, so the
   failure today is indistinguishable from an unknown backend error.
2. **A wasm clock.** All four storage operations call `std::time::Instant::now()`
   for their `last_error` timestamp, and `Instant` is unsupported on
   `wasm32-unknown-unknown`: in the spike every one of them trapped
   (`RuntimeError: unreachable`) while `backend_name` / `last_error` returned
   normally. Either a host clock import or a `cfg(wasm32)` clock shim is
   required before anything can run.
3. **Allocator exports.** The C ABI takes NUL-terminated `*const c_char`
   pointers into the module's linear memory and exports no allocator, so JS
   cannot legally place a name/value string there. `kylinkeystore_wasm_alloc`
   and `kylinkeystore_wasm_free` (wasm32-only, in `core/src/ffi.rs`) are
   required for marshalling; `get` keeps writing into a caller-provided buffer.
4. **A host that owns real storage.** The in-repo Node host backs the imports
   by calling the existing native addon (`wrappers/node`), so an Electron main
   process or CI job gets the true `os-keystore` backend and byte-identical
   behaviour. A browser host must supply its own store and report its own
   backend name — js-lite never falls back to plaintext.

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
kylinkeystore_host_backend_name(out_ptr, out_cap)                        -> i32
```

`kylinkeystore_host_get` returns `4` when `out_cap` is too small and writes
nothing else — exactly what the native stores do: the C ABI's own `write_out`
(`core/src/ffi.rs`) returns `BUFFER_TOO_SMALL` without a required length, and
buffer doubling is the wrapper's job (1 KiB start, ×2 up to 16 MiB).

## Rejected alternatives

| Option | Why not |
|---|---|
| Pure-JS reimplementation (WebCrypto + IndexedDB) | Forks every storage rule and every error code; parity with the other wrappers can never be proven by the shared fixture, and `backend_name` would become a Web-only label. |
| N-API addon only (i.e. keep only `wrappers/node`) | Needs a native addon load in the process; that is the exact environment js-lite exists to cover. |
| WASI + file storage | No OS keystore, plaintext on disk — violates the core's "no plaintext fallback" invariant. |

## Feasibility spike (Windows x64 dev host, 2026-11-07)

```bash
cargo build -p kylinkeystore --target wasm32-unknown-unknown --release --locked
```

Result: **compiles** (65 449-byte `kylinkeystore.wasm`).
`WebAssembly.Module.exports` = `memory`, `kylinkeystore_backend_name`,
`kylinkeystore_delete`, `kylinkeystore_exists`, `kylinkeystore_get`,
`kylinkeystore_last_error`, `kylinkeystore_set`; `imports` = **none**.

Instantiated in Node with a stub environment, then called:

- `kylinkeystore_backend_name` and `kylinkeystore_last_error` return normally.
- `set` / `get` / `delete` / `exists` all trap (`RuntimeError: unreachable`) —
  their `Instant::now()` call has no implementation on this target.
- Zero imports ⇒ no credential store is linked (the `keyring` platform stores
  are `cfg`-gated out), so even past the trap the store lookup would fail with
  `NoDefaultStore` (`keyring-core-1.0.1/src/api.rs` asserts exactly that) and
  surface as code 8, as noted above.

So the decision is *viable but gated*: the Web path is not impossible, and the
gate is four concrete pieces of work rather than an unproven assumption.

## Remaining work (tracked as the next task)

1. `core/src/wasm_host.rs` + a `Backend::Host` variant (`cfg(wasm32)`) for the
   imports above, and a `cfg(wasm32)` clock (host import or shim) replacing the
   `Instant` timestamps in `core/src/lib.rs`; unit tests on the host build that
   assert host-code → `SecretError` mapping.
2. `kylinkeystore_wasm_alloc` / `kylinkeystore_wasm_free` in `core/src/ffi.rs`
   (`cfg(wasm32)`) plus a wasm build target in `scripts/build.py` (build-time
   only — the asset stays `jslite-any`, never a `wasm32` core slot).
3. Host-reported backend name: `kylinkeystore_backend_name` currently writes the
   static `BACKEND_NAME` constant, so the C ABI needs a wasm32-only path that
   forwards to the host, otherwise a browser store would claim `os-keystore`.
4. `wrappers/js-lite/index.js` (instantiate, marshal, redact, same error
   surface) + a Node host module binding the imports to the native addon, then
   the `jslite` row in `LANGS` / `CONFORMANCE_LANGS` / `EXPECTED_RELEASE_SLOTS`
   (asset token `jslite`, slot `jslite-any`) and a `jslite` conformance runner.

Until those land, js-lite is deliberately **not** in `LANGS`,
`CONFORMANCE_LANGS`, or `EXPECTED_RELEASE_SLOTS`: a row that cannot run its own
sample would be a claim, not a wrapper.
