//! `pass` (the standard Unix password-store) backend.
//!
//! This is the Linux fallback used when the Secret Service is unreachable.
//! The value never appears in argv or the environment: `insert` reads it from
//! stdin and `show` returns it on stdout. The CLI is the storage engine, so a
//! host needs a working GPG key and non-interactive decryption.

use crate::error::SecretError;
use std::io::Write;
use std::path::{Component, Path, PathBuf};
use std::process::{Command, ExitStatus, Stdio};

/// Whether `pass` runs and its store is initialised.
#[cfg(target_os = "linux")]
pub(crate) fn available() -> bool {
    available_with("pass", store_dir().as_deref())
}

/// The store `pass` would use: `PASSWORD_STORE_DIR`, else `$HOME/.password-store`.
/// These are paths, never secret values.
fn store_dir() -> Option<PathBuf> {
    std::env::var_os("PASSWORD_STORE_DIR")
        .filter(|value| !value.is_empty())
        .map(PathBuf::from)
        .or_else(|| {
            std::env::var_os("HOME")
                .filter(|value| !value.is_empty())
                .map(|home| PathBuf::from(home).join(".password-store"))
        })
}

pub(crate) fn set(name: &str, value: &str) -> Result<(), SecretError> {
    set_with("pass", name, value)
}

pub(crate) fn get(name: &str) -> Result<Option<String>, SecretError> {
    get_with("pass", name)
}

pub(crate) fn delete(name: &str) -> Result<(), SecretError> {
    delete_with("pass", name)
}

pub(crate) fn exists(name: &str) -> Result<bool, SecretError> {
    match store_dir() {
        Some(store) => exists_with(&store, name),
        None => Err(SecretError::BackendUnavailable {
            service: name.to_string(),
            detail: "pass store not found".to_string(),
        }),
    }
}

/// Availability probe, with an injectable binary and store for tests.
///
/// `pass --help` proves the CLI runs; `pass ls` is deliberately not used
/// because it shells out to `tree`, which minimal servers often lack. The
/// `.gpg-id` marker proves the store is initialised. Limitation: a store
/// initialised only in a subfolder (`pass init -p sub`) has no root marker and
/// is treated as unavailable.
pub(crate) fn available_with(bin: &str, store: Option<&Path>) -> bool {
    let binary_ok = Command::new(bin)
        .arg("--help")
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::null())
        .status()
        .map(|status| status.success())
        .unwrap_or(false);
    let store_ok = store
        .map(|dir| dir.join(".gpg-id").is_file())
        .unwrap_or(false);
    binary_ok && store_ok
}

/// Store (or overwrite) `value` under `name`. `pass insert -m` reads the value
/// from stdin; `-f` overwrites an existing entry without prompting.
pub(crate) fn set_with(bin: &str, name: &str, value: &str) -> Result<(), SecretError> {
    let mut child = Command::new(bin)
        .args(["insert", "-m", "-f", name])
        .stdin(Stdio::piped())
        .stdout(Stdio::null())
        .stderr(Stdio::piped())
        .spawn()
        .map_err(|e| backend_err(name, e))?;

    let mut write_error = None;
    if let Some(stdin) = child.stdin.as_mut() {
        if let Err(e) = stdin.write_all(value.as_bytes()) {
            write_error = Some(e);
        }
    }
    if let Some(e) = write_error {
        let _ = child.kill();
        let _ = child.wait();
        return Err(backend_err(name, e));
    }

    let output = child.wait_with_output().map_err(|e| backend_err(name, e))?;
    if output.status.success() {
        return Ok(());
    }
    Err(status_err(name, output.status, &output.stderr))
}

/// Read `name`. `Ok(None)` means the entry does not exist.
pub(crate) fn get_with(bin: &str, name: &str) -> Result<Option<String>, SecretError> {
    let output = Command::new(bin)
        .args(["show", name])
        .stdin(Stdio::null())
        .output()
        .map_err(|e| backend_err(name, e))?;

    if output.status.success() {
        let value = String::from_utf8(output.stdout).map_err(|_| SecretError::NotUtf8 {
            service: name.to_string(),
        })?;
        return Ok(Some(value));
    }
    if is_missing(output.status) {
        return Ok(None);
    }
    Err(status_err(name, output.status, &output.stderr))
}

/// Delete `name`; a missing entry is not an error.
pub(crate) fn delete_with(bin: &str, name: &str) -> Result<(), SecretError> {
    let output = Command::new(bin)
        .args(["rm", "-f", name])
        .stdin(Stdio::null())
        .output()
        .map_err(|e| backend_err(name, e))?;

    if output.status.success() || is_missing(output.status) {
        return Ok(());
    }
    Err(status_err(name, output.status, &output.stderr))
}

/// Whether `name` exists. This checks the entry file directly instead of
/// decrypting it, so it never triggers a GPG prompt. `pass` stores every
/// non-directory entry as `<store>/<name>.gpg`.
pub(crate) fn exists_with(store: &Path, name: &str) -> Result<bool, SecretError> {
    match entry_path(name) {
        Some(relative) => Ok(store.join(relative).is_file()),
        // `pass` itself rejects absolute and parent traversals; report them as
        // absent rather than probing outside the store.
        None => Ok(false),
    }
}

/// Resolve `name` to its store-relative entry file, rejecting `..` and absolute
/// paths the same way `pass`'s `check_sneaky_paths` does.
fn entry_path(name: &str) -> Option<PathBuf> {
    let path = Path::new(name);
    if path.is_absolute() || path.components().any(|c| matches!(c, Component::ParentDir)) {
        return None;
    }
    Some(PathBuf::from(format!("{name}.gpg")))
}

/// `pass` uses exit code 1 for "not in the password store".
fn is_missing(status: ExitStatus) -> bool {
    status.code() == Some(1)
}

fn backend_err(name: &str, e: std::io::Error) -> SecretError {
    SecretError::BackendUnavailable {
        service: name.to_string(),
        detail: format!("pass: {e}"),
    }
}

/// Exit code 2 is a GPG/decryption failure, which is an access problem rather
/// than a missing backend. stderr is included as detail; stdout (which may hold
/// a decrypted secret) never is.
fn status_err(name: &str, status: ExitStatus, stderr: &[u8]) -> SecretError {
    let detail = truncate(stderr);
    let detail = if detail.is_empty() {
        format!("pass exited with {:?}", status.code())
    } else {
        detail
    };
    if status.code() == Some(2) {
        SecretError::AccessDenied {
            service: name.to_string(),
            detail,
        }
    } else {
        SecretError::BackendUnavailable {
            service: name.to_string(),
            detail,
        }
    }
}

fn truncate(stderr: &[u8]) -> String {
    let text = String::from_utf8_lossy(stderr).trim().to_string();
    // `String::truncate` panics on a non-char boundary; take chars instead.
    text.chars().take(200).collect()
}

#[cfg(all(test, unix))]
mod tests {
    use super::*;

    /// A fake `pass` script backed by a temporary directory. Every invocation
    /// appends its argv to `argv.log` so tests can prove the secret never
    /// reaches a command-line argument.
    struct FakePass {
        dir: PathBuf,
    }

    impl FakePass {
        fn new(label: &str) -> Self {
            let dir = std::env::temp_dir()
                .join(format!("kylinkeystore-pass-{}-{label}", std::process::id()));
            let _ = std::fs::remove_dir_all(&dir);
            std::fs::create_dir_all(dir.join("store")).expect("create store dir");
            std::fs::write(dir.join("store/.gpg-id"), "test@example.com").expect("write .gpg-id");
            let script = dir.join("pass");
            std::fs::write(
                &script,
                SCRIPT.replace("@STORE@", dir.join("store").to_str().expect("utf8 path")),
            )
            .expect("write fake pass");
            #[cfg(unix)]
            {
                use std::os::unix::fs::PermissionsExt;
                let mut perms = std::fs::metadata(&script).expect("stat").permissions();
                perms.set_mode(0o755);
                std::fs::set_permissions(&script, perms).expect("chmod");
            }
            Self { dir }
        }

        fn bin(&self) -> String {
            self.dir
                .join("pass")
                .to_str()
                .expect("utf8 path")
                .to_string()
        }

        fn store(&self) -> PathBuf {
            self.dir.join("store")
        }

        fn argv_log(&self) -> String {
            std::fs::read_to_string(self.dir.join("argv.log")).unwrap_or_default()
        }
    }

    impl Drop for FakePass {
        fn drop(&mut self) {
            let _ = std::fs::remove_dir_all(&self.dir);
        }
    }

    const SCRIPT: &str = r#"#!/bin/sh
store="@STORE@"
printf '%s\n' "$@" >> "@STORE@/../argv.log"
cmd="$1"
shift
case "$cmd" in
  help|--help|-h)
    exit 0
    ;;
  ls)
    [ -d "$store" ] && exit 0 || exit 1
    ;;
  insert)
    name="$3"
    mkdir -p "$(dirname "$store/$name.gpg")"
    cat > "$store/$name.gpg"
    ;;
  show)
    name="$1"
    case "$name" in locked*) echo "gpg: 解密失败" >&2; exit 2;; esac
    [ -f "$store/$name.gpg" ] || { echo "Error: $name is not in the password store." >&2; exit 1; }
    cat "$store/$name.gpg"
    ;;
  rm)
    name="$2"
    [ -f "$store/$name.gpg" ] || { echo "Error: $name is not in the password store." >&2; exit 1; }
    rm -f "$store/$name.gpg"
    ;;
  *)
    exit 2
    ;;
esac
"#;

    #[test]
    fn availability_requires_a_working_store() {
        let fake = FakePass::new("available");
        assert!(available_with(&fake.bin(), Some(&fake.store())));
        assert!(!available_with(&fake.bin(), None));
        assert!(!available_with("/nonexistent/pass", Some(&fake.store())));
    }

    #[test]
    fn round_trips_ascii_utf8_multiline_and_empty_values() {
        let fake = FakePass::new("roundtrip");
        let cases = [
            ("app.token", "sk-1234567890"),
            ("app.unicode", "密钥-ñ-💡"),
            ("app.private_key", "line-1\nline-2\nline-3"),
            ("app.empty", ""),
        ];
        for (name, value) in cases {
            set_with(&fake.bin(), name, value).expect("set");
            let got = get_with(&fake.bin(), name).expect("get").expect("present");
            assert_eq!(got, value, "round-trip for {name}");
        }
    }

    #[test]
    fn overwrites_an_existing_entry() {
        let fake = FakePass::new("overwrite");
        set_with(&fake.bin(), "app.token", "old").expect("first set");
        set_with(&fake.bin(), "app.token", "new").expect("second set");
        assert_eq!(
            get_with(&fake.bin(), "app.token").expect("get").as_deref(),
            Some("new")
        );
    }

    #[test]
    fn missing_entry_has_the_expected_semantics() {
        let fake = FakePass::new("missing");
        assert!(get_with(&fake.bin(), "app.missing").expect("get").is_none());
        assert!(!exists_with(&fake.store(), "app.missing").expect("exists"));
        delete_with(&fake.bin(), "app.missing").expect("delete of a missing entry");
    }

    #[test]
    fn exists_and_delete_after_set() {
        let fake = FakePass::new("exists");
        set_with(&fake.bin(), "app.token", "value").expect("set");
        assert!(exists_with(&fake.store(), "app.token").expect("exists"));
        delete_with(&fake.bin(), "app.token").expect("delete");
        assert!(!exists_with(&fake.store(), "app.token").expect("exists after delete"));
    }

    #[test]
    fn the_secret_never_reaches_argv() {
        let fake = FakePass::new("argv");
        let value = "sk-super-secret-value";
        set_with(&fake.bin(), "app.token", value).expect("set");
        let log = fake.argv_log();
        assert!(
            !log.contains(value),
            "argv log must not contain the secret: {log}"
        );
    }

    #[test]
    fn binary_output_maps_to_not_utf8() {
        let fake = FakePass::new("binary");
        // A value written outside the SDK may not be UTF-8.
        let store = fake.store();
        std::fs::write(store.join("app.binary.gpg"), [0xff, 0xfe]).expect("write raw");
        let err = get_with(&fake.bin(), "app.binary").expect_err("non-utf8");
        assert!(matches!(err, SecretError::NotUtf8 { .. }));
    }

    #[test]
    fn sneaky_names_are_never_probed_outside_the_store() {
        let fake = FakePass::new("sneaky");
        for name in ["../escape", "/etc/passwd", "a/../../b", "a/../b"] {
            assert!(!exists_with(&fake.store(), name).expect("exists"));
        }
    }

    #[test]
    fn decryption_failure_maps_to_access_denied() {
        let fake = FakePass::new("locked");
        let err = get_with(&fake.bin(), "locked.token").expect_err("gpg failure");
        match err {
            SecretError::AccessDenied { detail, .. } => {
                // Non-ASCII stderr must not panic while being truncated.
                assert!(detail.contains("解密失败"), "detail: {detail}");
            }
            other => panic!("expected AccessDenied, got {other:?}"),
        }
    }
}
