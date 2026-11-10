# Shared case set `v1`

`v1.json` is the single case spec for every E2E consumer app. `golden/v1.json`
holds the reviewed canonical `results` payload the apps must emit. Goldens are
fixed literals reviewed once; they are never regenerated to make a failing run
pass, and an app must never reimplement core logic to compute an expected value.

The case set is versioned against the C ABI major version declared by
`KYLINKEYSTORE_ABI_MAJOR` in `core/include/kylinkeystore.h`. Adding a case is
additive and requires all 11 apps to pass in the same PR; deleting a case or
changing a C ABI signature requires an ABI major bump and a new case-set file.

C08 carries `"mode": "negative"` and is **not** part of `golden/v1.json`: it runs
only under `--negative-missing-lib` and has its own `golden/negative-v1.json`.
The normal 8-case payload therefore never contains a case whose expected
outcome is a missing native library.

Golden literals were derived once from the shipped ABI (`BACKEND_NAME =
"os-keystore"`, error codes 3/4/5, `KYLINKEYSTORE_ABI_MAJOR 1`) and are reviewed
fixed values. No app reimplements core logic to compute them, and they are
never regenerated to make a failing run pass.

## Case to public API mapping

The abstract names in `sdk-e2e-sample-app-matrix.md` §6 map onto KylinKeystore's
real public surface as follows. `op` values are dispatched by each app to the
wrapper's documented API; only `sampleLinuxCppTest` calls the C ABI header
directly.

| ID | `op` | Public API used | Golden | Regression prevented |
|----|------|-----------------|--------|----------------------|
| C01 | `backend_name` | `backend_name()` then `last_error()` | `"os-keystore"`, empty last error | wrong version resolved, wrapper init broken, missing lock pin |
| C02 | `set_get` | `set(name, value)` → `get(name)` | `"s3cr3t-sample"` | core regression, stub wrapper, wrong core slice |
| C03 | `set_get` | `set` → `get` with non-ASCII, spaces, explicit length | `"密钥 空格 é 😀"` | NUL-termination assumptions, encoding loss at the ABI |
| C04 | `get_small_buffer` | `get` with `out_cap = 4` | error code `4` (`BUFFER_TOO_SMALL`), empty value | buffer truncation, wrong error mapping |
| C05 | `get_missing` | `get` on an absent name → `last_error()` | error code `3` (`NOT_FOUND`), empty value | lost error mapping, exception crossing the ABI |
| C06 | `lifecycle_loop` | 100 × `set` → `get` → `delete` | `"100"` | leaks, broken lifecycle bridging |
| C07 | `thread_local_last_error` | two concurrent callers, each reads its own `last_error()` | `"2"` | threading-convention violation |
| C08 | `missing_lib_negative` | separate `--negative-missing-lib` run with an invalid library path | error code `5` (`BACKEND_UNAVAILABLE`) | forbidden pure-language fallback |
| C09 | `abi_major` | report the C ABI major version of the resolved published asset | `"1"` | version drift, stale machine-level store |

## Documented v1 deviations

These are recorded rather than silently approximated; the standard's abstract
names assume an API shape this SDK has not shipped yet.

- **C06 / handle lifecycle.** ABI major 1 is stateless: there is no
  `create → use → destroy` handle. C06 therefore exercises the equivalent
  stateless `set → get → delete` lifecycle 100 times. A handle lifecycle, an
  explicit-length string API and a POD struct belong to ABI major 2 and require
  a new case-set version plus reviewed goldens.
- **C09 / version accessor.** ABI major 1 exposes no `version()` call. C09
  asserts that the pinned asset declares the same `abi_major` as this case set;
  the numeric version pin itself is checked by `install --frozen` and by the
  `sdk_version` field of the environment report.
- **C08 on mobile.** Apps without an explicit library-path override cannot run
  the negative mode; they must instead assert `native_loaded: true` in their
  environment report. `apps/matrix.json` records which cells support the
  negative mode.

## Determinism

No network, wall clock, randomness or machine-specific state is used by any
case. Environment metadata goes into `<app>.env.json`, never into `results`.
