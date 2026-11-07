//! iOS / Android backend: the platform keystore through `keyring-core`.
//!
//! `keyring` v1 (the desktop adapter) has no credential store on iOS or
//! Android — its `v1` entry point returns `Invalid("platform")` there. The
//! mobile builds therefore talk to `keyring-core` directly and select the
//! native store once per process:
//!
//! - **iOS**: Keychain Services through `apple-native-keyring-store`'s
//!   `protected` store (the only secure store available to a sandboxed app),
//!   local-only (`cloud-sync` off) so a secret never leaves the device.
//! - **Android**: Android Keystore + `SharedPreferences` through
//!   `android-native-keyring-store`. Its store requires the application
//!   context, which the app supplies through the crate's
//!   `initializeNdkContext` entry (exported from the same `cdylib`).
//!
//! A store that cannot be created is reported as `BackendUnavailable` on
//! every call — there is no plaintext fallback anywhere in this module.

use std::panic::{catch_unwind, AssertUnwindSafe};
use std::sync::OnceLock;

use crate::error::map_keyring_err;
use crate::{RedactedSecret, SERVICE};

/// One-time store initialisation result, kept as the failure detail so a
/// later call can report `BackendUnavailable` naming the secret it was asked
/// about (the store itself is process-wide).
static STORE: OnceLock<Result<(), String>> = OnceLock::new();

fn init_store() -> Result<(), String> {
    #[cfg(target_os = "ios")]
    {
        let store = catch_unwind(|| apple_native_keyring_store::protected::Store::new())
            .map_err(|_| "apple keystore store panicked while initialising".to_string())?
            .map_err(|e| e.to_string())?;
        keyring_core::set_default_store(store);
        Ok(())
    }
    #[cfg(target_os = "android")]
    {
        // `android_native_keyring_store::Store::new` reads the ndk-context
        // global, which panics when the app has not called
        // `KylinKeystore.initialize(context)` / `Keyring.initializeNdkContext`
        // first. The panic must never cross the JNI/FFI boundary, so it is
        // caught here and reported as an unavailable backend.
        let store = catch_unwind(|| android_native_keyring_store::Store::new())
            .map_err(|_| {
                "android keystore store panicked; call KylinKeystore.initialize(context) \
                 (or Keyring.initializeNdkContext) before any operation"
                    .to_string()
            })?
            .map_err(|e| e.to_string())?;
        keyring_core::set_default_store(store);
        Ok(())
    }
}

fn ready(service: &str) -> Result<(), crate::SecretError> {
    match STORE.get_or_init(init_store) {
        Ok(()) => Ok(()),
        Err(detail) => Err(crate::SecretError::BackendUnavailable {
            service: service.to_string(),
            detail: detail.clone(),
        }),
    }
}

/// Run one operation with panic isolation. The platform stores are third-party
/// code and an unwind that crosses `extern "C"` / `extern "system"` aborts the
/// process; a caught panic becomes `BackendUnavailable` instead.
fn guarded<T>(
    name: &str,
    body: impl FnOnce() -> Result<T, crate::SecretError>,
) -> Result<T, crate::SecretError> {
    match catch_unwind(AssertUnwindSafe(body)) {
        Ok(result) => result,
        Err(_) => Err(crate::SecretError::BackendUnavailable {
            service: name.to_string(),
            detail: "mobile keystore panicked".to_string(),
        }),
    }
}

fn entry(name: &str) -> Result<keyring_core::Entry, crate::SecretError> {
    keyring_core::Entry::new(SERVICE, name).map_err(|e| map_keyring_err(name, e))
}

pub(crate) fn set(name: &str, value: &str) -> Result<(), crate::SecretError> {
    guarded(name, || {
        ready(name)?;
        entry(name)?
            .set_password(value)
            .map_err(|e| map_keyring_err(name, e))
    })
}

pub(crate) fn get(name: &str) -> Result<Option<RedactedSecret>, crate::SecretError> {
    guarded(name, || {
        ready(name)?;
        match entry(name)?.get_password() {
            Ok(value) => Ok(Some(RedactedSecret::new(value))),
            Err(keyring_core::Error::NoEntry) => Ok(None),
            Err(e) => Err(map_keyring_err(name, e)),
        }
    })
}

pub(crate) fn delete(name: &str) -> Result<(), crate::SecretError> {
    guarded(name, || {
        ready(name)?;
        match entry(name)?.delete_credential() {
            Ok(()) => Ok(()),
            Err(keyring_core::Error::NoEntry) => Ok(()),
            Err(e) => Err(map_keyring_err(name, e)),
        }
    })
}

pub(crate) fn exists(name: &str) -> Result<bool, crate::SecretError> {
    guarded(name, || {
        ready(name)?;
        // Existence is checked on the raw bytes: a value that is not valid UTF-8
        // still exists even though `get_password` would reject it.
        match entry(name)?.get_secret() {
            Ok(_) => Ok(true),
            Err(keyring_core::Error::NoEntry) => Ok(false),
            Err(keyring_core::Error::BadEncoding(_)) => Ok(true),
            Err(e) => Err(map_keyring_err(name, e)),
        }
    })
}
