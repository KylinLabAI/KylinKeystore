# wrappers/

Thin per-language bindings over `core/include/kylinkeystore.h`.

Each wrapper only loads the prebuilt library, calls the C ABI, and copies the
caller-owned output buffer into a native type. **No storage logic, no rules, no
computation** — the Rust core is the only layer that talks to the OS keystore.
Every wrapper shares the same stable error codes:

`invalid_arg`, `invalid_utf8`, `not_found`, `buffer_too_small`,
`backend_unavailable`, `access_denied`, `not_utf8`, `other`.

## Status

| Wrapper | Status | Notes |
|---------|--------|-------|
| `rust` | ✅ | Safe facade over the `kylinkeystore` core crate. |
| `go` | ✅ | No cgo on Windows (`syscall.NewLazyDLL`); `dlopen`/`dlsym` via cgo on Unix. |
| `python` | ⬜ | Planned (P3). |
| `node` | ⬜ | Planned (P3). |
| `java` | ⬜ | Planned (P3). |
| `cpp` | ⬜ | Planned (P3). |
| `swift` | ⬜ | Planned (P3). |
| `kotlin` | ⬜ | Planned (P3). |
| `dart` | ⬜ | Planned (P3). |

## Rust

`wrappers/rust` is the `kylinkeystore-wrapper` crate. It re-exports the core's
`RedactedSecret`, adds the C-ABI-compatible embedded-NUL guard, and exposes a
language-neutral `Error::code()`.

```rust
use kylinkeystore_wrapper as ks;

ks::set("appid.secretid", &secret)?;
if let Some(secret) = ks::get("appid.secretid")? {
    signing_key = secret.expose(); // the only reader
}
```

## Go

```go
import "gitee.com/KylinLab/KylinKeystore/wrappers/go/kylinkeystore"

if err := kylinkeystore.Set("appid.secretid", secret); err != nil {
    return err
}
stored, err := kylinkeystore.Get("appid.secretid")
if errors.Is(err, kylinkeystore.ErrNotFound) {
    // not stored yet
}
if err == nil {
    signingKey = stored.Expose() // the only reader
}
```

`*Secret` renders as `****` through `String` / `GoString` and implements no
serialization interface.

### Library resolution

The C-ABI wrappers share one library-resolution contract, first match wins:

1. `KYLINKEYSTORE_LIB` — path to the shared library file.
2. `KYLINKEYSTORE_DIR` — directory containing the shared library.
3. `target/{release,debug}[/deps]/<lib>` found by walking up from the working
   directory or the executable directory (in-repo development).
4. The bare library name, left to the OS loader search path.

The Go Unix binding resolves symbols with `dlopen`/`dlsym`, so the library is
**not** a link-time dependency there either.

The Rust facade is different by design: it links the `kylinkeystore` core crate
directly, so there is no shared library and no resolution step.

## Testing

```bash
cargo test --workspace                 # core + Rust wrapper round-trip tests
cd wrappers/go && go test ./...        # Go wrapper round-trip tests
python test/runners/conformance.py --lang rust --lang go
```

The conformance runner is the cross-language gate; see
[`../test/README.md`](../test/README.md).
