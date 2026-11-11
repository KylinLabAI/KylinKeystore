//! End-to-end round-trip tests for the Rust wrapper against the real OS
//! keystore. Every test uses a unique name and deletes it on drop.
//!
//! These tests drive the REAL store (macOS Keychain, Windows Credential
//! Manager, Linux Secret Service), so they are **opt-in**: a plain
//! `cargo test` must stay hermetic and must never pop a system authorization
//! dialog. Set `KYLINKEYSTORE_RUN_REAL_OS=1` to exercise them; CI sets the
//! same variable (see `test/README.md`).

use kylinkeystore_wrapper as ks;

/// Opt-in switch for the real-OS round trip.
const REAL_OS_ENV: &str = "KYLINKEYSTORE_RUN_REAL_OS";

/// Whether this run may touch the real OS keystore.
///
/// The test binaries are ad-hoc signed, so a rebuild produces a new signature
/// and the Keychain's "Always Allow" ACL never binds — without this gate every
/// `cargo test` would prompt. Absent means off.
fn real_os_enabled() -> bool {
    std::env::var(REAL_OS_ENV).as_deref() == Ok("1")
}

/// Skip the current test unless the real-OS opt-in is set.
fn require_real_os() -> bool {
    if real_os_enabled() {
        return true;
    }
    eprintln!("skip: real-OS keystore test; set {REAL_OS_ENV}=1 to run it");
    false
}

/// A uniquely named secret that is deleted when the test ends.
///
/// Residue note (observed 2026-10-28, Windows 11): under heavy parallel
/// credential churn, Windows Credential Manager itself re-applies roughly 5%
/// of deleted generic credentials seconds AFTER a successful `CredDeleteW`
/// (verified: delete returns Ok, `exists` is false immediately after, the
/// entry reappears later; the store layer does one write and one delete per
/// operation, so the write-back is OS-side). A stray
/// `kylinkeystore.wrapper-rust.test.*` entry in `cmdkey /list` after a run is
/// that quirk — benign, no real secret, and safely removed with
/// `cmdkey /delete:LegacyGeneric:target=<name>.kylinkeystore`. Retrying the
/// delete does not help (it already succeeded).
struct TestSecret {
    name: String,
}

impl TestSecret {
    fn new(label: &str) -> Self {
        let nanos = std::time::SystemTime::now()
            .duration_since(std::time::UNIX_EPOCH)
            .map(|d| d.as_nanos())
            .unwrap_or(0);
        let name = format!(
            "kylinkeystore.wrapper-rust.test.{label}.{}.{nanos}",
            std::process::id()
        );
        let _ = ks::delete(&name);
        Self { name }
    }
}

impl Drop for TestSecret {
    fn drop(&mut self) {
        let _ = ks::delete(&self.name);
    }
}

#[test]
fn round_trip_set_get_exists_delete() {
    if !require_real_os() {
        return;
    }
    let secret = TestSecret::new("round-trip");
    let value = "correct horse battery staple";

    assert!(!ks::exists(&secret.name).expect("exists before set"));
    ks::set(&secret.name, value).expect("set");
    assert!(ks::exists(&secret.name).expect("exists after set"));

    let stored = ks::get(&secret.name).expect("get").expect("value present");
    assert_eq!(stored.expose(), value);

    ks::delete(&secret.name).expect("delete");
    assert!(!ks::exists(&secret.name).expect("exists after delete"));
    assert!(ks::get(&secret.name).expect("get after delete").is_none());
}

#[test]
fn overwrite_replaces_the_previous_value() {
    if !require_real_os() {
        return;
    }
    let secret = TestSecret::new("overwrite");

    ks::set(&secret.name, "first").expect("set first");
    ks::set(&secret.name, "second").expect("set second");

    let stored = ks::get(&secret.name).expect("get").expect("value present");
    assert_eq!(stored.expose(), "second");
}

#[test]
fn missing_secret_is_none_not_an_error() {
    if !require_real_os() {
        return;
    }
    let secret = TestSecret::new("missing");

    assert!(ks::get(&secret.name).expect("get missing").is_none());
    assert!(!ks::exists(&secret.name).expect("exists missing"));
}

#[test]
fn deleting_a_missing_secret_is_not_an_error() {
    if !require_real_os() {
        return;
    }
    let secret = TestSecret::new("delete-missing");

    ks::delete(&secret.name).expect("first delete");
    ks::delete(&secret.name).expect("second delete");
}

#[test]
fn empty_value_round_trips() {
    if !require_real_os() {
        return;
    }
    let secret = TestSecret::new("empty");

    ks::set(&secret.name, "").expect("set empty");
    let stored = ks::get(&secret.name).expect("get").expect("value present");
    assert_eq!(stored.expose(), "");
    assert!(stored.is_empty());
}

#[test]
fn unicode_value_round_trips() {
    if !require_real_os() {
        return;
    }
    let secret = TestSecret::new("unicode");
    let value = "密钥-🔑-café-ß-日本語";

    ks::set(&secret.name, value).expect("set unicode");
    let stored = ks::get(&secret.name).expect("get").expect("value present");
    assert_eq!(stored.expose(), value);
}

#[test]
fn long_value_round_trips() {
    if !require_real_os() {
        return;
    }
    let secret = TestSecret::new("long");
    // Windows Credential Manager rejects secrets around 1400+ bytes, so the
    // cross-language fixture (and this test) stay at 1200.
    let value = "k".repeat(1200);

    ks::set(&secret.name, &value).expect("set long");
    let stored = ks::get(&secret.name).expect("get").expect("value present");
    assert_eq!(stored.expose(), value);
}

#[test]
fn redacted_secret_never_renders_the_value() {
    if !require_real_os() {
        return;
    }
    let secret = TestSecret::new("redaction");
    let value = "hunter2-do-not-print";

    ks::set(&secret.name, value).expect("set");
    let stored = ks::get(&secret.name).expect("get").expect("value present");

    assert_eq!(format!("{stored}"), "****");
    assert_eq!(format!("{stored:?}"), "RedactedSecret(****)");
    assert!(!format!("{stored:?}").contains(value));
}

#[test]
fn error_codes_are_stable() {
    let invalid = ks::set("kylinkeystore.test.nul", "a\0b").unwrap_err();
    assert_eq!(invalid.code(), "invalid_arg");

    let invalid = ks::get("a\0b").unwrap_err();
    assert_eq!(invalid.code(), "invalid_arg");

    assert!(!invalid.to_string().contains('\0'));
}
