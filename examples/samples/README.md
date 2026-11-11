# KylinKeystore samples

Desktop samples follow the CLI contract below. The mobile samples (`sampleIOSSwiftTest`,
`sampleAndroidKotlinTest`, `sampleAndroidDartTest`, `sampleIOSDartTest`) and the
OHOS sample (`sampleOhosArktsTest`) are GUI apps with the same five operations
and an in-app self-test (E2E-23); `sample_runner.py` lists them but reports their
host blocker instead of building them.

One folder per catalog entry from the SDK plan (§2) — `sample<Platform><Lang>Test`
— with a thin entry file and a `build.json` descriptor. Every desktop folder runs
the same CLI contract against the *packaged* core slice, so a sample proves the
published artifact and wrapper source, not the repo's `core/src`.

## Layout

```
examples/samples/
  <sampleName>/            # one per catalog entry
    build.json             # sample / language / platform / form / entry / shared
    main.<ext>             # thin entry: delegates to the shared implementation
  _shared/<language>/
    sample.<ext>           # CLI contract + in-process self-test (single copy)
  _shared/…                # never compiled by build.py — sample-only
```

Adding a sample = a folder, a one-line entry, and a descriptor. The shared
implementation is written once per language.

## CLI contract (plan §3.1 / §3.2)

| flag | behaviour |
| --- | --- |
| `--self-test` | in-process E2E cases; prints `case=<id> result=pass\|fail\|skip reason=<code>` |
| `--backend` | prints the backend identifier (`os-keystore`) |
| `--set <name>` | reads the value from **stdin**; values never travel on argv |
| `--get <name>` | prints `size=<bytes> sha256=<prefix>` only — never the value |
| `--delete <name>` | deletes; a missing entry is not an error |
| `--exists <name>` | prints `exists=true\|false` |

Exit codes: `0` pass, `1` assertion/operation failure, `2` core library not
loadable, `3` backend unavailable. The Rust sample statically links the core
crate, so it has no load-failure path (`2` is documented as not applicable).

Self-test ownership: each sample runs `E2E-01…E2E-10` plus `E2E-11`, `E2E-12`
(where the language can represent the input), `E2E-14`, `E2E-15`. `E2E-13`
(cross-language), `E2E-16` (threads), `E2E-17` (no D-Bus session) and `E2E-18`
(multi-process) are emitted as `skip` with the harness that owns them — Phase 3
runs those, not the samples.

## Build inputs

* **Default**: the packaged core slice (`build/<host>/<config>/pkg/*-<host>.tar.gz`,
  extracted under `build/samples/<host>/<config>/vendor/core`) plus the wrapper
  sources. `scripts/sample_runner.py` prefers this and extracts it.
* **Fallback**: the repo-local staged slice `build/<host>/<config>/stage/core`
  when no tarball exists yet (the plan's documented fallback).
* **Rust exception**: `sampleMacRustTest` depends on the `kylinkeystore-wrapper`
  crate, which compiles the core crate statically — it is the one catalog sample
  that cannot consume a prebuilt library, and that is intentional.
* **js-lite**: the WASM module comes from the packaged `jslite-any` package
  (`build/any/<config>/pkg/*-jslite-any.tar.gz`); the host adapter is the native
  Node addon, so the run reaches a real OS keystore instead of a mock.

## Run and accept

```bash
python scripts/sample_runner.py list
python scripts/sample_runner.py build sampleWinCppTest
python scripts/sample_runner.py run sampleWinPythonTest -- --self-test
python scripts/sample_runner.py accept sampleMacJsLiteTest
python scripts/sample_runner.py accept-all
```

`accept` performs the Phase-2 acceptance checks per sample: self-test exits `0`
with no failing case; a deliberately wrong `KYLINKEYSTORE_LIB` exits `2`; a value
passed on argv is rejected with exit `1`; and a stdin round trip (`set` →
`get` size/SHA-256 → `exists` → `delete` → `exists`) behaves. `accept-all`
runs the host-runnable matrix and fails on the first regression. All artifacts
land under `build/samples/` (git-ignored).

## Catalog and host status

| language | entry (plan catalog) | Windows x64 | macOS arm64 | Linux x64 |
| --- | --- | --- | --- | --- |
| C++ | `sampleWinCppTest`, `sampleMacCppTest`, `sampleLinuxCppTest` | verified | deferred (host) | deferred (host) |
| Python | `sampleWinPythonTest`, `sampleMacPythonTest`, `sampleLinuxPythonTest` | verified | deferred (host) | deferred (host) |
| Node | `sampleWinNodeTest`, `sampleMacNodeTest` | verified | deferred (host) | — |
| Go | `sampleWinGoTest`, `sampleMacGoTest`, `sampleLinuxGoTest` | verified | deferred (host) | deferred (host) |
| Java | `sampleWinJavaTest`, `sampleMacJavaTest`, `sampleLinuxJavaTest` | verified | deferred (host) | deferred (host) |
| Kotlin | `sampleMacKotlinTest`, `sampleLinuxKotlinTest` | verified (mac entry) | deferred (host) | deferred (host) |
| Dart | `sampleMacDartTest` | verified (mac entry) | deferred (host) | deferred (host) |
| Rust | `sampleMacRustTest` | verified (mac entry) | deferred (host) | deferred (host) |
| Swift | `sampleMacSwiftTest` | deferred (no Swift toolchain) | deferred (no Swift toolchain) | — |
| JS-Lite | `sampleMacJsLiteTest` | verified (mac entry) | deferred (host) | deferred (host) |

"deferred (host)" means the sample source and descriptor are delivered and are
expected to build on that host, but this Windows dev machine cannot execute the
platform toolchain/OS backend. Each language's shared implementation is exercised
on Windows through whichever catalog entry is portable (the Kotlin/Dart/Rust/
js-lite "mac" entries above), so the deferred item is the *host platform*, not
the binding logic.

## Mobile samples (plan §3.2, Phase 4)

| sample | platform | binding path | GUI + in-app self-test |
| --- | --- | --- | --- |
| `sampleIOSSwiftTest` | iOS arm64 | Swift wrapper, `#if os(iOS)` direct C symbols (static slice) | yes (E2E-23) |
| `sampleAndroidKotlinTest` | Android arm64 | Kotlin Android facade + JNI bridge (`core/src/jni_bridge.rs`) | yes (E2E-23) |
| `sampleAndroidDartTest` | Android arm64 | Dart FFI over the Flutter plugin's `jniLibs` slice | yes (E2E-23) |
| `sampleIOSDartTest` | iOS arm64 | Dart FFI over the static slice linked into Runner | yes (E2E-23) |

Mobile slices are produced by `scripts/build.py`:

```bash
python scripts/build.py build --platform android-arm64 --allow-cross
python scripts/build.py build --platform ios-arm64 --lang rust   # macOS + Xcode
```

`android-arm64` is produced on any host with NDK 28 and the
`aarch64-linux-android` rust target; `ios-arm64` needs a macOS host with Xcode
(the slice carries a lipo'd `arm64` + `x86_64` simulator archive).

### Verified on macOS (E2E-23)

All four mobile samples were run against the real OS keystore, each `run.sh`
printing `case=E2E-23 result=pass reason=ok`:

| sample | host target | result |
| --- | --- | --- |
| `sampleIOSSwiftTest` | Xcode 26.5, iPhone 17 simulator | self-test 7/7 (Keychain) |
| `sampleIOSDartTest` | same, Flutter 3.44 + CocoaPods | integration test passed (Keychain) |
| `sampleAndroidKotlinTest` | Android 36 x86_64 emulator, NDK 28 | self-test 7/7 (Android Keystore) |
| `sampleAndroidDartTest` | same emulator, Flutter 3.44 | integration test passed (Android Keystore) |

```bash
# Real-OS validation is opt-in (`--real-os`, or KYLINKEYSTORE_RUN_REAL_OS=1).
python3 test/runners/e2e.py --lang rust --case E2E-23 --no-build --real-os
# e2e=E2E-23 result=pass reason=4 mobile sample(s) passed the E2E-23 self-test
```

The emulator host is x86_64, so the Kotlin/Dart Android runs used a locally
built x86_64 slice (`cargo build --target x86_64-linux-android` with the NDK
linker) passed through `KYLINKEYSTORE_ANDROID_LIB` /
`KYLINKEYSTORE_ANDROID_ABI=x86_64`; `scripts/build.py` still ships only the
arm64 slice. Flutter 3.44 needs the explicit test file
(`flutter test integration_test/mobile_smoke_test.dart`), because the directory
form reports "No tests were found".

### Deferred verification (mobile)

| item | blocker | what remains unproven |
| --- | --- | --- |
| Android on a physical arm64 device | no device attached; the runtime evidence above is an x86_64 emulator | install + in-app self-test on arm64 hardware |
| iOS device (arm64) run | no signing team/device on this host; only the simulator was exercised | on-device Keychain run with a provisioning profile |

## OHOS sample (plan §3.2, Phase 5)

| sample | platform | binding path | GUI + in-app self-test |
| --- | --- | --- | --- |
| `sampleOhosArktsTest` | OHOS arm64 | ArkTS facade → NAPI module → `libkylinkeystore.so` (Asset Store backend) | yes (E2E-23) |

The sample is a DevEco/hvigor app whose `entry` module depends on the wrapper
package by a relative `file:` path:

```json5
"@kylinlab/kylinkeystore": "file:../../../../wrappers/arkts"
```

Build the native artifacts first, then copy both `.so` files into
`wrappers/arkts/libs/arm64-v8a/` (the app resolves the har through that
dependency):

```bash
python scripts/build.py build --platform ohos-arm64 --lang rust,arkts --strict --allow-cross
# from build/ohos-arm64/release/stage/core/lib/      -> libkylinkeystore.so
# from build/ohos-arm64/release/stage/arkts/libs/arm64-v8a/ -> libkylinkeystore_arkts.so
```

### Deferred verification (OHOS)

| item | blocker | what remains unproven |
| --- | --- | --- |
| in-app E2E-23 | no OHOS device/emulator attached (`hdc` sees no target) | Asset Store round trip on a device |
| HAP assembly | DevEco Studio is installed on this host (`hvigor`/`ohpm` + OpenHarmony SDK), but the first `assembleHap` needs the ohpm plugin resolution/network and a signing config — attempted during Phase 5, see the task record | `hvigorw assembleHap` on a provisioned DevEco project |
| `.har` assembly | same toolchain dependency as above | `hvigorw assembleHar` for `wrappers/arkts` |
| OHOS CI runner | plan §7 R8: no OHOS CI runner exists | a CI row that builds the slice + NAPI module |

### Deferred verification (desktop)

| item | blocker | what remains unproven |
| --- | --- | --- |
| macOS / Linux sample rows | this host is Windows x64; no macOS/Linux runner here | per-host build via `sample_runner.py accept-all` on those runners |
| `sampleMacSwiftTest` | no `swiftc`/Swift toolchain on this host | `swift build` + `--self-test` + acceptance |
| js-lite browser host | WASM has no OS keystore; host imports are required (R2) | a real browser host adapter (the Node-addon host is verified) |
| Go wrong-lib on macOS/Linux | R5 removed the pure-Go fallback, so the recipe now expects exit `2` everywhere; this host verifies only Windows | macOS/Linux CI rows run `sample_runner accept-all` (Windows alone cannot prove it) |

Dart builds with `dart compile exe` (AOT), matching the catalog note; the
runner falls back to a normal `dart pub get` when the offline cache is empty.

