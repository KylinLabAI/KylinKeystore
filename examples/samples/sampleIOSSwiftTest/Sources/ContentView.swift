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

            // The same `SelfTest.run()` the XCTest driver calls, so the button
            // and the automated E2E-23 run exercise identical code.
            Button("Run self-test (E2E-23)") {
                let report = SelfTest.run()
                output = report.lines.joined(separator: "\n")
            }
        }
        .padding()
    }
}
