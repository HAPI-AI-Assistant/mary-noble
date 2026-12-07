import Foundation
import HelperCore

// face-helper — Zone 0 (spec/05 §3.1). Spawned by the kernel with two inherited socketpair fds:
//   face-helper --read-fd <n> --act-fd <m>     read: core (context.now, eventkit.read); act: kernel only
//   face-helper --self-test                    print TCC status JSON and exit (never prompts)
//   face-helper --request-permissions          Adam's one-time grant: show the macOS permission prompts

func fail(_ msg: String) -> Never {
    FileHandle.standardError.write(Data("face-helper: \(msg)\n".utf8))
    exit(64)
}

func printJSON(_ obj: Any) {
    let data = try! JSONSerialization.data(withJSONObject: obj, options: [.prettyPrinted, .sortedKeys])
    FileHandle.standardOutput.write(data + Data("\n".utf8))
}

func fdArg(_ v: String?, _ flag: String) -> Int32 {
    guard let v, let n = Int32(v) else { fail("\(flag) needs a number") }
    return n
}

var readFD: Int32 = -1
var actFD: Int32 = -1
var it = CommandLine.arguments.dropFirst().makeIterator()
while let a = it.next() {
    switch a {
    case "--read-fd": readFD = fdArg(it.next(), a)
    case "--act-fd": actFD = fdArg(it.next(), a)
    case "--self-test":
        printJSON(TCC.selfTest())
        exit(0)
    case "--request-permissions":
        TCC.request()
        printJSON(TCC.selfTest())
        exit(0)
    default: fail("unknown argument \(a)")
    }
}
if readFD < 0 || actFD < 0 { fail("--read-fd and --act-fd are required") }
signal(SIGPIPE, SIG_IGN)

final class Conn {
    let fd: Int32
    let channel: Channel
    let writeLock = NSLock()

    init(fd: Int32, channel: Channel) {
        self.fd = fd
        self.channel = channel
    }

    func send(_ obj: [String: Any]) {
        guard let data = try? Framing.encode(obj) else { return }
        writeLock.lock()
        defer { writeLock.unlock() }
        data.withUnsafeBytes { raw in
            var off = 0
            while off < data.count {
                let n = write(fd, raw.baseAddress! + off, data.count - off)
                if n <= 0 { return }
                off += n
            }
        }
    }

    func serve(_ helper: Helper) {
        var buffer = Data()
        var chunk = [UInt8](repeating: 0, count: 65536)
        while true {
            let n = read(fd, &chunk, chunk.count)
            if n <= 0 { exit(0) }  // the kernel (or core) went away: nothing to serve
            buffer.append(chunk, count: n)
            while let msg = (try? Framing.decode(&buffer)) ?? nil {
                let id = msg["id"] ?? NSNull()
                do {
                    let res = try helper.handle(channel, msg["method"] as? String ?? "",
                                                msg["params"] as? [String: Any] ?? [:])
                    send(["jsonrpc": "2.0", "id": id, "result": res])
                } catch let e as HelperError {
                    send(["jsonrpc": "2.0", "id": id,
                          "error": ["code": -32000, "message": e.message, "data": ["code": e.code]]])
                } catch {
                    send(["jsonrpc": "2.0", "id": id,
                          "error": ["code": -32603, "message": "\(error)", "data": ["code": "helper.unavailable"]]])
                }
            }
        }
    }
}

let helper = Helper(context: SystemContextSource(), calendar: EventKitStore(), tcc: TCC.selfTest)
let readConn = Conn(fd: readFD, channel: .read)
let actConn = Conn(fd: actFD, channel: .act)
Thread { readConn.serve(helper) }.start()
Thread { actConn.serve(helper) }.start()
actConn.send(["jsonrpc": "2.0", "method": "helper.ready", "params": ["version": Helper.version, "tcc": TCC.selfTest()]])

// SEN-003: push S0 deltas on the read channel (≥ 1 s apart); none while paused or denylisted.
let timer = DispatchSource.makeTimerSource(queue: DispatchQueue(label: "face-helper.push"))
timer.schedule(deadline: .now() + 0.25, repeating: 0.25)
timer.setEventHandler {
    if let e = helper.pollForPush() {
        readConn.send(["jsonrpc": "2.0", "method": "context.changed", "params": ["event": e]])
    }
}
timer.resume()
dispatchMain()
