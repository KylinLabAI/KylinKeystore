//! KylinKeystore core — OS keystore-backed secret storage.
//!
//! This crate is the **only** layer that talks to the OS keystore (macOS
//! Keychain / Linux Secret Service / Windows Credential Manager, via the
//! `keyring` adapter; on Linux, the `pass` CLI when no Secret Service is
//! reachable). Rust consumers depend on it directly; every other language
//! reaches it through the C ABI in [`ffi`], whose contract is
//! `core/include/kylinkeystore.h`.
//!
//! Security invariants (see the tests beside each type):
//! - [`RedactedSecret`] has no leaking `Debug` / `Display`, no `Serialize` /
//!   `Deserialize`, no `Deref`; [`RedactedSecret::expose`] is the only reader.
//! - A secret is **never** read from an environment variable or from argv —
//!   only from the OS keystore.
//! - A secret value is never printed, logged, or serialized by this crate.

mod backend;
mod error;
#[cfg(any(target_os = "linux", all(test, unix)))]
mod pass;
mod secret;

pub mod ffi;

pub use error::SecretError;
pub use secret::RedactedSecret;

/// Identifier reported to callers as the storage backend.
pub const BACKEND_NAME: &str = "os-keystore";

/// The fixed keyring `service` every secret is stored under. The caller's
/// `name` is the `account`, so one keystore service holds every app's secrets
/// without one service per name.
pub const SERVICE: &str = "kylinkeystore";

use backend::Backend;
use error::map_keyring_err;

fn keyring_set(name: &str, value: &str) -> Result<(), SecretError> {
    keyring::Entry::new(SERVICE, name)
        .map_err(|e| map_keyring_err(name, e))
        .and_then(|entry| {
            entry
                .set_password(value)
                .map_err(|e| map_keyring_err(name, e))
        })
}

/// Store (or overwrite) `value` under `name`.
pub fn set(name: &str, value: &str) -> Result<(), SecretError> {
    let started = std::time::Instant::now();
    tracing::debug!(target: "kylinkeystore", op = "set", secret_name = name, "enter");
    let result = match backend::current() {
        Backend::Keyring => keyring_set(name, value),
        #[cfg(any(target_os = "linux", all(test, unix)))]
        Backend::Pass => pass::set(name, value),
    };
    tracing::debug!(
        target: "kylinkeystore", op = "set", secret_name = name,
        ok = result.is_ok(), duration_ms = started.elapsed().as_millis() as u64,
        "exit"
    );
    result
}

fn keyring_get(name: &str) -> Result<Option<RedactedSecret>, SecretError> {
    keyring::Entry::new(SERVICE, name)
        .map_err(|e| map_keyring_err(name, e))
        .and_then(|entry| match entry.get_password() {
            Ok(value) => Ok(Some(RedactedSecret::new(value))),
            Err(keyring::Error::NoEntry) => Ok(None),
            Err(e) => Err(map_keyring_err(name, e)),
        })
}

/// Read the secret stored under `name`. `Ok(None)` means "no such entry".
pub fn get(name: &str) -> Result<Option<RedactedSecret>, SecretError> {
    let started = std::time::Instant::now();
    tracing::debug!(target: "kylinkeystore", op = "get", secret_name = name, "enter");
    let result = match backend::current() {
        Backend::Keyring => keyring_get(name),
        #[cfg(any(target_os = "linux", all(test, unix)))]
        Backend::Pass => pass::get(name).map(|value| value.map(RedactedSecret::new)),
    };
    tracing::debug!(
        target: "kylinkeystore", op = "get", secret_name = name,
        ok = result.is_ok(), found = matches!(result, Ok(Some(_))),
        duration_ms = started.elapsed().as_millis() as u64,
        "exit"
    );
    result
}

fn keyring_delete(name: &str) -> Result<(), SecretError> {
    keyring::Entry::new(SERVICE, name)
        .map_err(|e| map_keyring_err(name, e))
        .and_then(|entry| match entry.delete_credential() {
            Ok(()) => Ok(()),
            Err(keyring::Error::NoEntry) => Ok(()),
            Err(e) => Err(map_keyring_err(name, e)),
        })
}

/// Delete the secret stored under `name`. A missing entry is not an error.
pub fn delete(name: &str) -> Result<(), SecretError> {
    let started = std::time::Instant::now();
    tracing::debug!(target: "kylinkeystore", op = "delete", secret_name = name, "enter");
    let result = match backend::current() {
        Backend::Keyring => keyring_delete(name),
        #[cfg(any(target_os = "linux", all(test, unix)))]
        Backend::Pass => pass::delete(name),
    };
    tracing::debug!(
        target: "kylinkeystore", op = "delete", secret_name = name,
        ok = result.is_ok(), duration_ms = started.elapsed().as_millis() as u64,
        "exit"
    );
    result
}

fn keyring_exists(name: &str) -> Result<bool, SecretError> {
    keyring::Entry::new(SERVICE, name)
        .map_err(|e| map_keyring_err(name, e))
        // Existence is checked on the raw bytes: a value that is not valid
        // UTF-8 still *exists*, and `get_password` would report it as an error.
        .and_then(|entry| match entry.get_secret() {
            Ok(_) => Ok(true),
            Err(keyring::Error::NoEntry) => Ok(false),
            Err(keyring::Error::BadEncoding(_)) => Ok(true),
            Err(e) => Err(map_keyring_err(name, e)),
        })
}

/// Whether `name` exists in the keystore.
pub fn exists(name: &str) -> Result<bool, SecretError> {
    let started = std::time::Instant::now();
    tracing::debug!(target: "kylinkeystore", op = "exists", secret_name = name, "enter");
    let result = match backend::current() {
        Backend::Keyring => keyring_exists(name),
        #[cfg(any(target_os = "linux", all(test, unix)))]
        Backend::Pass => pass::exists(name),
    };
    tracing::debug!(
        target: "kylinkeystore", op = "exists", secret_name = name,
        ok = result.is_ok(), duration_ms = started.elapsed().as_millis() as u64,
        "exit"
    );
    result
}

/// The backend identifier, e.g. `"os-keystore"`.
pub fn backend_name() -> &'static str {
    BACKEND_NAME
}

#[cfg(test)]
#[allow(clippy::unwrap_used, clippy::expect_used)]
mod tests {
    use super::*;

    /// The account is the caller's `name`; the keyring service is a fixed
    /// constant. Nothing in this crate derives a secret's identity from the
    /// process environment (the env invariant itself is asserted against the
    /// source in `core/tests/security_invariants.rs`).
    #[test]
    fn service_is_the_fixed_keyring_service() {
        assert_eq!(SERVICE, "kylinkeystore");
        assert!(!SERVICE.is_empty());
    }

    #[test]
    fn backend_name_is_stable() {
        assert_eq!(backend_name(), "os-keystore");
        assert_eq!(BACKEND_NAME, "os-keystore");
    }
}
