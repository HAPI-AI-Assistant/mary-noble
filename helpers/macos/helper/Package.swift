// swift-tools-version:5.9
import PackageDescription

// face-helper (Zone 0): holds the TCC grants; read channel for core, act channel for the kernel (spec/05 §3.1).
let package = Package(
    name: "face-helper",
    platforms: [.macOS(.v14)],
    targets: [
        .target(
            name: "HelperCore",
            linkerSettings: [.linkedFramework("EventKit"), .linkedFramework("AppKit"),
                             .linkedFramework("ApplicationServices")]),
        .executableTarget(name: "face-helper", dependencies: ["HelperCore"]),
        .testTarget(name: "HelperCoreTests", dependencies: ["HelperCore"]),
    ]
)
