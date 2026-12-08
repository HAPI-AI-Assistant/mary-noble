import Foundation

/// SEN-020: secret scrubber. Built-in patterns are Zone 0 and always on; extra patterns can only add (SEN-022).
/// The same rules are implemented in core/senses/scrub.py (second pass, SEN-021); both are tested against
/// tests/fixtures/scrub_corpus.json.
public struct Scrubber {
    public static let replacement = "[redacted]"
    public static let builtinPatterns: [String] = [
        "-----BEGIN [A-Z ]*PRIVATE KEY-----[\\s\\S]*?-----END [A-Z ]*PRIVATE KEY-----",
        "\\bsk-[A-Za-z0-9_\\-]{16,}",
        "\\bAKIA[0-9A-Z]{16}\\b",
        "\\bgh[pousr]_[A-Za-z0-9]{36,}\\b",
        "\\bxox[abprs]-[A-Za-z0-9\\-]{10,}",
        "\\beyJ[A-Za-z0-9_\\-]{8,}\\.[A-Za-z0-9_\\-]{8,}\\.[A-Za-z0-9_\\-]{8,}",
        "(?i)\\b(?:password|passwd|pwd|secret|token|api[_-]?key)\\s*[:=]\\s*\\S+",
        "(?i)\\bbearer\\s+[A-Za-z0-9._\\-]{16,}",
    ]
    static let tokenPattern = try! NSRegularExpression(pattern: "[A-Za-z0-9+/=_\\-]{20,}")
    public static let minEntropy = 3.5

    let regexes: [NSRegularExpression]

    public init(extra: [String] = []) throws {
        regexes = try (Self.builtinPatterns + extra).map { try NSRegularExpression(pattern: $0) }
    }

    public func scrub(_ text: String) -> (text: String, count: Int) {
        var s = text
        var count = 0
        for re in regexes {
            let range = NSRange(s.startIndex..., in: s)
            count += re.numberOfMatches(in: s, range: range)
            s = re.stringByReplacingMatches(in: s, range: range, withTemplate: Self.replacement)
        }
        var out = ""
        var last = s.startIndex
        for m in Self.tokenPattern.matches(in: s, range: NSRange(s.startIndex..., in: s)) {
            guard let r = Range(m.range, in: s), Self.looksSecret(String(s[r])) else { continue }
            out += s[last ..< r.lowerBound] + Self.replacement
            last = r.upperBound
            count += 1
        }
        out += s[last...]
        return (out, count)
    }

    /// High-entropy run of ≥ 20 token characters containing both a letter and a digit.
    public static func looksSecret(_ t: String) -> Bool {
        guard t.contains(where: \.isNumber), t.contains(where: \.isLetter) else { return false }
        return entropy(t) >= minEntropy
    }

    public static func entropy(_ t: String) -> Double {
        var freq: [Character: Int] = [:]
        for c in t { freq[c, default: 0] += 1 }
        let n = Double(t.count)
        return freq.values.reduce(0) { acc, k in
            let p = Double(k) / n
            return acc - p * log2(p)
        }
    }
}
