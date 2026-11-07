//! Linux backend selection: prefer the Secret Service, fall back to `pass`.
//! Mobile builds use their platform store (`src/mobile.rs`) and never reach
//! this module's probes.
//!
//! Detection runs once per process and is cached, so one secret is always read
//! from the backend it was written to. `choose` is platform-independent so it
//! can be unit-tested anywhere; the probes are Linux-only.

use std::sync::OnceLock;

/// Which keystore implementation the current process uses.
///
/// The wasm build never constructs `Keyring`: its platform stores are `cfg`-ed
/// out, so the host backend is the only one that can exist there.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
#[cfg_attr(target_arch = "wasm32", allow(dead_code))]
pub(crate) enum Backend {
    /// The platform store reached through the `keyring` crate
    /// (Secret Service on Linux, Keychain on macOS, Credential Manager on
    /// Windows). `keyring` has no iOS/Android store, so those targets use
    /// [`Backend::Mobile`].
    #[cfg(not(any(target_os = "ios", target_os = "android")))]
    Keyring,
    /// The iOS Keychain / Android Keystore store selected in
    /// [`crate::mobile`].
    #[cfg(any(target_os = "ios", target_os = "android"))]
    Mobile,
    /// The `pass` password-store CLI.
    #[cfg(any(target_os = "linux", all(test, unix)))]
    Pass,
    /// The embedding host's store, reached through the wasm imports
    /// (`core/src/wasm_host.rs`). Web targets have no OS keystore, so the host
    /// is the only possible store there.
    #[cfg(target_arch = "wasm32")]
    Host,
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
    #[cfg(target_arch = "wasm32")]
    {
        Backend::Host
    }
    #[cfg(all(not(target_arch = "wasm32"), target_os = "linux"))]
    {
        let backend = choose(secret_service_available(), crate::pass::available());
        tracing::debug!(
            target: "kylinkeystore", backend = backend.as_str(),
            "linux keystore backend selected"
        );
        backend
    }
    #[cfg(all(
        not(target_arch = "wasm32"),
        any(target_os = "ios", target_os = "android")
    ))]
    {
        Backend::Mobile
    }
    #[cfg(all(
        not(target_arch = "wasm32"),
        not(target_os = "linux"),
        not(any(target_os = "ios", target_os = "android"))
    ))]
    {
        Backend::Keyring
    }
}

/// Fixed precedence: Secret Service when it is reachable, otherwise `pass`.
/// Neither available keeps the keyring path so calls still fail with
/// `BackendUnavailable`, preserving the existing error contract.
#[cfg(any(
    target_os = "linux",
    all(test, unix, not(target_os = "ios"), not(target_os = "android"))
))]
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

#[cfg(all(test, unix, not(target_os = "ios"), not(target_os = "android")))]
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
