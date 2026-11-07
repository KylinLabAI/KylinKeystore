# KylinKeystore

Cross-language, transparent secret storage backed by the OS keystore.

## Overview

KylinKeystore stores and retrieves **secrets only** — tokens, passwords, private
keys — by name, through the platform's native credential store (macOS Keychain,
Linux Secret Service, Windows Credential Manager). Callers never learn which
backend is in use.

Everything else is explicitly out of scope: usernames, base URLs, webhook URLs,
repository or platform names belong in normal configuration channels, not here.

The core logic lives in a Rust crate; every other language is a thin wrapper
over a stable C ABI. The SDK never reads secrets from environment variables or
command-line arguments, and never prints or logs a secret value.

## Getting Started

### Prerequisites

| You're working on | You need |
|-------------------|----------|
| **Rust core** (`core/`) | Rust toolchain (stable; `cargo`/`rustc` 1.98 verified) |
| **Running against real secrets** | macOS Keychain, Linux Secret Service (`libsecret`) or `pass`, or Windows Credential Manager |
| **A language wrapper** (`wrappers/`) | The prebuilt core library plus that language's toolchain |
| **Everything** | Rust — wrappers link the core artifact |

### Build entry

```bash
python3 scripts/build.py build          # host-native build
python3 scripts/build.py test           # build + every suite this machine can run
python3 scripts/build.py build --strict # release semantics: missing toolchain = failure
```

Single entrypoint for every language — see [`scripts/README.md`](scripts/README.md).

### First run

```bash
git clone https://gitee.com/KylinLab/KylinKeystore.git
cd KylinKeystore
python3 scripts/build.py test
```

## Project Structure

- `core/` — Rust crate `kylinkeystore` (the only layer that touches the OS
  keystore) and the stable C ABI header `core/include/kylinkeystore.h`.
- `wrappers/` — thin per-language bindings over the C ABI. No storage logic.
- `test/` — centralized cross-language conformance cases (`fixtures/`, `runners/`).
- `examples/` — minimal integration demos (`core_only_rust/`, `go_with_cabi/`).
- `scripts/` — build / package / artifact-pull entry points.
- `docs/` — `references.md` pointer plus symlinks into the centralized doc repo.
- `build/` — single build/artifact root: staging, packaged `build/dist/`, caches (git-ignored).

## Usage

Rust consumers can use the core crate directly, or the `wrappers/rust` facade
(`kylinkeystore-wrapper`), which adds the cross-language embedded-NUL guard and
the shared stable error codes:

```rust
use kylinkeystore_wrapper as ks;

ks::set("appid.secretid", &secret)?;
if let Some(secret) = ks::get("appid.secretid")? {
    // `expose()` is the only way to read the value.
    signing_key = secret.expose();
}
```

Go consumers use `wrappers/go`:

```go
import "gitee.com/KylinLab/KylinKeystore/wrappers/go/kylinkeystore"

if err := kylinkeystore.Set("appid.secretid", secret); err != nil {
    return err
}
stored, err := kylinkeystore.Get("appid.secretid")
if err == nil {
    signingKey = stored.Expose() // the only reader
}
```

Python, Node.js, Java, Kotlin, C++, Dart, Swift, js-lite (WASM) and OHOS ArkTS
consumers use their wrapper under `wrappers/` — per-language usage in
[`wrappers/README.md`](wrappers/README.md).

Any language without a wrapper calls the C ABI directly; the value is written
into a caller-owned buffer:

```c
char buf[4096];
size_t len = 0;
if (kylinkeystore_get("appid.secretid", buf, sizeof buf, &len) == KYLINKEYSTORE_OK) {
    /* use buf[0..len], then zero it */
}
```

Secret names are namespaced by the consuming app, e.g. `senbox.feishu`,
`kuxia.github`, `zhixia.codex`.

## Development

```bash
python3 scripts/build.py test               # unified gate: build + every runnable suite
python3 scripts/build.py test --lang rust   # one language
python3 scripts/build.py build --strict     # release semantics

cargo fmt --check && cargo clippy --workspace --all-targets   # core lint only
# per-language wrapper notes: see wrappers/README.md and scripts/README.md
```

## Contributing

Daily development happens on Gitee (`origin`); GitHub (`github`) is a mirror used
for CI. Branch off `master`, keep changes scoped, and update the canonical docs
under `kylin_app/draft/KylinKeystore/` when behaviour or the contract changes.

## Documentation

[`docs/references.md`](docs/references.md) maps every engineering and production
document and explains how to materialize the doc symlinks.

## License

Commercial — see [LICENSE](LICENSE).
