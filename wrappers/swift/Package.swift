// swift-tools-version: 5.9
// KylinKeystore — Swift SDK (SPM package over the C-ABI core).
//
// Pure-Swift target: the core library is resolved and loaded at RUNTIME with
// the shared wrapper contract (KYLINKEYSTORE_LIB -> KYLINKEYSTORE_DIR ->
// target/{release,debug} walk-up -> bare OS-loader name), so this package
// carries no vendored header copy and links nothing at build time.
//
// NOTE: this host (Windows dev machine) has no swiftc — sources are delivered
// and documented, but `swift build` / `swift test` are deferred. See README.md.
import PackageDescription

let package = Package(
    name: "KylinKeystore",
    products: [
        .library(name: "KylinKeystore", targets: ["KylinKeystore"]),
        .executable(
            name: "kylinkeystore-conformance-runner",
            targets: ["KylinKeystoreConformanceRunner"]
        ),
    ],
    targets: [
        .target(
            name: "KylinKeystore",
            path: "Sources/KylinKeystore",
            linkerSettings: [
                // glibc < 2.34 keeps dlopen in libdl; link it where it may
                // exist separately (macOS keeps it in libSystem).
                .linkedLibrary("dl", .when(platforms: [.linux]))
            ]
        ),
        .executableTarget(
            name: "KylinKeystoreConformanceRunner",
            dependencies: ["KylinKeystore"],
            path: "Sources/KylinKeystoreConformanceRunner"
        ),
        .testTarget(
            name: "KylinKeystoreTests",
            dependencies: ["KylinKeystore"],
            path: "Tests/KylinKeystoreTests"
        ),
    ]
)
