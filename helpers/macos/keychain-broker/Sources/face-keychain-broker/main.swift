import Foundation
import Security

// face-keychain-broker — U12 spike candidate B (spec/02 KER-060/061).
// Spoken to by the kernel over stdin/stdout: 4-byte big-endian length + JSON-RPC (same framing as spec/00 §8).
// Methods: secret.set {name, value}, secret.get {name}, secret.delete {name}, secret.list {},
//          broker.info {}, broker.probe_data_protection {}.
// Items: generic password, service "ai.face.secrets.<name>", account "face"; legacy-keychain ACL trusts only this
// binary (its code signature). User interaction is disabled: an access the ACL does not allow fails, never prompts.
//
//   face-keychain-broker [--keychain <path>]     (path: a test keychain; default: the user's default keychain)

let servicePrefix = "ai.face.secrets."
let account = "face"
var keychainPath: String?
var args = CommandLine.arguments.dropFirst().makeIterator()
while let a = args.next() {
    if a == "--keychain" { keychainPath = args.next() }
}

struct BrokerError: Error {
    let status: OSStatus
    let message: String
    init(_ status: OSStatus, _ message: String? = nil) {
        self.status = status
        self.message = message ?? (SecCopyErrorMessageString(status, nil) as String? ?? "OSStatus \(status)")
    }
}

func check(_ status: OSStatus) throws {
    if status != errSecSuccess { throw BrokerError(status) }
}

func openKeychain() throws -> SecKeychain? {
    guard let path = keychainPath else { return nil }
    var kc: SecKeychain?
    try check(SecKeychainOpen(path, &kc))
    return kc
}

let keychain: SecKeychain? = {
    do { return try openKeychain() } catch { return nil }
}()

func validName(_ v: Any?) throws -> String {
    guard let n = v as? String, n.range(of: "^[a-z][a-z0-9_]*$", options: .regularExpression) != nil, n.count <= 64
    else { throw BrokerError(errSecParam, "secret name must match ^[a-z][a-z0-9_]*$") }
    return n
}

func baseQuery(_ name: String) -> [String: Any] {
    var q: [String: Any] = [
        kSecClass as String: kSecClassGenericPassword,
        kSecAttrService as String: servicePrefix + name,
        kSecAttrAccount as String: account,
    ]
    if let kc = keychain { q[kSecMatchSearchList as String] = [kc] }
    return q
}

func selfOnlyAccess(_ label: String) throws -> SecAccess {
    var me: SecTrustedApplication?
    try check(SecTrustedApplicationCreateFromPath(nil, &me))  // nil = this executable
    var access: SecAccess?
    try check(SecAccessCreate(label as CFString, [me!] as CFArray, &access))
    return access!
}

func setSecret(_ name: String, _ value: String) throws {
    let data = Data(value.utf8)
    let status = SecItemUpdate(baseQuery(name) as CFDictionary, [kSecValueData as String: data] as CFDictionary)
    if status == errSecItemNotFound {
        var add = baseQuery(name)
        add.removeValue(forKey: kSecMatchSearchList as String)
        if let kc = keychain { add[kSecUseKeychain as String] = kc }
        add[kSecValueData as String] = data
        add[kSecAttrLabel as String] = servicePrefix + name
        add[kSecAttrAccess as String] = try selfOnlyAccess(servicePrefix + name)
        try check(SecItemAdd(add as CFDictionary, nil))
    } else {
        try check(status)
    }
}

func getSecret(_ name: String) throws -> String? {
    var q = baseQuery(name)
    q[kSecReturnData as String] = true
    q[kSecMatchLimit as String] = kSecMatchLimitOne
    var out: CFTypeRef?
    let status = SecItemCopyMatching(q as CFDictionary, &out)
    if status == errSecItemNotFound { return nil }
    try check(status)
    return String(data: out as! Data, encoding: .utf8)
}

func deleteSecret(_ name: String) throws -> Bool {
    let status = SecItemDelete(baseQuery(name) as CFDictionary)
    if status == errSecItemNotFound { return false }
    try check(status)
    return true
}

func listSecrets() throws -> [String] {
    var q: [String: Any] = [
        kSecClass as String: kSecClassGenericPassword,
        kSecAttrAccount as String: account,
        kSecReturnAttributes as String: true,
        kSecMatchLimit as String: kSecMatchLimitAll,
    ]
    if let kc = keychain { q[kSecMatchSearchList as String] = [kc] }
    var out: CFTypeRef?
    let status = SecItemCopyMatching(q as CFDictionary, &out)
    if status == errSecItemNotFound { return [] }
    try check(status)
    let items = out as? [[String: Any]] ?? []
    return items.compactMap { ($0[kSecAttrService as String] as? String) }
        .filter { $0.hasPrefix(servicePrefix) }
        .map { String($0.dropFirst(servicePrefix.count)) }
        .sorted()
}

/// Can this binary use the data-protection keychain (kSecAttrAccessibleAfterFirstUnlock, per KER-060)?
/// That keychain needs a keychain-access-groups entitlement, i.e. a provisioning profile; report what happens.
func probeDataProtection() -> [String: Any] {
    let q: [String: Any] = [
        kSecClass as String: kSecClassGenericPassword,
        kSecAttrService as String: servicePrefix + "u12_dp_probe",
        kSecAttrAccount as String: account,
        kSecUseDataProtectionKeychain as String: true,
        kSecAttrAccessible as String: kSecAttrAccessibleAfterFirstUnlock,
        kSecValueData as String: Data("probe".utf8),
    ]
    let add = SecItemAdd(q as CFDictionary, nil)
    var del: OSStatus = errSecSuccess
    if add == errSecSuccess || add == errSecDuplicateItem {
        del = SecItemDelete([kSecClass as String: kSecClassGenericPassword,
                             kSecAttrService as String: servicePrefix + "u12_dp_probe",
                             kSecUseDataProtectionKeychain as String: true] as CFDictionary)
    }
    return ["add_status": Int(add), "add_message": SecCopyErrorMessageString(add, nil) as String? ?? "",
            "delete_status": Int(del)]
}

func handle(_ method: String, _ p: [String: Any]) throws -> Any {
    switch method {
    case "secret.set":
        guard let v = p["value"] as? String, !v.isEmpty else { throw BrokerError(errSecParam, "value required") }
        try setSecret(try validName(p["name"]), v)
        return ["ok": true]
    case "secret.get":
        let v = try getSecret(try validName(p["name"]))
        return v.map { ["found": true, "value": $0] as [String: Any] } ?? ["found": false]
    case "secret.delete": return ["deleted": try deleteSecret(try validName(p["name"]))]
    case "secret.list": return ["names": try listSecrets()]
    case "broker.info":
        return ["executable": CommandLine.arguments[0], "keychain": keychainPath ?? "default",
                "pid": Int(getpid())]
    case "broker.probe_data_protection": return probeDataProtection()
    default: throw BrokerError(errSecUnimplemented, "unknown method \(method)")
    }
}

// --- framed stdio loop ---------------------------------------------------------------------------------------

SecKeychainSetUserInteractionAllowed(false)
let input = FileHandle.standardInput
let output = FileHandle.standardOutput

func readExact(_ n: Int) -> Data? {
    var buf = Data()
    while buf.count < n {
        let chunk = input.readData(ofLength: n - buf.count)
        if chunk.isEmpty { return nil }
        buf.append(chunk)
    }
    return buf
}

func reply(_ obj: [String: Any]) {
    guard let body = try? JSONSerialization.data(withJSONObject: obj) else { return }
    var len = UInt32(body.count).bigEndian
    output.write(Data(bytes: &len, count: 4) + body)
}

while let header = readExact(4) {
    let n = header.reduce(0) { ($0 << 8) | Int($1) }
    guard n <= 1 << 20, let body = readExact(n),
          let msg = try? JSONSerialization.jsonObject(with: body) as? [String: Any] else { exit(65) }
    let id = msg["id"] ?? NSNull()
    do {
        let result = try handle(msg["method"] as? String ?? "", msg["params"] as? [String: Any] ?? [:])
        reply(["jsonrpc": "2.0", "id": id, "result": result])
    } catch let e as BrokerError {
        reply(["jsonrpc": "2.0", "id": id,
               "error": ["code": -32000, "message": e.message, "data": ["osstatus": Int(e.status)]]])
    } catch {
        reply(["jsonrpc": "2.0", "id": id, "error": ["code": -32000, "message": "\(error)"]])
    }
}
