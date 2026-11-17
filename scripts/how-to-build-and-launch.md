# How to build and launch KylinKeystore

This guide explains how to rebuild KylinKeystore locally and exercise it, for feature verification and daily development.

All commands run from the repository root (the directory that contains `scripts/`). The single cross-platform entry point is `scripts/build.py` (stdlib-only Python 3; macOS / Linux / Windows). KylinKeystore is a **secret-storage SDK** (Rust core + stable C ABI + language bindings), so `dev` uses the `sdk` form: it builds the core (debug) and ends at the staged-artifact banner. This repo ships no runnable example, so `DEV_PLAN.launch` is `None` by declaration.

---

## What this repository is

- **Classification: SDK library** — no app, no server, no daemon, therefore no ports, no env-var secret input and no service config.
- Core: the Rust crate `kylinkeystore` (`core/`) is the only layer that touches the OS keystore (macOS Keychain, Linux Secret Service, Windows Credential Manager via the `keyring` crate). It exposes `core/include/kylinkeystore.h`, the single cross-language contract.
- Bindings: `wrappers/rust` is a safe path-dependency facade over the core crate (no C ABI); `wrappers/go`, `python`, `node`, `java`, `kotlin`, `swift`, `cpp`, `dart` are thin forwarders over the C ABI.
- Target platforms: `any` (platform-independent wrapper packages), `darwin-x64`, `darwin-arm64`, `linux-x64`, `windows-x64`. `linux-arm64`, mobile, OHOS and wasm slugs are **rejected at argument time** (`PRODUCIBLE_PLATFORMS`) because no such binding exists.

---

## 1. Build (most common = compile the core slice)

```bash
python3 scripts/build.py build
```

Steps performed:

1. `cargo build --locked --target <core triple>` with `CARGO_TARGET_DIR` redirected into `build/<platform>/<config>/obj/cargo`
2. `stage_core_slice()` copies `core/include/kylinkeystore.h` plus the shared and static libraries into `build/<platform>/<config>/stage/core/lib`, writes the in-package metadata last, and tars the core slice into `pkg/`
3. The script prints `KYLINKEYSTORE_LIB=build/<platform>/<config>/stage/core/lib`

Key parameters:

- `--platform` defaults to `auto` = the host-native slug. Only the five slugs above are producible; anything else fails immediately with a one-line reason (no silent downgrade).
- `--version` defaults to the root `Cargo.toml` `[workspace.package] version` ⇒ `v0.1.0`. Wrapper manifests are deliberately not probed. When supplied, the tag and every probed manifest must agree (warning locally, fatal under `--strict`).
- `--lang` defaults to `all` (rust, cpp, python, go, swift, dart, node, java, kotlin). On a native `--platform` build only the `rust` core slice is staged; every wrapper row prints `skip [<lang>]` because wrappers are `--platform any` only.
- To stage the eight wrapper packages (source only, nothing compiled), use the `any` row: `python3 scripts/build.py build --platform any`. That row also skips the toolchain probe (`select_langs(..., probe=False)`) because it compiles nothing.
- `--strict` makes a missing toolchain fatal and the tag/manifest gate fatal; without it you get `skip [lang]` and warnings.
- `--dry-run`, `--no-install`, `--no-package`, `--no-sdk` switch heavy steps off; `--dry-run` has zero side effects.
- `--config` (debug / release / relwithdebinfo / minsizerel) is accepted as a top-level option.

Prerequisites:

- Rust `stable` (`cargo` / `rustc` 1.98 verified in the repo docs). `scripts/build.py` preflights `cargo --version` and `rustc --version` and fails closed with an install hint.
- Python 3 for the build entry — the repo does not pin a Python version.
- An OS keystore backend to exercise real secrets: macOS Keychain, Linux Secret Service (`libsecret` from the platform package manager), or Windows Credential Manager.
- Wrapper toolchains only for the language whose suite you run: Go 1.22+, JDK (+ JNA) for Java/Kotlin, Node.js with node-gyp for `node`, Dart for `dart`, a Swift toolchain for `swift`, Python for `python`.

### Background run

The repo rule is that runtime artifacts never land in the tree. If you need a background log, write it under the system temp directory, outside the repository (per-platform temp variables are listed in Platform notes).

---

## 2. Quick check without a full build

```bash
python3 scripts/build.py build --dry-run       # print every command, execute nothing
python3 scripts/build.py build --lang rust     # core slice only
python3 scripts/build.py build --platform any  # wrapper tarballs only, no compile
```

Do not hand-run `cargo build`: the script owns the `CARGO_TARGET_DIR` redirect and the pinned target triple, and a bare `cargo` would create a stray `target/`. The core lint commands that are safe to run directly are:

```bash
cargo fmt --check
cargo clippy --workspace --all-targets
```

---

## 3. Exercise the SDK (no server to launch)

### Tests

```bash
python3 scripts/build.py test                 # build + every suite this machine can run
python3 scripts/build.py test --lang rust     # core only
python3 scripts/build.py test --lang python
```

`test` runs, per language:

- `rust`: `cargo fmt --all -- --check`, `cargo clippy --workspace --all-targets --locked -- -D warnings`, `cargo test --workspace --locked`
- `go` / `python` / `node` / `dart` / `swift`: the wrapper's own unit suite
- `cpp` / `java` / `kotlin`: no standalone suite — covered by the conformance runner
- the cross-language conformance suite once for the whole language set, against the one core library guaranteed by `ensure_core_library()` (it builds the debug profile on demand when the requested config's library is absent)

The suite loads the library through `KYLINKEYSTORE_LIB` (Python `unittest discover -s wrappers/python`, `go test ./...`, `dart test`, `npm run build && npm test`, …). Standalone equivalents:

```bash
cargo test --workspace
cd wrappers/go && go test ./...
python -m unittest discover -s wrappers/python -v
cd wrappers/dart && dart test
cd wrappers/node && npm run build && npm test
python test/runners/conformance.py --lang rust --lang go --lang python \
    --lang dart --lang cpp --lang java --lang kotlin --lang node
```

Set `KYLINKEYSTORE_LIB` (absolute path to the shared library file) or `KYLINKEYSTORE_DIR` (the directory containing it) before running a wrapper by hand; the loader order is `KYLINKEYSTORE_LIB` → `KYLINKEYSTORE_DIR` → `target/{release,debug}` → the OS loader path. `wrappers/cpp`, `java`, `kotlin` and `swift` are plain-`main` / framework-less harnesses; their compile recipes live in the harness headers and in `wrappers/README.md`.

### Rust facade (no C ABI)

`wrappers/rust` links the core crate directly, so there is no library to load:

```rust
use kylinkeystore_wrapper as ks;

ks::set("appid.secretid", &secret)?;
if let Some(secret) = ks::get("appid.secretid")? {
    signing_key = secret.expose(); // the only reader
}
```

### Wrapper usage (copy-paste shape)

Python:

```python
import kylinkeystore as ks
ks.set("appid.secretid", secret)
stored = ks.get("appid.secretid")   # raises KylinKeystoreError(code="not_found")
signing_key = stored.expose()       # the only reader
```

Go / Java / Kotlin / C++ / Dart / Swift / Node variants are in `wrappers/README.md`; all of them share the same error codes (`invalid_arg`, `invalid_utf8`, `not_found`, `buffer_too_small`, `backend_unavailable`, `access_denied`, `not_utf8`, `other`).

### Examples directory

`examples/core_only_rust/` and `examples/go_with_cabi/` contain only `.gitkeep` placeholders — there is **no runnable example in the repo**, so use the wrapper suites and the conformance runner above as the executable surface.

There are **no ports, daemons or config files** involved. The only runtime inputs are the secret name (`appid.secretid` namespace, chosen by the consuming app) and the secret value.

---

## 4. Release / production package

```bash
python3 scripts/build.py build   --platform <slug>
python3 scripts/build.py package --platform <slug>
```

Repeat the core-slice build for each of the four platform slugs (`darwin-x64`, `darwin-arm64`, `linux-x64`, `windows-x64`), plus one `--platform any` run to stage the wrapper packages, then `package`:

- core slice: `kylinkeystore-<v>-<platform>.tar.gz` + `.sha256`
- wrappers: `kylinkeystore-<v>-<token>-any.tar.gz` + `.sha256` with tokens `cplusplus`, `python`, `go`, `swift`, `dart`, `js`, `java`, `kotlin`

`package` collects only `pkg/` (`PACKAGE_SOURCES = ("pkg",)`), so intermediate `.dylib` / `.so` / `.dll` / `.a` files are never published as assets. Every tarball carries an in-package `kylinkeystore.json` written last (version, platform, per-file sha256).

`publish` is the only network step:

```bash
python3 scripts/build.py publish --version v0.1.0 --strict
```

**Local publish caveat:** `_assert_release_completeness` requires all twelve slots (`EXPECTED_RELEASE_SLOTS` = 4 core slices + 8 wrappers) in `build/dist/` regardless of `--strict`. A single-machine `publish` is therefore expected to stop at `incomplete release: missing required slot(s)` until CI's convergence step has merged every row; that guard is deliberate. Tooling resolves from `--kylinartifacts-dir`, `KYLINARTIFACTS_DIR`, `<KYLIN_OPC_DIR>/KylinArtifacts`, then auto-provisions into `build/.cache/kylinartifacts`. Note that a `--kylinartifacts-dir` without `scripts/kyart.py` is silently skipped in favour of the next candidate.

---

## Key notes

- **`dev` is the `sdk` form with no launch command.** It builds the core (debug); `python3 scripts/build.py dev --dry-run` prints the plan with zero side effects. The daily gate remains `build` + `test`.
- **`build/` is the only artifact root**: `build/<platform>/<config>/{gen,obj,lib,bin,stage,test,pkg}`, `build/dist/` (delivery staging), `build/.cache/`. The old root `dist/` was deleted; `clean` must not delete `build/.cache` unless you explicitly ask.
- **Security invariants** (treat a violation as a defect): `RedactedSecret` implements no `Debug` / `Display` / `Serialize` / `Deserialize` / `Deref`, `expose()` is the only read path; the SDK never reads secrets from env vars or argv; `kylinkeystore_get` writes into a caller-owned buffer and nothing is printed or logged; backend errors map onto the shared error variants without leaking raw detail.
- **Environment variables**: `KYLINKEYSTORE_LIB` / `KYLINKEYSTORE_DIR` (library resolution), `KYLINARTIFACTS_DIR` / `KYLIN_OPC_DIR` / `KYLINARTIFACTS_VERSION` (publish tooling). No secret is ever passed through the environment.
- **Runtime files** go to the system temp directory, never into the repository tree.
- **Caveats found while writing this doc**:
  - `scripts/README.md` says the post-build hint `KYLINKEYSTORE_LIB=build/<p>/<c>/stage/core/lib` is "the directory holding the built shared library", but every wrapper treats `KYLINKEYSTORE_LIB` as the **file** path and reserves `KYLINKEYSTORE_DIR` for the directory. `scripts/build.py` prints a directory. Use `KYLINKEYSTORE_DIR=<printed path>`, or set `KYLINKEYSTORE_LIB` to the `.dylib` / `.so` / `.dll` inside it.
  - `swift` is listed as a wrapper but `swift build` / `swift test` are deferred (no Swift toolchain on every host) and the Windows runtime loader is a fail-closed stub.
  - Python is required by the build entry but the repo pins no Python version; only Rust `1.98` is recorded as verified.

---

## Platform notes

- **Python command name**: the repo uses `python3`; on Windows the same interpreter may be spelled `python`.
- **Environment variables in a shell**: POSIX shells use `VAR=value command` or `export VAR=value`; PowerShell uses `$env:VAR = "value"`. The SDK reads the variables itself, so only the shell syntax differs.
- **Temp directory**: `%TEMP%` on Windows, `$TMPDIR` on macOS, `/tmp` on Linux — used for background logs; never the repo tree.
- **Secret backend per platform** (the only real per-OS behavior in this repo): macOS Keychain, Linux Secret Service (`libsecret` and a running secret-service daemon, normally shipped with the desktop session), Windows Credential Manager. When no Secret Service is reachable on Linux, the SDK falls back to `pass` if the CLI is installed and its store is initialised (a GPG key that decrypts non-interactively is required); a headless box with neither backend surfaces `backend_unavailable`.
- **Library names**: `.dylib` on macOS, `.so` on Linux, `.dll` on Windows — the wrappers resolve the right one from `KYLINKEYSTORE_LIB` / `KYLINKEYSTORE_DIR`.
- **Platform restriction is enforced in code**: only `any`, `darwin-x64`, `darwin-arm64`, `linux-x64`, `windows-x64` are producible; mobile/OHOS/wasm/`linux-arm64` are rejected at argument time, so no per-OS build special-casing is needed in these commands.
