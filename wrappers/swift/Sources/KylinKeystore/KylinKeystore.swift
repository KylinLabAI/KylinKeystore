import Foundation
#if canImport(Darwin)
import Darwin
#elseif canImport(Glibc)
import Glibc
#endif

// KylinKeystore Swift binding — pure Swift over the C-ABI core.
//
// This module is THIN: it loads the prebuilt core library at RUNTIME, calls
// the C ABI declared in `core/include/kylinkeystore.h` (function-pointer
// types below mirror that header; it is the single cross-language contract),
// and copies the caller-owned output buffer into a Swift value. No storage
// logic, no rules — the Rust core is the only layer that talks to the OS
// keystore.
//
// Library resolution uses only app-owned bundle paths relative to this source
// file, the bundle executable and their ancestors:
// `build/<platform>/<config>/{lib,bin}`, `lib/`, `bin/` and `stage/core/lib`.
// An explicit call-site path passed to `setLibraryPath(_:)` is exclusive. No
// module-location environment variable, bare name or global system-library
// search path is consulted.
//
// Secret values are returned as a redacted `Secret` whose `expose()` is the
// only reader; `description` / `debugDescription` render `****`.
//
// Platform support: macOS and Linux load via `dlopen`/`dlsym`. iOS links the
// core statically (the slice ships `libkylinkeystore.a` / an `.xcframework`):
// `dlopen` does not exist for app code there, so the symbols are referenced
// directly through the app's bridging header. Windows (Swift) is intentionally
// a fail-closed stub: this repo's dev host has no Swift toolchain, so WinSDK
// interop could not be compiled or reviewed against a real environment — a
// clear `backend_unavailable` beats unverifiable code. See README.md.

// MARK: - Stable error codes (shared with every KylinKeystore wrapper)

public enum KylinKeystoreCode {
    public static let invalidArg = "invalid_arg"
    public static let invalidUtf8 = "invalid_utf8"
    public static let notFound = "not_found"
    public static let bufferTooSmall = "buffer_too_small"
    public static let backendUnavailable = "backend_unavailable"
    public static let accessDenied = "access_denied"
    public static let notUtf8 = "not_utf8"
    public static let other = "other"
}

/// A wrapper-level failure with a stable, language-neutral `code`.
///
/// `detail` is the core's thread-local last-error text, which names the
/// secret and the failure kind — never a secret value.
public struct KylinKeystoreError: Error, CustomStringConvertible {
    public let code: String
    public let op: String
    public let detail: String

    public init(code: String, op: String, detail: String = "") {
        self.code = code
        self.op = op
        self.detail = detail
    }

    public var description: String {
        var message = "kylinkeystore \(op): \(code)"
        if !detail.isEmpty { message += ": \(detail)" }
        return message
    }
}

/// A secret value read from the OS keystore. The value has no accessor other
/// than `expose()`; every textual rendering masks it and the type conforms to
/// no serialization surface.
public final class Secret {
    private let value: String

    init(value: String) {
        self.value = value
    }

    /// The secret value. Never log, serialize, or print it.
    public func expose() -> String { value }

    public var isEmpty: Bool { value.isEmpty }
}

extension Secret: CustomStringConvertible {
    public var description: String { "****" }
}

extension Secret: CustomDebugStringConvertible {
    public var debugDescription: String { "****" }
}

// MARK: - C ABI (core/include/kylinkeystore.h)

private typealias SetFn = @convention(c) (
    UnsafePointer<CChar>?, UnsafePointer<CChar>?
) -> Int32

private typealias GetFn = @convention(c) (
    UnsafePointer<CChar>?, UnsafeMutablePointer<CChar>?, Int, UnsafeMutablePointer<Int>?
) -> Int32

/// `kylinkeystore_delete` and `kylinkeystore_exists` (exists negates errors).
private typealias SimpleFn = @convention(c) (UnsafePointer<CChar>?) -> Int32

/// `kylinkeystore_backend_name` and `kylinkeystore_last_error`.
private typealias TextFn = @convention(c) (UnsafeMutablePointer<CChar>?, Int) -> Int32

private struct Api {
    let set: SetFn
    let get: GetFn
    let delete: SimpleFn
    let exists: SimpleFn
    let backendName: TextFn
    let lastError: TextFn
}

// C-ABI return codes (core/include/kylinkeystore.h).
private let cOk: Int32 = 0
private let cErrBufferTooSmall: Int32 = 4

// The get() output buffer starts here and doubles up to maxBufferBytes when
// the core reports KYLINKEYSTORE_ERR_BUFFER_TOO_SMALL. No real secret is 16 MiB.
private let initialBuffer = 1024
private let maxBufferBytes = 16 << 20

private func codeName(_ code: Int32) -> String {
    switch code {
    case 1: return KylinKeystoreCode.invalidArg
    case 2: return KylinKeystoreCode.invalidUtf8
    case 3: return KylinKeystoreCode.notFound
    case 4: return KylinKeystoreCode.bufferTooSmall
    case 5: return KylinKeystoreCode.backendUnavailable
    case 6: return KylinKeystoreCode.accessDenied
    case 7: return KylinKeystoreCode.notUtf8
    default: return KylinKeystoreCode.other
    }
}

// MARK: - Library resolution and loading

// Opaque loader handle: `dlopen` returns one directly; the Windows stub
// (below) never produces a handle but keeps one shared code shape.
private typealias LibraryHandle = UnsafeMutableRawPointer

private let stateLock = NSLock()
private var loadedApi: Api?
private var openFailure: String?

private func libraryFileName() -> String {
    #if os(Windows)
    return "kylinkeystore.dll"
    #elseif os(Linux)
    return "libkylinkeystore.so"
    #else
    return "libkylinkeystore.dylib"
    #endif
}

private func isFile(_ path: String) -> Bool {
    var isDirectory: ObjCBool = false
    guard FileManager.default.fileExists(atPath: path, isDirectory: &isDirectory) else {
        return false
    }
    return !isDirectory.boolValue
}

private var explicitLibraryPath: String?

/// Set an exclusive call-site path. A wrong path never falls back.
public func setLibraryPath(_ path: String) {
    stateLock.lock()
    defer { stateLock.unlock() }
    explicitLibraryPath = path
    loadedApi = nil
    openFailure = nil
}

private func bundleRoots() -> [URL] {
    var roots: [URL] = []
    func addAncestors(_ start: URL) {
        var current = start
        for _ in 0..<8 {
            if !roots.contains(current) { roots.append(current) }
            let parent = current.deletingLastPathComponent()
            if parent.path == current.path { break }
            current = parent
        }
    }
    addAncestors(URL(fileURLWithPath: #filePath).deletingLastPathComponent())
    if let executable = Bundle.main.executableURL {
        addAncestors(executable.deletingLastPathComponent())
    }
    return roots
}

private func resolveLibraryPath() throws -> String {
    #if os(iOS)
    return "static-link"
    #elseif os(Windows)
    return "unsupported-windows"
    #else
    let name = libraryFileName()
    if let explicit = explicitLibraryPath, !explicit.isEmpty {
        let candidate = URL(fileURLWithPath: explicit).standardizedFileURL.path
        if !isFile(candidate) {
            throw KylinKeystoreError(
                code: KylinKeystoreCode.backendUnavailable, op: "load",
                detail: "native module kylinkeystore-core (\(name)) not found at explicit path "
                    + candidate + "; no fallback is attempted")
        }
        return candidate
    }
    var searched: [String] = []
    for root in bundleRoots() {
        let build = root.appendingPathComponent("build")
        if let platforms = try? FileManager.default.contentsOfDirectory(atPath: build.path) {
            for platform in platforms {
                let platformURL = build.appendingPathComponent(platform)
                var isDirectory: ObjCBool = false
                guard FileManager.default.fileExists(atPath: platformURL.path,
                                                     isDirectory: &isDirectory),
                      isDirectory.boolValue else { continue }
                if let configs = try? FileManager.default.contentsOfDirectory(atPath: platformURL.path) {
                    for config in configs {
                        let configURL = platformURL.appendingPathComponent(config)
                        var configIsDirectory: ObjCBool = false
                        guard FileManager.default.fileExists(atPath: configURL.path,
                                                             isDirectory: &configIsDirectory),
                              configIsDirectory.boolValue else { continue }
                        for sub in ["lib", "bin"] {
                            searched.append(configURL.appendingPathComponent(sub)
                                .appendingPathComponent(name).path)
                        }
                    }
                }
            }
        }
        for sub in ["lib", "bin", "stage/core/lib"] {
            searched.append(root.appendingPathComponent(sub).appendingPathComponent(name).path)
        }
    }
    for candidate in Array(Set(searched)) {
        if isFile(candidate) { return candidate }
    }
    throw KylinKeystoreError(
        code: KylinKeystoreCode.backendUnavailable, op: "load",
        detail: "native module kylinkeystore-core (\(name)) is missing from the app-owned bundle. "
            + "Stage it with 'swift build' through scripts/build.py or pass an explicit path to "
            + "setLibraryPath; no environment or global system-library fallback is attempted. "
            + "Searched: \(Array(Set(searched)).joined(separator: ", "))")
    #endif
}

private func platformLoad(_ path: String) -> (handle: LibraryHandle?, error: String?) {
    #if os(Windows)
    return (nil, "load \(path): the Swift wrapper does not support Windows yet — "
            + "use another binding, or contribute a reviewed WinSDK loader")
    #elseif os(iOS)
    // The iOS slice is a static library linked into the app. The sentinel handle
    // selects the direct-symbol path in `platformSymbol`.
    return (staticLinkedHandle, nil)
    #else
    let handle = path.withCString { cPath -> LibraryHandle? in
        dlopen(cPath, RTLD_NOW | RTLD_LOCAL)
    }
    guard let loaded = handle else {
        let detail = dlerror().map { String(cString: $0) } ?? "dlopen failed"
        return (nil, "load \(path): \(detail)")
    }
    return (loaded, nil)
    #endif
}

#if os(iOS)
/// Non-dlopen handle standing for "the core is statically linked".
private let staticLinkedHandle = UnsafeMutableRawPointer(bitPattern: 1)!
#endif

private func platformSymbol(_ handle: LibraryHandle, _ name: String) -> UnsafeMutableRawPointer? {
    #if os(Windows)
    return nil
    #elseif os(iOS)
    // The bridging header imports `core/include/kylinkeystore.h`, so each C
    // function is a directly addressable symbol. It must be typed as a C
    // function pointer first: a plain Swift reference to the imported function
    // is a 16-byte function value, and bit-casting that to a pointer traps at
    // runtime ("different sizes").
    switch name {
    case "kylinkeystore_set":
        let function: SetFn = kylinkeystore_set
        return unsafeBitCast(function, to: UnsafeMutableRawPointer.self)
    case "kylinkeystore_get":
        let function: GetFn = kylinkeystore_get
        return unsafeBitCast(function, to: UnsafeMutableRawPointer.self)
    case "kylinkeystore_delete":
        let function: SimpleFn = kylinkeystore_delete
        return unsafeBitCast(function, to: UnsafeMutableRawPointer.self)
    case "kylinkeystore_exists":
        let function: SimpleFn = kylinkeystore_exists
        return unsafeBitCast(function, to: UnsafeMutableRawPointer.self)
    case "kylinkeystore_backend_name":
        let function: TextFn = kylinkeystore_backend_name
        return unsafeBitCast(function, to: UnsafeMutableRawPointer.self)
    case "kylinkeystore_last_error":
        let function: TextFn = kylinkeystore_last_error
        return unsafeBitCast(function, to: UnsafeMutableRawPointer.self)
    default:
        return nil
    }
    #else
    return name.withCString { dlsym(handle, $0) }
    #endif
}

private func platformClose(_ handle: LibraryHandle) {
    #if !os(Windows) && !os(iOS)
    dlclose(handle)
    #endif
    #if os(iOS)
    _ = handle // statically linked: nothing to close
    #endif
}

private func load() throws -> Api {
    stateLock.lock()
    defer { stateLock.unlock() }
    if let ready = loadedApi { return ready }
    if let failure = openFailure {
        throw KylinKeystoreError(
            code: KylinKeystoreCode.backendUnavailable, op: "load", detail: failure)
    }
    let path: String
    do {
        path = try resolveLibraryPath()
    } catch let error as KylinKeystoreError {
        openFailure = error.detail
        throw error
    }
    let (handle, failure) = platformLoad(path)
    guard let loaded = handle else {
        // Fail closed for the whole process; every later call reports the
        // same backend_unavailable (matches every other wrapper).
        let message = failure ?? "load \(path): unknown loader failure"
        openFailure = message
        throw KylinKeystoreError(
            code: KylinKeystoreCode.backendUnavailable, op: "load", detail: message)
    }
    guard
        let setSym = platformSymbol(loaded, "kylinkeystore_set"),
        let getSym = platformSymbol(loaded, "kylinkeystore_get"),
        let deleteSym = platformSymbol(loaded, "kylinkeystore_delete"),
        let existsSym = platformSymbol(loaded, "kylinkeystore_exists"),
        let backendSym = platformSymbol(loaded, "kylinkeystore_backend_name"),
        let lastErrorSym = platformSymbol(loaded, "kylinkeystore_last_error")
    else {
        platformClose(loaded)
        let message = "load \(path): required symbol missing"
        openFailure = message
        throw KylinKeystoreError(
            code: KylinKeystoreCode.backendUnavailable, op: "load", detail: message)
    }
    let ready = Api(
        set: unsafeBitCast(setSym, to: SetFn.self),
        get: unsafeBitCast(getSym, to: GetFn.self),
        delete: unsafeBitCast(deleteSym, to: SimpleFn.self),
        exists: unsafeBitCast(existsSym, to: SimpleFn.self),
        backendName: unsafeBitCast(backendSym, to: TextFn.self),
        lastError: unsafeBitCast(lastErrorSym, to: TextFn.self)
    )
    loadedApi = ready
    return ready
}

// MARK: - Helpers

/// Encode an argument the C ABI can carry: `withCString` would silently
/// truncate at an embedded NUL, so it is rejected before the keystore is
/// touched. Swift strings are sequences of well-formed Unicode scalars — a
/// lone surrogate cannot exist — so the `invalid_utf8` input guard other
/// wrappers carry has no Swift counterpart (documented in README.md).
private func encode(_ text: String, op: String) throws -> String {
    if text.contains("\0") {
        throw KylinKeystoreError(
            code: KylinKeystoreCode.invalidArg, op: op, detail: "embedded NUL byte")
    }
    return text
}

/// Fetch the thread-local detail text after a failed call on this thread.
/// The text never contains a secret value (core contract).
private func lastErrorDetail(_ api: Api) -> String {
    var buffer = [CChar](repeating: 0, count: 512)
    let code = buffer.withUnsafeMutableBufferPointer {
        api.lastError($0.baseAddress, 512)
    }
    guard code == cOk else { return "" }
    return buffer.withUnsafeBufferPointer { pointer -> String in
        guard let base = pointer.baseAddress else { return "" }
        return String(cString: base)
    }
}

private func ksError(code: Int32, op: String, api: Api) -> KylinKeystoreError {
    KylinKeystoreError(code: codeName(code), op: op, detail: lastErrorDetail(api))
}

// MARK: - API

/// Store (or overwrite) `value` under `name`.
public func set(_ name: String, _ value: String) throws {
    let safeName = try encode(name, op: "set")
    let safeValue = try encode(value, op: "set")
    let api = try load()
    let code = safeName.withCString { namePtr in
        safeValue.withCString { valuePtr in api.set(namePtr, valuePtr) }
    }
    if code != cOk { throw ksError(code: code, op: "set", api: api) }
}

/// Read the secret stored under `name`.
///
/// Throws `KylinKeystoreError` with `code == "not_found"` when the entry does
/// not exist.
public func get(_ name: String) throws -> Secret {
    let safeName = try encode(name, op: "get")
    let api = try load()
    var capacity = initialBuffer
    while true {
        var valueData: Data?
        let code: Int32 = safeName.withCString { namePtr in
            let buffer = UnsafeMutablePointer<CChar>.allocate(capacity: capacity)
            buffer.initialize(repeating: 0, count: capacity)
            let lengthPointer = UnsafeMutablePointer<Int>.allocate(capacity: 1)
            lengthPointer.initialize(to: 0)
            defer {
                // Wipe before free: this buffer held value bytes.
                buffer.update(repeating: 0, count: capacity)
                buffer.deallocate()
                lengthPointer.deallocate()
            }
            let result = api.get(namePtr, buffer, capacity, lengthPointer)
            if result == cOk {
                valueData = Data(bytes: buffer, count: lengthPointer.pointee)
            }
            return result
        }
        if code == cOk {
            guard let data = valueData, let text = String(data: data, encoding: .utf8) else {
                throw KylinKeystoreError(
                    code: KylinKeystoreCode.notUtf8, op: "get", detail: lastErrorDetail(api))
            }
            return Secret(value: text)
        }
        if code != cErrBufferTooSmall || capacity >= maxBufferBytes {
            throw ksError(code: code, op: "get", api: api)
        }
        capacity = min(capacity * 2, maxBufferBytes)
    }
}

/// Delete the secret stored under `name`. A missing entry is not an error.
public func delete(_ name: String) throws {
    let safeName = try encode(name, op: "delete")
    let api = try load()
    let code = safeName.withCString { api.delete($0) }
    if code != cOk { throw ksError(code: code, op: "delete", api: api) }
}

/// Whether `name` is stored in the keystore.
public func exists(_ name: String) throws -> Bool {
    let safeName = try encode(name, op: "exists")
    let api = try load()
    let result = safeName.withCString { api.exists($0) }
    if result == 1 { return true }
    if result == 0 { return false }
    // The core returns a NEGATED error code for keystore failures.
    throw ksError(code: -result, op: "exists", api: api)
}

/// The backend identifier, e.g. `"os-keystore"`.
public func backendName() throws -> String {
    let api = try load()
    var capacity = 64
    while true {
        var buffer = [CChar](repeating: 0, count: capacity)
        let code = buffer.withUnsafeMutableBufferPointer {
            api.backendName($0.baseAddress, capacity)
        }
        if code == cOk {
            let text = buffer.withUnsafeBufferPointer { pointer -> String in
                guard let base = pointer.baseAddress else { return "" }
                return String(cString: base)
            }
            for index in buffer.indices { buffer[index] = 0 }
            return text
        }
        if code != cErrBufferTooSmall || capacity >= 4096 {
            throw ksError(code: code, op: "backendName", api: api)
        }
        for index in buffer.indices { buffer[index] = 0 }
        capacity *= 2
    }
}
