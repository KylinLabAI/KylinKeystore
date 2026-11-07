// KylinKeystore desktop sample — CLI + in-process self-test (Rust).
//
// `sampleMacRustTest` is the only Rust desktop sample; the CLI + self-test live
// here instead of a shared folder.
//
// CLI contract (plan §3.1/§3.2): `--self-test`, `--backend`, `--set <name>`
// (value on stdin), `--get <name>` (size + SHA-256 only), `--delete <name>`,
// `--exists <name>`. Exit codes: 0 pass, 1 assertion/operation failure,
// 3 backend unavailable. Exit 2 (core library not loadable) cannot occur here:
// the Rust wrapper links the core crate statically, so there is no dynamic
// library to load (recorded as `n/a` in the sample harness).
//
// Build input: `wrappers/rust` path dependency (plan §3.2). The wrapper itself
// depends on `../../core`, so this sample compiles the core library — the one
// documented exception to the "never core/src" rule, because the Rust wrapper
// is a crate facade rather than a C-ABI binding.
//
// `--get` prints only size + SHA-256; the value never reaches argv or stdout.

use std::io::{Read, Write};

use kylinkeystore_wrapper as kylin;

const MASK: &str = "****";
const SENTINEL: &str = "sentinel-do-not-print-7f3a";
const UNICODE_VALUE: &str = "密钥-🔑-café-ß-日本語";
const USAGE: &str = "usage: sample --self-test | --backend | --set <name> (value on stdin) | \
     --get <name> | --delete <name> | --exists <name>";

/// A case this single-process CLI cannot run; `reason` names its owner.
struct Skip(String);

/// A failed sample assertion.
struct Assertion(String);

enum CaseError {
    Skip(String),
    Assert(String),
    Wrapper(String),
}

impl From<Skip> for CaseError {
    fn from(skip: Skip) -> Self {
        CaseError::Skip(skip.0)
    }
}

impl From<Assertion> for CaseError {
    fn from(failure: Assertion) -> Self {
        CaseError::Assert(failure.0)
    }
}

impl From<kylin::Error> for CaseError {
    fn from(error: kylin::Error) -> Self {
        CaseError::Wrapper(error.code().to_string())
    }
}

type CaseResult = Result<(), CaseError>;

fn check(condition: bool, reason: &str) -> CaseResult {
    if condition {
        Ok(())
    } else {
        Err(CaseError::Assert(reason.to_string()))
    }
}

fn emit(case_id: &str, result: &str, reason: &str) {
    println!("case={case_id} result={result} reason={reason}");
}

fn run_case<F: FnOnce() -> CaseResult>(case_id: &str, body: F) -> bool {
    match body() {
        Ok(()) => {
            emit(case_id, "pass", "ok");
            true
        }
        Err(CaseError::Skip(reason)) => {
            emit(case_id, "skip", &reason);
            true
        }
        Err(CaseError::Assert(reason)) => {
            emit(case_id, "fail", &reason);
            false
        }
        Err(CaseError::Wrapper(code)) => {
            emit(case_id, "fail", &code);
            false
        }
    }
}

fn read_stdin_value() -> String {
    let mut buffer = Vec::new();
    let _ = std::io::stdin().read_to_end(&mut buffer);
    let mut text = String::from_utf8_lossy(&buffer).into_owned();
    if text.ends_with("\r\n") {
        text.truncate(text.len() - 2);
    } else if text.ends_with('\n') {
        text.truncate(text.len() - 1);
    }
    text
}

fn self_test() -> i32 {
    let namespace = format!(
        "kylinkeystore-sample-rust-{}-{}",
        std::process::id(),
        std::time::SystemTime::now()
            .duration_since(std::time::UNIX_EPOCH)
            .map(|value| value.as_nanos())
            .unwrap_or(0)
    );
    let mut created: Vec<String> = Vec::new();

    let mut name = |suffix: &str| {
        let full = format!("{namespace}.{suffix}");
        created.push(full.clone());
        full
    };

    let mut outcomes: Vec<bool> = Vec::new();

    outcomes.push(run_case("E2E-01", || {
        check(!kylin::backend_name().is_empty(), "backend name is empty")
    }));
    outcomes.push(run_case("E2E-02", || {
        check(
            kylin::backend_name() == "os-keystore",
            "unexpected backend",
        )
    }));
    outcomes.push(run_case("E2E-03", || {
        let entry = name("round-trip");
        kylin::delete(&entry)?;
        check(!kylin::exists(&entry)?, "entry must not exist before set")?;
        kylin::set(&entry, "correct horse battery staple")?;
        check(kylin::exists(&entry)?, "entry must exist after set")?;
        let secret = kylin::get(&entry)?
            .ok_or_else(|| CaseError::Assert("round trip read returned None".to_string()))?;
        check(
            secret.expose() == "correct horse battery staple",
            "round trip value mismatch",
        )?;
        kylin::delete(&entry)?;
        check(!kylin::exists(&entry)?, "entry must be gone after delete")
    }));
    outcomes.push(run_case("E2E-04", || {
        let entry = name("overwrite");
        kylin::set(&entry, "first")?;
        kylin::set(&entry, "second")?;
        let secret = kylin::get(&entry)?
            .ok_or_else(|| CaseError::Assert("overwrite read returned None".to_string()))?;
        check(secret.expose() == "second", "overwrite did not take effect")
    }));
    outcomes.push(run_case("E2E-05", || {
        let entry = name("missing");
        kylin::delete(&entry)?;
        check(
            kylin::get(&entry)?.is_none(),
            "get of a missing entry must return None",
        )?;
        kylin::set(&entry, "usable")?;
        let secret = kylin::get(&entry)?
            .ok_or_else(|| CaseError::Assert("entry unusable after None".to_string()))?;
        check(secret.expose() == "usable", "entry unusable after not_found")
    }));
    outcomes.push(run_case("E2E-06", || {
        let entry = name("delete-idempotent");
        kylin::delete(&entry)?;
        kylin::delete(&entry)?;
        check(!kylin::exists(&entry)?, "entry must not exist")
    }));
    outcomes.push(run_case("E2E-07", || {
        let present = name("exists-present");
        let absent = name("exists-absent");
        kylin::set(&present, "v")?;
        kylin::delete(&absent)?;
        check(kylin::exists(&present)?, "present entry reports exists=false")?;
        check(!kylin::exists(&absent)?, "absent entry reports exists=true")
    }));
    outcomes.push(run_case("E2E-08", || {
        let entry = name("empty");
        kylin::set(&entry, "")?;
        let secret = kylin::get(&entry)?
            .ok_or_else(|| CaseError::Assert("empty read returned None".to_string()))?;
        check(secret.expose() == "", "empty value mismatch")?;
        check(secret.is_empty(), "is_empty must be true")?;
        check(kylin::exists(&entry)?, "empty value must still exist")
    }));
    outcomes.push(run_case("E2E-09", || {
        let entry = name("unicode");
        kylin::set(&entry, UNICODE_VALUE)?;
        let secret = kylin::get(&entry)?
            .ok_or_else(|| CaseError::Assert("unicode read returned None".to_string()))?;
        check(secret.expose() == UNICODE_VALUE, "unicode round trip mismatch")
    }));
    outcomes.push(run_case("E2E-10", || {
        let entry = name("long");
        let long = "k".repeat(1200);
        kylin::set(&entry, &long)?;
        let secret = kylin::get(&entry)?
            .ok_or_else(|| CaseError::Assert("long read returned None".to_string()))?;
        check(secret.expose() == long, "long value mismatch")
    }));
    outcomes.push(run_case("E2E-11", || {
        let entry = name("embedded-nul");
        match kylin::set(&entry, "a\0b") {
            Err(error) => check(error.code() == "invalid_arg", "expected invalid_arg"),
            Ok(()) => Err(CaseError::Assert(
                "an embedded NUL must be rejected".to_string(),
            )),
        }?;
        check(!kylin::exists(&entry)?, "rejected value must not be stored")
    }));
    outcomes.push(run_case("E2E-12", || {
        Err(CaseError::Skip(
            "invalid_utf8_unrepresentable".to_string(),
        ))
    }));
    outcomes.push(run_case("E2E-13", || {
        Err(CaseError::Skip("cross_language_harness".to_string()))
    }));
    outcomes.push(run_case("E2E-14", || {
        let entry = name("masking");
        kylin::set(&entry, SENTINEL)?;
        let secret = kylin::get(&entry)?
            .ok_or_else(|| CaseError::Assert("masking read returned None".to_string()))?;
        check(secret.expose() == SENTINEL, "expose must return the value")?;
        check(format!("{secret}") == MASK, "Display must be masked")?;
        check(
            !format!("{secret}").contains(SENTINEL)
                && !format!("{secret:?}").contains(SENTINEL),
            "rendering leaked the value",
        )
    }));
    outcomes.push(run_case("E2E-15", || {
        let entry = name("error-text");
        kylin::set(&entry, SENTINEL)?;
        let missing = name("error-text-missing");
        kylin::delete(&missing)?;
        // The Rust facade reports a missing entry as `Ok(None)`; there is no
        // error text that could carry the value.
        match kylin::get(&missing) {
            Ok(None) => {}
            Ok(Some(_)) => {
                return Err(CaseError::Assert(
                    "a missing entry must not return a value".to_string(),
                ))
            }
            Err(error) => check(
                !format!("{error}").contains(SENTINEL),
                "error text leaked the value",
            )?,
        }
        let error = kylin::set(&missing, &format!("{SENTINEL}\0"))
            .expect_err("an embedded NUL must report an error");
        check(error.code() == "invalid_arg", "expected invalid_arg")?;
        check(
            !format!("{error}").contains(SENTINEL),
            "error text leaked the value",
        )
    }));

    emit("E2E-16", "skip", "thread_harness");
    emit("E2E-17", "skip", "requires_no_dbus_session");
    emit("E2E-18", "skip", "multi_process_harness");

    for entry in &created {
        let _ = kylin::delete(entry);
    }

    if outcomes.iter().all(|outcome| *outcome) {
        0
    } else {
        1
    }
}

fn main() {
    let args: Vec<String> = std::env::args().skip(1).collect();
    if args.is_empty() || args[0] == "-h" || args[0] == "--help" {
        println!("{USAGE}");
        return;
    }
    let op = args[0].as_str();
    let code = match op {
        "--self-test" => self_test(),
        "--backend" => {
            println!("{}", kylin::backend_name());
            0
        }
        "--set" => {
            if args.len() != 2 {
                eprintln!("{USAGE}");
                1
            } else {
                match kylin::set(&args[1], &read_stdin_value()) {
                    Ok(()) => {
                        println!("ok");
                        0
                    }
                    Err(error) => {
                        eprintln!("kylinkeystore --set: {error}");
                        1
                    }
                }
            }
        }
        "--get" => {
            if args.len() != 2 {
                eprintln!("{USAGE}");
                1
            } else {
                match kylin::get(&args[1]) {
                    Ok(Some(secret)) => {
                        let value = secret.expose();
                        println!(
                            "size={} sha256={}",
                            value.len(),
                            sha256_hex(value.as_bytes())[..16].to_string()
                        );
                        0
                    }
                    Ok(None) => {
                        eprintln!("kylinkeystore --get: not_found");
                        1
                    }
                    Err(error) => {
                        eprintln!("kylinkeystore --get: {error}");
                        1
                    }
                }
            }
        }
        "--delete" => {
            if args.len() != 2 {
                eprintln!("{USAGE}");
                1
            } else {
                match kylin::delete(&args[1]) {
                    Ok(()) => {
                        println!("ok");
                        0
                    }
                    Err(error) => {
                        eprintln!("kylinkeystore --delete: {error}");
                        1
                    }
                }
            }
        }
        "--exists" => {
            if args.len() != 2 {
                eprintln!("{USAGE}");
                1
            } else {
                match kylin::exists(&args[1]) {
                    Ok(present) => {
                        println!("exists={present}");
                        0
                    }
                    Err(error) => {
                        eprintln!("kylinkeystore --exists: {error}");
                        1
                    }
                }
            }
        }
        _ => {
            eprintln!("{USAGE}");
            1
        }
    };
    let _ = std::io::stdout().flush();
    std::process::exit(code);
}

// ---------------------------------------------------------------------------
// SHA-256 (the `--get` contract prints size + digest, never the value).
// ---------------------------------------------------------------------------

fn sha256_hex(data: &[u8]) -> String {
    const K: [u32; 64] = [
        0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1,
        0x923f82a4, 0xab1c5ed5, 0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3,
        0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174, 0xe49b69c1, 0xefbe4786,
        0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da,
        0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147,
        0x06ca6351, 0x14292967, 0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13,
        0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85, 0xa2bfe8a1, 0xa81a664b,
        0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
        0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a,
        0x5b9cca4f, 0x682e6ff3, 0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208,
        0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2,
    ];

    let mut state: [u32; 8] = [
        0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a, 0x510e527f, 0x9b05688c,
        0x1f83d9ab, 0x5be0cd19,
    ];

    let mut message = data.to_vec();
    message.push(0x80);
    while message.len() % 64 != 56 {
        message.push(0);
    }
    message.extend_from_slice(&((data.len() as u64) * 8).to_be_bytes());

    for chunk in message.chunks_exact(64) {
        let mut w = [0u32; 64];
        for i in 0..16 {
            w[i] = u32::from_be_bytes([
                chunk[i * 4],
                chunk[i * 4 + 1],
                chunk[i * 4 + 2],
                chunk[i * 4 + 3],
            ]);
        }
        for i in 16..64 {
            let s0 = w[i - 15].rotate_right(7) ^ w[i - 15].rotate_right(18) ^ (w[i - 15] >> 3);
            let s1 = w[i - 2].rotate_right(17) ^ w[i - 2].rotate_right(19) ^ (w[i - 2] >> 10);
            w[i] = w[i - 16]
                .wrapping_add(s0)
                .wrapping_add(w[i - 7])
                .wrapping_add(s1);
        }
        let (mut a, mut b, mut c, mut d) = (state[0], state[1], state[2], state[3]);
        let (mut e, mut f, mut g, mut h) = (state[4], state[5], state[6], state[7]);
        for i in 0..64 {
            let s1 = e.rotate_right(6) ^ e.rotate_right(11) ^ e.rotate_right(25);
            let ch = (e & f) ^ (!e & g);
            let t1 = h
                .wrapping_add(s1)
                .wrapping_add(ch)
                .wrapping_add(K[i])
                .wrapping_add(w[i]);
            let s0 = a.rotate_right(2) ^ a.rotate_right(13) ^ a.rotate_right(22);
            let maj = (a & b) ^ (a & c) ^ (b & c);
            let t2 = s0.wrapping_add(maj);
            h = g;
            g = f;
            f = e;
            e = d.wrapping_add(t1);
            d = c;
            c = b;
            b = a;
            a = t1.wrapping_add(t2);
        }
        state[0] = state[0].wrapping_add(a);
        state[1] = state[1].wrapping_add(b);
        state[2] = state[2].wrapping_add(c);
        state[3] = state[3].wrapping_add(d);
        state[4] = state[4].wrapping_add(e);
        state[5] = state[5].wrapping_add(f);
        state[6] = state[6].wrapping_add(g);
        state[7] = state[7].wrapping_add(h);
    }

    state
        .iter()
        .map(|value| format!("{value:08x}"))
        .collect::<String>()
}
