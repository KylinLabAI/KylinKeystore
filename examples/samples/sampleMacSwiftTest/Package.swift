// swift-tools-version: 5.9
// Sample package: `sampleMacSwiftTest`.
//
// Build input: the Swift wrapper sources (`../../../wrappers/swift`) + the
// packaged core slice loaded at run time (KYLINKEYSTORE_LIB), never `core/src`.
import PackageDescription

let package = Package(
    name: "sampleMacSwiftTest",
    dependencies: [
        // A LOCAL path dependency is identified by its directory basename
        // (`../../../wrappers/swift` -> "swift"), NOT by the manifest `name:`
        // ("KylinKeystore"). The product below is still named KylinKeystore.
        .package(path: "../../../wrappers/swift"),
    ],
    targets: [
        .executableTarget(
            name: "sampleMacSwiftTest",
            dependencies: [
                .product(name: "KylinKeystore", package: "swift"),
            ]
        ),
    ]
)
