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

Before implementing ANY feature, you MUST understand the design. Follow these
steps in order:

1. **Read [`docs/references.md`](docs/references.md)** — it maps every
   engineering document and where to find it.
2. **Read the relevant design doc(s)** — local symlink first, Gitee fallback.
3. **Do NOT guess or assume** — if a design doc does not cover something, flag
   it. If you cannot access a doc, say so.

| Task type | Docs to read |
|-----------|--------------|
| New core capability | `solution.md` → `core_module_design.md` |
| C ABI change | `core_module_design.md` → `solution.md` |
| New language wrapper | `solution.md` → `core_module_design.md` |
| Security invariant change | `solution.md` → `ta_solution.md` |

## Behavioral Guidelines

### 1. Think Before Coding
*Don't assume. Don't hide confusion. Surface tradeoffs.*

- State your assumptions explicitly. If uncertain, ask.
- If multiple interpretations exist, present them — don't pick silently.
- If a simpler approach exists, say so. Push back when warranted.
- If something is unclear, stop. Name what's confusing. Ask.

### 2. Simplicity First
*Minimum code that solves the problem. Nothing speculative.*

- No features beyond what was asked.
- No abstractions for single-use code.
- No "flexibility" or "configurability" that wasn't requested.
- No error handling for impossible scenarios.

### 3. Surgical Changes
*Touch only what you must. Clean up only your own mess.*

- Don't "improve" adjacent code, comments, or formatting.
- Don't refactor things that aren't broken.
- Match existing style, even if you'd do it differently.
- Remove imports/variables/functions that YOUR changes made unused.

### 4. Goal-Driven Execution
*Define success criteria. Loop until verified.*

- Transform tasks into verifiable goals with success criteria.
- For multi-step tasks, state a brief plan with verification checks.
- Strong success criteria let you loop independently.

## Editing Rules

- Match the existing Rust style; keep changes scoped to the request.
- Never edit the canonical design docs through the symlinks and never copy them
  into this repo — edit `kylin_app/draft/KylinKeystore/` instead.
- Do not hand-edit generated or vendored build output.
- Do not add dependencies to a wrapper that belong in `core/`.

## Quality Bar

- `cargo test --workspace` green.
- `cargo fmt --check` clean; `cargo clippy --workspace --all-targets` clean.
- The security invariants hold (see PART 2) — a failing invariant is a defect,
  not a warning.
- No secret value is ever printed, logged, serialized, or passed as a
  command-line argument.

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

- **`core/` MUST stay standalone** — it must never depend on a wrapper. Think
  Rust crate plus C ABI.
- **`wrappers/` are thin bindings only** — load the library, call the C ABI,
  copy the output buffer into a native type. No rules, no storage logic, no
  computation.
- **`core/include/kylinkeystore.h` is the single cross-language contract** —
  changing a signature is a breaking change for every wrapper.
- **`dist/` is the single distribution root** — all build output redirects there
  (`dist/packages/`, `dist/build/`, `dist/out/`). Do not scatter artifacts.
- **`test/` is centralized** (core + wrappers), not per-wrapper.
- **Do NOT reorganize, rename, or flatten the generated tree.**

## Security Invariants (non-negotiable)

- `RedactedSecret` MUST NOT implement `Debug`, `Display`, `Serialize`,
  `Deserialize`, or `Deref`. `expose()` is the only read entry point.
- The SDK MUST NOT read secrets from environment variables or argv.
- `kylinkeystore_get` writes into the caller's buffer; the SDK never prints,
  logs, or serializes the value.
- `keyring` errors map onto the SDK error variants; no raw backend detail leaks
  into a default message.
- Consumer apps namespace names as `appid.secretid`; the SDK does not enforce it.

## Secret vs Configuration Scope

Store secrets only (`api_key`, `token`, `password`, `private_key`, …). Usernames,
`base_url` / `api_url`, `webhook_url`, repository or platform names are NOT
secrets and must not be stored here.

### Unified Build

<!-- BUILD-ENTRY:START -->
<!-- BUILD-ENTRY:UNFILLED build-cmd -->
<!-- BUILD-ENTRY:UNFILLED dev-build-cmd -->
<!-- BUILD-ENTRY:UNFILLED release-build-cmd -->
<!-- BUILD-ENTRY:UNFILLED build-output-dir -->
> To be filled by app-release-build-script-creator when scripts/build.py is generated.
<!-- BUILD-ENTRY:END -->

- Single entrypoint: use it from the repo root for every build; do not hand-run
  `cargo build` per crate.
- CI parity: the entrypoint MUST stay byte-identical to the CI workflow's build
  step. Changing one means changing both.
- Output lands in the build output dir (gitignored). Never `git add` artifacts.

### SDK / Tool Detection & Install

- Required: Rust stable (`cargo` / `rustc` 1.98 verified); no external CLIs.
- Detect before build: `cargo --version` and `rustc --version`. A missing
  toolchain fails closed with the install hint — no silent fallback.
- Install: Rust via `rustup`, or `~/dev-tools` for a pinned toolchain (one
  canonical version per tool). Platform keystore libraries (`libsecret` on Linux)
  come from the platform package manager.
- Installed artifacts stay under `target/` and `dist/` (gitignored) — never
  commit them.
