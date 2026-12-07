import Foundation

/// spec/00 §8: every message is a 4-byte big-endian length followed by that many bytes of UTF-8 JSON.
public enum Framing {
    public static let maxFrame = 1 << 20

    public static func encode(_ object: Any) throws -> Data {
        let body = try JSONSerialization.data(withJSONObject: object, options: [.sortedKeys])
        guard body.count <= maxFrame else { throw KUIError.frameTooLarge(body.count) }
        var length = UInt32(body.count).bigEndian
        return Data(bytes: &length, count: 4) + body
    }

    /// Pops one complete frame off the front of `buffer`, or returns nil if it is not complete yet.
    public static func decode(_ buffer: inout Data) throws -> [String: Any]? {
        guard buffer.count >= 4 else { return nil }
        let length = buffer.prefix(4).reduce(0) { ($0 << 8) | Int($1) }
        guard length <= maxFrame else { throw KUIError.frameTooLarge(length) }
        guard buffer.count >= 4 + length else { return nil }
        let body = buffer.subdata(in: buffer.startIndex + 4 ..< buffer.startIndex + 4 + length)
        buffer.removeFirst(4 + length)
        guard let obj = try JSONSerialization.jsonObject(with: body) as? [String: Any] else {
            throw KUIError.protocolError("frame is not a JSON object")
        }
        return obj
    }
}

public enum KUIError: Error, CustomStringConvertible, Equatable {
    case frameTooLarge(Int)
    case protocolError(String)
    case connect(String)
    case closed
    case refused(code: String, message: String)

    public var description: String {
        switch self {
        case .frameTooLarge(let n): return "frame too large (\(n) bytes)"
        case .protocolError(let m): return "protocol error: \(m)"
        case .connect(let m): return "cannot reach the kernel: \(m)"
        case .closed: return "the kernel closed the connection"
        case .refused(let code, let message): return "refused: \(code): \(message)"
        }
    }
}
