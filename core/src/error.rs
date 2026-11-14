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
/// every platform that uses a `keyring`-style store. OHOS talks to the Asset
/// Store instead (`src/ohos.rs`), so this mapping is absent there.
#[cfg(not(target_env = "ohos"))]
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
        // `keyring`'s v1 `Entry::new` reports this when the platform store
        // could not be initialised at all (on Linux: the Secret Service is not
        // on the session bus, so `zbus::Service::new` fails). It replaces the
        // real initialisation error, so it is the "no backend" signal and must
        // stay `BackendUnavailable` — the variant every wrapper and E2E-17
        // treat as "no keystore, fail closed, no fallback".
        keyring_core::Error::NoDefaultStore => SecretError::BackendUnavailable {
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

/// OHOS Asset Store result code for a missing entry (`Asset_ResultCode`).
/// `delete` and `get` treat it as "absent", not as a failure.
/// (Only the `target_env = "ohos"` backend and the unit test below use it.)
#[cfg_attr(not(target_env = "ohos"), allow(dead_code))]
pub(crate) const ASSET_NOT_FOUND: i32 = 24_000_002;

/// Translate an OHOS Asset Store result code into an SDK variant.
///
/// The detail names the numeric code only — never a secret value or a raw
/// store message — so the mapping is safe to print. It lives here, outside
/// `cfg(target_env = "ohos")`, so every host can unit-test it.
#[cfg_attr(not(target_env = "ohos"), allow(dead_code))]
pub(crate) fn map_asset_code(service: &str, code: i32) -> SecretError {
    // `asset_type.h` Asset_ResultCode values.
    match code {
        201 | 24_000_004 | 24_000_005 => SecretError::AccessDenied {
            service: service.to_string(),
            detail: format!("asset store denied access ({code})"),
        },
        24_000_001 | 24_000_010 | 24_000_011 | 24_000_012 | 24_000_013 => {
            SecretError::BackendUnavailable {
                service: service.to_string(),
                detail: format!("asset store unavailable ({code})"),
            }
        }
        24_000_002 => SecretError::Other {
            service: service.to_string(),
            detail: "no entry".to_string(),
        },
        _ => SecretError::Other {
            service: service.to_string(),
            detail: format!("asset store failure ({code})"),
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
        // A store that could not be initialised at all (no Secret Service on
        // the bus) is the "no backend" case, never a generic Other.
        let no_store = map_keyring_err("svc", keyring_core::Error::NoDefaultStore);
        assert!(matches!(no_store, SecretError::BackendUnavailable { .. }));
        let storage = map_keyring_err(
            "svc",
            keyring_core::Error::NoStorageAccess(Box::new(std::io::Error::other("denied"))),
        );
        assert!(matches!(storage, SecretError::AccessDenied { .. }));
        // A non-UTF-8 stored value exists but can never be handed out as &str.
        let bad = map_keyring_err("svc", keyring_core::Error::BadEncoding(vec![0x80]));
        assert!(matches!(bad, SecretError::NotUtf8 { .. }));
    }

    #[test]
    fn map_asset_code_maps_ohos_result_codes() {
        assert!(matches!(
            map_asset_code("svc", 201),
            SecretError::AccessDenied { .. }
        ));
        assert!(matches!(
            map_asset_code("svc", 24_000_005),
            SecretError::AccessDenied { .. }
        ));
        assert!(matches!(
            map_asset_code("svc", 24_000_001),
            SecretError::BackendUnavailable { .. }
        ));
        assert!(matches!(
            map_asset_code("svc", 24_000_002),
            SecretError::Other { .. }
        ));
        // Every mapped detail names the code, never a secret value.
        let detail = map_asset_code("svc", 24_000_008).to_string();
        assert!(detail.contains("svc"));
        assert!(detail.contains("24000008"));
    }
}
