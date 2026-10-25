//! The secret value type — the single place a secret's bytes live.

use std::fmt;

/// A secret value whose bytes can never be printed, serialized, or dereferenced.
///
/// `RedactedSecret` deliberately implements **no** `Serialize`, `Deserialize`,
/// or `Deref`, and its `Debug` / `Display` output is a fixed mask. The only way
/// to read the value is [`RedactedSecret::expose`].
#[derive(Clone, PartialEq, Eq)]
pub struct RedactedSecret(String);

impl fmt::Debug for RedactedSecret {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str("RedactedSecret(****)")
    }
}

impl fmt::Display for RedactedSecret {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str("****")
    }
}

impl RedactedSecret {
    /// Wrap a value read from the OS keystore.
    ///
    /// Public so wrappers and tests can build the type the public API returns;
    /// it is a *constructor*, never a read entry point — [`Self::expose`] stays
    /// the only way to get the bytes out.
    pub fn new(value: String) -> Self {
        RedactedSecret(value)
    }

    /// The *only* way to read the secret.
    pub fn expose(&self) -> &str {
        &self.0
    }

    pub fn is_empty(&self) -> bool {
        self.0.is_empty()
    }
}

#[cfg(test)]
#[allow(clippy::unwrap_used, clippy::expect_used)]
mod tests {
    use super::*;

    const VALUE: &str = "hunter2";

    #[test]
    fn debug_and_display_never_leak_the_value() {
        let s = RedactedSecret::new(VALUE.to_string());
        let dbg = format!("{s:?}");
        assert_eq!(dbg, "RedactedSecret(****)");
        assert!(!dbg.contains(VALUE));
        assert_eq!(s.to_string(), "****");
        assert!(!s.to_string().contains(VALUE));
    }

    #[test]
    fn expose_is_the_only_reader() {
        let s = RedactedSecret::new(VALUE.to_string());
        assert_eq!(s.expose(), VALUE);
        assert!(!s.is_empty());
        assert!(RedactedSecret::new(String::new()).is_empty());
    }

    #[test]
    fn redacted_never_leaks_value() {
        let s = RedactedSecret::new(VALUE.to_string());
        // Every rendered form is a mask; only `expose()` returns the bytes.
        assert_eq!(format!("{s:?}"), "RedactedSecret(****)");
        assert_eq!(format!("{s}"), "****");
        assert_eq!(s.expose(), VALUE);
    }

    #[test]
    fn empty_secret_is_reported_as_empty() {
        let s = RedactedSecret::new(String::new());
        assert!(s.is_empty());
        assert_eq!(s.expose(), "");
        assert_eq!(format!("{s:?}"), "RedactedSecret(****)");
    }
}
