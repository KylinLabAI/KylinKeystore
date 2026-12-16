# `test/e2e/` — external-consumer sample-app matrix

**Delivery status: contract skeleton, not a completed 11-app E2E program.**
This change lands the peer suite layout, the declaration + committed lock, the
C01–C09 case contract with reviewed goldens, the 11-cell matrix declaration,
the internal run/compare helpers and the single build entry. The 11 independent
consumer **projects themselves are not committed yet** (see *Justified
omissions*). `test --e2e --strict` therefore fails closed until they land; no
stage in this repo claims a passing published-bytes matrix today. The remaining
work needs published artifacts and per-platform toolchains, which TODO-004's
`Scope → OUT` explicitly excludes.

### Scope basis (reference, not a restatement)

The umbrella item lives outside this source repo at
`KylinLab.OPC.Engineering/projects/KylinKeystore/todo/TODO-004.md`. Its
`Scope → OUT` excludes environment provisioning (hosts/devices/toolchains),
CI triggering and release publishing, and its `## Notes` states that the item
changes code, docs or workflow definitions only. The standards it cites are
knowledge docs in the `KylinAgents` repo (`SDKDevelopment/` and
`SoftwareTesting/`), not files in this source tree — which is why they are
referenced rather than copied here (cross-doc referencing rule in
`KylinAgents/guidelines/common.md` §2). Accepting this skeleton as the
delivered scope is recorded for review in TODO-004's `## Progress`; the 11
consumer projects and their published-byte runs remain open work.

This subtree is the top layer of the test pyramid and is designed to be a
**strict external consumer**: it declares only the SDK itself with a pinned
version, and its helpers fail closed only when readiness decides a restore is
needed and the published-bytes resolver (`kyart install --frozen`) is missing;
a ready tree never resolves KyArt or Git. The actual resolution/verification is
delegated to that store CLI at CI time — it is **not** reimplemented here and no
local `/core`, `wrappers/`, `build/` or `vendor/` bytes are ever accepted as
evidence. `examples/samples/` stays as-is: those 25 directories are developer
examples, not release evidence.

The in-repo smoke + cross-language conformance layer (`test/runners/`, driven by
`build.py test --lang all --strict`) remains the offline PR gate. E2E runs
**after** a candidate publish as its own stage and is never folded into it.

## Layout

```text
test/e2e/
├── README.md              this file: matrix, contracts, justified omissions
├── kylinartifacts.json    dependency declaration (product + pinned version + langs)
├── kylinartifacts.lock    committed lock; restored with `kyart install --frozen`
├── cases/v1.json          C01–C09 shared case spec, versioned against the C ABI major
├── cases/README.md        case → public API mapping and documented v1 deviations
├── golden/v1.json         reviewed canonical expected results (normal 8 cases)
├── golden/negative-v1.json reviewed canonical result for the C08 negative mode
├── apps/matrix.json       11 consumer cells (6 platform-primary + 5 language-primary)
└── scripts/
    ├── run.py             internal helper: launch apps, collect canonical results
    └── compare.py         internal helper: byte-identical conformance comparison
```

`run.py` / `compare.py` are **internal helpers**, not entry points. The only
entry is `scripts/build.py`:

```bash
python3 scripts/build.py build --e2e --platform darwin-arm64 --strict
python3 scripts/build.py test  --e2e --app sampleMacPythonTest --version v0.1.0 --strict
python3 scripts/build.py test  --e2e --platform darwin-arm64 --version v0.1.0 --strict
python3 scripts/build.py test  --e2e --app sampleMacNodeTest --negative-missing-lib --strict
```

`build --e2e` validates the contract and (once the apps exist) restores and
compiles the selected apps without running them. `test --e2e` runs them and
calls `compare.py` for the byte-identical gate. `--dry-run` still performs the
**real, read-only** contract validation (declaration, lock, matrix, selection)
even though it launches no app, so a PR gate proves something. `--strict` turns
a missing consumer project, toolchain, emulator, device or result file into a
hard failure — a missing cell is never a green cell.

CI must call only `scripts/build.py`; the workflow YAML under
`.github/workflows/` never inlines per-app commands. The candidate / nightly /
official jobs are gated on the `KYLINKEYSTORE_E2E_APPS_READY` repository
variable so they cannot auto-run and fail before the 11 consumer projects land.

## Matrix (N + M, not N × M)

`apps/matrix.json` declares **11 apps = 6 platform-primary + 5 language-primary**,
covering **11 / 11 language entry points** and **6 / 6 platforms**. Architecture
variants are extra runs of the same app, not new apps.

| # | App | Axis | Platform | Language | Runner cell |
|---|-----|------|----------|----------|-------------|
| P1 | `sampleWinGoTest` | platform | `windows-x64` | Go | Windows x64 |
| P2 | `sampleMacNodeTest` | platform | `darwin-arm64` + `darwin-x64` | Node | macOS (two runs) |
| P3 | `sampleLinuxCppTest` | platform | `linux-x64` | C/C++ | Linux x64 |
| P4 | `sampleIOSSwiftTest` | platform | `ios-arm64` | Swift | iOS device + simulator |
| P5 | `sampleAndroidKotlinTest` | platform | `android-arm64` | Kotlin | Android arm64 device + emulator |
| P6 | `sampleOhosArkTSTest` | platform | `ohos-arm64` | ArkTS | OHOS device / DevEco |
| L1 | `sampleMacPythonTest` | language | `darwin-arm64` | Python | macOS |
| L2 | `sampleMacRustTest` | language | `darwin-arm64` | Rust | macOS |
| L3 | `sampleMacJavaTest` | language | `darwin-arm64` | Java | macOS server JVM |
| L4 | `sampleAndroidDartTest` | language | `android-arm64` | Dart | Android arm64 APK |
| L5 | `sampleMacWasmTest` | language | `any` (headless browser host) | JS-Lite / WASM | macOS headless browser |

Both runtime branches of the TS asset are covered: `sampleMacNodeTest` exercises
the `node` condition and `sampleMacWasmTest` the `browser` / `.wasm` branch.
Android cells run the **delivered `arm64` slice**; an x86_64 emulator with a
locally built x86_64 slice is not release evidence.

### Justified omissions / pending cells

Per `sdk-e2e-sample-app-matrix.md` §4, every omission is written down here:

- **`rust-any` thin wrapper asset is not published yet.** `wrappers/rust` is
  still a path-dependency crate that links `core/` directly. `sampleMacRustTest`
  is declared in the matrix and must consume a published thin FFI crate asset
  once that asset ships; until then the cell cannot be run against published
  bytes and is a named follow-up, not a silently dropped language.
- **No app source is committed in this change.** Each cell's `entrypoint` is the
  path its independent consumer project will own. `run.py --build-only` reports
  the missing projects and `--strict` fails closed until they land, so an empty
  matrix can never be reported as a green run. Delivering the 11 consumer
  projects (each its own ecosystem manifest + lock + CLI that calls
  `kyart install --frozen`) is named follow-up work, recorded in TODO-004's
  `## Progress`, not a silently dropped language.
- **`-dev` linked bytes are never release evidence.** Only `-rcN` candidate or
  official assets resolved with `install --frozen` count.

## Contracts

- **Declaration + lock.** `kylinartifacts.json` pins the default version; the
  committed lock lists every allowed `-rcN` / official version, is authoritative
  and `install --frozen` fails on drift. `auto` is never committed as a platform.
  The resolver is needed only when readiness says restore; a ready tree skips
  KyArt/Git resolution entirely.
- **Lock-verified readiness (TODO-027).** `run.py` proves the committed lock
  from local bytes before starting any restore: host proof, store index, sha,
  real slot bytes (index files never count), vendor-link provenance and the
  declared `proof_slot` must all agree. A proven tree prints an explicit
  `skip kyart install` decision and makes no KyArt or Git invocation; an
  unproven tree restores with a process-scoped empty Git credential helper and
  sanitized failure logging. `--force-install` restores anyway, `--skip-install`
  is a hard override, and the conflicting pair fails closed. A private mirror
  that genuinely needs a configured helper may set `KYLIN_ALLOW_GUI_CRED=1`;
  that opt-out only removes static empty helpers. See the
  [non-interactive dependency bootstrap best practice](../../../../../KylinLab.OPC/KylinLab.OPC.Engineering/best_practice/non-interactive-dependency-bootstrap-keychain-popups.md)
  for the shared contract; the link is contract-level and need not exist on CI.
- **Read-only build validation.** `build --e2e` still validates only the
  declaration, lock, matrix and selection; it never restores published bytes,
  so a contract check cannot start Git.
- **Cases.** One shared deterministic set of 9 basic cases (`C01`–`C09`) with
  reviewed fixed golden literals: 8 normal cases in `golden/v1.json` plus C08 in
  its own `golden/negative-v1.json`. `cases/README.md` maps each to the public
  API and records the two ABI-major-1 deviations. Deeper edge cases belong in
  `test/unit` / `test/runners`, not here.
- **Result payload.** Each app writes `{"results": [...]}` as UTF-8 canonical
  JSON (sorted keys, fixed numeric formatting, no timestamps, no absolute
  paths, no host names). Environment metadata — `product`, `sdk_version`,
  `platform`, `language`, `binding`, `native_loaded`, device model, runner —
  goes into a **separate** `<app>.env.json` and is never compared.
- **Native load assertion.** `native_loaded: true` must be asserted by the
  app/runtime, not assumed; `run.py` rejects a positive result whose environment
  report does not assert it. This is the cheapest detector for a silent
  pure-language fallback.
- **Exit codes.** `0` = all cases pass, `1` = functional / conformance failure,
  `2` = environment or setup failure (SDK not resolved, native lib not loaded,
  device unavailable). C08 is the one exception: it runs in the separate
  `--negative-missing-lib` mode where a hard load error is the **expected**
  outcome (recorded `ok: true`); a fallback or silent success is a functional
  failure. On mobile, where an explicit library-path override is unavailable,
  at minimum `native_loaded: true` is asserted.
- **Conformance gate.** `compare.py` byte-compares only the canonical `results`
  array of every selected app against `golden/v1.json` (or `negative-v1.json` in
  C08 mode). A mismatch fails the run even when each app individually returned
  `0`. The comparison report is written next to the collected results.
- **Results location.** Results and the comparison report are written under the
  system temp folder, or under `KYLINKEYSTORE_E2E_RESULTS` when CI sets it to
  `${{ runner.temp }}/kylinkeystore/e2e-results`. Failure-artifact upload reads
  from that same directory; nothing is written into the repo tree.

## Cadence

| Stage | Command | Gate |
|-------|---------|------|
| Every PR (offline) | `build.py build --lang all` + `build.py test --lang all --strict` | smoke + conformance green, no KylinArtifacts access |
| Candidate `-rcN` | `build.py test --e2e --version <rcN> --strict` on every runner cell | all 11 cells green + byte-identical conformance |
| Nightly | full matrix, real devices, both macOS arches, C06 soak | trend / flake detection |
| Official release | smoke subset with only the version pin changed | official bytes resolve, verify and load |

On every failure CI collects the `*.json` results and comparison reports from
the results directory, plus build logs. Crash dumps and GUI screenshots are not
wired up until the mobile/GUI consumer projects land; they are not claimed as
implemented here. See `.github/workflows/e2e-cadence.yml`.
