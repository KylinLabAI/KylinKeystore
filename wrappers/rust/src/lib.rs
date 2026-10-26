//! Safe Rust facade over the [`kylinkeystore`] core crate.
//!
//! This is the `wrappers/rust` layer from the SDK plan: a thin, stable surface
//! for Rust consumers (and for the cross-language conformance runner). It adds
//! nothing but two things the core deliberately leaves to the binding layer:
//!
//! - **Embedded-NUL rejection.** The C ABI cannot represent a NUL inside a
//!   name or value, so every wrapper rejects it with [`Error::InvalidArgument`].
//!   Rejecting it here keeps Rust behaviour identical to every other language.
//! - **A language-neutral error code** ([`Error::code`]) shared with the Go,
//!   Python, Node, Java, C++, Swift, Kotlin, and Dart wrappers.
//!
//! All storage logic stays in the core. [`RedactedSecret`] is re-exported
//! unchanged, so `expose()` remains the only way to read a value and
//! `Debug` / `Display` remain masked.

use std::fmt;

pub use kylinkeystore::RedactedSecret;

/// Identifier reported to callers as the storage backend.
pub const BACKEND_NAME: &str = kylinkeystore::BACKEND_NAME;

/// A wrapper-level failure.
///
/// `Display` and `Debug` never contain a secret value: the core's
/// [`kylinkeystore::SecretError`] carries only the secret *name* and a stable
/// failure kind.
#[derive(Debug)]
pub enum Error {
    /// A name or value contained an embedded NUL byte, which the C ABI cannot
    /// represent.
    InvalidArgument,
    /// The core rejected the operation.
    Secret(kylinkeystore::SecretError),
}

impl Error {
    /// The stable, language-neutral error code shared by every wrapper.
    pub fn code(&self) -> &'static str {
        match self {
            Error::InvalidArgument => "invalid_arg",
            Error::Secret(e) => match e {
                kylinkeystore::SecretError::BackendUnavailable { .. } => "backend_unavailable",
                kylinkeystore::SecretError::AccessDenied { .. } => "access_denied",
                kylinkeystore::SecretError::NotUtf8 { .. } => "not_utf8",
                kylinkeystore::SecretError::Other { .. } => "other",
            },
        }
    }
}

impl fmt::Display for Error {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Error::InvalidArgument => f.write_str("invalid argument: embedded NUL byte"),
            Error::Secret(e) => e.fmt(f),
        }
    }
}

impl std::error::Error for Error {
    fn source(&self) -> Option<&(dyn std::error::Error + 'static)> {
        match self {
            Error::Secret(e) => Some(e),
            Error::InvalidArgument => None,
        }
    }
}

impl From<kylinkeystore::SecretError> for Error {
    fn from(e: kylinkeystore::SecretError) -> Self {
        Error::Secret(e)
    }
}

/// Reject an argument the C ABI cannot carry.
fn guard(s: &str) -> Result<(), Error> {
    if s.as_bytes().contains(&0) {
        Err(Error::InvalidArgument)
    } else {
        Ok(())
    }
}

/// Store (or overwrite) `value` under `name`.
pub fn set(name: &str, value: &str) -> Result<(), Error> {
    guard(name)?;
    guard(value)?;
    kylinkeystore::set(name, value).map_err(Error::from)
}

/// Read the secret stored under `name`. `Ok(None)` means "no such entry".
pub fn get(name: &str) -> Result<Option<RedactedSecret>, Error> {
    guard(name)?;
    kylinkeystore::get(name).map_err(Error::from)
}

/// Delete the secret stored under `name`. A missing entry is not an error.
pub fn delete(name: &str) -> Result<(), Error> {
    guard(name)?;
    kylinkeystore::delete(name).map_err(Error::from)
}

/// Whether `name` exists in the keystore.
pub fn exists(name: &str) -> Result<bool, Error> {
    guard(name)?;
    kylinkeystore::exists(name).map_err(Error::from)
}

/// The backend identifier, e.g. `"os-keystore"`.
pub fn backend_name() -> &'static str {
    kylinkeystore::backend_name()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn embedded_nul_is_rejected_before_the_keystore_is_touched() {
        assert_eq!(
            set("kylinkeystore.test.nul", "a\0b").unwrap_err().code(),
            "invalid_arg"
        );
        assert_eq!(get("a\0b").unwrap_err().code(), "invalid_arg");
        assert_eq!(delete("a\0b").unwrap_err().code(), "invalid_arg");
        assert_eq!(exists("a\0b").unwrap_err().code(), "invalid_arg");
    }

    #[test]
    fn backend_name_is_re_exported() {
        assert_eq!(backend_name(), "os-keystore");
        assert_eq!(BACKEND_NAME, "os-keystore");
    }
}
