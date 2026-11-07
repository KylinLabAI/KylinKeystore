// swift-tools-version: 5.9
// Sample package: `sampleMacSwiftTest`.
//
// Build input: the Swift wrapper sources (`../../../wrappers/swift`) + the
// packaged core slice loaded at run time (KYLINKEYSTORE_LIB), never `core/src`.
import PackageDescription

let package = Package(
    name: "sampleMacSwiftTest",
    dependencies: [
        .package(path: "../../../wrappers/swift"),
    ],
    targets: [
        .executableTarget(
            name: "sampleMacSwiftTest",
            dependencies: [
                .product(name: "KylinKeystore", package: "KylinKeystore"),
            ]
        ),
    ]
)
