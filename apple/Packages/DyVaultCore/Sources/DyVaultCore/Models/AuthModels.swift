import Foundation

public struct AuthView: Codable, Equatable, Sendable {
    public let authMode: AuthMode
    public let authenticated: Bool
    public let nonLoopbackWarning: Bool?

    private enum CodingKeys: String, CodingKey {
        case authMode = "auth_mode"
        case authenticated
        case nonLoopbackWarning = "non_loopback_warning"
    }
}

public struct ApiKeyView: Codable, Equatable, Sendable, Identifiable {
    public let id: RecordID
    public let name: String
    public let keyPrefix: String
    public let lastUsedAt: Date?
    public let revokedAt: Date?

    private enum CodingKeys: String, CodingKey {
        case id
        case name
        case keyPrefix = "key_prefix"
        case lastUsedAt = "last_used_at"
        case revokedAt = "revoked_at"
    }
}

public struct IssuedKey: Codable, Equatable, Sendable, Identifiable {
    public let id: RecordID
    public let name: String
    public let keyPrefix: String
    public let lastUsedAt: Date?
    public let revokedAt: Date?
    public let key: String

    private enum CodingKeys: String, CodingKey {
        case id
        case name
        case keyPrefix = "key_prefix"
        case lastUsedAt = "last_used_at"
        case revokedAt = "revoked_at"
        case key
    }
}
