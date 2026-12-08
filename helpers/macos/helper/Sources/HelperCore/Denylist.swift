import Foundation

/// SEN-002: denied apps/URLs never leave the helper — not even the fact of which app it was.
public struct Denylist: Equatable {
    public var apps: Set<String>
    public var urlPatterns: [String]

    /// spec/01 §8 policy defaults, used until the kernel configures the helper from policy.
    public static let defaults = Denylist(
        apps: ["com.1password.1password", "com.agilebits.onepassword7", "com.apple.keychainaccess"],
        urlPatterns: ["*bank*", "*paypal*"])

    public init(apps: Set<String>, urlPatterns: [String]) {
        self.apps = apps
        self.urlPatterns = urlPatterns
    }

    public func denies(bundleId: String?, url: String?) -> Bool {
        if let b = bundleId, apps.contains(b) { return true }
        guard let u = url else { return false }
        return urlPatterns.contains { fnmatch($0, u, FNM_CASEFOLD) == 0 }
    }
}
