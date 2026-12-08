import ApplicationServices
import CoreGraphics
import EventKit

/// Per-permission status the helper reports at start and on `tcc.self_test` (spec/05 §6). Never prompts.
public enum TCC {
    static func ek(_ type: EKEntityType) -> String {
        switch EKEventStore.authorizationStatus(for: type) {
        case .fullAccess: return "granted"
        case .writeOnly: return "write_only"
        case .denied: return "denied"
        case .restricted: return "restricted"
        case .notDetermined: return "not_determined"
        default: return "unknown"
        }
    }

    public static func selfTest() -> [String: String] {
        ["calendars": ek(.event), "reminders": ek(.reminder),
         "accessibility": AXIsProcessTrusted() ? "granted" : "not_granted",
         "screen_recording": CGPreflightScreenCaptureAccess() ? "granted" : "not_granted"]
    }

    /// Adam's one-time grant (`face-helper --request-permissions`): shows the macOS prompts. Never called by the
    /// kernel or core.
    public static func request() {
        let store = EKEventStore()
        let group = DispatchGroup()
        group.enter()
        store.requestFullAccessToEvents { _, _ in group.leave() }
        group.enter()
        store.requestFullAccessToReminders { _, _ in group.leave() }
        _ = group.wait(timeout: .now() + 120)
        _ = AXIsProcessTrustedWithOptions([kAXTrustedCheckOptionPrompt.takeUnretainedValue() as String: true]
            as CFDictionary)
        _ = CGRequestScreenCaptureAccess()
    }
}
