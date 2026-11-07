# KylinKeystore — ArkTS wrapper (OHOS)

Thin ArkTS binding over the C ABI, delivered as a `.har`-shaped library whose
`libs/arm64-v8a/` carries a prebuilt NAPI module. There is **no storage logic
here**: every call forwards to the six `kylinkeystore_*` symbols exported by
`libkylinkeystore.so` (the `ohos-arm64` core slice), and the core's OHOS backend
talks to the system Asset Store (`core/src/ohos.rs`).

```
wrappers/arkts/
  Index.ets                  public exports (KylinKeystore, Secret)
  Index.d.ts                 declarations for consumers and the IDE
  oh-package.json5           package identity (name / version / types)
  build-profile.json5        har project build profile (HarmonyOS SDK 6.0.1/21)
  hvigorfile.ts              harTasks
  hvigor/hvigor-config.json5 hvigor 6.21.1 (the DevEco-bundled version)
  src/main/module.json5      module type "har"
  src/main/ets/KylinKeystore.ets   the facade (Secret masks toString)
  src/main/ets/native.d.ts         ambient declaration for the NAPI module
  napi/kylinkeystore_napi.c        NAPI glue over the C ABI
  napi/CMakeLists.txt              optional in-DevEco rebuild
  libs/arm64-v8a/                  receives the compiled .so files
  include/kylinkeystore.h          (staged by build.py from core/include)
```

## Asset

`kylinkeystore-v0.1.0-arkts-ohos-arm64.tar.gz` — the one **platform-bound**
wrapper slot (a `.so` built for OHOS arm64 cannot be an `-any` asset):

```
build-profile.json5
hvigorfile.ts
hvigor/hvigor-config.json5
oh-package.json5
Index.ets / Index.d.ts
src/main/module.json5
src/main/ets/KylinKeystore.ets
src/main/ets/native.d.ts
napi/kylinkeystore_napi.c
napi/CMakeLists.txt
include/kylinkeystore.h
libs/arm64-v8a/libkylinkeystore_arkts.so
kylinkeystore.json
```

The core `libkylinkeystore.so` is **not** copied into the wrapper. Install both
slices side by side:

```bash
python scripts/build.py build --platform ohos-arm64 --lang rust,arkts --strict --allow-cross
# extract both packages, then in the app:
#   entry/libs/arm64-v8a/libkylinkeystore.so
#   entry/libs/arm64-v8a/libkylinkeystore_arkts.so
```

## Build requirements

* The OHOS NDK (`<sdk>/native` with `llvm/` and `sysroot/`) discovered from
  `OHOS_SDK_ROOT`, `DEVECO_SDK_HOME`, `DevEcoSdkRoot` or `DevEcoRoot`
  (`OHOS_NDK_HOME` may name `native` directly).
* The `aarch64-unknown-linux-ohos` rust target (`rustup target add …`).
* `build.py` sets `CARGO_TARGET_AARCH64_UNKNOWN_LINUX_OHOS_LINKER` to
  `llvm/bin/aarch64-unknown-linux-ohos-clang` and adds the arm64 sysroot to the
  search path; both are required because the rust target's `target_os` is
  `linux` (the OHOS backend is selected by `target_env = "ohos"`).

## API

| ArkTS | C ABI | Notes |
| --- | --- | --- |
| `KylinKeystore.set(name, value)` | `kylinkeystore_set` | create or overwrite |
| `KylinKeystore.get(name): Secret \| null` | `kylinkeystore_get` | `null` = no entry; buffer doubles 1 KiB → 16 MiB |
| `KylinKeystore.delete(name)` | `kylinkeystore_delete` | missing entry is not an error |
| `KylinKeystore.exists(name)` | `kylinkeystore_exists` | attributes-only query, the value is never read |
| `KylinKeystore.backendName()` | `kylinkeystore_backend_name` | `os-keystore` |
| `KylinKeystore.lastError()` | `kylinkeystore_last_error` | detail text of the last failure |

`Secret.expose()` is the only reader. `Secret.toString()` returns `****`, so
logging or interpolating a `Secret` cannot leak the value. The NAPI module
exports the same calls under `set/get/remove/exists/backend/lastError`; the
facade maps `delete` → `remove` because `delete` is a reserved word in ArkTS.

Errors throw `Error` with `err.code` set to `invalid_arg`, `invalid_utf8`,
`not_found`, `buffer_too_small`, `backend_unavailable`, `access_denied`,
`not_utf8` or `other`, and the detail names the entry and the failure kind only.

## Asset Store platform contract

The OHOS Asset Store (AssetStoreKit) has its own limits; they are the
platform's, not the SDK's, and are documented rather than hidden:

* `alias` (our `name`) is 1–256 bytes; `secret` (our value) is 1–1024 bytes.
  Larger values fail with `other` (result code 401).
* The store is app-scoped and requires a device application; it is not
  reachable from a desktop unit test, which is why the result-code mapping
  lives in `core/src/error.rs` and is unit-tested everywhere.
* No plaintext fallback exists: if the Asset Store answers `SERVICE_UNAVAILABLE`
  or denies access, the call fails closed.

## Verification

| item | state |
| --- | --- |
| `cargo build --target aarch64-unknown-linux-ohos` | verified on Windows x64: `libkylinkeystore.so` is ELF64 AArch64, `NEEDED libasset_ndk.z.so`, exports all six C-ABI symbols |
| NAPI module compile (NDK clang) | verified: `libkylinkeystore_arkts.so` is ELF64 AArch64, `NEEDED libkylinkeystore.so` + `libace_napi.z.so` |
| `build --platform ohos-arm64 --lang arkts --strict` | verified: produces `kylinkeystore-v0.1.0-arkts-ohos-arm64.tar.gz` + `.sha256` |
| `.har` assembly | `hvigorfile.ts` / `build-profile.json5` / `oh-package.json5` are delivered in the standard har layout; assembling it needs DevEco/hvigor with its ohpm registry — see the deferred table |
| in-app E2E-23 | deferred: no OHOS device/emulator (`hdc` sees no target) |
