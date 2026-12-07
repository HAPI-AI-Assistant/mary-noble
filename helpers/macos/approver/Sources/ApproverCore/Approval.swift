import Foundation

/// The kernel-rendered request (spec/01 ApprovalRequest). Only kernel facts are shown as facts;
/// `mary_says` is shown separately and labelled as unchecked (ARC-033).
public struct Fact: Equatable {
    public let label: String
    public let value: String
}

public struct PendingApproval: Equatable {
    public let id: String
    public let kind: String
    public let tier: String
    public let nonce: String
    public let payloadHash: String
    public let summaryPlain: String
    public let facts: [Fact]
    public let marySays: String?
    public let highAttention: Bool
    public let expiresAt: String
    public let channelsAllowed: [String]

    public init?(_ d: [String: Any]) {
        guard let id = d["id"] as? String, let kind = d["kind"] as? String, let tier = d["tier"] as? String,
              let nonce = d["nonce"] as? String, let hash = d["payload_hash"] as? String,
              let summary = d["summary_plain"] as? String, let expires = d["expires_at"] as? String,
              let facts = d["facts"] as? [[String: Any]], let channels = d["channels_allowed"] as? [String]
        else { return nil }
        self.id = id
        self.kind = kind
        self.tier = tier
        self.nonce = nonce
        self.payloadHash = hash
        self.summaryPlain = summary
        self.expiresAt = expires
        self.channelsAllowed = channels
        self.facts = facts.compactMap { f in
            guard let l = f["label"] as? String else { return nil }
            return Fact(label: l, value: f["value"].map { "\($0)" } ?? "")
        }
        self.marySays = d["mary_says"] as? String
        self.highAttention = d["high_attention"] as? Bool ?? false
    }

    /// The approver may only act on requests the kernel lists it as a channel for.
    public var approverMayDecide: Bool { channelsAllowed.contains("approver") }

    public var cardText: String {
        var lines = ["\(summaryPlain)", "", "Tier \(tier)\(highAttention ? " · HIGH ATTENTION" : "")  ·  expires \(expiresAt)", ""]
        lines += facts.map { "\($0.label): \($0.value)" }
        if let m = marySays, !m.isEmpty {
            lines += ["", "Mary says (not checked by the kernel): \(m)"]
        }
        return lines.joined(separator: "\n")
    }

    /// ApprovalDecision bound to this request's nonce and payload hash (spec/02 §5.3).
    public func decision(_ verdict: String, by: String, at: Date = Date(), reason: String? = nil) -> [String: Any] {
        precondition(verdict == "approve" || verdict == "reject")
        var d: [String: Any] = [
            "schema_version": 1, "approval_id": id, "nonce": nonce, "payload_hash": payloadHash,
            "decision": verdict, "channel": "approver", "decided_by": String(by.prefix(40)),
            "decided_at": Self.timestamp(at),
        ]
        if let r = reason, !r.isEmpty { d["reason"] = String(r.prefix(1000)) }
        return d
    }

    public static func timestamp(_ date: Date) -> String {
        let f = ISO8601DateFormatter()
        f.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
        f.timeZone = TimeZone(identifier: "UTC")
        return f.string(from: date)
    }

    public static func list(_ client: KUIClient) throws -> [PendingApproval] {
        let res = try client.call("approval.list_pending")
        return (res["pending"] as? [[String: Any]] ?? []).compactMap(PendingApproval.init)
    }
}
