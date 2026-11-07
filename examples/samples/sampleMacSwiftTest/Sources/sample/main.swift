// sampleMacSwiftTest — thin CLI client for the KylinKeystore Swift wrapper.
//
// The sample is glue only: it parses argv, reads a value from stdin, and calls
// the public functions of wrappers/swift. It contains no keystore logic, no
// retries, and no storage of its own.
//
// The secret value never appears on argv and never reaches stdout/stderr:
//   --set <name>      value from stdin
//   --get <name>      prints  len=<n> sha256=<first 16 hex chars>
//   --exists <name>   prints  1 or 0
//   --delete <name>   prints  ok
//   --backend         prints  the wrapper's backend name
//   --self-test       runs the shared in-process case subset
//
// Exit codes: 0 pass, 1 assertion/usage/error, 2 core library not loadable,
// 3 backend unavailable.

import CryptoKit
import Foundation
import KylinKeystore

let sample = "sampleMacSwiftTest"

let usageText =
    "usage: sample --self-test | --backend | --set <name> | --get <name> | "
    + "--delete <name> | --exists <name>\n"
    + "  the value for --set is read from stdin (never from argv)"

func usageError(_ detail: String) -> Int32 {
    FileHandle.standardError.write(Data("usage error: \(detail)\n\(usageText)\n".utf8))
    return 1
}

/// Read all of stdin, then drop one trailing newline so a line-oriented
/// producer works.
func readStdinValue() -> String? {
    let data = FileHandle.standardInput.readDataToEndOfFile()
    guard var value = String(data: data, encoding: .utf8) else { return nil }
    if value.hasSuffix("\n") { value.removeLast() }
    if value.hasSuffix("\r") { value.removeLast() }
    return value
}

func digestPrefix(_ value: String) -> String {
    let digest = SHA256.hash(data: Data(value.utf8))
    let hex = digest.map { String(format: "%02x", $0) }.joined()
    return String(hex.prefix(16))
}

/// A wrapper failure maps onto the shared exit contract.
func exitCodeFor(_ error: KylinKeystoreError) -> Int32 {
    if error.code == KylinKeystoreCode.backendUnavailable {
        return error.op == "load" ? 2 : 3
    }
    return 1
}

func reportError(_ error: KylinKeystoreError) {
    FileHandle.standardError.write(
        Data("error: \(error.code) (op=\(error.op))\n".utf8))
}

// ---------------------------------------------------------------------------
// Self-test
// ---------------------------------------------------------------------------

/// An assertion inside a case; the reason is the reason token.
struct CaseFail: Error {
    let reason: String
}

func expect(_ condition: Bool, _ reason: String) throws {
    if !condition { throw CaseFail(reason: reason) }
}

typealias Outcome = (result: String, reason: String)

final class SelfTest {
    let namespace = "kylinkeystore.sample.\(sample).\(ProcessInfo.processInfo.processIdentifier)"
    var names: [String] = []
    var lines: [String] = []
    var anyFail = false
    var loadFailed = false
    var backendUnavailable = false

    func name(_ suffix: String) -> String {
        let full = "\(namespace).\(suffix)"
        names.append(full)
        return full
    }

    func skip(_ caseId: String, _ reason: String) {
        lines.append("case=\(caseId) result=skip reason=\(reason)")
    }

    func runCase(_ caseId: String, _ body: () throws -> Outcome) {
        var outcome: Outcome
        do {
            outcome = try body()
        } catch let failure as CaseFail {
            outcome = ("fail", failure.reason)
        } catch let error as KylinKeystoreError {
            if error.code == KylinKeystoreCode.backendUnavailable {
                if error.op == "load" {
                    loadFailed = true
                } else {
                    backendUnavailable = true
                }
            }
            outcome = ("fail", error.code)
        } catch {
            outcome = ("fail", "exception")
        }
        if outcome.result == "fail" { anyFail = true }
        lines.append("case=\(caseId) result=\(outcome.result) reason=\(outcome.reason)")
    }

    func run() -> Int32 {
        runCase("E2E-01") { try caseLoad() }
        runCase("E2E-02") { try caseBackendIdentity() }
        runCase("E2E-03") { try caseRoundTrip() }
        runCase("E2E-04") { try caseOverwrite() }
        runCase("E2E-05") { try caseMissingGet() }
        runCase("E2E-06") { try caseDeleteIdempotent() }
        runCase("E2E-07") { try caseExistsSemantics() }
        runCase("E2E-08") { try caseEmptyValue() }
        runCase("E2E-09") { try caseUnicode() }
        runCase("E2E-10") { try caseLongValue() }
        skip("E2E-13", "cross_process")
        runCase("E2E-14") { try caseMasking() }
        runCase("E2E-15") { try caseErrorText() }
        runCase("E2E-16") { try caseThreadIsolation() }
        skip("E2E-17", "requires_no_backend_host")
        skip("E2E-18", "cross_process")

        for stored in names {
            try? delete(stored) // best effort
        }
        for line in lines {
            print(line)
        }
        if loadFailed { return 2 }
        if backendUnavailable { return 3 }
        return anyFail ? 1 : 0
    }

    func caseLoad() throws -> Outcome {
        try expect(backendName() == "os-keystore", "unexpected_backend")
        return ("pass", "ok")
    }

    func caseBackendIdentity() throws -> Outcome {
        try expect(backendName() == "os-keystore", "unexpected_backend")
        return ("pass", "ok")
    }

    func caseRoundTrip() throws -> Outcome {
        let target = name("e2e03")
        try delete(target)
        try expect(try exists(target) == false, "exists_after_delete")
        let value = "correct horse battery staple"
        try set(target, value)
        try expect(get(target).expose() == value, "value_mismatch")
        try expect(try exists(target), "exists_after_set")
        try delete(target)
        try expect(try exists(target) == false, "exists_after_second_delete")
        return ("pass", "ok")
    }

    func caseOverwrite() throws -> Outcome {
        let target = name("e2e04")
        try delete(target)
        try set(target, "first-value")
        try set(target, "second-value")
        try expect(get(target).expose() == "second-value", "not_overwritten")
        try expect(try exists(target), "exists_after_overwrite")
        try delete(target)
        return ("pass", "ok")
    }

    func caseMissingGet() throws -> Outcome {
        let target = name("e2e05")
        try delete(target)
        var notFound = false
        do {
            _ = try get(target)
        } catch let error as KylinKeystoreError {
            notFound = error.code == KylinKeystoreCode.notFound
        }
        try expect(notFound, "expected_not_found")
        // The process must stay usable: a following operation succeeds.
        try expect(try exists(name("e2e05.absent")) == false, "unexpected_exists")
        return ("pass", "ok")
    }

    func caseDeleteIdempotent() throws -> Outcome {
        let target = name("e2e06")
        try delete(target)
        try delete(target)
        try expect(try exists(target) == false, "exists_after_delete")
        return ("pass", "ok")
    }

    func caseExistsSemantics() throws -> Outcome {
        let present = name("e2e07.present")
        let absent = name("e2e07.absent")
        try delete(absent)
        try set(present, "present")
        try expect(try exists(present), "expected_1")
        try expect(try exists(absent) == false, "expected_0")
        try delete(present)
        return ("pass", "ok")
    }

    func caseEmptyValue() throws -> Outcome {
        let target = name("e2e08")
        try delete(target)
        try set(target, "")
        try expect(get(target).isEmpty, "expected_empty")
        try expect(try exists(target), "exists_after_empty_set")
        try delete(target)
        return ("pass", "ok")
    }

    func caseUnicode() throws -> Outcome {
        let target = name("e2e09")
        let value = "密钥-🔑-café-ß-日本語"
        try delete(target)
        try set(target, value)
        let same = try get(target).expose() == value
        try delete(target)
        try expect(same, "value_mismatch")
        return ("pass", "ok")
    }

    func caseLongValue() throws -> Outcome {
        let target = name("e2e10")
        let value = String(repeating: "k", count: 1200)
        try delete(target)
        try set(target, value)
        let same = try get(target).expose() == value
        try delete(target)
        try expect(same, "value_mismatch")
        return ("pass", "ok")
    }

    func caseMasking() throws -> Outcome {
        let target = name("e2e14")
        let value = "masking-sentinel-value"
        do {
            try delete(target)
            try set(target, value)
        } catch let error as KylinKeystoreError {
            _ = error
            return ("skip", "requires_backend")
        }
        let secret = try get(target)
        let rendered = [
            secret.description,
            secret.debugDescription,
            "\(secret)",
            String(describing: secret),
            String(reflecting: secret),
        ]
        try delete(target)
        for text in rendered {
            try expect(text.contains("****"), "mask_missing")
            try expect(!text.contains(value), "value_in_render")
        }
        try expect(secret.expose() == value, "expose_mismatch")
        return ("pass", "masked_renderings")
    }

    func caseErrorText() throws -> Outcome {
        let sentinel = "SENTINEL-\(ProcessInfo.processInfo.processIdentifier)-DO-NOT-LEAK"
        // invalid_arg: rejected by the wrapper guard before the keystore is
        // touched; the message must not echo the value.
        var invalidArg = false
        do {
            try set("e2e15\u{0}name", sentinel)
        } catch let error as KylinKeystoreError {
            try expect(error.code == KylinKeystoreCode.invalidArg, "wrong_code")
            try expect(!error.description.contains(sentinel), "sentinel_leaked")
            invalidArg = true
        }
        try expect(invalidArg, "expected_invalid_arg")
        // not_found: the detail text names the secret, never its value.
        let absent = name("e2e15.absent")
        try delete(absent)
        var notFound = false
        do {
            _ = try get(absent)
        } catch let error as KylinKeystoreError {
            try expect(error.code == KylinKeystoreCode.notFound, "expected_not_found")
            try expect(!error.description.contains(sentinel), "sentinel_leaked")
            notFound = true
        }
        try expect(notFound, "expected_not_found")
        return ("pass", "ok")
    }

    /// Two concurrent queue tasks each read their own thread-local last-error
    /// text, so a failure for one name must not surface the other's name.
    func caseThreadIsolation() throws -> Outcome {
        final class Box: @unchecked Sendable {
            var detail = ""
        }
        let alpha = name("e2e16.alpha")
        let beta = name("e2e16.beta")
        try delete(alpha)
        try delete(beta)
        let alphaBox = Box()
        let betaBox = Box()
        let group = DispatchGroup()
        group.enter()
        DispatchQueue.global().async {
            alphaBox.detail = Self.failureDetail(of: alpha)
            group.leave()
        }
        group.enter()
        DispatchQueue.global().async {
            betaBox.detail = Self.failureDetail(of: beta)
            group.leave()
        }
        group.wait()
        try expect(alphaBox.detail.contains("alpha"), "missing_alpha_detail")
        try expect(betaBox.detail.contains("beta"), "missing_beta_detail")
        try expect(!alphaBox.detail.contains("beta"), "cross_thread_contamination")
        try expect(!betaBox.detail.contains("alpha"), "cross_thread_contamination")
        return ("pass", "ok")
    }

    static func failureDetail(of name: String) -> String {
        do {
            _ = try get(name)
            return ""
        } catch let error as KylinKeystoreError {
            return error.detail
        } catch {
            return ""
        }
    }
}

// ---------------------------------------------------------------------------
// CLI
// ---------------------------------------------------------------------------
func run(_ argv: [String]) -> Int32 {
    guard let command = argv.first else { return usageError("missing command") }
    let rest = Array(argv.dropFirst())

    switch command {
    case "--self-test":
        guard rest.isEmpty else { return usageError("--self-test takes no arguments") }
        return SelfTest().run()

    case "--backend":
        guard rest.isEmpty else { return usageError("--backend takes no arguments") }
        do {
            print(try backendName())
            return 0
        } catch let error as KylinKeystoreError {
            reportError(error)
            return exitCodeFor(error)
        } catch {
            FileHandle.standardError.write(Data("error: other\n".utf8))
            return 1
        }

    case "--set", "--get", "--delete", "--exists":
        guard rest.count == 1 else {
            return usageError("\(command) takes exactly one name argument")
        }
        let target = rest[0]
        do {
            switch command {
            case "--set":
                guard let value = readStdinValue() else {
                    FileHandle.standardError.write(Data("error: invalid_utf8\n".utf8))
                    return 1
                }
                try set(target, value)
                print("ok")
                return 0
            case "--get":
                let value = try get(target).expose()
                print("len=\(value.utf8.count) sha256=\(digestPrefix(value))")
                return 0
            case "--delete":
                try delete(target)
                print("ok")
                return 0
            default:
                print(try exists(target) ? "1" : "0")
                return 0
            }
        } catch let error as KylinKeystoreError {
            reportError(error)
            return exitCodeFor(error)
        } catch {
            FileHandle.standardError.write(Data("error: other\n".utf8))
            return 1
        }

    default:
        return usageError("unknown command: \(command)")
    }
}

exit(run(Array(CommandLine.arguments.dropFirst())))
