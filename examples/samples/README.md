# Desktop samples

Twenty self-contained, thin CLI clients — one per wrapper/platform combination —
that exercise the packaged KylinKeystore SDK end to end. Every sample calls only
its wrapper's public API: no keystore logic, no retries, no storage of its own.

| Sample | Language | Wrapper | Host | Status |
| --- | --- | --- | --- | --- |
| `sampleMacCppTest` | C++17 | `wrappers/cpp` | macOS | verified on this host |
| `sampleWinCppTest` | C++17 | `wrappers/cpp` | Windows | source delivered, deferred verification |
| `sampleLinuxCppTest` | C++17 | `wrappers/cpp` | Linux | source delivered, deferred verification |
| `sampleMacRustTest` | Rust | `wrappers/rust` | macOS | verified on this host |
| `sampleMacPythonTest` | Python 3 | `wrappers/python` | macOS | verified on this host |
| `sampleWinPythonTest` | Python 3 | `wrappers/python` | Windows | source delivered, deferred verification |
| `sampleLinuxPythonTest` | Python 3 | `wrappers/python` | Linux | source delivered, deferred verification |
| `sampleMacGoTest` | Go | `wrappers/go` | macOS | verified on this host |
| `sampleWinGoTest` | Go | `wrappers/go` | Windows | source delivered, deferred verification |
| `sampleLinuxGoTest` | Go | `wrappers/go` | Linux | source delivered, deferred verification |
| `sampleMacNodeTest` | Node.js | `wrappers/node` | macOS | verified on this host |
| `sampleWinNodeTest` | Node.js | `wrappers/node` | Windows | source delivered, deferred verification |
| `sampleMacJsLiteTest` | JavaScript (WASM) | `wrappers/js-lite` | macOS host, native adapter | verified on this host |
| `sampleMacJavaTest` | Java 17+ | `wrappers/java` | macOS | verified on this host |
| `sampleWinJavaTest` | Java 17+ | `wrappers/java` | Windows | source delivered, deferred verification |
| `sampleLinuxJavaTest` | Java 17+ | `wrappers/java` | Linux | source delivered, deferred verification |
| `sampleMacKotlinTest` | Kotlin | `wrappers/kotlin` | macOS | verified on this host |
| `sampleLinuxKotlinTest` | Kotlin | `wrappers/kotlin` | Linux | source delivered, deferred verification |
| `sampleMacDartTest` | Dart 3 | `wrappers/dart` | macOS | verified on this host |
| `sampleMacSwiftTest` | Swift 5.9+ | `wrappers/swift` | macOS | verified on this host |

Windows and Linux variants could not be compiled on the macOS host this phase
was implemented on; they are the same source with the platform's toolchain
commands documented in their README. No result is claimed for them.

## CLI contract (identical for every sample)

```
--self-test        run the shared in-process case subset
--backend          print the wrapper's backend name
--set <name>       store a value read from stdin
--get <name>       print len=<n> sha256=<first 16 hex chars>
--delete <name>    delete an entry (missing entry is not an error)
--exists <name>    print 1 or 0
```

* The secret value is read from **stdin only**. `--set <name> <value>` — or any
  unexpected extra argv token — is a usage error: written to stderr, exit `1`,
  and the keystore is never touched.
* `--get` never prints the value. `len` is the UTF-8 byte length and `sha256` is
  the first 16 lowercase hex characters of the value's SHA-256.
* `--set` and `--delete` print `ok`. Diagnostics go to stderr; stdout carries
  only the machine-readable output above.
* No secret ever appears in stdout, stderr, logs, or these READMEs.

### Exit codes

| Code | Meaning |
| --- | --- |
| `0` | pass |
| `1` | assertion failure, usage error, or any other error |
| `2` | the core library could not be loaded |
| `3` | backend unavailable |

A wrapper error with code `backend_unavailable` and op `load` maps to `2`;
`backend_unavailable` otherwise maps to `3`; every other code maps to `1`.

### `--self-test`

One line per case, exactly:

```
case=E2E-NN result=pass|fail|skip reason=<token>
```

Cases: `E2E-01` load probe, `E2E-02` backend identity, `E2E-03` round trip,
`E2E-04` overwrite, `E2E-05` missing get, `E2E-06` delete idempotent,
`E2E-07` exists semantics, `E2E-08` empty value, `E2E-09` unicode,
`E2E-10` long value, `E2E-13` cross-language interop (skip), `E2E-14` secret
masking, `E2E-15` error text, `E2E-16` thread-local last-error isolation,
`E2E-17` fail-closed backend (skip), `E2E-18` multi-process concurrency (skip).

Entry names are namespaced `kylinkeystore.sample.<sample-name>.<pid>` and every
name is deleted at the end of the run.

## Environment variables

| Variable | Used by | Purpose |
| --- | --- | --- |
| `KYLINKEYSTORE_LIB` | all runtime-loading samples | path to the packaged core library |
| `KYLINKEYSTORE_DIR` | all runtime-loading samples | directory containing the core library |
| `KYLINKEYSTORE_WASM` | `sampleMacJsLiteTest` | path to the packaged `kylinkeystore.wasm` |
| `KYLINKEYSTORE_EXTRA_JARS` | Java/Kotlin | extra classpath entries (JNA, stdlib) when the offline cache cannot be scanned |

Resolution order in every wrapper: `KYLINKEYSTORE_LIB` → `KYLINKEYSTORE_DIR` →
in-repo `target/{release,debug}` walk-up → the OS loader. Sample sources contain
no absolute paths.

## Build and run

Each sample README carries its exact commands. In short:

1. Build/package the core slice once (from the repo root):
   `python3 scripts/build.py build --platform darwin-x64 --lang rust` then
   `python3 scripts/build.py package --platform darwin-x64`, and extract
   `build/dist/kylinkeystore-v0.1.0-darwin-x64.tar.gz` into
   `$TMPDIR/kylinkeystore/phase2/core`.
2. Point `KYLINKEYSTORE_LIB` at
   `$TMPDIR/kylinkeystore/phase2/core/lib/libkylinkeystore.dylib`.
3. Compile the sample into `$TMPDIR/kylinkeystore/phase2/<sample>/` — never into
   the repository tree.
4. Run `--self-test`, then the individual verbs.

## Phase-2 acceptance exceptions

Two wrappers cannot fail closed on a wrong `KYLINKEYSTORE_LIB` because of their
design. This is an accepted Phase-2 exception, recorded precisely rather than
faked:

* **Go — pure-Go fallback.** When the core library is absent or unloadable, the
  wrapper falls back to its built-in backend (`/usr/bin/security` on macOS,
  Secret Service / `pass` on Linux). A wrong `KYLINKEYSTORE_LIB` therefore still
  works (observed exit `0`), so exit `2` is unreachable through the fallback.
  The wrapper also exposes no last-error text, because a goroutine may migrate
  between OS threads (`E2E-16` skips with `no_last_error_api`).
* **Rust — link-time dependency.** The wrapper is a path dependency on the core
  crate, so there is no runtime load step: `KYLINKEYSTORE_LIB` is not consulted
  and exit `2` is unreachable (observed exit `0`). A missing entry is
  `Ok(None)` rather than a `not_found` error, and the facade exposes no
  thread-local last-error text (`E2E-16` skips with `no_last_error_api`).

Every other sample fails closed: a wrong `KYLINKEYSTORE_LIB` exits `2`.

Other per-language differences (properties of the wrappers, not exceptions):

* **js-lite** — a missing WASM module or a failed `WebAssembly` instantiation
  is a core-load failure (`backend_unavailable`, op `load`) and exits `2`.
  The binding carries only stable error codes (the underlying host error
  supplies the load/unavailable distinction), a missing entry is `null`, and
  the masking token is `[REDACTED]` rather than `****`.
* **Node.js / js-lite** — the CLI is single-threaded, so `E2E-16` skips with
  `no_thread_api`.
