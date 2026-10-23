# core/

Standalone Rust crate `kylinkeystore` — the only layer that computes or stores
anything. It has **zero dependency on any wrapper**.

- `src/` — `RedactedSecret`, the `keyring` backend, error mapping, and the C ABI
  implementation (phase P0).
- `include/kylinkeystore.h` — the stable C ABI contract every non-Rust wrapper
  calls.
- `tests/` — the security-invariant tests carried over from SenBox
  `senbox-core/src/secret.rs`.
- `examples/` — minimal Rust usage.

Rust consumers may depend on this crate directly; every other language links the
prebuilt library through the C ABI.
