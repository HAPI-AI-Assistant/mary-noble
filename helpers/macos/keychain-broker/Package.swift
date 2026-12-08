// swift-tools-version:5.9
import PackageDescription

// U12 spike, candidate B: a signed Swift binary that owns the Keychain items (ACL = this binary's code signature).
let package = Package(
    name: "face-keychain-broker",
    platforms: [.macOS(.v14)],
    targets: [.executableTarget(name: "face-keychain-broker", linkerSettings: [.linkedFramework("Security")])]
)
