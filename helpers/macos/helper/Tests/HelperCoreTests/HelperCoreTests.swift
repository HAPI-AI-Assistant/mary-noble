import XCTest
@testable import HelperCore

final class FakeContext: ContextSource {
    var current: Snapshot?
    init(_ s: Snapshot?) { current = s }
    func snapshot() -> Snapshot? { current }
}

final class FakeCalendar: CalendarStore {
    var writes: [WriteOp] = []
    func read(_ p: [String: Any]) throws -> [String: Any] { ["events": []] }
    func write(_ op: WriteOp) throws -> [String: Any] {
        writes.append(op)
        return ["id": "EK-\(writes.count)"]
    }
}

func makeHelper(_ s: Snapshot? = Snapshot(app: "Notes", bundleId: "com.apple.Notes", title: "Shopping"))
    -> (Helper, FakeContext, FakeCalendar)
{
    let ctx = FakeContext(s)
    let cal = FakeCalendar()
    return (Helper(context: ctx, calendar: cal, tcc: { ["calendars": "denied"] }), ctx, cal)
}

final class ScrubberTests: XCTestCase {
    func testSharedCorpus() throws {
        let corpus = URL(fileURLWithPath: #filePath)
            .deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
            .deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
            .appendingPathComponent("tests/fixtures/scrub_corpus.json")
        let cases = try JSONSerialization.jsonObject(with: Data(contentsOf: corpus)) as! [[String: Any]]
        XCTAssertGreaterThanOrEqual(cases.count, 10)
        let s = try Scrubber()
        for c in cases {
            let text = c["text"] as! String
            let (out, count) = s.scrub(text)
            for r in c["must_redact"] as! [String] { XCTAssertFalse(out.contains(r), "\(text) leaked \(r)") }
            for k in c["must_keep"] as! [String] { XCTAssertTrue(out.contains(k), "\(text) lost \(k)") }
            if let m = c["min_count"] as? Int { XCTAssertGreaterThanOrEqual(count, m, text) }
            if let m = c["max_count"] as? Int { XCTAssertLessThanOrEqual(count, m, text) }
        }
    }

    func testExtraPatternsOnlyAdd() throws {
        XCTAssertEqual(try Scrubber(extra: ["SYNTHETIC-\\d{4}"]).scrub("SYNTHETIC-1234 sk-test-4f9aB2cD8eF1gH3iJ5kL").count, 2)
    }
}

final class ChannelTests: XCTestCase {
    // SEN-T07 (unit half): act methods are refused on the read channel by the helper itself.
    func testReadChannelRefusesActMethods() {
        let (h, _, cal) = makeHelper()
        for m in ["eventkit.write", "senses.pause", "senses.resume", "helper.configure", "tcc.self_test"] {
            XCTAssertThrowsError(try h.handle(.read, m, ["op": "delete_event", "id": "x"])) { e in
                XCTAssertEqual((e as? HelperError)?.code, "policy.denied")
            }
        }
        XCTAssertTrue(cal.writes.isEmpty)
        XCTAssertThrowsError(try h.handle(.act, "context.now", [:]))  // context.now stays read-channel only
    }

    func testActChannelServesEventkitRead() throws {
        // spec/07 CAP-011: the kernel-only act channel routes both eventkit.read and .write for capabilities.
        let (h, _, _) = makeHelper()
        let out = try h.handle(.act, "eventkit.read", ["kind": "events", "start": "2026-01-01T00:00:00Z", "end": "2026-01-02T00:00:00Z"])
        XCTAssertNotNil(out["events"])
    }

    func testReadStatusHidesDenylistState() throws {
        let (h, _, _) = makeHelper()
        XCTAssertNil(try h.handle(.read, "helper.status", [:])["denylist_active"])
        XCTAssertNotNil(try h.handle(.act, "helper.status", [:])["denylist_active"])
    }
}

final class SensesTests: XCTestCase {
    // SEN-T05 (unit half): pause stops events; resume is act-only.
    func testPauseStopsEventsAndResumeIsActOnly() throws {
        let (h, _, _) = makeHelper()
        XCTAssertNotNil(h.currentEvent())
        _ = try h.handle(.act, "senses.pause", [:])
        XCTAssertNil(h.currentEvent())
        XCTAssertNil(h.pollForPush())
        XCTAssertThrowsError(try h.handle(.read, "senses.resume", [:]))
        _ = try h.handle(.act, "senses.resume", [:])
        XCTAssertNotNil(h.currentEvent())
    }

    // SEN-T01 (unit half): denylisted app or URL ⇒ no event at all, nothing about which app.
    func testDenylistedAppEmitsNothing() throws {
        let (h, ctx, _) = makeHelper(Snapshot(app: "1Password", bundleId: "com.1password.1password", title: "Vault"))
        XCTAssertNil(h.currentEvent())
        let r = try h.handle(.read, "context.now", [:])
        XCTAssertTrue(r["event"] is NSNull)
        XCTAssertEqual(r.count, 1)
        ctx.current = Snapshot(app: "Safari", bundleId: "com.apple.Safari", title: "x", url: "https://mybank.example/")
        XCTAssertNil(h.currentEvent())
        XCTAssertEqual(try h.handle(.act, "helper.status", [:])["denylist_active"] as? Bool, true)
    }

    func testConfigureReplacesDenylist() throws {
        let (h, _, _) = makeHelper()
        _ = try h.handle(.act, "helper.configure", ["denylist_apps": ["com.apple.Notes"], "denylist_url_patterns": []])
        XCTAssertNil(h.currentEvent())
        XCTAssertThrowsError(try h.handle(.act, "helper.configure", ["scrub_extra_patterns": ["("]]))
    }

    // SEN-T02 (helper half): titles are scrubbed before they leave.
    func testTitleIsScrubbed() throws {
        let (h, _, _) = makeHelper(Snapshot(app: "Term", bundleId: "com.apple.Terminal",
                                            title: "export KEY=sk-test-4f9aB2cD8eF1gH3iJ5kL7m"))
        let e = try XCTUnwrap(h.currentEvent())
        XCTAssertEqual(e["title"] as? String, "export KEY=[redacted]")
        XCTAssertEqual(e["redactions"] as? Int, 1)
    }

    func testPushThrottledToOnePerSecondAndOnlyOnChange() {
        let (h, ctx, _) = makeHelper()
        let t0 = Date()
        XCTAssertNotNil(h.pollForPush(now: t0))
        XCTAssertNil(h.pollForPush(now: t0.addingTimeInterval(2)))  // unchanged
        ctx.current?.title = "Other"
        XCTAssertNil(h.pollForPush(now: t0.addingTimeInterval(0.5)))  // changed? earlier than 1 s after last push
        XCTAssertNotNil(h.pollForPush(now: t0.addingTimeInterval(1.1)))
    }
}

final class WriteOpTests: XCTestCase {
    func testValidation() throws {
        let ok: [String: Any] = ["op": "create_event", "calendar": "Personal", "title": "Dentist",
                                 "start": "2026-12-10T09:00:00+00:00", "end": "2026-12-10T10:00:00.000Z"]
        guard case .createEvent(let cal, let title, _, _, _, _, _) = try WriteOp.parse(ok) else { return XCTFail() }
        XCTAssertEqual([cal, title], ["Personal", "Dentist"])
        var bad = ok
        bad["end"] = "2026-12-10T08:00:00Z"
        XCTAssertThrowsError(try WriteOp.parse(bad))
        bad = ok
        bad["start"] = "next thursday"
        XCTAssertThrowsError(try WriteOp.parse(bad))
        XCTAssertThrowsError(try WriteOp.parse(["op": "drop_table"]))
        XCTAssertEqual(try WriteOp.parse(["op": "complete_reminder", "id": "R1"]), .completeReminder(id: "R1", completed: true))
    }

    func testWriteGoesThroughValidatedOp() throws {
        let (h, _, cal) = makeHelper()
        XCTAssertEqual(try h.handle(.act, "eventkit.write", ["op": "delete_event", "id": "E1"])["id"] as? String, "EK-1")
        XCTAssertEqual(cal.writes, [.deleteEvent(id: "E1")])
    }
}
