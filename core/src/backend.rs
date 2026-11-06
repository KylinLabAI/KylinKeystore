//! Linux backend selection: prefer the Secret Service, fall back to `pass`.
//!
//! Detection runs once per process and is cached, so one secret is always read
//! from the backend it was written to. `choose` is platform-independent so it
//! can be unit-tested anywhere; the probes are Linux-only.

use std::sync::OnceLock;

/// Which keystore implementation the current process uses.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub(crate) enum Backend {
    /// The platform store reached through the `keyring` crate
    /// (Secret Service on Linux).
    Keyring,
    /// The `pass` password-store CLI.
    #[cfg(any(target_os = "linux", all(test, unix)))]
    Pass,
}

impl Backend {
    #[cfg(target_os = "linux")]
    pub(crate) fn as_str(self) -> &'static str {
        match self {
            Backend::Keyring => "secret-service",
            #[cfg(any(target_os = "linux", all(test, unix)))]
            Backend::Pass => "pass",
        }
    }
}

/// Sentinel account used to probe whether the Secret Service is reachable.
/// It is never written; `get_secret` only reports whether the store exists.
#[cfg(target_os = "linux")]
pub(crate) const PROBE_NAME: &str = "__kylinkeystore_backend_probe__";

/// The backend for this process, resolved on first use.
pub(crate) fn current() -> Backend {
    static BACKEND: OnceLock<Backend> = OnceLock::new();
    *BACKEND.get_or_init(resolve)
}

fn resolve() -> Backend {
    #[cfg(target_os = "linux")]
    {
        let backend = choose(secret_service_available(), crate::pass::available());
        tracing::debug!(
            target: "kylinkeystore", backend = backend.as_str(),
            "linux keystore backend selected"
        );
        backend
    }
    #[cfg(not(target_os = "linux"))]
    {
        Backend::Keyring
    }
}

/// Fixed precedence: Secret Service when it is reachable, otherwise `pass`.
/// Neither available keeps the keyring path so calls still fail with
/// `BackendUnavailable`, preserving the existing error contract.
#[cfg(any(target_os = "linux", all(test, unix)))]
pub(crate) fn choose(secret_service: bool, pass: bool) -> Backend {
    if secret_service {
        Backend::Keyring
    } else if pass {
        Backend::Pass
    } else {
        Backend::Keyring
    }
}

/// Whether the Secret Service can be reached at all.
///
/// `NoEntry` proves the service answered; `NoStorageAccess` / `BadEncoding`
/// mean it exists but is locked or holds oddly-encoded data — in both cases
/// the desktop backend is present and must NOT be replaced by `pass`.
#[cfg(target_os = "linux")]
fn secret_service_available() -> bool {
    match keyring::Entry::new(crate::SERVICE, PROBE_NAME) {
        Ok(entry) => match entry.get_secret() {
            Ok(_) | Err(keyring::Error::NoEntry) => true,
            Err(keyring::Error::PlatformFailure(_)) => false,
            Err(_) => true,
        },
        Err(keyring::Error::PlatformFailure(_)) => false,
        Err(_) => true,
    }
}

#[cfg(all(test, unix))]
mod tests {
    use super::*;

    #[test]
    fn secret_service_wins_when_both_are_available() {
        assert_eq!(choose(true, true), Backend::Keyring);
        assert_eq!(choose(true, false), Backend::Keyring);
    }

    #[test]
    fn pass_is_the_fallback() {
        assert_eq!(choose(false, true), Backend::Pass);
    }

    #[test]
    fn neither_available_keeps_the_keyring_error_path() {
        assert_eq!(choose(false, false), Backend::Keyring);
    }
}
