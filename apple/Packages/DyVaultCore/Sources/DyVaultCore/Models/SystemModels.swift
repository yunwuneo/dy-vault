import Foundation

public struct Health: Codable, Equatable, Sendable {
    public let status: String
    public let version: String
    public let authMode: AuthMode

    private enum CodingKeys: String, CodingKey {
        case status
        case version
        case authMode = "auth_mode"
    }
}

public struct Stats: Codable, Equatable, Sendable {
    public let accountID: RecordID?
    public let totalCreators: Int64
    public let storageStatus: StorageHealth
    public let storageMigrationActive: Bool
    public let pendingRetryDownloads: Int64
    public let totalWorks: Int64
    public let archivedWorks: Int64
    public let pendingOrFailedWorks: Int64
    public let unavailableWorks: Int64
    public let byWorkType: [String: Int64]
    public let byArchiveStatus: [String: Int64]
    public let totalCollections: Int64
    public let totalSizeBytes: Int64
    public let dataFreeBytes: Int64
    public let libraryFreeBytes: Int64
    public let lastSyncAt: Date?
    public let unacknowledgedEvents: Int64

    public init(from decoder: Decoder) throws {
        let fields = try decoder.container(keyedBy: CodingKeys.self)
        accountID = try fields.decodeIfPresent(RecordID.self, forKey: .accountID)
        totalCreators = try fields.decodeIfPresent(Int64.self, forKey: .totalCreators) ?? 0
        storageStatus = try fields.decodeIfPresent(StorageHealth.self, forKey: .storageStatus) ?? .online
        storageMigrationActive = try fields.decodeIfPresent(Bool.self, forKey: .storageMigrationActive) ?? false
        pendingRetryDownloads = try fields.decode(Int64.self, forKey: .pendingRetryDownloads)
        totalWorks = try fields.decode(Int64.self, forKey: .totalWorks)
        archivedWorks = try fields.decode(Int64.self, forKey: .archivedWorks)
        pendingOrFailedWorks = try fields.decode(Int64.self, forKey: .pendingOrFailedWorks)
        unavailableWorks = try fields.decode(Int64.self, forKey: .unavailableWorks)
        byWorkType = try fields.decode([String: Int64].self, forKey: .byWorkType)
        byArchiveStatus = try fields.decode([String: Int64].self, forKey: .byArchiveStatus)
        totalCollections = try fields.decode(Int64.self, forKey: .totalCollections)
        totalSizeBytes = try fields.decode(Int64.self, forKey: .totalSizeBytes)
        dataFreeBytes = try fields.decode(Int64.self, forKey: .dataFreeBytes)
        libraryFreeBytes = try fields.decode(Int64.self, forKey: .libraryFreeBytes)
        lastSyncAt = try fields.decodeIfPresent(Date.self, forKey: .lastSyncAt)
        unacknowledgedEvents = try fields.decode(Int64.self, forKey: .unacknowledgedEvents)
    }

    private enum CodingKeys: String, CodingKey {
        case totalCreators = "total_creators"
        case storageStatus = "storage_status"
        case storageMigrationActive = "storage_migration_active"
        case accountID = "account_id"
        case pendingRetryDownloads = "pending_retry_downloads"
        case totalWorks = "total_works"
        case archivedWorks = "archived_works"
        case pendingOrFailedWorks = "pending_or_failed_works"
        case unavailableWorks = "unavailable_works"
        case byWorkType = "by_work_type"
        case byArchiveStatus = "by_archive_status"
        case totalCollections = "total_collections"
        case totalSizeBytes = "total_size_bytes"
        case dataFreeBytes = "data_free_bytes"
        case libraryFreeBytes = "library_free_bytes"
        case lastSyncAt = "last_sync_at"
        case unacknowledgedEvents = "unacknowledged_events"
    }
}

public struct DashboardSummary: Codable, Equatable, Sendable {
    public let totalWorks: Int64
    public let totalCreators: Int64
    public let archivedWorks: Int64
    public let pendingOrFailedWorks: Int64
    public let metadataOnlyWorks: Int64
    public let unavailableWorks: Int64
    public let unavailableRetainedWorks: Int64
    public let totalCollections: Int64
    public let lastSyncAt: Date?
    public let unacknowledgedEvents: Int64

    public init(from decoder: Decoder) throws {
        let fields = try decoder.container(keyedBy: CodingKeys.self)
        totalWorks = try fields.decode(Int64.self, forKey: .totalWorks)
        totalCreators = try fields.decodeIfPresent(Int64.self, forKey: .totalCreators) ?? 0
        archivedWorks = try fields.decode(Int64.self, forKey: .archivedWorks)
        pendingOrFailedWorks = try fields.decode(Int64.self, forKey: .pendingOrFailedWorks)
        metadataOnlyWorks = try fields.decode(Int64.self, forKey: .metadataOnlyWorks)
        unavailableWorks = try fields.decode(Int64.self, forKey: .unavailableWorks)
        unavailableRetainedWorks = try fields.decode(Int64.self, forKey: .unavailableRetainedWorks)
        totalCollections = try fields.decode(Int64.self, forKey: .totalCollections)
        lastSyncAt = try fields.decodeIfPresent(Date.self, forKey: .lastSyncAt)
        unacknowledgedEvents = try fields.decode(Int64.self, forKey: .unacknowledgedEvents)
    }

    private enum CodingKeys: String, CodingKey {
        case totalCreators = "total_creators"
        case totalWorks = "total_works"
        case archivedWorks = "archived_works"
        case pendingOrFailedWorks = "pending_or_failed_works"
        case metadataOnlyWorks = "metadata_only_works"
        case unavailableWorks = "unavailable_works"
        case unavailableRetainedWorks = "unavailable_retained_works"
        case totalCollections = "total_collections"
        case lastSyncAt = "last_sync_at"
        case unacknowledgedEvents = "unacknowledged_events"
    }
}

public struct DashboardAttentionDownload: Codable, Equatable, Sendable, Identifiable {
    public let id: RecordID
    public let jobID: RecordID?
    public let workID: RecordID
    public let awemeID: String
    public let workDesc: String
    public let assetID: RecordID
    public let assetRole: AssetRole
    public let assetSortOrder: Int
    public let accountID: RecordID?
    public let accountLabel: String?
    public let accountNickname: String?
    public let accountArchivedAt: Date?
    public let status: AttentionDownloadStatus
    public let retryState: AttentionRetryState
    public let errorCode: String?
    public let lastError: String?
    public let attemptCount: Int64
    public let maxAttempts: Int64
    public let nextRetryAt: Date?
    public let finishedAt: Date?
    public let updatedAt: Date

    private enum CodingKeys: String, CodingKey {
        case id
        case jobID = "job_id"
        case workID = "work_id"
        case awemeID = "aweme_id"
        case workDesc = "work_desc"
        case assetID = "asset_id"
        case assetRole = "asset_role"
        case assetSortOrder = "asset_sort_order"
        case accountID = "account_id"
        case accountLabel = "account_label"
        case accountNickname = "account_nickname"
        case accountArchivedAt = "account_archived_at"
        case status
        case retryState = "retry_state"
        case errorCode = "error_code"
        case lastError = "last_error"
        case attemptCount = "attempt_count"
        case maxAttempts = "max_attempts"
        case nextRetryAt = "next_retry_at"
        case finishedAt = "finished_at"
        case updatedAt = "updated_at"
    }
}

public struct DashboardDownloads: Codable, Equatable, Sendable {
    public let queued: Int64
    public let running: Int64
    public let pendingRetry: Int64
    public let scheduledRetry: Int64
    public let pausedAccountRetry: Int64
    public let exhausted: Int64
    public let nonRetryable: Int64
    public let manualAttention: Int64
    public let attentionTotal: Int64
    public let attentionItems: [DashboardAttentionDownload]

    private enum CodingKeys: String, CodingKey {
        case queued
        case running
        case pendingRetry = "pending_retry"
        case scheduledRetry = "scheduled_retry"
        case pausedAccountRetry = "paused_account_retry"
        case exhausted
        case nonRetryable = "non_retryable"
        case manualAttention = "manual_attention"
        case attentionTotal = "attention_total"
        case attentionItems = "attention_items"
    }
}

public struct DashboardStorage: Codable, Equatable, Sendable {
    public let totalSizeBytes: Int64
    public let storageStatus: StorageHealth
    public let storageMigrationActive: Bool
    public let byWorkType: [String: Int64]
    public let libraryTotalBytes: Int64?
    public let libraryUsedBytes: Int64?
    public let libraryFreeBytes: Int64?
    public let dataTotalBytes: Int64?
    public let dataUsedBytes: Int64?
    public let dataFreeBytes: Int64?
    public let sameFilesystem: Bool?

    public init(from decoder: Decoder) throws {
        let fields = try decoder.container(keyedBy: CodingKeys.self)
        totalSizeBytes = try fields.decode(Int64.self, forKey: .totalSizeBytes)
        storageStatus = try fields.decodeIfPresent(StorageHealth.self, forKey: .storageStatus) ?? .online
        storageMigrationActive = try fields.decodeIfPresent(Bool.self, forKey: .storageMigrationActive) ?? false
        byWorkType = try fields.decode([String: Int64].self, forKey: .byWorkType)
        libraryTotalBytes = try fields.decodeIfPresent(Int64.self, forKey: .libraryTotalBytes)
        libraryUsedBytes = try fields.decodeIfPresent(Int64.self, forKey: .libraryUsedBytes)
        libraryFreeBytes = try fields.decodeIfPresent(Int64.self, forKey: .libraryFreeBytes)
        dataTotalBytes = try fields.decodeIfPresent(Int64.self, forKey: .dataTotalBytes)
        dataUsedBytes = try fields.decodeIfPresent(Int64.self, forKey: .dataUsedBytes)
        dataFreeBytes = try fields.decodeIfPresent(Int64.self, forKey: .dataFreeBytes)
        sameFilesystem = try fields.decodeIfPresent(Bool.self, forKey: .sameFilesystem)
    }

    private enum CodingKeys: String, CodingKey {
        case storageStatus = "storage_status"
        case storageMigrationActive = "storage_migration_active"
        case totalSizeBytes = "total_size_bytes"
        case byWorkType = "by_work_type"
        case libraryTotalBytes = "library_total_bytes"
        case libraryUsedBytes = "library_used_bytes"
        case libraryFreeBytes = "library_free_bytes"
        case dataTotalBytes = "data_total_bytes"
        case dataUsedBytes = "data_used_bytes"
        case dataFreeBytes = "data_free_bytes"
        case sameFilesystem = "same_filesystem"
    }
}

public struct DashboardDistributions: Codable, Equatable, Sendable {
    public let byArchiveStatus: [String: Int64]
    public let byWorkType: [String: Int64]
    public let bySource: [String: Int64]
    public let byAvailability: [String: Int64]
    public let byCodec: [String: Int64]

    private enum CodingKeys: String, CodingKey {
        case byArchiveStatus = "by_archive_status"
        case byWorkType = "by_work_type"
        case bySource = "by_source"
        case byAvailability = "by_availability"
        case byCodec = "by_codec"
    }
}

public struct DashboardTrendPoint: Codable, Equatable, Sendable {
    public let date: String
    public let discovered: Int64
    public let archived: Int64

    private enum CodingKeys: String, CodingKey {
        case date
        case discovered
        case archived
    }
}

public struct DashboardTrend: Codable, Equatable, Sendable {
    public let days: Int64
    public let tzOffsetMinutes: Int64
    public let points: [DashboardTrendPoint]

    private enum CodingKeys: String, CodingKey {
        case days
        case tzOffsetMinutes = "tz_offset_minutes"
        case points
    }
}

public struct DashboardJobItem: Codable, Equatable, Sendable, Identifiable {
    public let id: RecordID
    public let targetCreatorNickname: String?
    public let accountID: RecordID
    public let accountLabel: String
    public let accountNickname: String?
    public let accountArchivedAt: Date?
    public let scope: JobScope
    public let targetRef: String?
    public let mode: JobMode
    public let trigger: JobTrigger
    public let status: JobStatus
    public let worksSeen: Int64
    public let worksCreated: Int64
    public let worksUpdated: Int64
    public let worksDisappeared: Int64
    public let assetsDownloaded: Int64
    public let assetsFailed: Int64
    public let currentStage: String?
    public let errorCode: String?
    public let errorMessage: String?
    public let startedAt: Date?
    public let finishedAt: Date?
    public let createdAt: Date

    private enum CodingKeys: String, CodingKey {
        case targetCreatorNickname = "target_creator_nickname"
        case id
        case accountID = "account_id"
        case accountLabel = "account_label"
        case accountNickname = "account_nickname"
        case accountArchivedAt = "account_archived_at"
        case scope
        case targetRef = "target_ref"
        case mode
        case trigger
        case status
        case worksSeen = "works_seen"
        case worksCreated = "works_created"
        case worksUpdated = "works_updated"
        case worksDisappeared = "works_disappeared"
        case assetsDownloaded = "assets_downloaded"
        case assetsFailed = "assets_failed"
        case currentStage = "current_stage"
        case errorCode = "error_code"
        case errorMessage = "error_message"
        case startedAt = "started_at"
        case finishedAt = "finished_at"
        case createdAt = "created_at"
    }
}

public struct DashboardResponse: Codable, Equatable, Sendable {
    public let generatedAt: Date
    public let accountID: RecordID?
    public let summary: DashboardSummary
    public let downloads: DashboardDownloads
    public let storage: DashboardStorage
    public let distributions: DashboardDistributions
    public let trend: DashboardTrend
    public let recentJobs: [DashboardJobItem]

    private enum CodingKeys: String, CodingKey {
        case generatedAt = "generated_at"
        case accountID = "account_id"
        case summary
        case downloads
        case storage
        case distributions
        case trend
        case recentJobs = "recent_jobs"
    }
}
