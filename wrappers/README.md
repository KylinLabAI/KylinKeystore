# wrappers/

Thin per-language bindings over `core/include/kylinkeystore.h`.

Each wrapper only loads the prebuilt library, calls the C ABI, and copies the
caller-owned output buffer into a native type. **No storage logic, no rules, no
computation** — the Rust core is the only layer that talks to the OS keystore.

Planned wrappers: `rust` (safe wrapper over the crate), `go`, `python`, `node`,
`java`, `cpp`, `swift`, `kotlin`, `dart`. The first phase implements `rust` and
`go`; the rest stay empty placeholders.
