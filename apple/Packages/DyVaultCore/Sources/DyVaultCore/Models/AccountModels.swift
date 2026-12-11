import Foundation

public struct CursorSummary: Codable, Equatable, Sendable {
    public let scopeKey: String
    public let backfillCompleted: Bool
    public let backfillCursor: String?
    public let lastIncrementalAt: Date?
    public let lastDeepSyncAt: Date?

    private enum CodingKeys: String, CodingKey {
        case scopeKey = "scope_key"
        case backfillCompleted = "backfill_completed"
        case backfillCursor = "backfill_cursor"
        case lastIncrementalAt = "last_incremental_at"
        case lastDeepSyncAt = "last_deep_sync_at"
    }
}

public struct CredentialsMeta: Codable, Equatable, Sendable {
    public let presentKeys: [String]
    public let missingRecommendedKeys: [String]
    public let cookieCount: Int64?
    public let fingerprintSha2568: String?
    public let detectedFormat: String?

    private enum CodingKeys: String, CodingKey {
        case presentKeys = "present_keys"
        case missingRecommendedKeys = "missing_recommended_keys"
        case cookieCount = "cookie_count"
        case fingerprintSha2568 = "fingerprint_sha256_8"
        case detectedFormat = "detected_format"
    }
}

public struct AccountView: Codable, Equatable, Sendable, Identifiable {
    public let archivedAt: Date?
    public let isArchived: Bool
    public let worksCount: Int64
    public let collectionsCount: Int64
    public let canDelete: Bool
    public let id: RecordID
    public let platform: String
    public let label: String
    public let adapterName: String
    public let secUID: String?
    public let uid: String?
    public let nickname: String?
    public let credentialsMeta: CredentialsMeta
    public let credentialsUpdatedAt: Date?
    public let authStatus: AccountStatus
    public let authStatusReason: String?
    public let lastHealthCheckAt: Date?
    public let cooldownUntil: Date?
    public let syncEnabled: Bool
    public let syncScopes: [SyncScope]
    public let pollIntervalMinutes: Int64
    public let deepSyncIntervalDays: Int64
    public let syncCursors: [CursorSummary]
    public let createdAt: Date
    public let updatedAt: Date

    private enum CodingKeys: String, CodingKey {
        case archivedAt = "archived_at"
        case isArchived = "is_archived"
        case worksCount = "works_count"
        case collectionsCount = "collections_count"
        case canDelete = "can_delete"
        case id
        case platform
        case label
        case adapterName = "adapter_name"
        case secUID = "sec_uid"
        case uid
        case nickname
        case credentialsMeta = "credentials_meta"
        case credentialsUpdatedAt = "credentials_updated_at"
        case authStatus = "auth_status"
        case authStatusReason = "auth_status_reason"
        case lastHealthCheckAt = "last_health_check_at"
        case cooldownUntil = "cooldown_until"
        case syncEnabled = "sync_enabled"
        case syncScopes = "sync_scopes"
        case pollIntervalMinutes = "poll_interval_minutes"
        case deepSyncIntervalDays = "deep_sync_interval_days"
        case syncCursors = "sync_cursors"
        case createdAt = "created_at"
        case updatedAt = "updated_at"
    }
}
