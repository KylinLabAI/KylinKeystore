import XCTest
@testable import KylinKeystore

// End-to-end tests for the Swift wrapper against the real OS keystore.
// Run with `swift test`. Every test uses a unique secret name and deletes it
// afterwards.
//
// Note: the lone-surrogate input guard that other wrappers carry cannot be
// expressed here — Swift strings are sequences of well-formed Unicode
// scalars, so a lone surrogate is unrepresentable by construction. The
// embedded-NUL guard (invalid_arg) is testable and covered below.
final class KylinKeystoreTests: XCTestCase {
    private var counter = 0

    private func uniqueName(_ label: String) -> String {
        counter += 1
        let pid = ProcessInfo.processInfo.processIdentifier
        return "kylinkeystore.wrapper-swift.test.\(label).\(pid).\(counter)"
    }

    private func assertThrowsCode(
        _ expected: String,
        file: StaticString = #filePath,
        line: UInt = #line,
        _ body: () throws -> Void
    ) {
        XCTAssertThrowsError(try body(), file: file, line: line) { error in
            XCTAssertEqual(
                (error as? KylinKeystoreError)?.code, expected,
                "expected code \(expected), got \(error)", file: file, line: line)
        }
    }

    func testRoundTrip() throws {
        let name = uniqueName("round-trip")
        let value = "correct horse battery staple"

        XCTAssertFalse(try exists(name), "exists before set is false")
        try set(name, value)
        XCTAssertTrue(try exists(name), "exists after set is true")
        XCTAssertEqual(try get(name).expose(), value, "get returns the value")

        try delete(name)
        XCTAssertFalse(try exists(name), "exists after delete is false")
        assertThrowsCode(KylinKeystoreCode.notFound) { _ = try get(name) }
    }

    func testOverwrite() throws {
        let name = uniqueName("overwrite")
        try set(name, "first")
        try set(name, "second")
        XCTAssertEqual(try get(name).expose(), "second")
        try delete(name)
    }

    func testMissingGet() throws {
        let name = uniqueName("missing")
        assertThrowsCode(KylinKeystoreCode.notFound) { _ = try get(name) }
        XCTAssertFalse(try exists(name))
    }

    func testDeleteMissingIsOk() throws {
        let name = uniqueName("delete-missing")
        try delete(name)
        try delete(name)
        XCTAssertFalse(try exists(name))
    }

    func testEmptyValue() throws {
        let name = uniqueName("empty")
        try set(name, "")
        let secret = try get(name)
        XCTAssertEqual(secret.expose(), "")
        XCTAssertTrue(secret.isEmpty)
        try delete(name)
    }

    func testUnicodeValue() throws {
        let name = uniqueName("unicode")
        let value = "密钥-🔑-café-ß-日本語"
        try set(name, value)
        XCTAssertEqual(try get(name).expose(), value)
        try delete(name)
    }

    func testLongValue() throws {
        let name = uniqueName("long")
        // Windows Credential Manager rejects secrets around 1400+ bytes, so
        // the cross-language fixture (and this test) stay at 1200. This size
        // forces get()'s buffer past its 1024-byte start.
        let value = String(repeating: "k", count: 1200)
        try set(name, value)
        XCTAssertEqual(try get(name).expose(), value)
        try delete(name)
    }

    func testEmbeddedNulRejected() throws {
        assertThrowsCode(KylinKeystoreCode.invalidArg) {
            try set(uniqueName("nul"), "s3cr3t-value\0")
        }
        // The failure message must not contain the attempted value.
        do {
            try set(uniqueName("nul2"), "s3cr3t-value\0")
            XCTFail("set with embedded NUL should throw")
        } catch let failure as KylinKeystoreError {
            XCTAssertFalse(
                failure.description.contains("s3cr3t-value"),
                "error message masks the value")
        }

        assertThrowsCode(KylinKeystoreCode.invalidArg) { _ = try get("a\0b") }
        assertThrowsCode(KylinKeystoreCode.invalidArg) { try delete("a\0b") }
        assertThrowsCode(KylinKeystoreCode.invalidArg) { _ = try exists("a\0b") }
    }

    func testSecretRedaction() throws {
        let name = uniqueName("redaction")
        let value = "hunter2-do-not-print"
        try set(name, value)
        let secret = try get(name)

        XCTAssertEqual("\(secret)", "****")
        XCTAssertEqual(String(describing: secret), "****")
        XCTAssertEqual(String(reflecting: secret), "****")
        XCTAssertEqual(secret.expose(), value)
        try delete(name)
    }

    func testBackendName() throws {
        XCTAssertEqual(try backendName(), "os-keystore")
    }
}
