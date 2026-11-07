//! OHOS backend: the system Asset Store through the NDK C API.
//!
//! `keyring` (the desktop adapter) has no OHOS store, so an OHOS build talks
//! to `libasset_ndk.z.so` directly (`asset_api.h`, AssetStoreKit). One asset
//! record per secret:
//!
//! - `ASSET_TAG_ALIAS` = the caller's `name` (the account identifier),
//! - `ASSET_TAG_SECRET` = the value,
//! - `ASSET_TAG_CONFLICT_RESOLUTION` = `ASSET_CONFLICT_OVERWRITE`, so `set`
//!   keeps the SDK's "create or overwrite" semantics.
//!
//! There is no plaintext fallback: a store that cannot answer is reported as
//! `BackendUnavailable` on every call. The Asset Store requires the caller to
//! be a device application, so nothing here can be exercised in a unit test on
//! a desktop host — the result-code mapping lives in `error.rs` and IS tested
//! everywhere.

use std::panic::{catch_unwind, AssertUnwindSafe};
use std::ptr;

use crate::error::{map_asset_code, ASSET_NOT_FOUND};
use crate::{RedactedSecret, SecretError};

/// `Asset_Tag` values (`asset_type.h`). Type bits are `0x3 << 28` for bytes
/// and `0x2 << 28` for numbers.
const TAG_SECRET: u32 = 0x3000_0001;
const TAG_ALIAS: u32 = 0x3000_0002;
const TAG_RETURN_TYPE: u32 = 0x2000_0040;
const TAG_CONFLICT_RESOLUTION: u32 = 0x2000_0044;
/// `Asset_ReturnType::ASSET_RETURN_ALL` — the query result carries the secret.
const RETURN_ALL: u32 = 0;
/// `Asset_ReturnType::ASSET_RETURN_ATTRIBUTES` — attributes only, no secret.
const RETURN_ATTRIBUTES: u32 = 1;
/// `Asset_ConflictResolution::ASSET_CONFLICT_OVERWRITE`.
const CONFLICT_OVERWRITE: u32 = 0;

/// `Asset_Blob` (`asset_type.h`): a variable-length byte array.
#[repr(C)]
struct AssetBlob {
    size: u32,
    data: *mut u8,
}

/// `Asset_Value`: a C union of bool / u32 / blob. The union's alignment and
/// size are set by its largest member (the blob's pointer).
#[repr(C)]
union AssetValue {
    #[allow(dead_code)]
    boolean: u8,
    #[allow(dead_code)]
    u32_value: u32,
    blob: std::mem::ManuallyDrop<AssetBlob>,
}

/// `Asset_Attr`: one tag plus its typed value.
#[repr(C)]
struct AssetAttr {
    tag: u32,
    value: AssetValue,
}

/// `Asset_Result`: one asset's attribute array.
#[repr(C)]
struct AssetResult {
    #[allow(dead_code)]
    count: u32,
    #[allow(dead_code)]
    attrs: *mut AssetAttr,
}

/// `Asset_ResultSet`: the assets a query returned.
#[repr(C)]
struct AssetResultSet {
    count: u32,
    results: *mut AssetResult,
}

// `libasset_ndk.z.so` is the on-device Asset Store NDK library. The link name
// carries the `.z` suffix because that is the file name — `-lasset_ndk.z`
// resolves `libasset_ndk.z.so`, which is what the OHOS sysroot ships.
#[link(name = "asset_ndk.z")]
extern "C" {
    fn OH_Asset_Add(attributes: *const AssetAttr, attr_cnt: u32) -> i32;
    fn OH_Asset_Remove(query: *const AssetAttr, query_cnt: u32) -> i32;
    fn OH_Asset_Query(
        query: *const AssetAttr,
        query_cnt: u32,
        result_set: *mut AssetResultSet,
    ) -> i32;
    fn OH_Asset_ParseAttr(result: *const AssetResult, tag: u32) -> *mut AssetAttr;
    fn OH_Asset_FreeResultSet(result_set: *mut AssetResultSet);
}

/// Borrow `bytes` as an `Asset_Blob`. The blob never outlives the slice.
fn blob(bytes: &mut [u8]) -> AssetBlob {
    let size = bytes.len() as u32;
    AssetBlob {
        size,
        data: bytes.as_mut_ptr(),
    }
}

fn attr_blob(tag: u32, blob: &mut AssetBlob) -> AssetAttr {
    AssetAttr {
        tag,
        value: AssetValue {
            blob: std::mem::ManuallyDrop::new(AssetBlob {
                size: blob.size,
                data: blob.data,
            }),
        },
    }
}

fn attr_u32(tag: u32, value: u32) -> AssetAttr {
    AssetAttr {
        tag,
        value: AssetValue { u32_value: value },
    }
}

/// Run one Asset Store call with panic isolation. The service is third-party
/// code called across an `extern "C"` boundary: an unwind there aborts the
/// process, so a panic becomes `BackendUnavailable` instead.
fn guarded<T>(name: &str, body: impl FnOnce() -> Result<T, SecretError>) -> Result<T, SecretError> {
    match catch_unwind(AssertUnwindSafe(body)) {
        Ok(result) => result,
        Err(_) => Err(SecretError::BackendUnavailable {
            service: name.to_string(),
            detail: "ohos asset store panicked".to_string(),
        }),
    }
}

fn code_error(name: &str, code: i32) -> SecretError {
    map_asset_code(name, code)
}

/// Store (or overwrite) `value` under `name`.
pub(crate) fn set(name: &str, value: &str) -> Result<(), SecretError> {
    guarded(name, || {
        let mut name_bytes = name.as_bytes().to_vec();
        let mut value_bytes = value.as_bytes().to_vec();
        let mut alias = blob(&mut name_bytes);
        let mut secret = blob(&mut value_bytes);
        let attrs = [
            attr_blob(TAG_ALIAS, &mut alias),
            attr_blob(TAG_SECRET, &mut secret),
            attr_u32(TAG_CONFLICT_RESOLUTION, CONFLICT_OVERWRITE),
        ];
        let code = unsafe { OH_Asset_Add(attrs.as_ptr(), attrs.len() as u32) };
        if code == 0 {
            Ok(())
        } else {
            Err(code_error(name, code))
        }
    })
}

/// Read the secret stored under `name`. `Ok(None)` means "no such entry".
pub(crate) fn get(name: &str) -> Result<Option<RedactedSecret>, SecretError> {
    guarded(name, || {
        let mut name_bytes = name.as_bytes().to_vec();
        let mut alias = blob(&mut name_bytes);
        let query = [
            attr_blob(TAG_ALIAS, &mut alias),
            attr_u32(TAG_RETURN_TYPE, RETURN_ALL),
        ];
        let mut result_set = AssetResultSet {
            count: 0,
            results: ptr::null_mut(),
        };
        let code = unsafe { OH_Asset_Query(query.as_ptr(), query.len() as u32, &mut result_set) };
        if code == ASSET_NOT_FOUND {
            return Ok(None);
        }
        if code != 0 {
            return Err(code_error(name, code));
        }
        // Copy the bytes out BEFORE freeing the result set: `OH_Asset_ParseAttr`
        // hands back a pointer owned by the result set.
        let mut found = None;
        if !result_set.results.is_null() && result_set.count > 0 {
            let attr = unsafe { OH_Asset_ParseAttr(result_set.results, TAG_SECRET) };
            if !attr.is_null() {
                let blob = unsafe { &(*attr).value.blob };
                if !blob.data.is_null() {
                    let bytes =
                        unsafe { std::slice::from_raw_parts(blob.data, blob.size as usize) };
                    let text = std::str::from_utf8(bytes)
                        .map_err(|_| SecretError::NotUtf8 {
                            service: name.to_string(),
                        })?
                        .to_string();
                    found = Some(RedactedSecret::new(text));
                }
            }
        }
        unsafe { OH_Asset_FreeResultSet(&mut result_set) };
        Ok(found)
    })
}

/// Delete the secret stored under `name`. A missing entry is not an error.
pub(crate) fn delete(name: &str) -> Result<(), SecretError> {
    guarded(name, || {
        let mut name_bytes = name.as_bytes().to_vec();
        let mut alias = blob(&mut name_bytes);
        let query = [attr_blob(TAG_ALIAS, &mut alias)];
        let code = unsafe { OH_Asset_Remove(query.as_ptr(), query.len() as u32) };
        if code == 0 || code == ASSET_NOT_FOUND {
            Ok(())
        } else {
            Err(code_error(name, code))
        }
    })
}

/// Whether `name` exists. The query asks for attributes only, so the secret
/// value is never read to answer an existence question.
pub(crate) fn exists(name: &str) -> Result<bool, SecretError> {
    guarded(name, || {
        let mut name_bytes = name.as_bytes().to_vec();
        let mut alias = blob(&mut name_bytes);
        let query = [
            attr_blob(TAG_ALIAS, &mut alias),
            attr_u32(TAG_RETURN_TYPE, RETURN_ATTRIBUTES),
        ];
        let mut result_set = AssetResultSet {
            count: 0,
            results: ptr::null_mut(),
        };
        let code = unsafe { OH_Asset_Query(query.as_ptr(), query.len() as u32, &mut result_set) };
        if code == ASSET_NOT_FOUND {
            return Ok(false);
        }
        if code != 0 {
            return Err(code_error(name, code));
        }
        let found = result_set.count > 0 && !result_set.results.is_null();
        unsafe { OH_Asset_FreeResultSet(&mut result_set) };
        Ok(found)
    })
}
