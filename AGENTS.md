# AGENTS.md

Behavioral guidelines and repo instructions for AI agents working in the
KylinKeystore repository.

> Behavioral guidelines adapted from Karpathy's CLAUDE.md template.

<!-- ════════════════════════════════════════════════════════════════════════
     PART 1 — STANDARD (generated & maintained by repo-instruction-files skill)
     Do not hand-edit. Regenerate via the skill instead.
     ════════════════════════════════════════════════════════════════════════ -->

## BLOCKING REQUIREMENT — READ THIS FIRST

Before doing any work in any session, your FIRST action MUST be to use the Read
tool to read [README.md](README.md). README.md contains the project purpose,
repository layout, common commands, and development workflow — all of which
OVERRIDE your default assumptions about this repo. Do not skip this step.

## BLOCKING REQUIREMENT — Read Engineering Docs First

Before implementing ANY feature, you MUST understand the design:

1. Read [`docs/references.md`](docs/references.md) — it maps every engineering
   document and where to find it.
2. Read the relevant design doc(s) — local symlink first, Gitee fallback.
3. Do NOT guess. If a doc does not cover something, flag it; if a doc is
   unreachable, say so.

| Task type | Docs to read |
|-----------|--------------|
| New core capability | `solution.md` → `core_module_design.md` |
| C ABI change | `core_module_design.md` → `solution.md` |
| New language wrapper | `solution.md` → `core_module_design.md` |
| Security invariant change | `solution.md` → `ta_solution.md` |

## Behavioral Guidelines

### 1. Think Before Coding
- State assumptions explicitly; if uncertain, ask.
- Present multiple interpretations instead of picking silently.
- If a simpler approach exists, say so. If unclear, stop and name it.

### 2. Simplicity First
- Minimum code that solves the problem; nothing speculative.
- No abstractions for single-use code, no unrequested configurability.
- If 200 lines could be 50, rewrite it.

### 3. Surgical Changes
- Touch only what the request requires; match existing Rust style.
- Do not "improve" or reformat adjacent code.
- Remove only imports/variables your change made unused.

### 4. Goal-Driven Execution
- Define verifiable success criteria; loop until tests are green.

## Editing Rules

- Keep changes scoped to the request.
- Never edit the canonical design docs through the symlinks, and never copy them
  into this repo — edit `kylin_app/draft/KylinKeystore/` instead.
- Do not hand-edit generated or vendored build output.
- Do not add dependencies to a wrapper that belong in `core/`.

## Quality Bar

- `cargo test --workspace` green.
- `cargo fmt --check` clean; `cargo clippy --workspace --all-targets` clean.
- The security invariants hold (PART 2) — a broken invariant is a defect.
- No secret value is ever printed, logged, serialized, or passed as an argument.

## Test Automation Layout (MANDATORY)

All committed test cases, fixtures, and test helpers MUST live under the
top-level `test/` tree. Keep the peer suites `unit/`, `integration/`, `e2e/`,
`performance/`, `fixtures/`, and `tools/` under `test/`, with `test/README.md`
as the suite map and one runner entry per suite. A missing suite is valid only
with a written reason in `test/README.md`. Do NOT create or keep a second
top-level `tests/` tree beside `test/`, even when a language's native tooling
discovers cases there — route discovery through the repo's single build/test
entrypoint documented in PART 2. If PART 2 declares no entry yet, flag the gap
and do not invent a second `tests/` tree.
Passing `check_test_layout.py` is not sufficient proof when a top-level `tests/`
exists; the canonical tree and its suite map are the contract.

This rule supersedes any `native-convention exception` in the referenced
guideline for source repos; aligning the checker and guideline is a separate
follow-up.

Reference: `repo-skeleton-creator` Test Automation Layout;
`KylinLab.OPC.Engineering/guidelines/test-folder-compliance.md`.


## Runtime & Temp Files (MANDATORY)

All runtime-generated artifacts (debug logs, screenshots, cloned working copies,
build scratch, downloaded fixtures) MUST go to the system temp folder, never into
the repo tree:

- macOS/Linux: `$TMPDIR` (fallback `/tmp`); Windows: `$TEMP`.
- Prefer a repo-scoped subdir, e.g. `$TMPDIR/KylinKeystore/<purpose>/`.
- Never `git add` these.

## Secrets In Config / Env Files (MANDATORY)

When the user supplies a config or env file containing secrets, never expose
those values in the chat session or as command-line arguments. Load them into the
process environment at runtime and use them silently; keep `.env` / credential
files gitignored and never commit them.

<!-- ────────────────────────────────────────────────────────────────────────
     END OF PART 1 — STANDARD
     ──────────────────────────────────────────────────────────────────────── -->

<!-- ════════════════════════════════════════════════════════════════════════
     PART 2 — REPO-SPECIFIC GUIDELINES
     Owned by the repo maintainer. Add repo-specific rules below this line.
     You may freely edit here; try to keep PART 1 untouched.
     ════════════════════════════════════════════════════════════════════════ -->

## SDK Architecture Rules

- **`core/` MUST stay standalone** — never depend on a wrapper.
- **`wrappers/` are thin bindings only** — load the library, call the C ABI,
  copy the output buffer into a native type. No rules, no storage logic.
  There are no pure-language fallbacks: when the core library cannot be loaded
  (including a `CGO_ENABLED=0` Go build), the wrapper fails closed with
  `backend_unavailable` instead of opening a second storage path (R5,
  `wrappers/README.md`).
- **`core/include/kylinkeystore.h` is the single cross-language contract** —
  changing a signature is a breaking change for every wrapper.
- **`build/` is the single build & distribution root** (`build/dist/` holds the
  packaged assets); **`test/` is centralized**.
- **Do NOT reorganize, rename, or flatten the generated tree.**

## Security Invariants (non-negotiable)

- `RedactedSecret` MUST NOT implement `Debug`, `Display`, `Serialize`,
  `Deserialize`, or `Deref`. `expose()` is the only read entry point.
- The SDK MUST NOT read secrets from environment variables or argv.
- `kylinkeystore_get` writes into the caller's buffer; the SDK never prints,
  logs, or serializes the value.
- Backend errors map onto the SDK error variants; no raw detail leaks by default.
- Consumer apps namespace names as `appid.secretid`; the SDK does not enforce it.

## Scope — Secrets Only

Store secrets only (`api_key`, `token`, `password`, `private_key`, …). Usernames,
`base_url` / `api_url`, `webhook_url`, repository or platform names are NOT
secrets and must not be stored here.

### Unified Build

<!-- BUILD-ENTRY:START -->
- `python3 scripts/build.py build`
- `python3 scripts/build.py test`
- `python3 scripts/build.py build --strict`
- `build/`

<!-- BUILD-ENTRY:END -->

- Single entrypoint: use it from the repo root; do not hand-run `cargo build`.
- CI parity: the entrypoint MUST stay byte-identical to the CI workflow's build
  step. Changing one means changing both.
- Output lands in the build output dir (gitignored). Never `git add` artifacts.

### SDK / Tool Detection & Install

- Required: Rust stable (`cargo` / `rustc` 1.98 verified); no external CLIs for
  the core. Each wrapper's toolchain is detected by `scripts/build.py` (see
  `scripts/README.md`) and only needed for that language's suite.
- Detect before build: `cargo --version` and `rustc --version`; a missing
  toolchain fails closed with the install hint — no silent fallback.
- Install: Rust via `rustup`, or `~/dev-tools` for a pinned toolchain. Platform
  keystore libraries (`libsecret` on Linux) come from the platform package manager.
- Installed artifacts stay under `build/` (gitignored); `clean` removes it.
