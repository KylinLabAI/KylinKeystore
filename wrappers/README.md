# wrappers/

Thin per-language bindings over `core/include/kylinkeystore.h`.

Each wrapper only loads the prebuilt library, calls the C ABI, and copies the
caller-owned output buffer into a native type. **No storage logic, no rules, no
computation** — the Rust core is the only layer that talks to the OS keystore.
Every wrapper shares the same stable error codes:

`invalid_arg`, `invalid_utf8`, `not_found`, `buffer_too_small`,
`backend_unavailable`, `access_denied`, `not_utf8`, `other`.

## Status

| Wrapper | Status | Notes |
|---------|--------|-------|
| `rust` | ✅ | Safe facade over the `kylinkeystore` core crate. |
| `go` | ✅ | No cgo on Windows (`syscall.NewLazyDLL`); `dlopen`/`dlsym` via cgo on Unix; `CGO_ENABLED=0` fails closed with `backend_unavailable` (R5 — no pure-Go fallback). |
| `python` | ✅ | `ctypes`, stdlib only; `unittest` suite (12 tests). |
| `node` | ✅ | Raw N-API C addon, **zero npm deps**; `node:test` suite (11 tests). |
| `js-lite` | ✅ | Web (WASM) binding: the core compiled to `wasm32-unknown-unknown` + host imports; `node:test` suite (16 tests) + the shared conformance fixture. See [`js-lite/README.md`](js-lite/README.md). |
| `java` | ✅ | JNA (+ gson in the runner); plain-`main` test harness. |
| `cpp` | ✅ | Header-only `kylinkeystore.hpp`, runtime `LoadLibrary`/`dlopen`; `test/test.cpp`. |
| `swift` | ⚠️ | Sources + runner + XCTest delivered; runner is registered in the conformance matrix (build-then-run, so SwiftPM's log never pollutes the JSON-lines pipe); `swift build`/`swift test`/conformance still **deferred** (no `swiftc` on this host); Windows loader fail-closed; iOS links the static slice directly (`#if os(iOS)`) — see [`swift/README.md`](swift/README.md). |
| `kotlin` | ✅ | Desktop: JNA (+ gson in the runner), offline embeddable compiler; plain-`main` test harness. Android: `wrappers/kotlin/android` Gradle library over the JNI bridge (`core/src/jni_bridge.rs`); `sampleAndroidKotlinTest` builds a debug APK on this host (`jniLibs/arm64-v8a/libkylinkeystore.so` verified); on-device run deferred. |
| `dart` | ✅ | `dart:ffi` + `package:ffi`; `dart test` suite (12 tests). Mobile resolution (iOS process image / Android `libkylinkeystore.so`) plus the `wrappers/dart/flutter` plugin and the two Flutter samples — `flutter analyze` clean; APK/device run deferred. |
| `arkts` | ⚠️ | OHOS ArkTS: an `.ets` facade over a prebuilt NAPI C module (`napi/kylinkeystore_napi.c`) that forwards to the C ABI; the core's OHOS backend calls the system Asset Store (`core/src/ohos.rs`). Platform-bound: staged only as `arkts-ohos-arm64`. Slice + NAPI module compile and the package is **verified on this host** (OHOS NDK); `.har` assembly and on-device E2E-23 deferred (no hvigor/ohpm resolution or `hdc` target here) — see [`arkts/README.md`](arkts/README.md). |

## Rust

`wrappers/rust` is the `kylinkeystore-wrapper` crate. It re-exports the core's
`RedactedSecret`, adds the C-ABI-compatible embedded-NUL guard, and exposes a
language-neutral `Error::code()`.

```rust
use kylinkeystore_wrapper as ks;

ks::set("appid.secretid", &secret)?;
if let Some(secret) = ks::get("appid.secretid")? {
    signing_key = secret.expose(); // the only reader
}
```

## Go

```go
import "gitee.com/KylinLab/KylinKeystore/wrappers/go/kylinkeystore"

if err := kylinkeystore.Set("appid.secretid", secret); err != nil {
    return err
}
stored, err := kylinkeystore.Get("appid.secretid")
if errors.Is(err, kylinkeystore.ErrNotFound) {
    // not stored yet
}
if err == nil {
    signingKey = stored.Expose() // the only reader
}
```

`*Secret` renders as `****` through `String` / `GoString` and implements no
serialization interface.

The package has **no pure-Go fallback** (decision record below). A
`CGO_ENABLED=0` build, or a cgo build that cannot load
`libkylinkeystore.dylib` / `libkylinkeystore.so`, fails closed: every call
returns `*Error{Code: backend_unavailable, Op: "load"}` with the resolver's
message. Build with `CGO_ENABLED=1` and stage the platform core slice into the
app-owned bundle. Windows is unaffected — it loads the DLL through `syscall`
and needs no cgo.

### R5 decision record — no pure-Go fallback

- **Decision**: the Go wrapper is a thin binding only. The `CGO_ENABLED=0`
  backends (macOS `/usr/bin/security`, Linux Secret Service via `godbus` and
  the `pass` shell-out) were removed; a build without cgo fails closed with
  `backend_unavailable`.
- **Why**: two storage paths behind one API silently changed semantics —
  different item access behaviour, a value transiently on the `security`
  command line, and a `pass` fallback the core never uses. The SDK's
  architecture rule is one core plus thin wrappers; a wrapper that owns a
  backend is a second implementation, and R5 could only ever be "green" by
  parity-by-inspection.
- **Rejected alternative — architecture exception**: keep the fallback and
  document it as the one sanctioned exception. Rejected because every other
  wrapper and the mobile slices fail closed; a Go-only backend would make
  conformance, error mapping and E2E-17 meaningless for that language.
- **Breaking change**: a `CGO_ENABLED=0` build (Go's default when no C
  compiler is present) now returns `backend_unavailable` from every call
  instead of a working store. Such users must build with `CGO_ENABLED=1` and
  ship (or point at) the core library.
- **Evidence**: E2E-21 builds a throwaway module with `CGO_ENABLED=0` and
  asserts `backend_unavailable`; `go vet`/`go build` pass on Windows and
  cross-compile for `linux`/`darwin` with `CGO_ENABLED=0`.

## Python

```python
import kylinkeystore as ks

ks.set("appid.secretid", secret)
stored = ks.get("appid.secretid")   # raises KylinKeystoreError(code="not_found")
signing_key = stored.expose()       # the only reader
```

`ctypes` over the C ABI, standard library only. `str` / `repr` render `****`.

## Node

```js
const ks = require('@kylinlab/kylinkeystore'); // in-repo: require('./wrappers/node')

ks.set('appid.secretid', secret);
const stored = ks.get('appid.secretid'); // throws KylinKeystoreError, err.code
const signingKey = stored.expose();      // the only reader
```

A raw N-API **C** addon with **zero npm dependencies** — `npm run build`
compiles it with the npm-bundled node-gyp, no install step. The addon doubles
the `get()` buffer in C (1 KiB → 16 MiB) and wipes it before free; `Secret`
renders `****` through `toString` / `toJSON` / `util.inspect`.

## Web (`js-lite`)

```js
const { createKylinKeystore } = require('./wrappers/js-lite');

// The Web has no OS keystore, so the host owns storage. The repo's conformance
// runner adapts the native addon into that shape (`js-lite/tool/conformance-runner.js`);
// a browser supplies its own store. A host.get result must be a string or null.
const ks = createKylinKeystore({ host });
ks.set('appid.secretid', secret);
const stored = ks.get('appid.secretid'); // null when absent
const signingKey = stored.expose();      // the only reader
```

The Rust core is compiled to `wasm32-unknown-unknown` and ships inside the
`jslite-any` package, so every storage rule (guards, error codes, redaction,
buffer doubling, "delete missing is not an error") stays in `core/`. js-lite
adds marshalling only: it places arguments in linear memory
(`kylinkeystore_wasm_alloc` / `_free`), calls the same C ABI, and forwards the
five host imports. Full interface and design rationale:
[`js-lite/README.md`](js-lite/README.md).

## Java

```java
KylinKeystore.set("appid.secretid", secret);
try {
    KylinKeystore.Secret stored = KylinKeystore.get("appid.secretid");
    String signingKey = stored.expose();      // the only reader
} catch (KylinKeystore.KylinKeystoreError e) {
    if (e.code().equals(KylinKeystore.CODE_NOT_FOUND)) {
        // not stored yet
    }
}
```

JNA over the C ABI (gson is used by the conformance runner only). `Secret`
has no `toString`/serialization surface that reveals the value — `expose()`
is the only reader.

## Kotlin

```kotlin
import ai.kylinlab.kylinkeystore.get
import ai.kylinlab.kylinkeystore.set

set("appid.secretid", secret)
val stored = get("appid.secretid") // throws KylinKeystoreException(code = ...)
val signingKey = stored.expose()   // the only reader
```

The same JNA binding shape as Java with an idiomatic top-level API;
`toString()` renders `****`.

### Android

`wrappers/kotlin/android` is a Gradle library (`ai.kylinlab.kylinkeystore`)
that talks to the core through JNI instead of JNA (JNA is not available on
Android):

```kotlin
KylinKeystore.initialize(context)        // once, before any operation
set("appid.secretid", secret)
val stored = get("appid.secretid")       // KylinKeystoreException(code = "not_found")
val signingKey = stored.expose()
```

`initialize` also bootstraps `ndk-context` through the Android keystore store
(`io.crates.keyring.Keyring.initializeNdkContext`), which the core needs to
reach `AndroidKeyStore`. Exceptions carry `(numericCode, op, detail)`; nothing
returns a plaintext value except `expose()`. The native library
`libkylinkeystore.so` must be staged into the consuming app's
`jniLibs/arm64-v8a` (see `examples/samples/sampleAndroidKotlinTest`).

## C++

Header-only `kylinkeystore.hpp` — includes, links nothing, resolves and loads
the library at runtime:

```cpp
#include <kylinkeystore.hpp>

kylinkeystore::set("appid.secretid", secret);
try {
    auto stored = kylinkeystore::get("appid.secretid");
    std::string signing_key = stored.expose(); // the only reader
} catch (const kylinkeystore::Error &e) {
    if (e.code() == "not_found") {
        // not stored yet
    }
}
```

`kylinkeystore::Error::code()` carries the shared stable code;
`Secret::expose()` is the only reader.

## Dart

```dart
import 'package:kylinkeystore/kylinkeystore.dart';

set('appid.secretid', secret);
try {
  final stored = get('appid.secretid');
  final signingKey = stored.expose(); // the only reader
} on KylinKeystoreError catch (e) {
  if (e.code == 'not_found') {
    // not stored yet
  }
}
```

`dart:ffi` at runtime (+ `package:ffi` for pointer helpers); `toString()`
renders `****`.

On mobile the loader differs: iOS links the static slice into the app binary and
resolves symbols from `DynamicLibrary.process()`; Android opens the packaged
`libkylinkeystore.so` from `jniLibs/arm64-v8a`. The `wrappers/dart/flutter`
plugin stages the Android slice and initialises `ndk-context` at
engine attach, and links the iOS slice with `-force_load`. See
`wrappers/dart/flutter/README.md` and `examples/samples/sampleAndroidDartTest` /
`sampleIOSDartTest`.

## Swift

```swift
import KylinKeystore

try set("appid.secretid", secret)
let stored = try get("appid.secretid") // throws KylinKeystoreError(code:)
let signingKey = stored.expose()       // the only reader
```

A pure-Swift SPM package that loads the core at runtime (`dlopen`/`dlsym` on
macOS/Linux). Sources, XCTest suite, and the conformance runner are delivered;
**`swift build` / `swift test` are deferred** (no Swift toolchain on the
Windows dev host) and the Windows runtime loader is a deliberate fail-closed
stub. On iOS the package takes the `#if os(iOS)` path: the core is a static
slice linked into the app, so the six C-ABI functions resolve directly
(declared through the app's bridging header) — no `dlopen`, which iOS apps
cannot use for a bundled library. See [`swift/README.md`](swift/README.md).

## ArkTS (OHOS)

```ts
import { KylinKeystore } from '@kylinlab/kylinkeystore';

KylinKeystore.set('appid.secretid', secret);
const stored = KylinKeystore.get('appid.secretid'); // null when absent
const signingKey = stored?.expose();                 // the only reader
```

The `.ets` facade is a thin binding over `libs/arm64-v8a/libkylinkeystore_arkts.so`
(a NAPI C module), which forwards to the same six C-ABI symbols in
`libkylinkeystore.so`. `Secret.toString()` renders `****`; `delete` maps to the
NAPI `remove` export because `delete` is a reserved word in ArkTS. The core's
OHOS backend (`core/src/ohos.rs`) uses the system Asset Store
(`libasset_ndk.z.so`) with `alias` = name and `secret` = value, so there is no
plaintext fallback. Because ArkTS cannot compile native glue at app-build time,
this is the one platform-bound wrapper (`arkts-ohos-arm64`, never `-any`).
Details, platform limits and the evidence table:
[`arkts/README.md`](arkts/README.md).

## Library resolution

The C-ABI wrappers resolve only app-owned bundle paths relative to the wrapper
source, the executable and their ancestors:
`build/<platform>/<config>/{lib,bin}`, `lib/`, `bin/` and `stage/core/lib`.
Each wrapper also accepts an optional explicit call-site path hook; a wrong
explicit path is exclusive and never falls back. No module-location environment
variable, bare name or global system-library search path is consulted. The
single source of truth for module ids, slices, filenames and staged paths is
[`ci/module-contract.json`](../ci/module-contract.json).

The Go Unix binding resolves symbols with `dlopen`/`dlsym`, so the library is
**not** a link-time dependency there either. A `CGO_ENABLED=0` build cannot
compile that loader at all, and a cgo build may lack the shared library; both
fail closed with `backend_unavailable` (R5 — no pure-Go fallback).

The Rust facade is different by design: it links the `kylinkeystore` core crate
directly, so there is no shared library and no resolution step.

On mobile there is no loader search path to rely on: iOS resolves against the
process image (the slice is static, linked into the app), and Android opens the
APK-packaged `libkylinkeystore.so` by name. OHOS is the same: the NAPI module is
loaded from the app's `libs/arm64-v8a/` and resolves `libkylinkeystore.so` from
that directory. All three are out-of-tree additions to the contract above —
desktop resolution is unchanged.

## Shared guard order

Two inputs are rejected by every wrapper before the keystore is touched:

- an embedded NUL byte (the C ABI is NUL-terminated) → `invalid_arg`;
- input that is not valid UTF-8 — a lone surrogate in the JS/Dart/Java/Kotlin
  string model, invalid UTF-8 bytes in the C++/Python byte model →
  `invalid_utf8`. (Rust and Swift have no counterpart: their string types
  cannot hold a lone surrogate.)

When an argument contains **both** defects, the guards are checked in
language-internal order — NUL first in Node/Java/Kotlin/C++, UTF-8 first in
Python/Dart — so only unambiguous inputs are part of the cross-language
contract, and the conformance suite tests exactly those.

## Testing

```bash
cargo test --workspace                          # core + Rust wrapper tests (real-store round trip skipped)
KYLINKEYSTORE_RUN_REAL_OS=1 cargo test --workspace  # also drive the real OS keystore
cd wrappers/go && go test ./...                 # Go wrapper tests
python -m unittest discover -s wrappers/python  # Python wrapper tests
cd wrappers/dart && dart test                   # Dart wrapper tests
cd wrappers/node && npm run build && npm test   # Node addon build + tests
cd wrappers/js-lite && npm test                 # Web binding tests (set KYLINKEYSTORE_WASM)

# Mobile bindings (host-gated; see each sample's build.json for the blocker).
cd wrappers/dart/flutter && flutter analyze
cd examples/samples/sampleAndroidDartTest && flutter analyze && flutter test
cd examples/samples/sampleIOSDartTest && flutter analyze

# Cross-language gate: builds the core, then drives every registered runner.
python test/runners/conformance.py --lang rust --lang go --lang python \
    --lang dart --lang cpp --lang java --lang kotlin --lang node --lang js-lite --lang swift
```

The C++ / Java / Kotlin unit harnesses are plain-`main` programs on purpose —
no test framework, so each builds offline with only its runtime dependencies.
Compile recipes live in the harness header comments; in short:

- **C++** (MSVC, from `wrappers/cpp`): first `mkdir %TEMP%\kylinkeystore\cpp-test`
  (a missing `/Fe` directory fails with C1083), then
  `cl /nologo /std:c++17 /EHsc /utf-8 /Iinclude /I..\..\core\include
  /Fe:%TEMP%\kylinkeystore\cpp-test\test.exe
  /Fo:%TEMP%\kylinkeystore\cpp-test\test.obj test\test.cpp` (run the exe with
  cwd = `wrappers/cpp`; full form in the `test.cpp` header)
- **Java**: `javac -encoding UTF-8 -cp "$JNA_JAR:$GSON_JAR" -d <temp-classes>
  <java-sources>`, then
  `java -cp <temp-classes>;$JNA_JAR ai.kylinlab.kylinkeystore.KylinKeystoreTest`
- **Kotlin**: compile with the offline `kotlin-compiler-embeddable` (plus
  stdlib/annotations/trove4j), then
  `java -cp <temp-classes>;<stdlib>;<jna>;<gson>
  ai.kylinlab.kylinkeystore.KylinKeystoreTestKt`
- **Swift**: `swift test` on a host with a Swift toolchain
  (deferred — see [`swift/README.md`](swift/README.md)).

The conformance runner is the cross-language gate; see
[`../test/README.md`](../test/README.md).
