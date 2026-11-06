//! Security invariants carried over from SenBox `senbox-core/src/secret.rs`,
//! asserted through the crate's public API.

use std::path::PathBuf;

use kylinkeystore::RedactedSecret;

/// Source files that make up the core. Anything that reads a secret from the
/// process environment would live here.
const SOURCE_FILES: [&str; 6] = [
    "lib.rs",
    "secret.rs",
    "error.rs",
    "ffi.rs",
    "backend.rs",
    "pass.rs",
];

fn src_dir() -> PathBuf {
    PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("src")
}

/// The SDK MUST NOT read secrets from an environment variable or from argv —
/// a secret's only source is the OS keystore. This scans the core's own source
/// so the invariant cannot regress silently.
#[test]
fn sdk_never_reads_env() {
    for file in SOURCE_FILES {
        let path = src_dir().join(file);
        let text = std::fs::read_to_string(&path)
            .unwrap_or_else(|e| panic!("cannot read {}: {e}", path.display()));
        for forbidden in ["env::var(", "env::args", "env::args_os"] {
            assert!(
                !text.contains(forbidden),
                "{} must not read from the process environment (found `{forbidden}`)",
                path.display()
            );
        }
        // `pass` needs to locate its store. Only *path* variables are allowed,
        // and only in pass.rs — a secret is still never read from the
        // environment.
        if file == "pass.rs" {
            for line in text.lines().filter(|line| line.contains("env::var_os")) {
                assert!(
                    line.contains("PASSWORD_STORE_DIR") || line.contains("HOME"),
                    "pass.rs may only read path variables: {line}"
                );
            }
        } else {
            assert!(
                !text.contains("env::var_os"),
                "{} must not read from the process environment",
                path.display()
            );
        }
    }
}

#[test]
fn backend_name_is_stable() {
    assert_eq!(kylinkeystore::backend_name(), "os-keystore");
    assert_eq!(kylinkeystore::BACKEND_NAME, "os-keystore");
}

/// The fixed keyring service; the caller's `name` is the account.
#[test]
fn service_is_a_fixed_constant() {
    assert_eq!(kylinkeystore::SERVICE, "kylinkeystore");
}

/// A secret's rendered forms never contain its value — checked on a value that
/// came back from the real OS keystore rather than a hand-built one.
#[test]
fn a_secret_from_the_keystore_never_renders_its_value() {
    let value = match round_trip() {
        Ok(Some(v)) => v,
        Ok(None) => panic!("round trip stored a value but read nothing back"),
        Err(e) => {
            eprintln!("skipping: OS keystore unavailable in this environment ({e})");
            return;
        }
    };
    assert!(!format!("{value:?}").contains(VALUE));
    assert!(!value.to_string().contains(VALUE));
    assert_eq!(value.expose(), VALUE);
    assert!(!value.is_empty());
}

const NAME: &str = "kylinkeystore.test.round-trip";
const VALUE: &str = "kylinkeystore-test-value";

/// Store -> read -> delete against the real OS keystore.
///
/// The entry is removed on every path: a test secret left behind in the user's
/// real keystore would outlive the run.
fn round_trip() -> Result<Option<RedactedSecret>, kylinkeystore::SecretError> {
    // Also removes the entry when an intermediate assertion panics.
    let _guard = EntryGuard;
    let read = store_and_read();
    kylinkeystore::delete(NAME)?;
    assert!(
        !kylinkeystore::exists(NAME)?,
        "`exists` must report a deleted secret as absent"
    );
    read
}

/// Removes the test entry on drop, so a failing assertion cannot leave a
/// secret behind in the user's real keystore.
struct EntryGuard;

impl Drop for EntryGuard {
    fn drop(&mut self) {
        let _ = kylinkeystore::delete(NAME);
    }
}

fn store_and_read() -> Result<Option<RedactedSecret>, kylinkeystore::SecretError> {
    kylinkeystore::set(NAME, VALUE)?;
    let read = kylinkeystore::get(NAME)?;
    assert!(
        kylinkeystore::exists(NAME)?,
        "`exists` must report a stored secret"
    );
    Ok(read)
}
