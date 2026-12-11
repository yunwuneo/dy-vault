import Foundation

public enum Redactor {
    private static let mask = "[REDACTED]"
    private static let headers = "cookie|set-cookie|authorization|x-api-key|x-dy-vault-signature"
    private static let fields = """
    dy_vault_session sessionid sessionid_ss sid_tt sid_guard uid_tt uid_tt_ss sid_ucp_v1 ssid_ucp_v1 ttwid uifid mstoken odin_tt passport_csrf_token passport_auth_status passport_auth_status_ss s_v_web_id csrf_session_id token access_token refresh_token api_key apikey password admin_password admin_password_hash secret_key credentials_enc signing_secret bot_token device_key bark_key webhook_key webhook_url config_enc
    """.split(separator: " ").joined(separator: "|")
    private static let names = headers + "|" + fields
    private static let sensitive = Set(names.split(separator: "|").map(String.init))
    private static let querySecrets = sensitive.union(["key", "secret", "sign", "x-signature", "signature", "x-bogus", "a_bogus"])
    private static let quoted = #""(?:\\[\s\S]|[^"\\])*+"|'(?:\\[\s\S]|[^'\\])*+'"#
    private static let quotePair = #"((?<![\w-])b?(["']?)(?:"# + names + #")\2[ \t]*(?::\s*|=[ \t]*)b?)("# + quoted + ")"
    private static let rules: [(NSRegularExpression, String)] = ([
        (#"(?i)(\(\s*b?(["'])(?:"# + headers + #")\2\s*,\s*b?)(?:"# + quoted + ")", "$1\"[REDACTED]\""),
        ("(?i)" + quotePair, "$1\"[REDACTED]\""),
        (#"(?i)((["'])(?:"# + names + #")\2[ \t]*:[ \t]*)(?!["'])[^\r\n]+"#, "$1[REDACTED]"),
        (#"(?i)(\bBearer\s+)\S+"#, "$1[REDACTED]"),
        (#"(?i)((?<![\w-])(?:"# + headers + #")[ \t]*:[ \t]*)[^\r\n]*+(?:\r?\n[ \t]+[^\r\n]*+)*+"#, "$1[REDACTED]"),
        (#"(?i)((?<![\w-])(?:"# + fields + #")[ \t]*:[ \t]*)[^\r\n]+"#, "$1[REDACTED]"),
        (#"(?i)((?<![\w-])(?:"# + names + #")[ \t]*=[ \t]*)(?:\[REDACTED\]|[^\s&;'"}\])]+)"#, "$1[REDACTED]"),
        (#"(?i)(/bot)[0-9]{5,20}(?::|%3a)[A-Za-z0-9_-]+"#, "$1[REDACTED]"),
        (#"(?i)(/open-apis/bot/v2/hook/)[^/?#\s"']+"#, "$1[REDACTED]"),
        (#"(?i)(https?://api\.day\.app/)(?!push(?:/|\?|#|$))[^/?#\s"']+"#, "$1[REDACTED]"),
        (#"dyv_[A-Za-z0-9_-]+"#, "[REDACTED]"),
    ] as [(String, String)]).map { (try! NSRegularExpression(pattern: $0.0), $0.1) }
    private static let queryPattern = try! NSRegularExpression(pattern: #"([?&][^=?&#\s]+=)(?:"# + quoted + #"|\[REDACTED\]|[^\s&;'"}\])]+)"#)

    private static let containerPattern = try! NSRegularExpression(
        pattern: #"(?i)(?<![\w-])b?(["']?)(?:"# + names + #")\1[ \t]*(?::\s*|=[ \t]*)([\[{])"#)

    public static func redact(_ text: String) -> String {
        var value = redactContainers(text)
        let matches = queryPattern.matches(in: value, range: NSRange(value.startIndex..., in: value))
        for match in matches.reversed() {
            guard let full = Range(match.range, in: value), let keyRange = Range(match.range(at: 1), in: value),
                  let key = value[keyRange].dropFirst().dropLast().removingPercentEncoding,
                  querySecrets.contains(key.lowercased()) else { continue }
            value.replaceSubrange(keyRange.upperBound..<full.upperBound, with: mask)
        }
        return rules.reduce(value) { result, rule in
            rule.0.stringByReplacingMatches(in: result, range: NSRange(result.startIndex..., in: result), withTemplate: rule.1)
        }
    }

    private static func redactContainers(_ text: String) -> String {
        var result = ""
        var remaining = text.startIndex
        for match in containerPattern.matches(in: text, range: NSRange(text.startIndex..., in: text)) {
            guard let opening = Range(match.range(at: 2), in: text), opening.lowerBound >= remaining else { continue }
            result += text[remaining..<opening.lowerBound]
            result += "\"" + mask + "\""
            remaining = containerEnd(text, startingAt: opening.lowerBound)
        }
        result += text[remaining...]
        return result
    }

    private static func containerEnd(_ text: String, startingAt first: String.Index) -> String.Index {
        var depth = 0
        var quote: Character?
        var escaped = false
        var index = first
        while index < text.endIndex {
            let character = text[index]
            text.formIndex(after: &index)
            if let activeQuote = quote {
                if escaped { escaped = false }
                else if character == "\\" { escaped = true }
                else if character == activeQuote { quote = nil }
            } else {
                switch character {
                case "\"", "'": quote = character
                case "{", "[": depth += 1
                case "}", "]":
                    depth -= 1
                    if depth == 0 { return index }
                default: break
                }
            }
        }
        return text.endIndex
    }

    public static func redact(_ mapping: [String: JSONValue]) -> [String: JSONValue] {
        mapping.reduce(into: [:]) { result, pair in
            result[redact(pair.key)] = sensitive.contains(pair.key.lowercased()) ? .string(mask) : redact(pair.value)
        }
    }

    private static func redact(_ value: JSONValue) -> JSONValue {
        switch value {
        case .object(let mapping): .object(redact(mapping))
        case .array(let values): .array(values.map(redact))
        case .string(let text): .string(redact(text))
        default: value
        }
    }
}
