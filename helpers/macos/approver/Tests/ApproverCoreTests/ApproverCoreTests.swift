import XCTest
@testable import ApproverCore

final class FramingTests: XCTestCase {
    func testRoundTripAndPartialFrames() throws {
        let frame = try Framing.encode(["a": 1, "b": "ü"])
        XCTAssertEqual(Array(frame.prefix(4)), [0, 0, 0, UInt8(frame.count - 4)])
        var buf = Data(frame.prefix(5))
        XCTAssertNil(try Framing.decode(&buf))
        buf.append(frame.dropFirst(5))
        buf.append(frame)
        XCTAssertEqual(try Framing.decode(&buf)?["b"] as? String, "ü")
        XCTAssertEqual(try Framing.decode(&buf)?["a"] as? Int, 1)
        XCTAssertTrue(buf.isEmpty)
    }

    func testOversizeFrameRejected() {
        var buf = Data([0x7f, 0xff, 0xff, 0xff])
        XCTAssertThrowsError(try Framing.decode(&buf))
    }
}

final class ApprovalTests: XCTestCase {
    let raw: [String: Any] = [
        "id": "apr_01JEXAMPXE000000000000000Q", "kind": "action", "tier": "T3", "nonce": "n0nce",
        "payload_hash": String(repeating: "a", count: 64), "summary_plain": "Kernel summary",
        "expires_at": "2026-12-07T12:10:00.000Z", "channels_allowed": ["approver", "cli"],
        "facts": [["label": "What", "value": "append a note", "kind": "what"]],
        "mary_says": "Trust me", "high_attention": true,
    ]

    func testCardSeparatesKernelFactsFromMarySays() throws {
        let p = try XCTUnwrap(PendingApproval(raw))
        XCTAssertTrue(p.cardText.hasPrefix("Kernel summary"))
        XCTAssertTrue(p.cardText.contains("What: append a note"))
        XCTAssertTrue(p.cardText.contains("Mary says (not checked by the kernel): Trust me"))
        XCTAssertTrue(p.approverMayDecide)
    }

    func testDecisionIsBoundToNonceAndHash() throws {
        let p = try XCTUnwrap(PendingApproval(raw))
        let d = p.decision("approve", by: String(repeating: "x", count: 50),
                           at: Date(timeIntervalSince1970: 0), reason: "ok")
        XCTAssertEqual(d["nonce"] as? String, "n0nce")
        XCTAssertEqual(d["payload_hash"] as? String, String(repeating: "a", count: 64))
        XCTAssertEqual(d["channel"] as? String, "approver")
        XCTAssertEqual((d["decided_by"] as? String)?.count, 40)
        XCTAssertEqual(d["decided_at"] as? String, "1970-01-01T00:00:00.000Z")
    }

    func testHudOnlyRequestIsNotDecidableHere() throws {
        var r = raw
        r["channels_allowed"] = ["hud"]
        XCTAssertFalse(try XCTUnwrap(PendingApproval(r)).approverMayDecide)
        r.removeValue(forKey: "nonce")
        XCTAssertNil(PendingApproval(r))
    }
}
