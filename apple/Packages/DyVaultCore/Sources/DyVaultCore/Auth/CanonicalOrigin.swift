import Foundation
import Darwin

public struct CanonicalOrigin: Codable, Hashable, Sendable {
    public enum Scheme: String, Codable, Sendable {
        case http, https
        public var defaultPort: Int { self == .https ? 443 : 80 }
    }

    public let scheme: Scheme
    public let host: String
    public let effectivePort: Int

    public var headerValue: String {
        let authority = host.contains(":") ? "[\(host)]" : host
        let port = effectivePort == scheme.defaultPort ? "" : ":\(effectivePort)"
        return "\(scheme.rawValue)://\(authority)\(port)"
    }

    public init(url: URL) throws {
        try self.init(raw: url.absoluteString)
    }

    fileprivate init(raw: String) throws {
        guard let separator = raw.range(of: "://"),
              let scheme = Scheme(rawValue: raw[..<separator.lowerBound].lowercased()) else {
            throw DyVaultError.invalidServerURL(.unsupportedScheme)
        }
        let authority = raw[separator.upperBound...].prefix { !"/?#".contains($0) }
        guard !authority.contains("@"), !authority.contains("%"), !authority.contains("\\"),
              !authority.isEmpty else { throw DyVaultError.invalidServerURL(.invalidHost) }

        let hostname: String
        let port: Substring?
        if authority.hasPrefix("[") {
            guard let end = authority.firstIndex(of: "]"),
                  let address = Self.ipv6(String(authority[authority.index(after: authority.startIndex)..<end])) else {
                throw DyVaultError.invalidServerURL(.invalidHost)
            }
            hostname = address
            let suffix = authority[authority.index(after: end)...]
            guard suffix.isEmpty || suffix.hasPrefix(":") else { throw DyVaultError.invalidServerURL(.invalidPort) }
            port = suffix.isEmpty ? nil : suffix.dropFirst()
        } else {
            let parts = authority.split(separator: ":", omittingEmptySubsequences: false)
            guard parts.count <= 2, !parts[0].isEmpty,
                  let parsedHost = URL(string: "https://" + parts[0]) else {
                throw DyVaultError.invalidServerURL(.invalidHost)
            }
            // Foundation's host accessor returns Unicode for IDNs. The serialized authority is the ASCII A-label.
            let ascii = parsedHost.absoluteString.dropFirst("https://".count).lowercased()
            hostname = ascii.hasSuffix(".") ? String(ascii.dropLast()) : ascii
            guard hostname.utf8.count <= 253,
                  hostname.range(of: #"\A[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)*\z"#,
                                 options: .regularExpression) != nil else {
                throw DyVaultError.invalidServerURL(.invalidHost)
            }
            port = parts.count == 2 ? parts[1] : nil
        }
        var effectivePort = scheme.defaultPort
        if let port {
            guard !port.isEmpty, port.utf8.allSatisfy({ (48...57).contains($0) }),
                  let number = Int(port), (1...65535).contains(number) else {
                throw DyVaultError.invalidServerURL(.invalidPort)
            }
            effectivePort = number
        }
        self.scheme = scheme
        self.host = hostname
        self.effectivePort = effectivePort
    }

    private static func ipv6(_ text: String) -> String? {
        var address = in6_addr()
        guard !text.contains("%"), inet_pton(AF_INET6, text, &address) == 1 else { return nil }
        let bytes = withUnsafeBytes(of: address) { Array($0) }
        // inet_ntop emits IPv4-mapped addresses in dotted form. The server uses hex groups.
        var output = [CChar](repeating: 0, count: Int(INET6_ADDRSTRLEN))
        guard inet_ntop(AF_INET6, &address, &output, socklen_t(output.count)) != nil else { return nil }
        let compact = String(decoding: output.prefix { $0 != 0 }.map(UInt8.init(bitPattern:)), as: UTF8.self)
        guard compact.contains(".") else { return compact }
        let high = UInt16(bytes[12]) << 8 | UInt16(bytes[13])
        let low = UInt16(bytes[14]) << 8 | UInt16(bytes[15])
        let head = compact[..<(compact.lastIndex(of: ":")!)].hasSuffix(":") ? "::" : "::ffff:"
        return head + String(high, radix: 16) + ":" + String(low, radix: 16)
    }
}

public enum HTTPNetworkScope: Sendable, Equatable {
    case loopback, privateOrLocal, publicNetwork
}

public struct ValidatedServerURL: Sendable, Equatable {
    public let baseURL: URL
    public let origin: CanonicalOrigin
    public let httpScope: HTTPNetworkScope?
}

public enum ServerURLValidator {
    public static func normalize(_ raw: String, allowInsecurePublicHTTP: Bool = false) throws -> ValidatedServerURL {
        let value = raw.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !value.isEmpty, value.rangeOfCharacter(from: .whitespacesAndNewlines.union(.controlCharacters)) == nil,
              !value.contains("\\"), !value.contains("?"), !value.contains("#") else {
            throw DyVaultError.invalidServerURL(.forbiddenComponent)
        }
        let origin = try CanonicalOrigin(raw: value)
        guard let original = URL(string: value), let components = URLComponents(url: original, resolvingAgainstBaseURL: false) else {
            throw DyVaultError.invalidServerURL(.malformed)
        }
        var path = components.percentEncodedPath
        while path.hasSuffix("/") { path.removeLast() }
        for segment in path.split(separator: "/", omittingEmptySubsequences: false).dropFirst() {
            guard let decoded = segment.removingPercentEncoding, decoded != ".", decoded != "..",
                  !decoded.contains("/"), !decoded.contains("\\"),
                  decoded.rangeOfCharacter(from: .controlCharacters) == nil else {
                throw DyVaultError.invalidServerURL(.invalidPath)
            }
        }
        let scope = origin.scheme == .http ? networkScope(origin.host) : nil
        if scope == .publicNetwork && !allowInsecurePublicHTTP { throw DyVaultError.insecurePublicHTTPBlocked }
        guard let baseURL = URL(string: origin.headerValue + path, encodingInvalidCharacters: false) else {
            throw DyVaultError.invalidServerURL(.invalidPath)
        }
        return ValidatedServerURL(baseURL: baseURL, origin: origin, httpScope: scope)
    }

    static func networkScope(_ host: String) -> HTTPNetworkScope {
        if host == "localhost" || host == "::1" { return .loopback }
        var v4 = in_addr()
        if inet_aton(host, &v4) == 1 {
            let address = UInt32(bigEndian: v4.s_addr)
            if address >> 24 == 127 { return .loopback }
            if address >> 24 == 10 || address >> 20 == 0xAC1 || address >> 16 == 0xC0A8
                || address >> 22 == 0x191 { return .privateOrLocal }
            return .publicNetwork
        }
        var v6 = in6_addr()
        if inet_pton(AF_INET6, host, &v6) == 1 {
            let bytes = withUnsafeBytes(of: v6) { Array($0) }
            if bytes[0] & 0xFE == 0xFC || (bytes[0] == 0xFE && bytes[1] & 0xC0 == 0x80) { return .privateOrLocal }
            if bytes.prefix(10).allSatisfy({ $0 == 0 }) && bytes[10] == 255 && bytes[11] == 255 {
                return networkScope(bytes.suffix(4).map(String.init).joined(separator: "."))
            }
            return .publicNetwork
        }
        if !host.contains(".") || [".local", ".home.arpa", ".lan", ".internal"].contains(where: host.hasSuffix) {
            return .privateOrLocal
        }
        return .publicNetwork
    }
}
