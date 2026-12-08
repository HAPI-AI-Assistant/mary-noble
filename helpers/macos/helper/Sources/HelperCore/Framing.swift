import Foundation

/// spec/00 §8 framing: 4-byte big-endian length + UTF-8 JSON object.
public enum Framing {
    public static let maxFrame = 1 << 20

    public static func encode(_ object: Any) throws -> Data {
        let body = try JSONSerialization.data(withJSONObject: object, options: [.sortedKeys])
        guard body.count <= maxFrame else { throw HelperError("schema.invalid", "frame too large") }
        var length = UInt32(body.count).bigEndian
        return Data(bytes: &length, count: 4) + body
    }

    public static func decode(_ buffer: inout Data) throws -> [String: Any]? {
        guard buffer.count >= 4 else { return nil }
        let length = buffer.prefix(4).reduce(0) { ($0 << 8) | Int($1) }
        guard length <= maxFrame else { throw HelperError("schema.invalid", "frame too large") }
        guard buffer.count >= 4 + length else { return nil }
        let body = buffer.subdata(in: buffer.startIndex + 4 ..< buffer.startIndex + 4 + length)
        buffer.removeFirst(4 + length)
        guard let obj = try JSONSerialization.jsonObject(with: body) as? [String: Any] else {
            throw HelperError("schema.invalid", "frame is not a JSON object")
        }
        return obj
    }
}

/// `code` is one of the kernel's closed error codes (spec/00 §8.3).
public struct HelperError: Error, Equatable {
    public let code: String
    public let message: String
    public init(_ code: String, _ message: String) {
        self.code = code
        self.message = message
    }
}
