import AppKit
import ApplicationServices

public struct Snapshot: Equatable {
    public var app: String
    public var bundleId: String
    public var title: String?
    public var url: String?
    public var idleSeconds: Double

    public init(app: String, bundleId: String, title: String? = nil, url: String? = nil, idleSeconds: Double = 0) {
        self.app = app
        self.bundleId = bundleId
        self.title = title
        self.url = url
        self.idleSeconds = idleSeconds
    }
}

public protocol ContextSource {
    func snapshot() -> Snapshot?
}

/// S0 from the system: frontmost app (NSWorkspace), focused window title (Accessibility, only if granted),
/// idle seconds (CGEventSource). Browser URL is not read in v1.
public final class SystemContextSource: ContextSource {
    public init() {}

    public func snapshot() -> Snapshot? {
        guard let app = NSWorkspace.shared.frontmostApplication, let bundle = app.bundleIdentifier else { return nil }
        var title: String?
        if AXIsProcessTrusted() {
            let ax = AXUIElementCreateApplication(app.processIdentifier)
            var win: CFTypeRef?
            if AXUIElementCopyAttributeValue(ax, kAXFocusedWindowAttribute as CFString, &win) == .success,
               let w = win, CFGetTypeID(w) == AXUIElementGetTypeID() {
                var t: CFTypeRef?
                if AXUIElementCopyAttributeValue(w as! AXUIElement, kAXTitleAttribute as CFString, &t) == .success {
                    title = t as? String
                }
            }
        }
        let anyInput = CGEventType(rawValue: ~0)!
        let idle = CGEventSource.secondsSinceLastEventType(.combinedSessionState, eventType: anyInput)
        return Snapshot(app: app.localizedName ?? bundle, bundleId: bundle, title: title, idleSeconds: idle)
    }
}
