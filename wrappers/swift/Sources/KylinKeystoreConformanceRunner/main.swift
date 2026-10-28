import Foundation
import KylinKeystore

// JSON-lines conformance runner for the Swift wrapper.
//
// `test/runners/conformance.py` starts this process once and sends one JSON
// request per line; each request is answered with exactly one JSON response
// line (same protocol as every other language runner):
//
//     {"op":"set","name":"...","value":"..."} -> {"ok":true}
//     {"op":"get","name":"..."}               -> {"ok":true,"value":"..."}
//     {"op":"delete","name":"..."}            -> {"ok":true}
//     {"op":"exists","name":"..."}            -> {"ok":true,"exists":true}
//     {"op":"backend"}                        -> {"ok":true,"backend":"os-keystore"}
//     failure                                 -> {"ok":false,"error":"<code>","message":"..."}
//
// Values travel only over this pipe; the orchestrator compares them by bytes
// and never prints them. Responses are written as raw UTF-8 bytes through
// FileHandle (pipes bypass any console codepage).

private struct Request: Decodable {
    let op: String?
    let name: String?
    let value: String?
}

private struct OkResponse: Encodable {
    let ok: Bool
    let value: String?
    let exists: Bool?
    let backend: String?

    init(value: String? = nil, exists: Bool? = nil, backend: String? = nil) {
        self.ok = true
        self.value = value
        self.exists = exists
        self.backend = backend
    }
}

private struct FailResponse: Encodable {
    let ok: Bool
    let error: String
    let message: String

    init(error: String, message: String) {
        self.ok = false
        self.error = error
        self.message = message
    }
}

private func encode<T: Encodable>(_ response: T) -> Data {
    if let data = try? JSONEncoder().encode(response) {
        return data
    }
    // Encoding our fixed shapes cannot fail in practice; if it ever did,
    // report a structured failure without any value bytes.
    return Data("{\"ok\":false,\"error\":\"other\",\"message\":\"response encode failed\"}".utf8)
}

private func handle(_ request: Request) -> Data {
    let op = request.op ?? ""
    let name = request.name ?? ""
    do {
        switch op {
        case "set":
            try set(name, request.value ?? "")
            return encode(OkResponse())
        case "get":
            return encode(OkResponse(value: try get(name).expose()))
        case "delete":
            try delete(name)
            return encode(OkResponse())
        case "exists":
            return encode(OkResponse(exists: try exists(name)))
        case "backend":
            return encode(OkResponse(backend: try backendName()))
        default:
            return encode(FailResponse(
                error: KylinKeystoreCode.invalidArg, message: "unknown op: \(op)"))
        }
    } catch let failure as KylinKeystoreError {
        return encode(FailResponse(error: failure.code, message: failure.description))
    } catch {
        return encode(FailResponse(
            error: KylinKeystoreCode.other, message: String(describing: error)))
    }
}

while let line = readLine(strippingNewline: true) {
    let text = line.trimmingCharacters(in: .whitespaces)
    if text.isEmpty { continue }
    let response: Data
    if let payload = text.data(using: .utf8),
       let request = try? JSONDecoder().decode(Request.self, from: payload) {
        response = handle(request)
    } else {
        response = encode(FailResponse(
            error: KylinKeystoreCode.invalidArg, message: "invalid request"))
    }
    var output = response
    output.append(0x0A)
    FileHandle.standardOutput.write(output)
}
