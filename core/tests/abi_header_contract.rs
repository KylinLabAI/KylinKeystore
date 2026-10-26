//! The C-ABI header and its Rust implementation must never drift.
//!
//! `core/include/kylinkeystore.h` is the single cross-language contract: a code
//! or a signature that changes on one side only silently breaks every wrapper.
//! This test reads the header as text and re-asserts both sides agree.

use std::collections::HashMap;
use std::path::PathBuf;

use kylinkeystore::ffi;

fn header_text() -> String {
    let path = PathBuf::from(env!("CARGO_MANIFEST_DIR"))
        .join("include")
        .join("kylinkeystore.h");
    std::fs::read_to_string(&path).unwrap_or_else(|e| panic!("cannot read {path:?}: {e}"))
}

/// Every `#define KYLINKEYSTORE_* <int>` in the header.
fn defines(text: &str) -> HashMap<String, i32> {
    let mut out = HashMap::new();
    for line in text.lines() {
        let line = line.trim();
        let Some(rest) = line.strip_prefix("#define") else {
            continue;
        };
        let mut parts = rest.split_whitespace();
        match (parts.next(), parts.next(), parts.next()) {
            (Some(name), Some(value), None) => {
                if let Ok(parsed) = value.parse::<i32>() {
                    out.insert(name.to_string(), parsed);
                }
            }
            _ => continue,
        }
    }
    out
}

#[test]
fn return_codes_match_the_header() {
    let codes = defines(&header_text());
    let expected: [(&str, i32); 9] = [
        ("KYLINKEYSTORE_OK", ffi::KYLINKEYSTORE_OK),
        (
            "KYLINKEYSTORE_ERR_NULL_ARG",
            ffi::KYLINKEYSTORE_ERR_NULL_ARG,
        ),
        (
            "KYLINKEYSTORE_ERR_INVALID_UTF8",
            ffi::KYLINKEYSTORE_ERR_INVALID_UTF8,
        ),
        (
            "KYLINKEYSTORE_ERR_NOT_FOUND",
            ffi::KYLINKEYSTORE_ERR_NOT_FOUND,
        ),
        (
            "KYLINKEYSTORE_ERR_BUFFER_TOO_SMALL",
            ffi::KYLINKEYSTORE_ERR_BUFFER_TOO_SMALL,
        ),
        (
            "KYLINKEYSTORE_ERR_BACKEND_UNAVAILABLE",
            ffi::KYLINKEYSTORE_ERR_BACKEND_UNAVAILABLE,
        ),
        (
            "KYLINKEYSTORE_ERR_ACCESS_DENIED",
            ffi::KYLINKEYSTORE_ERR_ACCESS_DENIED,
        ),
        (
            "KYLINKEYSTORE_ERR_NOT_UTF8",
            ffi::KYLINKEYSTORE_ERR_NOT_UTF8,
        ),
        ("KYLINKEYSTORE_ERR_OTHER", ffi::KYLINKEYSTORE_ERR_OTHER),
    ];
    for (name, rust_value) in expected {
        match codes.get(name) {
            Some(header_value) => assert_eq!(
                *header_value, rust_value,
                "`{name}` differs between the header and ffi.rs"
            ),
            None => panic!("`{name}` is missing from the header"),
        }
    }
}

#[test]
fn every_abi_function_is_declared_in_the_header() {
    let text = header_text();
    for function in [
        "kylinkeystore_set",
        "kylinkeystore_get",
        "kylinkeystore_delete",
        "kylinkeystore_exists",
        "kylinkeystore_backend_name",
        "kylinkeystore_last_error",
    ] {
        assert!(
            text.contains(&format!("int {function}(")),
            "`{function}` is not declared as `int {function}(...)` in the header"
        );
    }
}
