//! C-ABI surface — the universal cross-language entry point.
//!
//! The contract is declared in `core/include/kylinkeystore.h`; this module is
//! its single implementation. Every function returns `0` on success and a
//! stable non-zero code on failure, with the detail text retrievable through
//! [`kylinkeystore_last_error`].
//!
//! ## Rules
//! - **Inputs are NUL-terminated UTF-8 C strings** owned by the caller.
//! - **Outputs are written into caller-provided buffers** and NUL-terminated.
//!   `out_cap` must therefore be at least `len + 1` bytes.
//! - **No secret value is ever logged or stored in the last-error text.** The
//!   last error names the secret and the failure kind, never the value.
//!
//! Trace events are emitted by the Rust API these functions delegate to, so
//! the FFI layer itself adds none.

use std::cell::RefCell;
use std::ffi::{CStr, CString};
use std::os::raw::{c_char, c_int};

use crate::{delete, exists, get, set};

/// C-ABI return codes (mirrors the `KYLINKEYSTORE_*` defines in
/// `core/include/kylinkeystore.h`).
pub const KYLINKEYSTORE_OK: c_int = 0;
/// A required pointer argument was null.
pub const KYLINKEYSTORE_ERR_NULL_ARG: c_int = 1;
/// An input string was not valid UTF-8.
pub const KYLINKEYSTORE_ERR_INVALID_UTF8: c_int = 2;
/// No secret is stored under that name.
pub const KYLINKEYSTORE_ERR_NOT_FOUND: c_int = 3;
/// The caller's output buffer is too small for the value plus its terminator.
pub const KYLINKEYSTORE_ERR_BUFFER_TOO_SMALL: c_int = 4;
/// The OS keystore could not be reached.
pub const KYLINKEYSTORE_ERR_BACKEND_UNAVAILABLE: c_int = 5;
/// The OS keystore refused the operation.
pub const KYLINKEYSTORE_ERR_ACCESS_DENIED: c_int = 6;
/// The stored value is not valid UTF-8.
pub const KYLINKEYSTORE_ERR_NOT_UTF8: c_int = 7;
/// Any other keystore failure.
pub const KYLINKEYSTORE_ERR_OTHER: c_int = 8;

thread_local! {
    static LAST_ERROR: RefCell<Option<CString>> = const { RefCell::new(None) };
}

/// Static empty string returned by [`kylinkeystore_last_error`] when nothing
/// has failed on this thread yet.
static EMPTY_ERROR: &[u8] = b"\0";

/// Record the detail of a failure for the calling thread.
///
/// `secret_name` is the identifier, never the value — so a recorded error can
/// never carry a secret.
fn record_error(secret_name: &str, e: &crate::SecretError) {
    let text = format!("{secret_name}: {}", error_kind(e));
    LAST_ERROR.with(|cell| *cell.borrow_mut() = CString::new(text).ok());
}

/// The stable failure kind, used instead of the raw backend text so an opaque
/// platform message can never smuggle a secret into a log or an error string.
fn error_kind(e: &crate::SecretError) -> &'static str {
    match e {
        crate::SecretError::BackendUnavailable { .. } => "backend unavailable",
        crate::SecretError::AccessDenied { .. } => "access denied",
        crate::SecretError::NotUtf8 { .. } => "stored value is not valid UTF-8",
        crate::SecretError::Other { .. } => "keystore error",
    }
}

fn code_of(e: &crate::SecretError) -> c_int {
    match e {
        crate::SecretError::BackendUnavailable { .. } => KYLINKEYSTORE_ERR_BACKEND_UNAVAILABLE,
        crate::SecretError::AccessDenied { .. } => KYLINKEYSTORE_ERR_ACCESS_DENIED,
        crate::SecretError::NotUtf8 { .. } => KYLINKEYSTORE_ERR_NOT_UTF8,
        crate::SecretError::Other { .. } => KYLINKEYSTORE_ERR_OTHER,
    }
}

/// Read a NUL-terminated UTF-8 argument.
///
/// # Safety
/// `p` must be null or point to a valid NUL-terminated C string that outlives
/// the returned borrow.
unsafe fn arg_str<'a>(p: *const c_char) -> Result<&'a str, c_int> {
    if p.is_null() {
        return Err(KYLINKEYSTORE_ERR_NULL_ARG);
    }
    CStr::from_ptr(p)
        .to_str()
        .map_err(|_| KYLINKEYSTORE_ERR_INVALID_UTF8)
}

/// Copy `bytes` into the caller's buffer, NUL-terminated.
///
/// `out_cap` must be at least `bytes.len() + 1`.
///
/// # Safety
/// `out_buf` must be null or point to at least `out_cap` writable bytes;
/// `out_len` must be null or point to a writable `size_t`.
unsafe fn write_out(
    out_buf: *mut c_char,
    out_cap: usize,
    out_len: *mut usize,
    bytes: &[u8],
) -> c_int {
    if out_buf.is_null() {
        return KYLINKEYSTORE_ERR_NULL_ARG;
    }
    if out_cap < bytes.len() + 1 {
        return KYLINKEYSTORE_ERR_BUFFER_TOO_SMALL;
    }
    std::ptr::copy_nonoverlapping(bytes.as_ptr(), out_buf as *mut u8, bytes.len());
    *out_buf.add(bytes.len()) = 0;
    if !out_len.is_null() {
        *out_len = bytes.len();
    }
    KYLINKEYSTORE_OK
}

/// Store (or overwrite) `value` under `name`.
///
/// # Safety
/// `name` and `value` must be null or valid NUL-terminated UTF-8 C strings.
#[no_mangle]
pub unsafe extern "C" fn kylinkeystore_set(name: *const c_char, value: *const c_char) -> c_int {
    let (name, value) = match (arg_str(name), arg_str(value)) {
        (Ok(n), Ok(v)) => (n, v),
        (Err(code), _) | (_, Err(code)) => return code,
    };
    match set(name, value) {
        Ok(()) => KYLINKEYSTORE_OK,
        Err(e) => {
            record_error(name, &e);
            code_of(&e)
        }
    }
}

/// Read the secret stored under `name` into `out_buf`.
///
/// `out_cap` is the buffer capacity in bytes and must be at least
/// `len + 1`; `out_len` receives the number of bytes written, excluding the
/// terminator. The caller owns the buffer and zeroes it after use.
///
/// # Safety
/// `name` must be null or a valid NUL-terminated UTF-8 C string; `out_buf`
/// must be null or point to at least `out_cap` writable bytes; `out_len` must
/// be null or point to a writable `size_t`.
#[no_mangle]
pub unsafe extern "C" fn kylinkeystore_get(
    name: *const c_char,
    out_buf: *mut c_char,
    out_cap: usize,
    out_len: *mut usize,
) -> c_int {
    let name = match arg_str(name) {
        Ok(n) => n,
        Err(code) => return code,
    };
    if out_buf.is_null() || out_len.is_null() {
        return KYLINKEYSTORE_ERR_NULL_ARG;
    }
    match get(name) {
        Ok(Some(secret)) => write_out(out_buf, out_cap, out_len, secret.expose().as_bytes()),
        Ok(None) => {
            // The stable kind for this path is "not found", matching the
            // returned code; the generic Other form would say "keystore error"
            // and leave the caller unable to tell a miss from a backend fault.
            let text = format!("{name}: not found");
            LAST_ERROR.with(|cell| *cell.borrow_mut() = CString::new(text).ok());
            KYLINKEYSTORE_ERR_NOT_FOUND
        }
        Err(e) => {
            record_error(name, &e);
            code_of(&e)
        }
    }
}

/// Delete the secret stored under `name`. A missing entry is not an error.
///
/// # Safety
/// `name` must be null or a valid NUL-terminated UTF-8 C string.
#[no_mangle]
pub unsafe extern "C" fn kylinkeystore_delete(name: *const c_char) -> c_int {
    let name = match arg_str(name) {
        Ok(n) => n,
        Err(code) => return code,
    };
    match delete(name) {
        Ok(()) => KYLINKEYSTORE_OK,
        Err(e) => {
            record_error(name, &e);
            code_of(&e)
        }
    }
}

/// `1` when `name` exists, `0` when it does not, a negative error code
/// (`-KYLINKEYSTORE_ERR_*`) on failure.
///
/// # Safety
/// `name` must be null or a valid NUL-terminated UTF-8 C string.
#[no_mangle]
pub unsafe extern "C" fn kylinkeystore_exists(name: *const c_char) -> c_int {
    let name = match arg_str(name) {
        Ok(n) => n,
        Err(code) => return -code,
    };
    match exists(name) {
        Ok(true) => 1,
        Ok(false) => 0,
        Err(e) => {
            record_error(name, &e);
            -code_of(&e)
        }
    }
}

/// Write the backend identifier (e.g. `"os-keystore"`) into `out_buf`.
///
/// # Safety
/// `out_buf` must be null or point to at least `out_cap` writable bytes.
#[no_mangle]
pub unsafe extern "C" fn kylinkeystore_backend_name(out_buf: *mut c_char, out_cap: usize) -> c_int {
    write_out(
        out_buf,
        out_cap,
        std::ptr::null_mut(),
        crate::backend_name().as_bytes(),
    )
}

/// Write the detail text of the last failure on this thread into `out_buf`,
/// or `""` when nothing has failed. Do not free.
///
/// # Safety
/// `out_buf` must be null or point to at least `out_cap` writable bytes.
#[no_mangle]
pub unsafe extern "C" fn kylinkeystore_last_error(out_buf: *mut c_char, out_cap: usize) -> c_int {
    let message = LAST_ERROR.with(|cell| cell.borrow().clone());
    let bytes = match message.as_ref() {
        Some(c) => c.as_bytes_with_nul().to_vec(),
        None => EMPTY_ERROR.to_vec(),
    };
    write_out(
        out_buf,
        out_cap,
        std::ptr::null_mut(),
        &bytes[..bytes.len() - 1],
    )
}

/// Allocate `len` bytes inside the module's linear memory.
///
/// Only the `wasm32-unknown-unknown` build exports this. A JS caller has no
/// other legal way to place the NUL-terminated arguments the C ABI above
/// requires, because the module exports no allocator and the Rust heap owns
/// the rest of the memory. Native consumers own their buffers and never need it.
///
/// Every block is 8-byte aligned (and rounded up to a multiple of 8) so JS can
/// place a `u32` length word — the `out_len` argument of `get` — in the memory
/// it allocated without an unaligned-view `RangeError`.
///
/// # Safety
/// The returned pointer must be released with [`kylinkeystore_wasm_free`] using
/// the same `len`.
#[cfg(target_arch = "wasm32")]
#[no_mangle]
pub extern "C" fn kylinkeystore_wasm_alloc(len: usize) -> *mut u8 {
    let layout = match wasm_layout(len) {
        Some(layout) => layout,
        None => return std::ptr::null_mut(),
    };
    // SAFETY: the layout is valid and its size is non-zero.
    unsafe { std::alloc::alloc(layout) }
}

/// The layout [`kylinkeystore_wasm_alloc`] and [`kylinkeystore_wasm_free`] agree on:
/// 8-byte aligned and rounded up to a multiple of 8 (zero bytes still get one unit).
#[cfg(target_arch = "wasm32")]
fn wasm_layout(len: usize) -> Option<std::alloc::Layout> {
    // `checked_` so a length near `usize::MAX` cannot wrap to a zero-size layout.
    let size = len.max(1).checked_next_multiple_of(8)?;
    std::alloc::Layout::from_size_align(size, 8).ok()
}

/// Release memory obtained from [`kylinkeystore_wasm_alloc`].
///
/// # Safety
/// `ptr` must come from `kylinkeystore_wasm_alloc` with the same `len`, and
/// must not be used afterwards.
#[cfg(target_arch = "wasm32")]
#[no_mangle]
pub unsafe extern "C" fn kylinkeystore_wasm_free(ptr: *mut u8, len: usize) {
    if ptr.is_null() {
        return;
    }
    if let Some(layout) = wasm_layout(len) {
        // SAFETY: the caller guarantees the pointer/length pair came from the
        // matching alloc call.
        std::alloc::dealloc(ptr, layout);
    }
}

#[cfg(test)]
#[allow(clippy::unwrap_used, clippy::expect_used)]
mod tests {
    use super::*;
    use std::ffi::CString;

    #[test]
    fn null_arguments_are_rejected() {
        let name = CString::new("kylinkeystore.test.null").unwrap();
        assert_eq!(
            unsafe { kylinkeystore_set(std::ptr::null(), name.as_ptr()) },
            KYLINKEYSTORE_ERR_NULL_ARG
        );
        assert_eq!(
            unsafe { kylinkeystore_set(name.as_ptr(), std::ptr::null()) },
            KYLINKEYSTORE_ERR_NULL_ARG
        );
        assert_eq!(
            unsafe { kylinkeystore_delete(std::ptr::null()) },
            KYLINKEYSTORE_ERR_NULL_ARG
        );
        assert_eq!(
            unsafe { kylinkeystore_exists(std::ptr::null()) },
            -KYLINKEYSTORE_ERR_NULL_ARG
        );
        let buf = [0u8; 16];
        let mut len = 0usize;
        assert_eq!(
            unsafe { kylinkeystore_get(name.as_ptr(), std::ptr::null_mut(), buf.len(), &mut len) },
            KYLINKEYSTORE_ERR_NULL_ARG
        );
    }

    #[test]
    fn non_utf8_argument_is_rejected() {
        // 0xFF is never valid UTF-8, so the name is refused before the
        // keystore is touched at all.
        let raw: [u8; 3] = [0xFF, 0xFE, 0];
        let mut buf = [0u8; 64];
        let mut len = 0usize;
        assert_eq!(
            unsafe {
                kylinkeystore_get(
                    raw.as_ptr() as *const c_char,
                    buf.as_mut_ptr() as *mut c_char,
                    buf.len(),
                    &mut len,
                )
            },
            KYLINKEYSTORE_ERR_INVALID_UTF8
        );
    }

    #[test]
    fn backend_name_round_trip_and_buffer_guard() {
        let mut buf = [0u8; 32];
        let code =
            unsafe { kylinkeystore_backend_name(buf.as_mut_ptr() as *mut c_char, buf.len()) };
        assert_eq!(code, KYLINKEYSTORE_OK);
        assert_eq!(
            std::str::from_utf8(&buf[..crate::BACKEND_NAME.len()]).unwrap(),
            crate::BACKEND_NAME
        );

        let mut small = [0u8; 2];
        let code =
            unsafe { kylinkeystore_backend_name(small.as_mut_ptr() as *mut c_char, small.len()) };
        assert_eq!(code, KYLINKEYSTORE_ERR_BUFFER_TOO_SMALL);
    }

    /// The detail text names the secret and the failure kind — never the value.
    #[test]
    fn last_error_reports_the_failure_without_the_value() {
        let name = CString::new("kylinkeystore.test.definitely-absent").unwrap();
        let mut buf = [0u8; 64];
        let mut len = 0usize;
        let code = unsafe {
            kylinkeystore_get(
                name.as_ptr(),
                buf.as_mut_ptr() as *mut c_char,
                buf.len(),
                &mut len,
            )
        };
        // Either the entry is absent (the expected case) or the platform
        // keystore is unreachable in this environment — both are error paths
        // that record a detail text, which is what this test asserts on.
        assert_ne!(code, KYLINKEYSTORE_OK);

        let mut err = [0u8; 128];
        assert_eq!(
            unsafe { kylinkeystore_last_error(err.as_mut_ptr() as *mut c_char, err.len()) },
            KYLINKEYSTORE_OK
        );
        let text = unsafe { CStr::from_ptr(err.as_ptr() as *const c_char) }
            .to_str()
            .unwrap();
        assert!(text.contains("kylinkeystore.test.definitely-absent"));
        assert!(text.contains("not found") || text.contains("backend unavailable"));
    }
}
