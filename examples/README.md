# Examples

Small runnable programs that consume KylinKeystore the way a real application
does.

- [`samples/`](samples/README.md) — the desktop sample matrix
  (`sample<Platform><Lang>Test`): one folder per language/platform entry, built
  and accepted against the packaged core slice by `scripts/sample_runner.py`.
- `core_only_rust/` — the core crate used directly from Rust.
- `go_with_cabi/` — the Go wrapper over the C ABI.

Sample source carries no storage logic and no wrapper reimplementation: each
shared implementation is a thin CLI + self-test over the published wrapper API,
so a green run proves the binding and the artifact rather than a copy of the
core.
