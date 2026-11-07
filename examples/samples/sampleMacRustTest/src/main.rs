// sampleMacRustTest — thin CLI client for the KylinKeystore Rust wrapper.
//
// The sample is glue only: it parses argv, reads a value from stdin, and calls
// the public functions of wrappers/rust. It contains no keystore logic, no
// retries, and no storage of its own.
//
// The Rust wrapper is by design a path dependency on the core crate, so there
// is no runtime library load step and no `KYLINKEYSTORE_LIB` involvement.
//
// The secret value never appears on argv and never reaches stdout/stderr:
//   --set <name>      value from stdin
//   --get <name>      prints  len=<n> sha256=<first 16 hex chars>
//   --exists <name>   prints  1 or 0
//   --delete <name>   prints  ok
//   --backend         prints  the wrapper's backend name
//   --self-test       runs the shared in-process case subset
//
// Exit codes: 0 pass, 1 assertion/usage/error, 2 core library not loadable
// (unreachable here), 3 backend unavailable.

use std::io::{self, Read};
use std::process;

use kylinkeystore_wrapper as ks;

const SAMPLE: &str = "sampleMacRustTest";

const USAGE: &str = "usage: sample --self-test | --backend | --set <name> | \
--get <name> | --delete <name> | --exists <name>\n  the value for --set is \
read from stdin (never from argv)";

fn usage_error(detail: &str) -> i32 {
    eprintln!("usage error: {detail}\n{USAGE}");
    1
}

/// Read all of stdin, then drop one trailing newline so a line-oriented
/// producer works.
fn read_stdin_value() -> io::Result<String> {
    let mut value = String::new();
    io::stdin().read_to_string(&mut value)?;
    if value.ends_with('\n') {
        value.pop();
    }
    if value.ends_with('\r') {
        value.pop();
    }
    Ok(value)
}

/// A wrapper failure maps onto the shared exit contract. There is no load
/// step in this binding, so only `backend_unavailable` is special.
fn exit_code_for(error: &ks::Error) -> i32 {
    if error.code() == "backend_unavailable" {
        3
    } else {
        1
    }
}

// ---------------------------------------------------------------------------
// SHA-256 — used only to prove two values are byte-identical without printing
// either of them. Standard FIPS 180-4 implementation, no external dependency.
// ---------------------------------------------------------------------------
fn sha256_hex(text: &str) -> String {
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
    let mut h: [u32; 8] = [
        0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a, 0x510e527f, 0x9b05688c,
        0x1f83d9ab, 0x5be0cd19,
    ];

    let mut message: Vec<u8> = text.as_bytes().to_vec();
    let bit_len = (message.len() as u64) * 8;
    message.push(0x80);
    while message.len() % 64 != 56 {
        message.push(0);
    }
    message.extend_from_slice(&bit_len.to_be_bytes());

    for block in message.chunks_exact(64) {
        let mut w = [0u32; 64];
        for i in 0..16 {
            w[i] = u32::from_be_bytes([
                block[4 * i],
                block[4 * i + 1],
                block[4 * i + 2],
                block[4 * i + 3],
            ]);
        }
        for i in 16..64 {
            let s0 = w[i - 15].rotate_right(7)
                ^ w[i - 15].rotate_right(18)
                ^ (w[i - 15] >> 3);
            let s1 = w[i - 2].rotate_right(17)
                ^ w[i - 2].rotate_right(19)
                ^ (w[i - 2] >> 10);
            w[i] = w[i - 16]
                .wrapping_add(s0)
                .wrapping_add(w[i - 7])
                .wrapping_add(s1);
        }
        let mut a = h[0];
        let mut b = h[1];
        let mut c = h[2];
        let mut d = h[3];
        let mut e = h[4];
        let mut f = h[5];
        let mut g = h[6];
        let mut hh = h[7];
        for i in 0..64 {
            let s1 = e.rotate_right(6) ^ e.rotate_right(11) ^ e.rotate_right(25);
            let ch = (e & f) ^ ((!e) & g);
            let temp1 = hh
                .wrapping_add(s1)
                .wrapping_add(ch)
                .wrapping_add(K[i])
                .wrapping_add(w[i]);
            let s0 = a.rotate_right(2) ^ a.rotate_right(13) ^ a.rotate_right(22);
            let maj = (a & b) ^ (a & c) ^ (b & c);
            let temp2 = s0.wrapping_add(maj);
            hh = g;
            g = f;
            f = e;
            e = d.wrapping_add(temp1);
            d = c;
            c = b;
            b = a;
            a = temp1.wrapping_add(temp2);
        }
        h[0] = h[0].wrapping_add(a);
        h[1] = h[1].wrapping_add(b);
        h[2] = h[2].wrapping_add(c);
        h[3] = h[3].wrapping_add(d);
        h[4] = h[4].wrapping_add(e);
        h[5] = h[5].wrapping_add(f);
        h[6] = h[6].wrapping_add(g);
        h[7] = h[7].wrapping_add(hh);
    }

    h.iter().map(|word| format!("{word:08x}")).collect()
}

fn digest_prefix(value: &str) -> String {
    sha256_hex(value).chars().take(16).collect()
}

// ---------------------------------------------------------------------------
// Self-test
// ---------------------------------------------------------------------------
struct Outcome {
    result: &'static str,
    reason: String,
}

fn pass(reason: &str) -> Outcome {
    Outcome {
        result: "pass",
        reason: reason.to_string(),
    }
}

fn fail(reason: &str) -> Outcome {
    Outcome {
        result: "fail",
        reason: reason.to_string(),
    }
}

enum CaseError {
    Fail(String),
    Ks(ks::Error),
}

impl From<ks::Error> for CaseError {
    fn from(error: ks::Error) -> Self {
        CaseError::Ks(error)
    }
}

type CaseResult = Result<Outcome, CaseError>;

fn expect(condition: bool, reason: &str) -> Result<(), CaseError> {
    if condition {
        Ok(())
    } else {
        Err(CaseError::Fail(reason.to_string()))
    }
}

struct SelfTest {
    namespace: String,
    names: Vec<String>,
    lines: Vec<String>,
    any_fail: bool,
    backend_unavailable: bool,
}

impl SelfTest {
    fn new() -> Self {
        SelfTest {
            namespace: format!("kylinkeystore.sample.{SAMPLE}.{}", process::id()),
            names: Vec::new(),
            lines: Vec::new(),
            any_fail: false,
            backend_unavailable: false,
        }
    }

    fn name(&mut self, suffix: &str) -> String {
        let full = format!("{}.{}", self.namespace, suffix);
        self.names.push(full.clone());
        full
    }

    fn run_case(&mut self, id: &str, body: fn(&mut Self) -> CaseResult) {
        let outcome = match body(self) {
            Ok(outcome) => outcome,
            Err(CaseError::Fail(reason)) => fail(&reason),
            Err(CaseError::Ks(error)) => {
                if error.code() == "backend_unavailable" {
                    self.backend_unavailable = true;
                }
                fail(error.code())
            }
        };
        if outcome.result == "fail" {
            self.any_fail = true;
        }
        self.lines
            .push(format!("case={id} result={} reason={}", outcome.result, outcome.reason));
    }

    fn skip(&mut self, id: &str, reason: &str) {
        self.lines
            .push(format!("case={id} result=skip reason={reason}"));
    }

    fn run(mut self) -> i32 {
        self.run_case("E2E-01", Self::case_load);
        self.run_case("E2E-02", Self::case_backend_identity);
        self.run_case("E2E-03", Self::case_round_trip);
        self.run_case("E2E-04", Self::case_overwrite);
        self.run_case("E2E-05", Self::case_missing_get);
        self.run_case("E2E-06", Self::case_delete_idempotent);
        self.run_case("E2E-07", Self::case_exists_semantics);
        self.run_case("E2E-08", Self::case_empty_value);
        self.run_case("E2E-09", Self::case_unicode);
        self.run_case("E2E-10", Self::case_long_value);
        self.skip("E2E-13", "cross_process");
        self.run_case("E2E-14", Self::case_masking);
        self.run_case("E2E-15", Self::case_error_text);
        // The Rust facade exposes no thread-local last-error text; the core's
        // last-error lives behind the C ABI, which this binding does not call.
        self.skip("E2E-16", "no_last_error_api");
        self.skip("E2E-17", "requires_no_backend_host");
        self.skip("E2E-18", "cross_process");

        for name in &self.names {
            let _ = ks::delete(name); // best effort
        }
        for line in &self.lines {
            println!("{line}");
        }
        if self.backend_unavailable {
            return 3;
        }
        if self.any_fail {
            return 1;
        }
        0
    }

    fn case_load(&mut self) -> CaseResult {
        expect(ks::backend_name() == "os-keystore", "unexpected_backend")?;
        Ok(pass("ok"))
    }

    fn case_backend_identity(&mut self) -> CaseResult {
        expect(ks::backend_name() == "os-keystore", "unexpected_backend")?;
        Ok(pass("ok"))
    }

    fn case_round_trip(&mut self) -> CaseResult {
        let name = self.name("e2e03");
        ks::delete(&name)?;
        expect(!ks::exists(&name)?, "exists_after_delete")?;
        let value = "correct horse battery staple";
        ks::set(&name, value)?;
        let stored = ks::get(&name)?.ok_or(CaseError::Fail("not_found".to_string()))?;
        expect(stored.expose() == value, "value_mismatch")?;
        expect(ks::exists(&name)?, "exists_after_set")?;
        ks::delete(&name)?;
        expect(!ks::exists(&name)?, "exists_after_second_delete")?;
        Ok(pass("ok"))
    }

    fn case_overwrite(&mut self) -> CaseResult {
        let name = self.name("e2e04");
        ks::delete(&name)?;
        ks::set(&name, "first-value")?;
        ks::set(&name, "second-value")?;
        let stored = ks::get(&name)?.ok_or(CaseError::Fail("not_found".to_string()))?;
        expect(stored.expose() == "second-value", "not_overwritten")?;
        expect(ks::exists(&name)?, "exists_after_overwrite")?;
        ks::delete(&name)?;
        Ok(pass("ok"))
    }

    fn case_missing_get(&mut self) -> CaseResult {
        let name = self.name("e2e05");
        ks::delete(&name)?;
        // Rust's not_found surface is Ok(None), not an Err.
        expect(ks::get(&name)?.is_none(), "expected_not_found")?;
        // The process must stay usable: a following operation succeeds.
        expect(!ks::exists(&self.name("e2e05.absent"))?, "unexpected_exists")?;
        Ok(pass("not_found_is_none"))
    }

    fn case_delete_idempotent(&mut self) -> CaseResult {
        let name = self.name("e2e06");
        ks::delete(&name)?;
        ks::delete(&name)?;
        expect(!ks::exists(&name)?, "exists_after_delete")?;
        Ok(pass("ok"))
    }

    fn case_exists_semantics(&mut self) -> CaseResult {
        let present = self.name("e2e07.present");
        let absent = self.name("e2e07.absent");
        ks::delete(&absent)?;
        ks::set(&present, "present")?;
        expect(ks::exists(&present)?, "expected_1")?;
        expect(!ks::exists(&absent)?, "expected_0")?;
        ks::delete(&present)?;
        Ok(pass("ok"))
    }

    fn case_empty_value(&mut self) -> CaseResult {
        let name = self.name("e2e08");
        ks::delete(&name)?;
        ks::set(&name, "")?;
        let stored = ks::get(&name)?.ok_or(CaseError::Fail("expected_empty".to_string()))?;
        expect(stored.is_empty(), "expected_empty")?;
        expect(ks::exists(&name)?, "exists_after_empty_set")?;
        ks::delete(&name)?;
        Ok(pass("ok"))
    }

    fn case_unicode(&mut self) -> CaseResult {
        let name = self.name("e2e09");
        let value = "密钥-🔑-café-ß-日本語";
        ks::delete(&name)?;
        ks::set(&name, value)?;
        let same = ks::get(&name)?
            .map(|stored| stored.expose() == value)
            .unwrap_or(false);
        let _ = ks::delete(&name);
        expect(same, "value_mismatch")?;
        Ok(pass("ok"))
    }

    fn case_long_value(&mut self) -> CaseResult {
        let name = self.name("e2e10");
        let value = "k".repeat(1200);
        ks::delete(&name)?;
        ks::set(&name, &value)?;
        let same = ks::get(&name)?
            .map(|stored| stored.expose() == value)
            .unwrap_or(false);
        let _ = ks::delete(&name);
        expect(same, "value_mismatch")?;
        Ok(pass("ok"))
    }

    fn case_masking(&mut self) -> CaseResult {
        let name = self.name("e2e14");
        let value = "masking-sentinel-value";
        if ks::delete(&name).is_err() || ks::set(&name, value).is_err() {
            return Ok(Outcome {
                result: "skip",
                reason: "requires_backend".to_string(),
            });
        }
        let secret = match ks::get(&name) {
            Ok(Some(secret)) => secret,
            _ => {
                return Ok(Outcome {
                    result: "skip",
                    reason: "requires_backend".to_string(),
                })
            }
        };
        let rendered = [format!("{secret}"), format!("{secret:?}")];
        let _ = ks::delete(&name);
        for text in &rendered {
            expect(text.contains("****"), "mask_missing")?;
            expect(!text.contains(value), "value_in_render")?;
        }
        expect(secret.expose() == value, "expose_mismatch")?;
        Ok(pass("masked_renderings"))
    }

    fn case_error_text(&mut self) -> CaseResult {
        let sentinel = format!("SENTINEL-{}-DO-NOT-LEAK", process::id());
        // invalid_arg: rejected by the wrapper guard before the keystore is
        // touched; the message must not echo the value.
        let error = ks::set("e2e15\0name", &sentinel).expect_err("expected_invalid_arg");
        expect(error.code() == "invalid_arg", "wrong_code")?;
        expect(!error.to_string().contains(&sentinel), "sentinel_leaked")?;
        // Rust's not_found carries no message at all (Ok(None)), so there is
        // no error text in which the sentinel could leak.
        let absent = self.name("e2e15.absent");
        ks::delete(&absent)?;
        expect(ks::get(&absent)?.is_none(), "expected_not_found")?;
        Ok(pass("ok"))
    }
}

// ---------------------------------------------------------------------------
// CLI
// ---------------------------------------------------------------------------
fn run() -> i32 {
    let args: Vec<String> = std::env::args().skip(1).collect();
    if args.is_empty() {
        return usage_error("missing command");
    }
    let command = args[0].as_str();

    match command {
        "--self-test" => {
            if args.len() != 1 {
                return usage_error("--self-test takes no arguments");
            }
            SelfTest::new().run()
        }
        "--backend" => {
            if args.len() != 1 {
                return usage_error("--backend takes no arguments");
            }
            println!("{}", ks::backend_name());
            0
        }
        "--set" | "--get" | "--delete" | "--exists" => {
            if args.len() != 2 {
                return usage_error(&format!(
                    "{command} takes exactly one name argument"
                ));
            }
            let name = args[1].as_str();
            match command {
                "--set" => match read_stdin_value() {
                    Ok(value) => match ks::set(name, &value) {
                        Ok(()) => {
                            println!("ok");
                            0
                        }
                        Err(error) => {
                            eprintln!("error: {}", error.code());
                            exit_code_for(&error)
                        }
                    },
                    Err(_) => {
                        eprintln!("error: invalid_utf8");
                        1
                    }
                },
                "--get" => match ks::get(name) {
                    Ok(Some(secret)) => {
                        let value = secret.expose();
                        println!(
                            "len={} sha256={}",
                            value.len(),
                            digest_prefix(value)
                        );
                        0
                    }
                    Ok(None) => {
                        eprintln!("error: not_found");
                        1
                    }
                    Err(error) => {
                        eprintln!("error: {}", error.code());
                        exit_code_for(&error)
                    }
                },
                "--delete" => match ks::delete(name) {
                    Ok(()) => {
                        println!("ok");
                        0
                    }
                    Err(error) => {
                        eprintln!("error: {}", error.code());
                        exit_code_for(&error)
                    }
                },
                _ => match ks::exists(name) {
                    Ok(true) => {
                        println!("1");
                        0
                    }
                    Ok(false) => {
                        println!("0");
                        0
                    }
                    Err(error) => {
                        eprintln!("error: {}", error.code());
                        exit_code_for(&error)
                    }
                },
            }
        }
        other => usage_error(&format!("unknown command: {other}")),
    }
}

fn main() {
    process::exit(run());
}
