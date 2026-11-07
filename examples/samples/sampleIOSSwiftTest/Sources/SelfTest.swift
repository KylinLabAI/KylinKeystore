import Foundation

/// In-process E2E-23 smoke: the same checks the GUI runs on demand.
///
/// Both `ContentView` and the XCTest driver call this, so the automated run
/// and the button press prove the identical sequence against the real iOS
/// Keychain. Only `expose()` reads the value, and nothing is printed.
enum SelfTest {
    struct Report {
        let lines: [String]
        let passed: Int
        let total: Int

        var failed: Int { total - passed }
    }

    static func run() -> Report {
        let entry = "sample-ios-swift/self-test/\(UUID().uuidString)"
        let secret = "value-\(UUID().uuidString)"
        var lines: [String] = []
        var passed = 0
        var total = 0

        func check(_ label: String, _ block: () throws -> Void) {
            total += 1
            do {
                try block()
                passed += 1
                lines.append("PASS \(label)")
            } catch {
                lines.append("FAIL \(label): \(error)")
            }
        }

        check("set/get round trip") {
            try set(entry, secret)
            guard try get(entry).expose() == secret else { throw TestFailure("value mismatch") }
            guard "\(try get(entry))" == "****" else { throw TestFailure("description leaked") }
        }
        check("overwrite") {
            try set(entry, "second")
            guard try get(entry).expose() == "second" else { throw TestFailure("overwrite failed") }
        }
        check("exists") {
            guard try exists(entry) else { throw TestFailure("exists false after set") }
        }
        check("missing get is not_found") {
            do {
                _ = try get("\(entry)-missing")
                throw TestFailure("missing lookup succeeded")
            } catch let failure as KylinKeystoreError {
                guard failure.code == KylinKeystoreCode.notFound else {
                    throw TestFailure("code was \(failure.code)")
                }
            }
        }
        check("delete") {
            try delete(entry)
            guard try !exists(entry) else { throw TestFailure("entry survived delete") }
        }
        check("delete missing is ok") { try delete(entry) }
        check("backend") {
            guard try backendName() == "os-keystore" else { throw TestFailure("unexpected backend") }
        }

        lines.append(passed == total ? "E2E-23 PASS \(passed)/\(total)"
                                     : "E2E-23 FAIL \(total - passed)/\(total)")
        return Report(lines: lines, passed: passed, total: total)
    }
}

private struct TestFailure: Error, CustomStringConvertible {
    let text: String
    init(_ text: String) { self.text = text }
    var description: String { text }
}
