import SwiftUI

/// iOS GUI sample: the five operations plus the in-app self-test (E2E-23).
///
/// The screen never renders a secret value — only its name, whether it exists,
/// and its length.
struct ContentView: View {
    @State private var name = "sample-ios-swift/entry"
    @State private var value = ""
    @State private var output = "ready"

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            Text(output).font(.system(size: 13, design: .monospaced))

            TextField("entry name", text: $name)
                .textFieldStyle(.roundedBorder)

            SecureField("value (never displayed)", text: $value)
                .textFieldStyle(.roundedBorder)

            HStack {
                Button("Backend") {
                    do { output = "backend: \(try backendName())" }
                    catch { output = "error: \(error)" }
                }
                Button("Set") {
                    do {
                        try set(name, value)
                        output = "stored \(name) (\(value.count) chars)"
                        value = ""
                    } catch { output = "error: \(error)" }
                }
                Button("Get") {
                    do {
                        let secret = try get(name)
                        output = "get \(name): \(secret) (\(secret.expose().count) chars)"
                    } catch { output = "error: \(error)" }
                }
                Button("Delete") {
                    do {
                        try delete(name)
                        output = "deleted \(name)"
                    } catch { output = "error: \(error)" }
                }
                Button("Exists") {
                    do { output = "exists \(name): \(try exists(name))" }
                    catch { output = "error: \(error)" }
                }
            }

            Button("Run self-test (E2E-23)") { output = selfTest() }
        }
        .padding()
    }

    private func selfTest() -> String {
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
        return lines.joined(separator: "\n")
    }
}

private struct TestFailure: Error, CustomStringConvertible {
    let text: String
    init(_ text: String) { self.text = text }
    var description: String { text }
}
