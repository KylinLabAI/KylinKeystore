# kylinkeystore in-repo build script

The **single build entry point** shared by local + CI. The command an engineer runs locally is exactly
what the CI runner runs (ScriptContract §0 / §2; Engine §4.1).

Recommended path: `scripts/build.py` — the only accepted filename (legacy aliases such as `build.sh`
must not be reintroduced; see Engine §2 / ScriptContract §0).

## Subcommands (ScriptContract §2; missing any of the six required is non-compliant — only `deps` is optional)

| Call | Purpose | Network |
|------|---------|:---:|
| `build build --platform <p> --version <v> [--lang …] [--strict]` | build; artifacts land in `build/<p>/<c>/` | No |
| `build test [--lang …] [--strict]` | per-language unit suite + cross-language conformance | No |
| `build clean[:artifact\|:obj\|:cache\|:all]` | graded cleanup | No |
| `build package --platform <p> --version <v> [--allow-cross]` | collect + rename by asset name, land in `build/dist/` (delivery staging root) | No |
| `build publish …` | build + publish to KylinArtifacts (the only step that necessarily touches the network) | Yes |

`dev` is the `sdk` form: it builds the core (`cargo build` into
`build/<platform>/debug/obj`) and ends at the staged artifact banner. This library
ships no runnable example in-repo, so `launch` is `None` by declaration (legal only
for the `sdk` / pure `service` forms).

## Parameters (ScriptContract §3)

| Parameter | Rule | Anchor |
|-----------|------|--------|
| `--lang` | language subset (see *Languages* below for the full value set and each one's output) | §3.1 |
| `--platform` | `any` or `<os>-<arch>`; defaults to host-native (`auto`) — CI always pins it explicitly; anything outside the set errors directly, no silent downgrade | §3.2 |
| `--version` | CI passes an exact v-prefixed version, strictly consistent with the source tag; when omitted, read the repo package manifest (a `dev` fallback is an anti-pattern) | §3.3 |
| `--strict` | **required for CI**: missing toolchain = fatal; also makes the tag == manifest gate fatal; local best-effort (prints `skip [lang]`) | §3.4 |
| `--allow-cross` | open non-host-native targets within the Engine §3 matrix. **Never required for `--platform any`** (host-independent, nothing to cross-compile) | §3.2 |
| `--dry-run` | run with **zero side effects** — no install, no write, no delete, no network. Every side-effecting helper (`run` / `rmtree` / `ensure_layout` / `copy2` / `copy_tree`) branches on it, so the entry point can be run every day cheaply (Build Entry Contract improvement, B5). **Exception:** `build/test --e2e` still starts a read-only contract-validation subprocess so a PR dry-run proves the declaration / lock / matrix; it writes nothing to the repo | §0 |
| `--no-install` | skip the install step (threaded to `run_step()`; a step that has nothing to install honors it implicitly) | §0 |
| `--no-package` | skip the package/collect step (no artifact copy into `build/dist`) | §0 |
| `--no-sdk` | skip SDK consumption (this repo IS the SDK, so nothing to skip) | §0 |
| `--e2e` | **option of `build` / `test` only**: drive the `test/e2e/` external-consumer matrix through this same entry (never a second build tool) | E2E matrix §7.1 |
| `--app` | with `--e2e`: select one consumer app by canonical name | E2E matrix §7.1 |
| `--negative-missing-lib` | with `--e2e`: run the C08 no-fallback negative mode | E2E matrix §6 |

### E2E stage (`--e2e`)

`build --e2e` validates the E2E declaration, lock, matrix and selection; it
restores and compiles the selected `test/e2e/apps/` cells **once those consumer
projects exist** and does not run them. `test --e2e` runs them and applies the
byte-identical conformance gate. Both delegate to the **internal** helpers
`test/e2e/scripts/run.py` and `test/e2e/scripts/compare.py`. CI YAML only calls
`scripts/build.py` — see `.github/workflows/pr-gate.yml` (offline PR gate) and
`.github/workflows/e2e-cadence.yml` (candidate / nightly / official stages).
The 11 consumer projects are named follow-up work; until they land, a real
`test --e2e --strict` fails closed and the three published-byte CI stages are
gated on `KYLINKEYSTORE_E2E_APPS_READY`. See `test/e2e/README.md`.

```bash
python3 scripts/build.py build --e2e --platform darwin-arm64 --strict
python3 scripts/build.py test --e2e --app sampleMacPythonTest --version v0.1.0 --strict
```

`test --e2e` needs published bytes and runs after a candidate publish; it is
never folded into the offline `test --lang all` PR gate. `test --lang all` also
discovers the `test/unit/` and `test/integration/` peer suites, so a PR cannot
change the E2E contract without running its regression tests.

### Languages (`--lang`)

Full value set: `rust cpp python go swift dart node js-lite java kotlin arkts`.

| `--lang` | `build` produces | `test` runs | Asset token |
|---|---|---|---|
| `rust` | the native core slice `<os>-<arch>` | `cargo fmt --check` + `cargo clippy -D warnings` + `cargo test --workspace` | — (core slice carries no language segment) |
| `cpp` | `cplusplus-any` wrapper | conformance only (no standalone suite) | `cplusplus` |
| `python` | `python-any` wrapper | `unittest discover` + conformance | `python` |
| `go` | `go-any` wrapper | `go test ./...` + conformance | `go` |
| `swift` | `swift-any` wrapper | `swift build` + `swift test` + conformance | `swift` |
| `dart` | `dart-any` wrapper | `dart pub get` + `dart test` + conformance | `dart` |
| `node` | `js-any` wrapper (plain-JS npm package) | `npm run build` + `npm test` + conformance | `js` |
| `js-lite` | `jslite-any` wrapper (JS sources **+ the compiled wasm core module**) | builds the wasm module, `npm run build` in `wrappers/node` (the conformance host adapter), `npm test` in `wrappers/js-lite`, conformance | `jslite` |
| `java` | `java-any` wrapper | conformance only | `java` |
| `kotlin` | `kotlin-any` wrapper | conformance only | `kotlin` |
| `arkts` | `arkts-ohos-arm64` wrapper (`.ets` facade + prebuilt NAPI module **+ the core `.so` from the ohos-arm64 slice is a separate asset**) | no host suite: the binding is exercised on device (E2E-23) | `arkts` |

Tokens follow `app-release-build-script-creator/references/lang-token-map.md`: the store slot grammar
allows only lowercase letters and digits, so `cpp` must be `cplusplus` (never `c++`) and the plain-JS
`node` wrapper ships as `js` (never the `ts` dual target). Both are legal store slots and are emitted
verbatim — never collapsed onto a bare `any`.

## Inventory evidence (`scripts/inventory.py`)

`python scripts/inventory.py [--strict]` reproduces the release-surface inventory (wrapper tree to a
depth of two with `build.py`'s packaging ignore list applied, `build/dist/` assets with sidecar
state, tarball member lists, the `LANGS` / `PRODUCIBLE_PLATFORMS` / `CONFORMANCE_LANGS` /
`EXPECTED_RELEASE_SLOTS` declarations, and each declared slot's present/MISSING state). It replaces
the macOS-only `find` / `ls` / `tar -tzf` / `grep` evidence commands with one host-independent,
**read-only** command so the same lines can be pasted into a task record from Windows, Linux or
macOS. It is not a build step: an unbuilt checkout reports every slot MISSING. `--strict` exits
non-zero when any declared slot is missing or when two assets claim one slot — the missing-slot half
of the same invariant `publish`'s `_assert_release_completeness` enforces (publish additionally
rejects illegal tokens); run it without `--strict` when the point is to record which slots a given
host cannot produce.

## Desktop sample matrix (`scripts/sample_runner.py`)

`examples/samples/` holds one folder per desktop catalog entry (plan §3.2). This
runner is the only build/execute entry for them; it never compiles `core/src`
into a sample (the Rust sample's documented static crate dependency is the one
exception).

| Call | Purpose |
|---|---|
| `python scripts/sample_runner.py list` | catalog + whether this host can run each sample |
| `… build <sample>` | build a single sample |
| `… run <sample> -- <args>` | build + execute the CLI |
| `… accept <sample>` | Phase-2 checks: self-test `0`, explicit missing-library path → `2`, argv value → `1`, stdin round trip |
| `… accept-all [--strict]` | every host-runnable sample, one exit code; `--strict` makes a missing toolchain fatal (the CI matrix gate) |

CI provisioning for those checks: `JNA_JAR` (the Java/Kotlin binding jar) and
`KOTLIN_LIBS` (a Kotlin compiler distribution's `lib/` directory), plus the
language toolchains on `PATH` — both workflows' `samples` job does exactly that.

Core input: it extracts the packaged slice (`build/<host>/<config>/pkg/*-<host>.tar.gz`)
under `build/samples/<host>/<config>/vendor/`; the repo-local `stage/core` slice
is the documented fallback. The js-lite sample consumes the packaged
`jslite-any` module. Runtime artifacts stay under `build/samples/` (covered by
the existing `/build/` ignore rule). A sample whose `build.json` carries a
`deferred` entry (`"default"` or a host slug) is listed but refused at build
time with that blocker instead of failing mid-build — mobile samples use this.
Deferred host/toolchain items are listed in `examples/samples/README.md`.

## Recorded decisions

These are the repo-specific decisions a reader of `build.py` should not have to re-derive.

- **`rust` stages no `rust-any` asset.** `wrappers/rust` is a *path-dependency crate* over `core/`
  (`kylinkeystore = { path = "../../core" }`), so it links the core directly and has no C-ABI boundary.
  A `rust-any` asset would therefore ship a **copy of the compiled core** inside a wrapper — exactly
  what the thin-wrapper gate (`_assert_thin`, SDK architecture §2) forbids. `--lang rust` produces the
  native core slices instead. Exposing the crate to consumers is the workspace path-dependency's job,
  not a store asset's.
- **Two-layer model (SKILL.md B.4b).** The Rust core is compiled per platform into a core slice
  (`include/` + `lib/`), and every language wrapper is compiler-free glue that ships its sources plus
  `core/include/kylinkeystore.h`. A consumer resolves the matching core slice at install time.
  Core slices also carry `LICENSE` + `README.md` at the asset root (both included in
  `kylinkeystore.json`'s `files[]`) and are refused by `MAX_ASSET_BYTES` when a single asset
  exceeds the 2 GiB single-asset limit (SDK architecture §5 / §7.1).
- **Wrapper staging is `--platform any` only.** A `-any` wrapper is platform-independent by definition
  (PackageConfig §4), so compiling and archiving it once per platform matrix row would produce N
  byte-identical assets. `build --platform <os>-<arch>` prints `skip [<lang>]` for each wrapper and
  stages only the core slice; the `any` row stages all nine wrappers on one runner.
- **`--platform any` skips the toolchain gate for all wrappers except `js-lite`.** ScriptContract
  §3.4 is about a *missing compiler*, and a `-any` stage copies sources only — except `js-lite`,
  which compiles the core to `wasm32-unknown-unknown` and therefore genuinely needs
  `cargo` + `rustup target add wasm32-unknown-unknown` on the staging host. `select_langs()` is
  called with `probe=False` there but `probe_langs=("js-lite",)`, so a missing cargo is reported
  as `skip [js-lite]` (or fatal under `--strict`) instead of surfacing as a raw cargo error.
- **The core target triple is always pinned** via `CORE_TRIPLES` (`--target <triple>`), never inferred
  from the host (ScriptContract §6.2). `CARGO_TARGET_DIR` points at
  `build/<p>/<c>/obj/cargo`, so cargo never writes a second `target/` root into the source tree.
- **`test` forces the debug profile on demand.** `ensure_core_library()` looks for the requested
  config's library first and builds the debug profile when absent, which keeps `build --config
  release` + `test` a two-command local loop without a second full release build. It stages the
  slice into the app-owned bundle (`build/<p>/<c>/{lib,bin}`) and every wrapper suite loads from
  there; no module-location environment variable is set.
- **The local direct-connect hint points at the staged bundle.** After a native build the script
  prints the staged library path under `build/<p>/<c>/{lib,bin}`, derived from the single module
  contract in `ci/module-contract.json`.
- **`linux-arm64` is not producible; every other platform with a binding is.** Mobile/OHOS wrappers
  exist now, so `ios-arm64`, `android-arm64` and `ohos-arm64` are in `PRODUCIBLE_PLATFORMS` **and in
  `EXPECTED_RELEASE_SLOTS`** (OD-1) — and they need a real cross toolchain:
  `mobile_toolchain_env()` requires `xcrun --sdk iphoneos` + a `darwin` host for iOS (the slice is
  static, wrapped by `xcodebuild -create-xcframework`), an NDK (`ANDROID_NDK_HOME`, else newest
  `$ANDROID_HOME/ndk/*`) plus the `aarch64-linux-android` linker for Android, and — for OHOS — the
  OHOS NDK (`<sdk>/native` with `llvm/` + `sysroot/`) discovered from `OHOS_SDK_ROOT`,
  `DEVECO_SDK_HOME`, `DevEcoSdkRoot`, `DevEcoRoot` or `OHOS_NDK_HOME`, plus the
  `aarch64-unknown-linux-ohos` rust target. On Windows the NDK's `*.cmd` shim is preferred (the
  extension-less file is a shell script and fails with os error 193). A missing toolchain fails with
  that exact reason at build time. The plan §6 Phase 6 "3 mobile wrappers" are NOT extra slots: they
  are the single thin `swift-any`, `kotlin-any` and `dart-any` assets (PackageConfig §2.2.1), and
  `MOBILE_WRAPPER_MARKERS` makes the iOS/Android/Flutter packaging inside each tarball a release gate.
  `linux-arm64` has no wrapper yet, so `resolve_platform()` still rejects it at *argument* time with a
  one-line reason (`PRODUCIBLE_PLATFORMS`) instead of dying mid-build. `wasm32` follows the same rule:
  it is an internal build-time Rust target for the js-lite package (`build_wasm_core` + `WASM_TRIPLE`),
  never a `--platform` slug and never a slot (Engine §3).
- **`PACKAGE_SOURCES = ("pkg",)`** — the core slice and every wrapper are already wrapped into
  version-stamped tarballs in `pkg/`, so `package` must not re-collect the intermediate `.dylib` /
  `.so` / `.a` sitting in `bin`/`lib`.
- **The single artifact root is `build/`.** The old root `dist/` (README + `{build,out,packages}`
  `.gitkeep`) was deleted; `/build/` is the only ignore rule. A second live artifact root keeps a
  `clean` from ever fully cleaning (OutputFolder §0). Symmetrically, the `target/` rule was removed so
  a stray cargo output shows in `git status`.
- **A local `publish` needs a converged `build/dist/`.** `_assert_release_completeness` (U-4) fails on
  any missing `EXPECTED_RELEASE_SLOTS` entry **regardless of `--strict`**, because a partial release
  would ship an SDK without a platform or a binding. So `publish` on one machine only succeeds after
  the seven core slices (`darwin-x64/arm64`, `linux-x64`, `windows-x64`, `ios-arm64`,
  `android-arm64`, `ohos-arm64`), nine compiler-free wrappers and the platform-bound
  `arkts-ohos-arm64` wrapper have been gathered into `build/dist/` — which is what the CI convergence
  step does. The gate is why the accidental-partial-release class of defect cannot happen silently.
- **Two more gates run in `publish` before any store call (plan §6 Phase 6).**
  `_assert_sample_matrix` requires a sample descriptor for every plan §3.2
  platform×language cell, so a missing sample blocks the release even on a host
  that cannot build it; `_assert_release_integrity` requires a matching `.sha256`
  sidecar and in-package metadata (product/version/platform) for every asset, so
  a dropped sidecar (the `darwin-arm64` defect) or a repacked tarball is fatal.
  It also applies `MOBILE_WRAPPER_MARKERS` (OD-1): `swift-any` must carry the
  SwiftPM source, `kotlin-any` the Android Gradle library, and `dart-any` the
  Flutter plugin, so a wrapper tree stripped of its mobile packaging cannot ship
  as a "mobile wrapper" on the strength of its slot name alone.
  Both are host-independent, so the Woodpecker hub and the GitHub publish path
  enforce the same checks.
- **`EXPECTED_RELEASE_SLOTS` = 17** (7 core slices + 9 thin `-any` wrappers + `arkts-ohos-arm64`):
  `darwin-x64`, `darwin-arm64`, `linux-x64`, `windows-x64`, `ios-arm64`, `android-arm64`,
  `ohos-arm64`, `cplusplus-any`, `python-any`, `go-any`, `swift-any`, `dart-any`, `js-any`,
  `jslite-any`, `java-any`, `kotlin-any`, `arkts-ohos-arm64`.
- **`arkts` is the one platform-bound wrapper.** ArkTS cannot compile native glue at app-build time,
  so `stage_wrapper_arkts` compiles `napi/kylinkeystore_napi.c` with the OHOS NDK clang and ships the
  resulting `libs/arm64-v8a/libkylinkeystore_arkts.so` in a har-shaped package. It links against the
  **core slice's** `libkylinkeystore.so` (never a copy of it), so the wrapper stays thin. Staging is
  refused on every platform other than `ohos-arm64`, and `_assert_thin` (which only inspects `-any`
  packages) does not apply to it by design; the core `.so` still ships only in its own slice.
- **`js-lite` is the one wrapper whose package carries a compiled artifact.** A browser cannot load a
  native addon, so `stage_wrapper_any` compiles `core/` for `wasm32-unknown-unknown`
  (`build_wasm_core`) and copies the module into the staging package as `<product>.wasm`. This is still
  thin glue: the module *is* the core, not a copy of a per-platform library, so `_assert_thin` (whose
  core-extension list excludes `.wasm`) passes. The wasm triple is build-time only — `asset_name`
  refuses `BUILD_STAGE_ONLY`, so no slot ever says `wasm32`.
- **`test --lang js-lite` builds both halves.** Its unit suite needs only the wasm module and an
  in-memory host; its conformance runner binds the host imports to the native Node addon, so the
  script builds that addon too and exports `KYLINKEYSTORE_WASM` for the orchestrator.
- **External `<AppName>-SDK` release repo + Gitee mirror are omitted.** No `config.yaml` declares
  `github-release` / `gitee-release` channels for this app, and the current pipeline is
  KylinArtifacts-only, so the workflows publish to the store only.
- **`app-release-artifact-gate` is not inlined in YAML.** Its path cannot be verified on a runner;
  asset naming and structure are enforced in code instead by `publish` (`ASSET_NAME_RE`,
  `_assert_thin`, `_assert_release_completeness`).
- **`kylinartifacts.json` dependency closure.** Each staged tarball carries an in-package
  `kylinkeystore.json` written **last** by `write_product_metadata()`, recording the version, platform
  and per-file sha256 so a consumer's `kyart install` resolves the whole dependency closure from its
  top-level declaration alone (PackageConfig §6.6). This repo declares no runtime dependency, so the
  `dependencies` field is omitted and older consumers keep working.

## `--version` manifest resolution (ScriptContract §3.3)

With `--version` omitted the script probes the repo's **own** package manifests in this order and takes
the first compliant, `v`-normalized hit — `kylinartifacts.json`, `package.json`, `Cargo.toml`,
`pyproject.toml`, `pubspec.yaml`, `build.gradle(.kts)`, `pom.xml`, `*.csproj`.

This repo resolves from the root `Cargo.toml` (`[workspace.package] version`) ⇒ **`v0.1.0`**. The
wrapper manifests are **deliberately not probed**: `wrappers/dart/pubspec.yaml`, `wrappers/node/
package.json` and `wrappers/python` each carry their own version, and any of them drifting from the
workspace version would silently publish a differently-named release.

The second probe tier covers a repo whose source of truth is a one-line version file (`VERSION`,
`version.txt`, `<product>.version`, `<product_with_underscores>.version`), and the last resort is the
repo's own latest `v*` git tag — reported with a warning so the ambiguity stays visible. Nothing
available → **hard failure** (never a silent `dev`).

## Tag == manifest gate (Engine §3 / ScriptContract §3.3)

When `--version` IS supplied (CI always forwards the source tag), the script compares it against
**every** probed manifest: the release core of the tag (`v1.2.0-rc1` → `1.2.0`) must equal the release
core each manifest declares. A mismatch is a **warning** locally and **fatal** under `--strict` — so
CI fails a drifting tag while a developer mid-bump is not blocked. The gate lives in the script (one
implementation for local + CI); ci.yml must NOT inline a version comparison.

## `package` sources (`PACKAGE_SOURCES`, OutputFolder §0)

`package` collects **only** the subdirectories listed in `PACKAGE_SOURCES`. This repo narrows it to
`("pkg",)` so the intermediate `.dylib` / `.so` / `.a` left in `bin`/`lib` are never published as if
they were assets. A staged file that already carries the canonical asset name (including a
`<language>` segment) is copied **verbatim**; only un-named files are renamed to the App form, and
compound extensions are preserved (`.tar.gz` never collapses to `.gz`).

## Local publish caveat

`publish` on a single machine is expected to fail with `incomplete release: missing required slot(s)`
unless `build/dist/` already holds all twelve assets. That is the U-4 gate doing its job, not a defect
in the build — gather the four core slices (one per platform) and the eight `-any` wrappers into
`build/dist/` first. In CI the matrix builds each row and the convergence step merges them.

## `publish` environment (ScriptContract §2.5)

`publish` is the ONLY network step and the ONLY publish endpoint; it attaches `--release-type` itself
(`-rcN` ⇒ `non-official`) so callers never pass it (Engine §4.4). It publishes every
`build/dist/<product>-<version>-*` asset, deriving `--platform` from the filename. Resolution order
for the KylinArtifacts CLI is the explicit `--kylinartifacts-dir`, then env `KYLINARTIFACTS_DIR`, then
`$KYLIN_OPC_DIR/KylinArtifacts`, then auto-provisioning into `build/.cache/kylinartifacts` — it is
**not** a package-manager install.

> **Caution when testing `publish` locally:** a `--kylinartifacts-dir` that does not contain
> `scripts/kyart.py` is silently skipped by the resolution, and the next candidate (the auto-provision
> clone of the real repo) is used instead. Point the flag at a directory whose `scripts/kyart.py`
> really is a stub, and unset `KYLINARTIFACTS_DIR` when proving the run offline.

## Non-interactive dependency bootstrap (TODO-027)

`build`, `test`, `deps`, `publish`, `scripts/pull-kylinkeystore.py` and the
`test/e2e/scripts/run.py` restore path share one process-scoped contract:
`scripts/with_git_env.py` appends `credential.helper=""` at the next free
`GIT_CONFIG_*` index and sets `GIT_TERMINAL_PROMPT=0`. Existing config pairs —
including `url.*.insteadOf` token rewrites — are preserved verbatim. KyArt and
tooling-clone children run through that env; KyArt output is captured, replayed
only after redaction, and a failing call writes a sanitized diagnostic to the
system temp folder (never into the repo).

Local readiness is proven before any KyArt or Git process is resolved: a
committed manifest/lock must agree with the `.kyart-store.json` index, sha,
real slot bytes and vendor-link provenance. A proven tree prints an explicit
`==> deps already satisfy ...; skip kyart install` decision and makes no KyArt
or Git invocation; a cold or mismatched tree restores. `--force-install`
restores even when ready, `--skip-install` is a hard no-restore override, and
the two flags together fail closed. `KYLIN_ALLOW_GUI_CRED=1` is the private-mirror
opt-out and removes only the static empty helper; it is set only on CI steps that
genuinely need `gh auth setup-git`. No global Git helper is added by this work.

See the shared
[non-interactive dependency bootstrap best practice](../../../../KylinLab.OPC/KylinLab.OPC.Engineering/best_practice/non-interactive-dependency-bootstrap-keychain-popups.md)
for the cross-repo contract. The link is contract-level: a CI clone of this repo
does not require the sibling Engineering checkout to exist.

## `--strict` two-tier semantics (ScriptContract §3.4)

| Mode | When toolchain missing | Usage |
|------|------------------------|-------|
| default (local) | prints `skip [lang]`, continues with other languages | runs on any machine |
| `--strict` (CI) | **fatal error**, fails immediately | ensures CI is not "green but missing pieces" |

## `clean` gradient (OutputFolder §6.2)

| Form | Action | Clears `build/.cache` |
|------|--------|:---:|
| `clean` (default) | `rm -rf build/<p>/<c>` | **No** |
| `clean:artifact` | clears `bin` / `lib` / `pkg` / `stage` / `build/dist` (delivery staging root) | **No** |
| `clean:obj` | clears `obj` / `gen` | **No** |
| `clean:cache` | `rm -rf build/.cache` | Yes (only this tier, and explicit) |
| `clean:all` | `rm -rf build` | Yes (full restart) |

> Red line: the default `clean` **must not** delete `build/.cache`, otherwise every clean triggers a
> full re-download of dependencies.

## Output layout (OutputFolder §0 / §2)

```
build/
├─ .cache/kylinartifacts/             # auto-provisioned KylinArtifacts tooling cache
├─ dist/                              # SINGLE delivery-staging root: output of package, input of publish
└─ <platform>/<config>/{gen,obj,lib,bin,stage,test,pkg}   # per-platform build + packaging intermediates
```

## host → target matrix (Engine §3 · sole authority)

| Build host | Buildable / publishable targets |
|---|---|
| macOS | `darwin-arm64` `darwin-x64` `ios-arm64` `ios-sim-*` `android-arm64` `linux-x64` `linux-arm64` `ohos-arm64` `wasm32` |
| Windows | `windows-x64` `windows-arm64` `android-arm64` `linux-x64` `linux-arm64` `ohos-arm64` `wasm32` |
| Linux | `linux-x64` `linux-arm64` `android-arm64` `ohos-arm64` `wasm32` |

`wasm32` / `ios-sim-*` are **build-time** slugs only, and **never enter asset names** (Engine §3
"build-time vs publish-time").

`any` (platform-independent assets, ScriptContract §4 / PackageConfig §2) is **host-independent**:
every host builds it and it never needs `--allow-cross`, so it is deliberately absent from the three
rows above (which list only `<os>-<arch>` targets).

**This repo only produces** `any`, `darwin-x64`, `darwin-arm64`, `linux-x64`, `windows-x64` —
`resolve_platform()` rejects everything else at argument time.

## CI wiring (Engine §4.1 / §6.1)

The workflow YAML only does thin orchestration: triggers, matrix→script-parameter mapping, secrets,
publish glue. Every build/test step is a single line `build <cmd>` and **must carry `--strict`**; the
full YAML text yields **0 hits** when searching for `g++` / `npm run` / `cargo build` / `gradle` /
`swift build`.

## How `run_step()` is implemented

Signature: `run_step(lang, phase, root, platform_slug, config, version="", strict=False)` — `version`
is the SAME v-prefixed version `package` / `publish` use, so a version-stamped artifact is named
identically by all three subcommands (Engine §4.3). It stays a thin wrapper with zero business logic.

`build`
- `rust` → `build_core()` (cargo `--locked --target <triple>`, `CARGO_TARGET_DIR` redirected) then
  `stage_core_slice()`: `core/include/kylinkeystore.h` + the shared and static libraries, in-package
  metadata written last, tarred to `pkg/<product>-<version>-<platform>.tar.gz` + `.sha256`.
- every wrapper → `stage_wrapper_any()`: the wrapper tree minus local toolchain caches
  (`WRAPPER_IGNORE`), plus `include/kylinkeystore.h` (the single cross-language contract), metadata,
  tarred to `pkg/<product>-<version>-<language>-any.tar.gz` + `.sha256`. **Nothing is compiled.**

`test`
- `rust` → `cargo fmt --all -- --check`, `cargo clippy --workspace --all-targets --locked -- -D
  warnings`, `cargo test --workspace --locked` (the repo quality bar, AGENTS.md).
- `go` / `python` / `node` / `dart` / `swift` → the wrapper's own unit suite.
- `cpp` / `java` / `kotlin` → no standalone suite; covered by the conformance runner.
- the cross-language conformance suite is driven **once** for the whole language set by `cmd_test`
  (`_conformance()`), against the one core library `ensure_core_library()` guarantees.

**Prerequisite scope.** Platform-sensitive prerequisites are declared inside the one branch that needs
them, never hoisted into a shared prologue (B1(c) / B8): the Rust triple lives in `build_core()`, the
bytecode redirect lives in `test_python()`, and the node-gyp output directory stays inside the
wrapper's own (already ignored) `build/`.
