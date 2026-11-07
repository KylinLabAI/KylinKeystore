//! The `wasm32-unknown-unknown` backend: the keystore is supplied by the host.
//!
//! The Web has no OS keystore, so this target cannot use `keyring` (whose
//! platform stores are all `cfg`-gated out — the module links zero store). The
//! embedding host (an Electron main process, a Node adapter, a browser service)
//! provides the five platform verbs through imports instead.
//!
//! The core keeps every storage rule — argument validation, error mapping,
//! redaction, "delete missing is not an error", buffer doubling. The host owns
//! only the bytes. Imports carry explicit byte lengths (no NUL terminators and
//! no allocator handshake); the module's `kylinkeystore_wasm_alloc` /
//! `kylinkeystore_wasm_free` exports exist solely so *JS* callers can build the
//! NUL-terminated arguments the C ABI requires.

// Compiled on the host too (test builds), so the code→error mapping is unit
// tested on the dev machine instead of only on a wasm runtime.
#![cfg_attr(not(target_arch = "wasm32"), allow(dead_code))]

use crate::{RedactedSecret, SecretError};

// Return codes mirror `core/include/kylinkeystore.h` and are the only numbers
// the host boundary speaks.
const HOST_OK: i32 = 0;
const HOST_NOT_FOUND: i32 = 3;
const HOST_BUFFER_TOO_SMALL: i32 = 4;
const HOST_BACKEND_UNAVAILABLE: i32 = 5;
const HOST_ACCESS_DENIED: i32 = 6;
const HOST_NOT_UTF8: i32 = 7;

/// First buffer handed to the host for a value, and the ceiling the doubling
/// may reach (the same 1 KiB → 16 MiB the native wrappers use).
const FIRST_CAPACITY: usize = 1024;
const MAX_CAPACITY: usize = 16 * 1024 * 1024;

/// Reported when the host cannot answer `backend_name`; never silently
/// downgraded to `os-keystore`, which the host does not have.
pub(crate) const UNKNOWN_HOST_BACKEND: &str = "host-unknown";

#[link(wasm_import_module = "env")]
extern "C" {
    fn kylinkeystore_host_set(
        name: *const u8,
        name_len: usize,
        value: *const u8,
        value_len: usize,
    ) -> i32;
    fn kylinkeystore_host_get(
        name: *const u8,
        name_len: usize,
        out: *mut u8,
        out_cap: usize,
        out_len: *mut usize,
    ) -> i32;
    fn kylinkeystore_host_delete(name: *const u8, name_len: usize) -> i32;
    fn kylinkeystore_host_exists(name: *const u8, name_len: usize) -> i32;
    fn kylinkeystore_host_backend_name(out: *mut u8, out_cap: usize, out_len: *mut usize) -> i32;
}

fn host_error(service: &str, code: i32) -> SecretError {
    let detail = format!("host keystore returned code {code}");
    match code {
        HOST_BACKEND_UNAVAILABLE => SecretError::BackendUnavailable {
            service: service.to_string(),
            detail,
        },
        HOST_ACCESS_DENIED => SecretError::AccessDenied {
            service: service.to_string(),
            detail,
        },
        HOST_NOT_UTF8 => SecretError::NotUtf8 {
            service: service.to_string(),
        },
        _ => SecretError::Other {
            service: service.to_string(),
            detail,
        },
    }
}

pub(crate) fn set(name: &str, value: &str) -> Result<(), SecretError> {
    // SAFETY: both pointers and lengths describe live `&str` bytes for the
    // duration of the call; the host must not retain them.
    let code =
        unsafe { kylinkeystore_host_set(name.as_ptr(), name.len(), value.as_ptr(), value.len()) };
    if code == HOST_OK {
        Ok(())
    } else {
        Err(host_error(name, code))
    }
}

pub(crate) fn get(name: &str) -> Result<Option<RedactedSecret>, SecretError> {
    let mut capacity = FIRST_CAPACITY;
    loop {
        let mut buffer = vec![0u8; capacity];
        let mut written = 0usize;
        // SAFETY: `buffer` is `capacity` writable bytes and `written` is a live
        // `usize` the host may write during the call.
        let code = unsafe {
            kylinkeystore_host_get(
                name.as_ptr(),
                name.len(),
                buffer.as_mut_ptr(),
                capacity,
                &mut written,
            )
        };
        match code {
            HOST_OK => {
                buffer.truncate(written.min(capacity));
                return String::from_utf8(buffer)
                    .map(|value| Some(RedactedSecret::new(value)))
                    .map_err(|_| SecretError::NotUtf8 {
                        service: name.to_string(),
                    });
            }
            HOST_NOT_FOUND => return Ok(None),
            HOST_BUFFER_TOO_SMALL if capacity < MAX_CAPACITY => {
                capacity = (capacity * 2).min(MAX_CAPACITY);
            }
            other => return Err(host_error(name, other)),
        }
    }
}

pub(crate) fn delete(name: &str) -> Result<(), SecretError> {
    // SAFETY: the pointer and length describe live `&str` bytes for the call.
    let code = unsafe { kylinkeystore_host_delete(name.as_ptr(), name.len()) };
    if code == HOST_OK || code == HOST_NOT_FOUND {
        Ok(())
    } else {
        Err(host_error(name, code))
    }
}

pub(crate) fn exists(name: &str) -> Result<bool, SecretError> {
    // SAFETY: the pointer and length describe live `&str` bytes for the call.
    let code = unsafe { kylinkeystore_host_exists(name.as_ptr(), name.len()) };
    match code {
        1 => Ok(true),
        0 => Ok(false),
        negative => Err(host_error(name, -negative)),
    }
}

/// The host's backend identifier, or [`UNKNOWN_HOST_BACKEND`] when it cannot
/// report one (the module still runs — a missing name must not hide the store).
pub(crate) fn backend_name() -> String {
    let mut capacity = 64;
    loop {
        let mut buffer = vec![0u8; capacity];
        let mut written = 0usize;
        // SAFETY: `buffer` is `capacity` writable bytes and `written` is a live
        // `usize` the host may write during the call.
        let code =
            unsafe { kylinkeystore_host_backend_name(buffer.as_mut_ptr(), capacity, &mut written) };
        match code {
            HOST_OK => {
                buffer.truncate(written.min(capacity));
                return String::from_utf8(buffer)
                    .unwrap_or_else(|_| UNKNOWN_HOST_BACKEND.to_string());
            }
            HOST_BUFFER_TOO_SMALL if capacity < 1024 => capacity *= 2,
            _ => return UNKNOWN_HOST_BACKEND.to_string(),
        }
    }
}

#[cfg(test)]
#[allow(clippy::unwrap_used, clippy::expect_used)]
mod tests {
    use super::*;

    #[test]
    fn host_codes_map_onto_the_stable_error_variants() {
        assert!(matches!(
            host_error("svc", HOST_BACKEND_UNAVAILABLE),
            SecretError::BackendUnavailable { .. }
        ));
        assert!(matches!(
            host_error("svc", HOST_ACCESS_DENIED),
            SecretError::AccessDenied { .. }
        ));
        assert!(matches!(
            host_error("svc", HOST_NOT_UTF8),
            SecretError::NotUtf8 { .. }
        ));
        assert!(matches!(
            host_error("svc", HOST_NOT_FOUND),
            SecretError::Other { .. }
        ));
        assert!(matches!(host_error("svc", -1), SecretError::Other { .. }));
    }
}
