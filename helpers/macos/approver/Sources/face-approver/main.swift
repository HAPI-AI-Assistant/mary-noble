import AppKit
import ApproverCore

// face-approver — Zone 0 approval surface (spec/00 §9). It shows only kernel-rendered facts and sends a decision
// only when a human clicks. Nothing here decides on its own.
//
//   face-approver --socket <kernel-ui.sock> (--token-file <path> | --token-stdin) [--list]

struct Options {
    var socket = ""
    var token = ""
    var list = false
    var decidedBy = NSUserName()
}

func parseOptions() -> Options {
    var o = Options()
    var it = CommandLine.arguments.dropFirst().makeIterator()
    func fail(_ msg: String) -> Never {
        FileHandle.standardError.write(Data("face-approver: \(msg)\n".utf8))
        exit(64)
    }
    func need(_ v: String?, _ msg: String) -> String {
        guard let v else { fail(msg) }
        return v
    }
    while let a = it.next() {
        switch a {
        case "--socket": o.socket = need(it.next(), "--socket needs a path")
        case "--token-file":
            let p = need(it.next(), "--token-file needs a path")
            o.token = need(try? String(contentsOfFile: p, encoding: .utf8), "cannot read \(p)")
        case "--token-stdin": o.token = need(readLine(), "no token on stdin")  // kernel hands it over at spawn
        case "--as": o.decidedBy = need(it.next(), "--as needs a name")
        case "--list": o.list = true
        default: fail("unknown argument \(a)")
        }
    }
    if o.socket.isEmpty || o.token.isEmpty { fail("--socket and a token are required") }
    o.token = o.token.trimmingCharacters(in: .whitespacesAndNewlines)
    return o
}

let options = parseOptions()

func connect() throws -> KUIClient {
    let c = try KUIClient(socketPath: options.socket)
    try c.hello(token: options.token)
    return c
}

if options.list {
    // Non-interactive read-only view (used by tests and for a quick look); cannot decide anything.
    do {
        let items = try PendingApproval.list(try connect()).map {
            ["id": $0.id, "tier": $0.tier, "kind": $0.kind, "approver_may_decide": $0.approverMayDecide,
             "card": $0.cardText] as [String: Any]
        }
        let data = try JSONSerialization.data(withJSONObject: items, options: [.prettyPrinted, .sortedKeys])
        FileHandle.standardOutput.write(data + Data("\n".utf8))
        exit(0)
    } catch {
        FileHandle.standardError.write(Data("face-approver: \(error)\n".utf8))
        exit(1)
    }
}

final class Panel: NSObject, NSApplicationDelegate, NSTableViewDataSource, NSTableViewDelegate {
    var window: NSPanel!
    let table = NSTableView()
    let card = NSTextView()
    let reason = NSTextField()
    let status = NSTextField(labelWithString: "")
    let approve = NSButton(title: "Approve", target: nil, action: nil)
    let reject = NSButton(title: "Reject", target: nil, action: nil)
    var pending: [PendingApproval] = []
    var client: KUIClient?

    func applicationDidFinishLaunching(_ n: Notification) {
        window = NSPanel(contentRect: NSRect(x: 0, y: 0, width: 640, height: 420),
                         styleMask: [.titled, .closable, .resizable], backing: .buffered, defer: false)
        window.title = "Mary Noble — approvals (kernel)"
        window.level = .floating
        let col = NSTableColumn(identifier: .init("req"))
        col.title = "Waiting for you"
        table.addTableColumn(col)
        table.dataSource = self
        table.delegate = self
        let tableScroll = NSScrollView()
        tableScroll.documentView = table
        tableScroll.hasVerticalScroller = true
        card.isEditable = false
        card.font = .systemFont(ofSize: 13)
        let cardScroll = NSScrollView()
        cardScroll.documentView = card
        cardScroll.hasVerticalScroller = true
        reason.placeholderString = "Reason (optional)"
        reject.target = self; reject.action = #selector(doReject)
        approve.target = self; approve.action = #selector(doApprove)
        reject.keyEquivalent = "\u{1b}"  // Escape rejects; nothing approves by keyboard default
        let buttons = NSStackView(views: [status, NSView(), reason, reject, approve])
        let split = NSSplitView()
        split.isVertical = true
        split.addArrangedSubview(tableScroll)
        split.addArrangedSubview(cardScroll)
        let root = NSStackView(views: [split, buttons])
        root.orientation = .vertical
        root.edgeInsets = NSEdgeInsets(top: 8, left: 8, bottom: 8, right: 8)
        window.contentView = root
        window.center()
        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
        refresh()
        Timer.scheduledTimer(withTimeInterval: 2, repeats: true) { [weak self] _ in self?.refresh() }
    }

    func refresh() {
        do {
            if client == nil { client = try connect() }
            let selected = selectedRequest?.id
            pending = try PendingApproval.list(client!)
            table.reloadData()
            if let s = selected, let i = pending.firstIndex(where: { $0.id == s }) {
                table.selectRowIndexes([i], byExtendingSelection: false)
            } else if !pending.isEmpty {
                table.selectRowIndexes([0], byExtendingSelection: false)
            }
            status.stringValue = pending.isEmpty ? "Nothing is waiting." : ""
        } catch {
            client = nil
            pending = []
            table.reloadData()
            status.stringValue = "\(error)"
        }
        showSelected()
    }

    var selectedRequest: PendingApproval? {
        let r = table.selectedRow
        return r >= 0 && r < pending.count ? pending[r] : nil
    }

    func showSelected() {
        let req = selectedRequest
        card.string = req?.cardText ?? ""
        approve.isEnabled = req?.approverMayDecide ?? false
        reject.isEnabled = req?.approverMayDecide ?? false
    }

    func numberOfRows(in tableView: NSTableView) -> Int { pending.count }

    func tableView(_ tv: NSTableView, objectValueFor col: NSTableColumn?, row: Int) -> Any? {
        "\(pending[row].tier)  \(pending[row].summaryPlain)"
    }

    func tableViewSelectionDidChange(_ n: Notification) { showSelected() }

    @objc func doApprove() {
        guard let req = selectedRequest else { return }
        if req.tier == "T3" || req.highAttention {
            let alert = NSAlert()
            alert.messageText = "Approve this \(req.tier) request?"
            alert.informativeText = req.cardText
            alert.addButton(withTitle: "Cancel")
            alert.addButton(withTitle: "Approve")
            guard alert.runModal() == .alertSecondButtonReturn else { return }
        }
        send(req, "approve")
    }

    @objc func doReject() {
        if let req = selectedRequest { send(req, "reject") }
    }

    func send(_ req: PendingApproval, _ verdict: String) {
        do {
            _ = try client?.call("approval.respond",
                                 req.decision(verdict, by: options.decidedBy, reason: reason.stringValue))
            status.stringValue = "\(verdict == "approve" ? "Approved" : "Rejected") \(req.id)"
            reason.stringValue = ""
        } catch {
            status.stringValue = "\(error)"
        }
        refresh()
    }
}

let app = NSApplication.shared
let delegate = Panel()
app.delegate = delegate
app.setActivationPolicy(.accessory)
app.run()
