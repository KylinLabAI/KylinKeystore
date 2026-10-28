# wrappers/swift/

Swift binding for KylinKeystore — a pure-Swift SPM package over the C ABI
declared in `core/include/kylinkeystore.h`.

## Layout

```
swift/
├── Package.swift                             # swift-tools 5.9 (library + runner + tests)
├── Sources/KylinKeystore/KylinKeystore.swift # wrapper: resolution, guards, Secret, API
├── Sources/KylinKeystoreConformanceRunner/   # JSON-lines RPC runner (executable)
├── Tests/KylinKeystoreTests/                 # XCTest end-to-end suite
└── README.md
```

## Design

- **Thin glue only.** No vendored header copy: the C function-pointer types
  (`@convention(c)`) mirror `core/include/kylinkeystore.h` directly, so the
  contract cannot drift, and nothing links at build time.
- **Runtime library resolution** (first match wins), identical to every other
  wrapper:
  1. `KYLINKEYSTORE_LIB` — path to the shared library file
  2. `KYLINKEYSTORE_DIR` — directory containing the shared library
  3. `target/{release,debug}[/deps]/<lib>` walking up from the working
     directory (in-repo development)
  4. the bare library name, left to the OS loader search path
- **Shared stable error codes** (`invalid_arg`, `invalid_utf8`, `not_found`,
  `buffer_too_small`, `backend_unavailable`, `access_denied`, `not_utf8`,
  `other`) on `KylinKeystoreError.code`.
- **Buffer doubling** in `get()`: 1 KiB start, doubling to 16 MiB on
  `KYLINKEYSTORE_ERR_BUFFER_TOO_SMALL`, wiped before free.
- **Redacted `Secret`**: `expose()` is the only reader;
  `description` / `debugDescription` render `****`; no serialization
  conformance.
- **Embedded-NUL guard**: rejected as `invalid_arg` before the keystore is
  touched (`withCString` would truncate). The lone-surrogate guard
  (`invalid_utf8`) that other wrappers carry is *unrepresentable* in Swift —
  `String` holds only well-formed Unicode scalars by construction.
- **Windows**: deliberately a fail-closed stub (`backend_unavailable` with a
  pointer at the C ABI / other bindings). This repo's dev host has no Swift
  toolchain, so a WinSDK `LoadLibraryW` loader could not be compiled or
  reviewed against a real environment; a clear failure beats unverifiable
  code. macOS and Linux use `dlopen`/`dlsym`.

## Commands

```bash
cd wrappers/swift
swift build                       # build the library
swift test                        # end-to-end tests against the OS keystore
swift run kylinkeystore-conformance-runner   # JSON-lines RPC process
```

## Status

| Item | State |
|------|-------|
| Sources (wrapper + runner + tests) | Delivered |
| `swift build` / `swift test` | **Deferred** — no `swiftc` on the Windows dev host (documented, not run) |
| Conformance registration in `test/runners/conformance.py` | Not registered — runner is protocol-compatible; add `"swift": swift_runner` on a host with Swift |
| Windows runtime loader | Fail-closed stub (see Design) |
