// swift-tools-version:5.9
import PackageDescription

let package = Package(
    name: "face-approver",
    platforms: [.macOS(.v14)],
    products: [.executable(name: "face-approver", targets: ["face-approver"])],
    targets: [
        .target(name: "ApproverCore"),
        .executableTarget(name: "face-approver", dependencies: ["ApproverCore"]),
        .testTarget(name: "ApproverCoreTests", dependencies: ["ApproverCore"]),
    ]
)
