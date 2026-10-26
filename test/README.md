# test/

Centralized cross-language conformance suite for KylinKeystore wrappers.

The suite exists to prove the SDK plan's cross-language invariant: the same
`name` stored through any wrapper is readable through any other wrapper, with
identical behaviour on the success and error paths. There is **one** fixture
(`fixtures/cases.json`) and **one** orchestrator (`runners/conformance.py`);
each language contributes only a thin JSON-lines RPC process.

## Layout

```text
test/
  fixtures/cases.json          stateful conformance cases (single source of truth)
  runners/conformance.py       orchestrator (builds the core library, drives runners)
  runners/rust_runner/         Rust RPC process over wrappers/rust
```

The Go RPC process lives with its module at
`wrappers/go/cmd/conformance-runner/`.

## Run

```bash
# Build the core library, then run every implemented language.
python test/runners/conformance.py --lang rust --lang go

# Skip the cargo build when target/ is already fresh.
python test/runners/conformance.py --lang rust --no-build
```

The orchestrator resolves the core library in this order: `KYLINKEYSTORE_LIB`,
then `target/{release,debug}[/deps]/<lib>` inside the repo. It exports the
resolved absolute path as `KYLINKEYSTORE_LIB` for every runner.

## Fixture schema

```jsonc
{
  "namespace": "kylinkeystore.conformance",
  "cases": [
    {
      "name": "round_trip",
      "vars": { "value": "..." },
      "steps": [
        { "op": "delete", "name": "$ns.$run.$case" },
        { "op": "exists", "name": "$ns.$run.$case", "expect": { "exists": false } },
        { "op": "set",    "name": "$ns.$run.$case", "value": "$value" },
        { "op": "get",    "name": "$ns.$run.$case", "expect": { "value": "$value" } }
      ]
    }
  ]
}
```

- `$ns`, `$run`, and `$case` are provided by the orchestrator. `$run` is unique
  per invocation, so concurrent runs never collide.
- `vars` are expanded once per case (a var may reference the built-ins).
- A value may be `{"repeat": {"text": "k", "count": 1200}}` to generate a long
  fixture without a 1200-character JSON literal.
- A step without `expect` expects success (`{"ok": true}`).
- `expect` is exactly one of `{"ok": true}`, `{"error": "<code>"}`,
  `{"value": "<string>"}`, `{"exists": true|false}`, or
  `{"backend": "os-keystore"}`.
- `Template` rules apply: write a literal `$` as `$$`.

## Runner protocol

One JSON object per line on stdin, one per line on stdout:

| Request | Success response | Failure response |
|---------|------------------|------------------|
| `{"op":"set","name":...,"value":...}` | `{"ok":true}` | `{"ok":false,"error":"<code>","message":"..."}` |
| `{"op":"get","name":...}` | `{"ok":true,"value":"..."}` | same |
| `{"op":"delete","name":...}` | `{"ok":true}` | same |
| `{"op":"exists","name":...}` | `{"ok":true,"exists":true}` | same |
| `{"op":"backend"}` | `{"ok":true,"backend":"os-keystore"}` | same |

Stable error codes: `invalid_arg`, `invalid_utf8`, `not_found`,
`buffer_too_small`, `backend_unavailable`, `access_denied`, `not_utf8`, `other`.

## Security

- Fixture values are test data, not real secrets.
- On a mismatch the orchestrator prints only the UTF-8 byte length and a
  SHA-256 prefix — never the value.
- Every case is cleaned up with best-effort deletes after it runs, including on
  failure.

## Platform note

The long-value case is 1200 bytes because Windows Credential Manager rejects
secrets around 1400+ bytes. It still exercises the wrappers' buffer-doubling
path, which starts at 1024 bytes.
