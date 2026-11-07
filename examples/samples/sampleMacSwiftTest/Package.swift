// swift-tools-version: 5.9
// sampleMacSwiftTest — SPM package for the thin Swift CLI sample.
//
// The wrapper (wrappers/swift) loads the packaged core library at runtime, so
// this package links nothing but the wrapper module. Build artifacts stay out
// of the repo via `swift build --scratch-path` (see README.md).
import PackageDescription

let package = Package(
    name: "sampleMacSwiftTest",
    platforms: [
        // CryptoKit (SHA-256 for the CLI digest) is available on macOS 10.15+;
        // this package pins .v12 as its supported floor.
        .macOS(.v12),
    ],
    dependencies: [
        .package(path: "../../../wrappers/swift"),
    ],
    targets: [
        .executableTarget(
            name: "sample",
            dependencies: [
                // Path dependencies are identified by their directory name.
                .product(name: "KylinKeystore", package: "swift"),
            ],
            path: "Sources/sample"
        ),
    ]
)
