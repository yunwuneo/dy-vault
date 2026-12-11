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
    public let creatorsCount: Int64
    public let syncCreatorsEnabled: Bool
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

    public init(from decoder: Decoder) throws {
        let fields = try decoder.container(keyedBy: CodingKeys.self)
        archivedAt = try fields.decodeIfPresent(Date.self, forKey: .archivedAt)
        creatorsCount = try fields.decodeIfPresent(Int64.self, forKey: .creatorsCount) ?? 0
        syncCreatorsEnabled = try fields.decodeIfPresent(Bool.self, forKey: .syncCreatorsEnabled) ?? false
        isArchived = try fields.decode(Bool.self, forKey: .isArchived)
        worksCount = try fields.decode(Int64.self, forKey: .worksCount)
        collectionsCount = try fields.decode(Int64.self, forKey: .collectionsCount)
        canDelete = try fields.decode(Bool.self, forKey: .canDelete)
        id = try fields.decode(RecordID.self, forKey: .id)
        platform = try fields.decode(String.self, forKey: .platform)
        label = try fields.decode(String.self, forKey: .label)
        adapterName = try fields.decode(String.self, forKey: .adapterName)
        secUID = try fields.decodeIfPresent(String.self, forKey: .secUID)
        uid = try fields.decodeIfPresent(String.self, forKey: .uid)
        nickname = try fields.decodeIfPresent(String.self, forKey: .nickname)
        credentialsMeta = try fields.decode(CredentialsMeta.self, forKey: .credentialsMeta)
        credentialsUpdatedAt = try fields.decodeIfPresent(Date.self, forKey: .credentialsUpdatedAt)
        authStatus = try fields.decode(AccountStatus.self, forKey: .authStatus)
        authStatusReason = try fields.decodeIfPresent(String.self, forKey: .authStatusReason)
        lastHealthCheckAt = try fields.decodeIfPresent(Date.self, forKey: .lastHealthCheckAt)
        cooldownUntil = try fields.decodeIfPresent(Date.self, forKey: .cooldownUntil)
        syncEnabled = try fields.decode(Bool.self, forKey: .syncEnabled)
        syncScopes = try fields.decode([SyncScope].self, forKey: .syncScopes)
        pollIntervalMinutes = try fields.decode(Int64.self, forKey: .pollIntervalMinutes)
        deepSyncIntervalDays = try fields.decode(Int64.self, forKey: .deepSyncIntervalDays)
        syncCursors = try fields.decode([CursorSummary].self, forKey: .syncCursors)
        createdAt = try fields.decode(Date.self, forKey: .createdAt)
        updatedAt = try fields.decode(Date.self, forKey: .updatedAt)
    }

    private enum CodingKeys: String, CodingKey {
        case creatorsCount = "creators_count"
        case syncCreatorsEnabled = "sync_creators_enabled"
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
