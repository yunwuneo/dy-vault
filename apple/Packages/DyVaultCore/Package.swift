// swift-tools-version: 6.2
import PackageDescription

let package = Package(
    name: "DyVaultCore",
    defaultLocalization: "zh-Hans",
    platforms: [.iOS(.v26), .macOS(.v26)],
    products: [.library(name: "DyVaultCore", targets: ["DyVaultCore"])],
    targets: [
        .target(name: "DyVaultCore"),
        .testTarget(name: "DyVaultCoreTests", dependencies: ["DyVaultCore"]),
    ],
    swiftLanguageModes: [.v6]
)
