import Foundation

/// Blocking client for `kernel-ui.sock` (KUI). Server notifications that arrive while waiting are queued.
public final class KUIClient {
    private let fd: Int32
    private var buffer = Data()
    private var nextID = 1
    public private(set) var notifications: [[String: Any]] = []

    public init(socketPath: String) throws {
        fd = socket(AF_UNIX, SOCK_STREAM, 0)
        guard fd >= 0 else { throw KUIError.connect(String(cString: strerror(errno))) }
        var addr = sockaddr_un()
        addr.sun_family = sa_family_t(AF_UNIX)
        let pathBytes = Array(socketPath.utf8)
        guard pathBytes.count < MemoryLayout.size(ofValue: addr.sun_path) else {
            close(fd)
            throw KUIError.connect("socket path too long")
        }
        withUnsafeMutableBytes(of: &addr.sun_path) { raw in
            raw.copyBytes(from: pathBytes)
            raw[pathBytes.count] = 0
        }
        let rc = withUnsafePointer(to: &addr) {
            $0.withMemoryRebound(to: sockaddr.self, capacity: 1) {
                connect(fd, $0, socklen_t(MemoryLayout<sockaddr_un>.size))
            }
        }
        guard rc == 0 else {
            let msg = String(cString: strerror(errno))
            close(fd)
            throw KUIError.connect(msg)
        }
    }

    deinit { close(fd) }

    public func hello(token: String) throws {
        _ = try call("session.hello", ["token": token])
    }

    public func call(_ method: String, _ params: [String: Any] = [:]) throws -> [String: Any] {
        let id = nextID
        nextID += 1
        try send(["jsonrpc": "2.0", "id": id, "method": method, "params": params])
        while true {
            let msg = try receive()
            if let rid = msg["id"] as? Int, rid == id {
                if let err = msg["error"] as? [String: Any] {
                    let data = err["data"] as? [String: Any] ?? [:]
                    throw KUIError.refused(
                        code: data["code"] as? String ?? "error",
                        message: data["user_message"] as? String ?? err["message"] as? String ?? "")
                }
                return msg["result"] as? [String: Any] ?? [:]
            }
            if msg["method"] != nil { notifications.append(msg) }
        }
    }

    private func send(_ obj: [String: Any]) throws {
        let data = try Framing.encode(obj)
        try data.withUnsafeBytes { raw in
            var off = 0
            while off < data.count {
                let n = write(fd, raw.baseAddress! + off, data.count - off)
                if n <= 0 { throw KUIError.closed }
                off += n
            }
        }
    }

    private func receive() throws -> [String: Any] {
        var chunk = [UInt8](repeating: 0, count: 65536)
        while true {
            if let msg = try Framing.decode(&buffer) { return msg }
            let n = read(fd, &chunk, chunk.count)
            if n <= 0 { throw KUIError.closed }
            buffer.append(chunk, count: n)
        }
    }
}
