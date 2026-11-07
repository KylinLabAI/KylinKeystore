//! The SDK error type and the `keyring` -> `SecretError` mapping.

use std::fmt;

/// A keystore operation failure.
///
/// `service` names **the secret the failure is about** (the `name` the caller
/// passed) — it is the identifier, never the value. The fixed keyring service
/// is [`crate::SERVICE`].
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum SecretError {
    /// The OS keystore itself could not be reached.
    BackendUnavailable { service: String, detail: String },
    /// The OS keystore refused the operation (locked keychain, no consent…).
    AccessDenied { service: String, detail: String },
    /// The stored bytes are not valid UTF-8.
    NotUtf8 { service: String },
    /// Any other keystore failure, including a missing entry.
    Other { service: String, detail: String },
}

impl fmt::Display for SecretError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            SecretError::BackendUnavailable { service, detail } => {
                write!(f, "keystore backend unavailable for '{service}': {detail}")
            }
            SecretError::AccessDenied { service, detail } => {
                write!(f, "keystore rejected access to '{service}': {detail}")
            }
            SecretError::NotUtf8 { service } => {
                write!(f, "stored value for '{service}' is not valid UTF-8")
            }
            SecretError::Other { service, detail } => {
                write!(f, "keystore error for '{service}': {detail}")
            }
        }
    }
}

impl std::error::Error for SecretError {}

/// Translate a `keyring` failure into an SDK variant.
///
/// `keyring` re-exports `keyring-core`'s error type, and the mobile backend
/// (`src/mobile.rs`) links `keyring-core` directly, so one mapping serves
/// every platform.
pub(crate) fn map_keyring_err(service: &str, e: keyring_core::Error) -> SecretError {
    match e {
        keyring_core::Error::NoEntry => SecretError::Other {
            service: service.to_string(),
            detail: "no entry".to_string(),
        },
        keyring_core::Error::PlatformFailure(_) => SecretError::BackendUnavailable {
            service: service.to_string(),
            detail: e.to_string(),
        },
        keyring_core::Error::NoStorageAccess(_) => SecretError::AccessDenied {
            service: service.to_string(),
            detail: e.to_string(),
        },
        // The stored bytes exist but are not valid UTF-8, so they can never be
        // handed out as a `&str`.
        keyring_core::Error::BadEncoding(_) => SecretError::NotUtf8 {
            service: service.to_string(),
        },
        _ => SecretError::Other {
            service: service.to_string(),
            detail: e.to_string(),
        },
    }
}

#[cfg(test)]
#[allow(clippy::unwrap_used, clippy::expect_used)]
mod tests {
    use super::*;

    #[test]
    fn secret_error_display_names_the_secret() {
        let e = SecretError::BackendUnavailable {
            service: "feishu".into(),
            detail: "denied".into(),
        };
        assert!(e.to_string().contains("feishu"));
        let e = SecretError::AccessDenied {
            service: "x".into(),
            detail: "no".into(),
        };
        assert!(e.to_string().contains("x"));
        let e = SecretError::NotUtf8 {
            service: "y".into(),
        };
        assert!(e.to_string().contains("y"));
        let e = SecretError::Other {
            service: "z".into(),
            detail: "w".into(),
        };
        assert!(e.to_string().contains("z"));
    }

    #[test]
    fn map_keyring_err_maps_variants() {
        // NoEntry is mapped to Other; PlatformFailure -> BackendUnavailable.
        let noentry = map_keyring_err("svc", keyring_core::Error::NoEntry);
        assert!(matches!(noentry, SecretError::Other { .. }));
        let io_err = std::io::Error::other("boom");
        let platform = map_keyring_err(
            "svc",
            keyring_core::Error::PlatformFailure(Box::new(io_err)),
        );
        assert!(matches!(platform, SecretError::BackendUnavailable { .. }));
        let storage = map_keyring_err(
            "svc",
            keyring_core::Error::NoStorageAccess(Box::new(std::io::Error::other("denied"))),
        );
        assert!(matches!(storage, SecretError::AccessDenied { .. }));
        // A non-UTF-8 stored value exists but can never be handed out as &str.
        let bad = map_keyring_err("svc", keyring_core::Error::BadEncoding(vec![0x80]));
        assert!(matches!(bad, SecretError::NotUtf8 { .. }));
    }
}
