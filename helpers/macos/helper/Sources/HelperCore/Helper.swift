import Foundation

public enum Channel: String {
    case read, act
}

/// Method dispatch for both channels. Thread-safe: the read and act channels are served on separate threads.
public final class Helper {
    public static let version = "0.1.0"
    /// SEN-001: the helper itself refuses methods on the wrong channel, even though core never holds the act fd.
    public static let readMethods: Set<String> = ["context.now", "eventkit.read", "helper.status"]
    public static let actMethods: Set<String> = [
        "eventkit.write", "eventkit.read", "senses.pause", "senses.resume", "helper.configure", "helper.status",
        "tcc.self_test",
    ]

    let context: ContextSource
    let calendar: CalendarStore
    let tcc: () -> [String: String]
    let lock = NSLock()
    public private(set) var paused = false
    public private(set) var denylist: Denylist
    var scrubber: Scrubber
    var extraPatterns: [String] = []
    var denylistActive = false
    var lastKey: [String]?
    var lastPush: Date?

    public init(context: ContextSource, calendar: CalendarStore, tcc: @escaping () -> [String: String],
                denylist: Denylist = .defaults) {
        self.context = context
        self.calendar = calendar
        self.tcc = tcc
        self.denylist = denylist
        scrubber = try! Scrubber()
    }

    public func handle(_ ch: Channel, _ method: String, _ p: [String: Any]) throws -> [String: Any] {
        guard (ch == .read ? Self.readMethods : Self.actMethods).contains(method) else {
            throw HelperError("policy.denied", "\(method) is not allowed on the \(ch.rawValue) channel (SEN-001)")
        }
        switch method {
        case "context.now":
            return ["event": currentEvent() ?? NSNull()]
        case "eventkit.read":
            return try calendar.read(p)
        case "eventkit.write":
            return try calendar.write(try WriteOp.parse(p))
        case "senses.pause":
            withLock { paused = true }
            return ["paused": true]
        case "senses.resume":
            withLock { paused = false; lastKey = nil }
            return ["paused": false]
        case "helper.configure":
            return try configure(p)
        case "helper.status":
            var s: [String: Any] = ["version": Self.version, "senses": withLock { paused } ? "paused" : "on"]
            if ch == .act {  // which-app-is-denied stays out of the read channel (SEN-002)
                s["denylist_active"] = withLock { denylistActive }
                s["tcc"] = tcc()
            }
            return s
        case "tcc.self_test":
            return tcc()
        default:
            throw HelperError("policy.denied", "unknown method \(method)")
        }
    }

    func configure(_ p: [String: Any]) throws -> [String: Any] {
        let apps = p["denylist_apps"] as? [String] ?? Array(denylist.apps)
        let urls = p["denylist_url_patterns"] as? [String] ?? denylist.urlPatterns
        let extra = p["scrub_extra_patterns"] as? [String] ?? []
        let s: Scrubber
        do { s = try Scrubber(extra: extraPatterns + extra) } catch {
            throw HelperError("schema.invalid", "a scrub pattern does not compile")
        }
        withLock {
            denylist = Denylist(apps: Set(apps), urlPatterns: urls)
            extraPatterns += extra  // add-only (SEN-022): built-ins can never be removed
            scrubber = s
        }
        return ["ok": true, "denylist_apps": apps.count, "scrub_patterns": Scrubber.builtinPatterns.count
            + extraPatterns.count]
    }

    /// S0 event, or nil when paused, nothing is frontmost, or the frontmost app/URL is denylisted.
    public func currentEvent(now: Date = Date()) -> [String: Any]? {
        let (isPaused, deny, scrub) = withLock { (paused, denylist, scrubber) }
        guard !isPaused, let s = context.snapshot() else { return nil }
        let denied = deny.denies(bundleId: s.bundleId, url: s.url)
        withLock { denylistActive = denied }
        if denied { return nil }
        var redactions = 0
        var e: [String: Any] = ["ts": iso(now), "app": String(s.app.prefix(120)),
                                "bundle_id": String(s.bundleId.prefix(160)),
                                "idle_s": Int(s.idleSeconds), "idle": s.idleSeconds >= 60]
        if let t = s.title {
            let r = scrub.scrub(t)
            e["title"] = String(r.text.prefix(300))
            redactions += r.count
        }
        if let u = s.url {
            let r = scrub.scrub(u)
            e["url"] = String(r.text.prefix(2000))
            redactions += r.count
        }
        e["redactions"] = redactions
        return e
    }

    /// SEN-003: an event to push when app/title/url changed, at most one per second.
    public func pollForPush(now: Date = Date()) -> [String: Any]? {
        guard let e = currentEvent(now: now) else { return nil }
        let key = [e["bundle_id"], e["title"], e["url"]].map { ($0 as? String) ?? "" }
        return withLock {
            guard key != lastKey, lastPush.map({ now.timeIntervalSince($0) >= 1 }) ?? true else { return nil }
            lastKey = key
            lastPush = now
            return e
        }
    }

    func withLock<T>(_ f: () -> T) -> T {
        lock.lock()
        defer { lock.unlock() }
        return f()
    }
}
