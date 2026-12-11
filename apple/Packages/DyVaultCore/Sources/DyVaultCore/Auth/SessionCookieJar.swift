import Foundation

public struct StoredSessionCookie: Codable, Equatable, Sendable {
    public static let sessionName = "dy_vault_session"

    public let name: String
    public let value: String
    public let origin: CanonicalOrigin
    public let domain: String
    public let path: String
    public let expiresAt: Date?
    public let isSecure: Bool
    public let isHTTPOnly: Bool
    public let sameSite: String?
    public let storedAt: Date
}

public actor SessionCookieJar {
    public let serverID: UUID
    public let origin: CanonicalOrigin
    private let secrets: any SecretStore
    private let now: @Sendable () -> Date
    private var cookie: StoredSessionCookie?
    private var hydrated = false
    private var revision: UInt64 = 0

    public init(serverID: UUID, origin: CanonicalOrigin, secrets: any SecretStore,
                now: @escaping @Sendable () -> Date = { Date() }) {
        self.serverID = serverID
        self.origin = origin
        self.secrets = secrets
        self.now = now
    }

    public func cookieHeader(for url: URL) async throws -> String? {
        guard (try? CanonicalOrigin(url: url)) == origin else { return nil }
        try await loadIfNeeded()
        guard let cookie, isValid(cookie) else { return nil }
        guard matchesPath(cookie.path, url: url) else { return nil }
        return "\(cookie.name)=\(cookie.value)"
    }

    public func capture(_ header: String, from url: URL, required: Bool) async throws -> Bool {
        guard (try? CanonicalOrigin(url: url)) == origin else { throw DyVaultError.missingSessionCookie }
        var parseURL = url
        if origin.scheme == .http, var components = URLComponents(url: url, resolvingAgainstBaseURL: false) {
            components.scheme = "https"
            if let httpsURL = components.url { parseURL = httpsURL }
        }
        let parsed = HTTPCookie.cookies(withResponseHeaderFields: ["Set-Cookie": header], for: parseURL)
            .first { $0.name == StoredSessionCookie.sessionName }
        guard let parsed else {
            if required { throw DyVaultError.missingSessionCookie }
            return false
        }
        if parsed.isSecure && origin.scheme == .http {
            throw DyVaultError.secureCookieOverInsecureHTTP
        }
        let cookie = StoredSessionCookie(
            name: parsed.name, value: parsed.value, origin: origin, domain: parsed.domain,
            path: parsed.path, expiresAt: parsed.expiresDate, isSecure: parsed.isSecure,
            isHTTPOnly: parsed.isHTTPOnly,
            sameSite: parsed.properties?[HTTPCookiePropertyKey("SameSite")] as? String,
            storedAt: now()
        )
        if required && !matchesPath(cookie.path, url: url) { throw DyVaultError.missingSessionCookie }
        if cookie.value.isEmpty || cookie.expiresAt.map({ $0 <= now() }) == true {
            try await clear()
            if required { throw DyVaultError.missingSessionCookie }
            return true
        }
        guard isValid(cookie) else { throw DyVaultError.missingSessionCookie }
        let oldValue = self.cookie?.value
        revision &+= 1
        let currentRevision = revision
        try await secrets.write(APICoding.encoder().encode(cookie), kind: .session, serverID: serverID)
        guard currentRevision == revision else { return false }
        hydrated = true
        self.cookie = cookie
        return oldValue != cookie.value
    }

    public func clear() async throws {
        discardMemory()
        try await secrets.delete(.session, serverID: serverID)
    }

    func discardMemory() {
        revision &+= 1
        hydrated = true
        cookie = nil
    }

    private func loadIfNeeded() async throws {
        guard !hydrated else { return }
        let currentRevision = revision
        let data = try await secrets.read(.session, serverID: serverID)
        guard !hydrated, currentRevision == revision else { return }
        hydrated = true
        if let data {
            if let stored = try? APICoding.decoder().decode(StoredSessionCookie.self, from: data), isValid(stored) {
                cookie = stored
            } else {
                try await clear()
            }
        }
    }

    private func isValid(_ cookie: StoredSessionCookie) -> Bool {
        let domain = cookie.domain.lowercased().trimmingCharacters(in: CharacterSet(charactersIn: ".[ ]"))
        return cookie.name == StoredSessionCookie.sessionName && cookie.origin == origin
            && (origin.host == domain || (cookie.domain.hasPrefix(".") && origin.host.hasSuffix("." + domain)))
            && cookie.path.hasPrefix("/") && !(cookie.isSecure && origin.scheme == .http)
            && (cookie.expiresAt.map { $0 > now() } ?? true)
            && cookie.value.range(of: #"\A[A-Za-z0-9_-]+\z"#, options: .regularExpression) != nil
    }

    private func matchesPath(_ cookiePath: String, url: URL) -> Bool {
        let encoded = URLComponents(url: url, resolvingAgainstBaseURL: false)?.percentEncodedPath ?? url.path
        let path = encoded.isEmpty ? "/" : encoded
        return path == cookiePath || path.hasPrefix(cookiePath + (cookiePath.hasSuffix("/") ? "" : "/"))
    }
}
