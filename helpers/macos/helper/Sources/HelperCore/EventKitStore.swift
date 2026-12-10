import EventKit
import Foundation

public protocol CalendarStore {
    func read(_ p: [String: Any]) throws -> [String: Any]
    func write(_ op: WriteOp) throws -> [String: Any]
}

/// A validated `eventkit.write` request (spec/05 §3.5: dates parse, fields present). Pure, so it is unit-tested.
public enum WriteOp: Equatable {
    case createEvent(calendar: String, title: String, start: Date, end: Date, allDay: Bool, notes: String?,
                     location: String?)
    case moveEvent(id: String, start: Date, end: Date)
    case deleteEvent(id: String)
    case createReminder(list: String, title: String, due: Date?)
    case completeReminder(id: String, completed: Bool)
    case deleteReminder(id: String)

    public static func parse(_ p: [String: Any]) throws -> WriteOp {
        func str(_ k: String, max: Int = 300) throws -> String {
            guard let v = p[k] as? String, !v.isEmpty, v.count <= max else {
                throw HelperError("schema.invalid", "\(k) must be a non-empty string ≤ \(max) chars")
            }
            return v
        }
        func date(_ k: String) throws -> Date {
            guard let v = p[k] as? String, let d = parseDate(v) else {
                throw HelperError("schema.invalid", "\(k) must be an ISO-8601 timestamp with offset")
            }
            return d
        }
        func range() throws -> (Date, Date) {
            let (s, e) = (try date("start"), try date("end"))
            guard e > s else { throw HelperError("schema.invalid", "end must be after start") }
            return (s, e)
        }
        switch p["op"] as? String {
        case "create_event":
            let (s, e) = try range()
            return .createEvent(calendar: try str("calendar", max: 120), title: try str("title"), start: s, end: e,
                                allDay: p["all_day"] as? Bool ?? false, notes: p["notes"] as? String,
                                location: p["location"] as? String)
        case "move_event":
            let (s, e) = try range()
            return .moveEvent(id: try str("id", max: 512), start: s, end: e)
        case "delete_event": return .deleteEvent(id: try str("id", max: 512))
        case "create_reminder":
            return .createReminder(list: try str("list", max: 120), title: try str("title"),
                                   due: p["due"] == nil ? nil : try date("due"))
        case "complete_reminder":
            return .completeReminder(id: try str("id", max: 512), completed: p["completed"] as? Bool ?? true)
        case "delete_reminder": return .deleteReminder(id: try str("id", max: 512))
        default: throw HelperError("schema.invalid", "unknown eventkit.write op")
        }
    }

    public static func parseDate(_ s: String) -> Date? {
        let f = ISO8601DateFormatter()
        f.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
        if let d = f.date(from: s) { return d }
        f.formatOptions = [.withInternetDateTime]
        return f.date(from: s)
    }
}

func iso(_ d: Date?) -> Any {
    guard let d else { return NSNull() }
    let f = ISO8601DateFormatter()
    f.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
    return f.string(from: d)
}

func eventJSON(_ ev: EKEvent) -> [String: Any] {
    ["id": ev.eventIdentifier ?? "", "calendar": ev.calendar.title, "title": ev.title ?? "",
     "start": iso(ev.startDate), "end": iso(ev.endDate), "all_day": ev.isAllDay,
     "location": ev.location ?? NSNull(), "has_invitees": !(ev.attendees ?? []).isEmpty]
}

/// Real EventKit. Every call checks the TCC grant first and fails `tcc.denied` without it (spec/05 §6).
public final class EventKitStore: CalendarStore {
    let store = EKEventStore()

    public init() {}

    func require(_ type: EKEntityType) throws {
        guard EKEventStore.authorizationStatus(for: type) == .fullAccess else {
            throw HelperError("tcc.denied", "\(type == .event ? "Calendars" : "Reminders") access not granted")
        }
    }

    func calendar(_ title: String, _ type: EKEntityType) throws -> EKCalendar {
        guard let c = store.calendars(for: type).first(where: { $0.title == title }) else {
            throw HelperError("schema.invalid", "no \(type == .event ? "calendar" : "list") named that")
        }
        guard c.allowsContentModifications else { throw HelperError("cap.failed", "that calendar is read-only") }
        return c
    }

    public func read(_ p: [String: Any]) throws -> [String: Any] {
        switch p["kind"] as? String {
        case "calendars":
            try require(.event)
            return ["calendars": store.calendars(for: .event).map {
                ["id": $0.calendarIdentifier, "title": $0.title, "writable": $0.allowsContentModifications]
            }]
        case "events":
            try require(.event)
            guard let s = (p["start"] as? String).flatMap(WriteOp.parseDate),
                  let e = (p["end"] as? String).flatMap(WriteOp.parseDate), e > s,
                  e.timeIntervalSince(s) <= 366 * 86400
            else { throw HelperError("schema.invalid", "start/end must be ISO-8601, end after start, ≤ 1 year") }
            let pred = store.predicateForEvents(withStart: s, end: e, calendars: nil)
            return ["events": store.events(matching: pred).map(eventJSON)]
        case "event":
            // DAT-111: single-event read for the kernel's escalation probe (CAP-T08).
            try require(.event)
            guard let id = p["id"] as? String, !id.isEmpty, id.count <= 512,
                  let ev = store.event(withIdentifier: id)
            else { throw HelperError("cap.failed", "no such event") }
            return ["event": eventJSON(ev)]
        case "reminders":
            try require(.reminder)
            let pred = store.predicateForIncompleteReminders(withDueDateStarting: nil, ending: nil, calendars: nil)
            let done = DispatchSemaphore(value: 0)
            var items: [EKReminder] = []
            store.fetchReminders(matching: pred) { r in
                items = r ?? []
                done.signal()
            }
            _ = done.wait(timeout: .now() + 10)
            return ["reminders": items.map { r -> [String: Any] in
                ["id": r.calendarItemIdentifier, "list": r.calendar.title, "title": r.title ?? "",
                 "due": iso(r.dueDateComponents?.date), "completed": r.isCompleted]
            }]
        default: throw HelperError("schema.invalid", "kind must be calendars|events|reminders")
        }
    }

    public func write(_ op: WriteOp) throws -> [String: Any] {
        switch op {
        case let .createEvent(cal, title, start, end, allDay, notes, location):
            try require(.event)
            let ev = EKEvent(eventStore: store)
            ev.calendar = try calendar(cal, .event)
            ev.title = title
            ev.startDate = start
            ev.endDate = end
            ev.isAllDay = allDay
            ev.notes = notes
            ev.location = location
            try store.save(ev, span: .thisEvent, commit: true)
            return ["id": ev.eventIdentifier ?? "", "created": true]
        case let .moveEvent(id, start, end):
            try require(.event)
            guard let ev = store.event(withIdentifier: id) else { throw HelperError("cap.failed", "no such event") }
            let before: [String: Any] = ["start": iso(ev.startDate), "end": iso(ev.endDate)]
            ev.startDate = start
            ev.endDate = end
            try store.save(ev, span: .thisEvent, commit: true)
            return ["id": id, "moved": true, "before": before]
        case let .deleteEvent(id):
            try require(.event)
            guard let ev = store.event(withIdentifier: id) else { throw HelperError("cap.failed", "no such event") }
            let snapshot: [String: Any] = ["calendar": ev.calendar.title, "title": ev.title ?? "",
                                           "start": iso(ev.startDate), "end": iso(ev.endDate),
                                           "all_day": ev.isAllDay, "notes": ev.notes ?? NSNull(),
                                           "location": ev.location ?? NSNull()]
            try store.remove(ev, span: .thisEvent, commit: true)
            return ["id": id, "deleted": true, "snapshot": snapshot]
        case let .createReminder(list, title, due):
            try require(.reminder)
            let r = EKReminder(eventStore: store)
            r.calendar = try calendar(list, .reminder)
            r.title = title
            if let due { r.dueDateComponents = Calendar.current.dateComponents(in: .current, from: due) }
            try store.save(r, commit: true)
            return ["id": r.calendarItemIdentifier, "created": true]
        case let .completeReminder(id, completed):
            try require(.reminder)
            guard let r = store.calendarItem(withIdentifier: id) as? EKReminder else {
                throw HelperError("cap.failed", "no such reminder")
            }
            let was = r.isCompleted
            r.isCompleted = completed
            try store.save(r, commit: true)
            return ["id": id, "completed": completed, "was_completed": was]
        case let .deleteReminder(id):
            try require(.reminder)
            guard let r = store.calendarItem(withIdentifier: id) as? EKReminder else {
                throw HelperError("cap.failed", "no such reminder")
            }
            try store.remove(r, commit: true)
            return ["id": id, "deleted": true]
        }
    }
}
