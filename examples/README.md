# Examples

Small runnable programs that consume KylinKeystore the way a real application
does.

- [`samples/`](samples/README.md) — the sample matrix (`sample<Platform><Lang>Test`):
  one folder per language/platform entry. Desktop entries are built and accepted
  against the packaged core slice by `scripts/sample_runner.py`; the four mobile
  entries are GUI apps with an in-app self-test. All four were verified on macOS
  against the real OS keystore (iPhone 17 simulator and an Android x86_64
  emulator) — see the samples README; only a physical arm64 Android/iOS device
  run remains deferred.
- `core_only_rust/` — the core crate used directly from Rust.
- `go_with_cabi/` — the Go wrapper over the C ABI.

Sample source carries no storage logic and no wrapper reimplementation: each
shared implementation is a thin CLI + self-test over the published wrapper API,
so a green run proves the binding and the artifact rather than a copy of the
core.
