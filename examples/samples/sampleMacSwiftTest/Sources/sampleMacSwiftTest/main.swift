// KylinKeystore desktop sample — CLI + in-process self-test (Swift).
//
// `sampleMacSwiftTest` is the only Swift desktop sample; the CLI + self-test
// live here instead of a shared folder.
//
// CLI contract (plan §3.1/§3.2): `--self-test`, `--backend`, `--set <name>`
// (value on stdin), `--get <name>` (size + SHA-256 only), `--delete <name>`,
// `--exists <name>`. Exit codes: 0 pass, 1 assertion/operation failure,
// 2 core library not loadable, 3 backend unavailable.
//
// Build input: `wrappers/swift` + the packaged core slice, never `core/src`.

import Foundation
import KylinKeystore

let mask = "****"
let sentinel = "sentinel-do-not-print-7f3a"
let longValue = String(repeating: "k", count: 1200)
let unicodeValue = "密钥-🔑-café-ß-日本語"
let usage = "usage: sample --self-test | --backend | --set <name> (value on stdin) | "
    + "--get <name> | --delete <name> | --exists <name>"

/// A case this single-process CLI cannot run; `reason` names its owner.
struct Skip: Error {
    let reason: String
}

/// A failed sample assertion.
struct Assertion: Error {
    let reason: String
}

func emit(_ caseId: String, _ result: String, _ reason: String) {
    print("case=\(caseId) result=\(result) reason=\(reason)")
}

func check(_ condition: Bool, _ reason: String) throws {
    if !condition {
        throw Assertion(reason: reason)
    }
}

func runCase(_ caseId: String, _ body: () throws -> Void) -> Bool {
    do {
        try body()
    } catch let skip as Skip {
        emit(caseId, "skip", skip.reason)
        return true
    } catch let failure as Assertion {
        emit(caseId, "fail", failure.reason)
        return false
    } catch let error as KylinKeystoreError {
        emit(caseId, "fail", error.code)
        return false
    } catch {
        emit(caseId, "fail", "unexpected_error")
        return false
    }
    emit(caseId, "pass", "ok")
    return true
}

func readStdinValue() -> String {
    let data = FileHandle.standardInput.readDataToEndOfFile()
    guard var text = String(data: data, encoding: .utf8) else { return "" }
    if text.hasSuffix("\r\n") {
        text.removeLast(2)
    } else if text.hasSuffix("\n") {
        text.removeLast()
    }
    return text
}

func selfTest() -> Int32 {
    let namespace = "kylinkeystore-sample-swift-\(UUID().uuidString.replacingOccurrences(of: "-", with: "").prefix(16))"
    var created: [String] = []
    var outcomes: [Bool] = []

    func name(_ suffix: String) -> String {
        let full = "\(namespace).\(suffix)"
        created.append(full)
        return full
    }

    outcomes.append(runCase("E2E-01") {
        try check(!backendName().isEmpty, "backend name is empty")
    })
    outcomes.append(runCase("E2E-02") {
        try check(backendName() == "os-keystore", "unexpected backend")
    })
    outcomes.append(runCase("E2E-03") {
        let entry = name("round-trip")
        try delete(entry)
        try check(!exists(entry), "entry must not exist before set")
        try set(entry, "correct horse battery staple")
        try check(exists(entry), "entry must exist after set")
        try check(get(entry).expose() == "correct horse battery staple", "round trip value mismatch")
        try delete(entry)
        try check(!exists(entry), "entry must be gone after delete")
    })
    outcomes.append(runCase("E2E-04") {
        let entry = name("overwrite")
        try set(entry, "first")
        try set(entry, "second")
        try check(get(entry).expose() == "second", "overwrite did not take effect")
    })
    outcomes.append(runCase("E2E-05") {
        let entry = name("missing")
        try delete(entry)
        do {
            _ = try get(entry)
            throw Assertion(reason: "get of a missing entry must fail")
        } catch let error as KylinKeystoreError {
            try check(error.code == "not_found", "expected not_found")
        }
        try set(entry, "usable")
        try check(get(entry).expose() == "usable", "entry unusable after not_found")
    })
    outcomes.append(runCase("E2E-06") {
        let entry = name("delete-idempotent")
        try delete(entry)
        try delete(entry)
        try check(!exists(entry), "entry must not exist")
    })
    outcomes.append(runCase("E2E-07") {
        let present = name("exists-present")
        let absent = name("exists-absent")
        try set(present, "v")
        try delete(absent)
        try check(exists(present), "present entry reports exists=false")
        try check(!exists(absent), "absent entry reports exists=true")
    })
    outcomes.append(runCase("E2E-08") {
        let entry = name("empty")
        try set(entry, "")
        let secret = try get(entry)
        try check(secret.expose() == "", "empty value mismatch")
        try check(secret.isEmpty, "isEmpty must be true")
        try check(exists(entry), "empty value must still exist")
    })
    outcomes.append(runCase("E2E-09") {
        let entry = name("unicode")
        try set(entry, unicodeValue)
        try check(get(entry).expose() == unicodeValue, "unicode round trip mismatch")
    })
    outcomes.append(runCase("E2E-10") {
        let entry = name("long")
        try set(entry, longValue)
        try check(get(entry).expose() == longValue, "long value mismatch")
    })
    outcomes.append(runCase("E2E-11") {
        let entry = name("embedded-nul")
        do {
            try set(entry, "a\u{0}b")
            throw Assertion(reason: "an embedded NUL must be rejected")
        } catch let error as KylinKeystoreError {
            try check(error.code == "invalid_arg", "expected invalid_arg")
        }
        try check(!exists(entry), "rejected value must not be stored")
    })
    outcomes.append(runCase("E2E-12") {
        throw Skip(reason: "invalid_utf8_unrepresentable")
    })
    outcomes.append(runCase("E2E-13") {
        throw Skip(reason: "cross_language_harness")
    })
    outcomes.append(runCase("E2E-14") {
        let entry = name("masking")
        try set(entry, sentinel)
        let secret = try get(entry)
        try check(secret.expose() == sentinel, "expose must return the value")
        try check(String(describing: secret) == mask, "description must be masked")
        try check(!"\(secret)".contains(sentinel), "rendering leaked the value")
    })
    outcomes.append(runCase("E2E-15") {
        let entry = name("error-text")
        try set(entry, sentinel)
        let missing = name("error-text-missing")
        try delete(missing)
        do {
            _ = try get(missing)
            throw Assertion(reason: "a missing entry must report an error")
        } catch let error as KylinKeystoreError {
            try check(error.code == "not_found", "expected not_found")
            try check(!"\(error)".contains(sentinel), "error text leaked the value")
        }
        do {
            try set(missing, sentinel + "\u{0}")
            throw Assertion(reason: "an embedded NUL must report an error")
        } catch let error as KylinKeystoreError {
            try check(!"\(error)".contains(sentinel), "error text leaked the value")
        }
    })

    emit("E2E-16", "skip", "thread_harness")
    emit("E2E-17", "skip", "requires_no_dbus_session")
    emit("E2E-18", "skip", "multi_process_harness")

    for entry in created {
        try? delete(entry)
    }
    return outcomes.allSatisfy { $0 } ? 0 : 1
}

func loadFailureExit(_ error: KylinKeystoreError) -> Int32 {
    if error.code == "backend_unavailable" && error.op != "load" { return 3 }
    return 2
}

func run(_ args: [String]) -> Int32 {
    if args.isEmpty || args[0] == "-h" || args[0] == "--help" {
        print(usage)
        return 0
    }
    let op = args[0]

    do {
        _ = try backendName()
    } catch let error as KylinKeystoreError {
        FileHandle.standardError.write("kylinkeystore: \(error.code)\n".data(using: .utf8)!)
        return loadFailureExit(error)
    } catch {
        FileHandle.standardError.write("kylinkeystore: unexpected_error\n".data(using: .utf8)!)
        return 2
    }

    do {
        switch op {
        case "--self-test":
            return selfTest()
        case "--backend":
            print(try backendName())
            return 0
        case "--set":
            guard args.count == 2 else {
                FileHandle.standardError.write("\(usage)\n".data(using: .utf8)!)
                return 1
            }
            try set(args[1], readStdinValue())
            print("ok")
            return 0
        case "--get":
            guard args.count == 2 else {
                FileHandle.standardError.write("\(usage)\n".data(using: .utf8)!)
                return 1
            }
            let value = try get(args[1]).expose()
            print("size=\(value.utf8.count) sha256=\(sha256Hex(Array(value.utf8)).prefix(16))")
            return 0
        case "--delete":
            guard args.count == 2 else {
                FileHandle.standardError.write("\(usage)\n".data(using: .utf8)!)
                return 1
            }
            try delete(args[1])
            print("ok")
            return 0
        case "--exists":
            guard args.count == 2 else {
                FileHandle.standardError.write("\(usage)\n".data(using: .utf8)!)
                return 1
            }
            print("exists=\(try exists(args[1]))")
            return 0
        default:
            FileHandle.standardError.write("\(usage)\n".data(using: .utf8)!)
            return 1
        }
    } catch let error as KylinKeystoreError {
        FileHandle.standardError.write("kylinkeystore \(op): \(error.code)\n".data(using: .utf8)!)
        return error.code == "backend_unavailable" ? 3 : 1
    } catch {
        FileHandle.standardError.write("kylinkeystore \(op): unexpected_error\n".data(using: .utf8)!)
        return 1
    }
}

exit(run(Array(CommandLine.arguments.dropFirst())))

// ---------------------------------------------------------------------------
// SHA-256 (the `--get` contract prints size + digest, never the value).
// ---------------------------------------------------------------------------

func sha256Hex(_ data: [UInt8]) -> String {
    let k: [UInt32] = [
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
    ]
    var state: [UInt32] = [
        0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a, 0x510e527f, 0x9b05688c,
        0x1f83d9ab, 0x5be0cd19,
    ]
    var message = data
    message.append(0x80)
    while message.count % 64 != 56 {
        message.append(0)
    }
    let bitLength = UInt64(data.count) * 8
    for shift in stride(from: 56, through: 0, by: -8) {
        message.append(UInt8((bitLength >> UInt64(shift)) & 0xFF))
    }
    for chunkStart in stride(from: 0, to: message.count, by: 64) {
        var w = [UInt32](repeating: 0, count: 64)
        for i in 0..<16 {
            let base = chunkStart + i * 4
            w[i] = (UInt32(message[base]) << 24) | (UInt32(message[base + 1]) << 16)
                | (UInt32(message[base + 2]) << 8) | UInt32(message[base + 3])
        }
        for i in 16..<64 {
            let s0 = rotateRight(w[i - 15], 7) ^ rotateRight(w[i - 15], 18) ^ (w[i - 15] >> 3)
            let s1 = rotateRight(w[i - 2], 17) ^ rotateRight(w[i - 2], 19) ^ (w[i - 2] >> 10)
            w[i] = w[i - 16] &+ s0 &+ w[i - 7] &+ s1
        }
        var (a, b, c, d) = (state[0], state[1], state[2], state[3])
        var (e, f, g, h) = (state[4], state[5], state[6], state[7])
        for i in 0..<64 {
            let s1 = rotateRight(e, 6) ^ rotateRight(e, 11) ^ rotateRight(e, 25)
            let ch = (e & f) ^ (~e & g)
            let t1 = h &+ s1 &+ ch &+ k[i] &+ w[i]
            let s0 = rotateRight(a, 2) ^ rotateRight(a, 13) ^ rotateRight(a, 22)
            let maj = (a & b) ^ (a & c) ^ (b & c)
            let t2 = s0 &+ maj
            h = g
            g = f
            f = e
            e = d &+ t1
            d = c
            c = b
            b = a
            a = t1 &+ t2
        }
        state[0] = state[0] &+ a
        state[1] = state[1] &+ b
        state[2] = state[2] &+ c
        state[3] = state[3] &+ d
        state[4] = state[4] &+ e
        state[5] = state[5] &+ f
        state[6] = state[6] &+ g
        state[7] = state[7] &+ h
    }
    return state.map { String(format: "%08x", $0) }.joined()
}

func rotateRight(_ value: UInt32, _ count: UInt32) -> UInt32 {
    (value >> count) | (value << (32 - count))
}
