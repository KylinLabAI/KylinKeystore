//! JSON-lines conformance runner for the Rust wrapper.
//!
//! `test/runners/conformance.py` starts this process once and sends one JSON
//! request per line:
//!
//! ```text
//! {"op":"set","name":"...","value":"..."}
//! {"op":"get","name":"..."}
//! {"op":"delete","name":"..."}
//! {"op":"exists","name":"..."}
//! {"op":"backend"}
//! ```
//!
//! Each request gets exactly one JSON response line:
//! `{"ok":true,...}` or `{"ok":false,"error":"<stable-code>","message":"..."}`.
//!
//! Values travel only over this pipe. The orchestrator compares them by bytes
//! and never prints them.

use std::io::{self, BufRead, Write};

use kylinkeystore_wrapper as ks;
use serde_json::{json, Value};

fn error_response(e: ks::Error) -> Value {
    json!({ "ok": false, "error": e.code(), "message": e.to_string() })
}

fn handle(req: &Value) -> Value {
    let op = req.get("op").and_then(Value::as_str).unwrap_or("");
    let name = req.get("name").and_then(Value::as_str).unwrap_or("");
    match op {
        "set" => {
            let value = req.get("value").and_then(Value::as_str).unwrap_or("");
            match ks::set(name, value) {
                Ok(()) => json!({ "ok": true }),
                Err(e) => error_response(e),
            }
        }
        "get" => match ks::get(name) {
            Ok(Some(secret)) => json!({ "ok": true, "value": secret.expose() }),
            Ok(None) => json!({ "ok": false, "error": "not_found" }),
            Err(e) => error_response(e),
        },
        "delete" => match ks::delete(name) {
            Ok(()) => json!({ "ok": true }),
            Err(e) => error_response(e),
        },
        "exists" => match ks::exists(name) {
            Ok(exists) => json!({ "ok": true, "exists": exists }),
            Err(e) => error_response(e),
        },
        "backend" => json!({ "ok": true, "backend": ks::backend_name() }),
        other => json!({
            "ok": false,
            "error": "invalid_arg",
            "message": format!("unknown op: {other}"),
        }),
    }
}

fn main() {
    let stdin = io::stdin();
    let stdout = io::stdout();
    let mut out = stdout.lock();

    for line in stdin.lock().lines() {
        let line = match line {
            Ok(line) => line,
            Err(e) => {
                eprintln!("rust_runner: stdin error: {e}");
                std::process::exit(1);
            }
        };
        if line.trim().is_empty() {
            continue;
        }
        let response = match serde_json::from_str::<Value>(&line) {
            Ok(req) => handle(&req),
            Err(e) => json!({
                "ok": false,
                "error": "invalid_arg",
                "message": format!("invalid request: {e}"),
            }),
        };
        if writeln!(out, "{response}").is_err() || out.flush().is_err() {
            std::process::exit(1);
        }
    }
}
