import Foundation

public struct Page<T: Codable & Equatable & Sendable>: Codable, Equatable, Sendable {
    public let items: [T]
    public let total: Int64
    public let page: Int32
    public let pageSize: Int

    private enum CodingKeys: String, CodingKey {
        case items
        case total
        case page
        case pageSize = "page_size"
    }

    public init(items: [T], total: Int64, page: Int32, pageSize: Int) {
        self.items = items
        self.total = total
        self.page = page
        self.pageSize = pageSize
    }
}

public struct JobView: Codable, Equatable, Sendable, Identifiable {
    public let accountLabel: String
    public let targetCreatorNickname: String?
    public let accountNickname: String?
    public let accountArchivedAt: Date?
    public let id: RecordID
    public let accountID: RecordID
    public let scope: JobScope
    public let targetRef: String?
    public let mode: JobMode
    public let trigger: JobTrigger
    public let status: JobStatus
    public let pagesFetched: Int64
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

    public func canCancel(authState: AuthState, selectedAccountID: RecordID?, accountIsArchived: Bool) -> Bool {
        authState == .authenticated && (selectedAccountID == nil || selectedAccountID == accountID)
            && accountArchivedAt == nil && !accountIsArchived && currentStage != "canceling"
            && (status == .queued || status == .running)
    }

    private enum CodingKeys: String, CodingKey {
        case targetCreatorNickname = "target_creator_nickname"
        case accountLabel = "account_label"
        case accountNickname = "account_nickname"
        case accountArchivedAt = "account_archived_at"
        case id
        case accountID = "account_id"
        case scope
        case targetRef = "target_ref"
        case mode
        case trigger
        case status
        case pagesFetched = "pages_fetched"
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

public struct DownloadView: Codable, Equatable, Sendable, Identifiable {
    public let accountID: RecordID?
    public let errorCode: String?
    public let retryScheduled: Bool
    public let retryState: RetryState
    public let accountLabel: String?
    public let accountNickname: String?
    public let accountArchivedAt: Date?
    public let id: RecordID
    public let jobID: RecordID?
    public let workID: RecordID
    public let assetID: RecordID
    public let status: DownloadStatus
    public let attemptCount: Int64
    public let maxAttempts: Int64
    public let bytesDownloaded: Int64
    public let bytesTotal: Int64?
    public let nextRetryAt: Date?
    public let lastError: String?
    public let startedAt: Date?
    public let finishedAt: Date?
    public let createdAt: Date
    public let updatedAt: Date
    public let awemeID: String
    public let workDesc: String
    public let assetRole: AssetRole?
    public let assetSortOrder: Int

    private enum CodingKeys: String, CodingKey {
        case accountID = "account_id"
        case errorCode = "error_code"
        case retryScheduled = "retry_scheduled"
        case retryState = "retry_state"
        case accountLabel = "account_label"
        case accountNickname = "account_nickname"
        case accountArchivedAt = "account_archived_at"
        case id
        case jobID = "job_id"
        case workID = "work_id"
        case assetID = "asset_id"
        case status
        case attemptCount = "attempt_count"
        case maxAttempts = "max_attempts"
        case bytesDownloaded = "bytes_downloaded"
        case bytesTotal = "bytes_total"
        case nextRetryAt = "next_retry_at"
        case lastError = "last_error"
        case startedAt = "started_at"
        case finishedAt = "finished_at"
        case createdAt = "created_at"
        case updatedAt = "updated_at"
        case awemeID = "aweme_id"
        case workDesc = "work_desc"
        case assetRole = "asset_role"
        case assetSortOrder = "asset_sort_order"
    }
}

public struct EventView: Codable, Equatable, Sendable, Identifiable {
    public let accountLabel: String?
    public let accountNickname: String?
    public let accountArchivedAt: Date?
    public let id: RecordID
    public let accountID: RecordID?
    public let jobID: RecordID?
    public let workID: RecordID?
    public let level: EventLevel
    public let category: EventCategory
    public let code: String
    public let message: String
    public let detail: [String: JSONValue]?
    public let acknowledgedAt: Date?
    public let createdAt: Date

    private enum CodingKeys: String, CodingKey {
        case accountLabel = "account_label"
        case accountNickname = "account_nickname"
        case accountArchivedAt = "account_archived_at"
        case id
        case accountID = "account_id"
        case jobID = "job_id"
        case workID = "work_id"
        case level
        case category
        case code
        case message
        case detail
        case acknowledgedAt = "acknowledged_at"
        case createdAt = "created_at"
    }
}

public struct Acknowledgment: Codable, Equatable, Sendable {
    public let acknowledgedCount: Int64

    private enum CodingKeys: String, CodingKey {
        case acknowledgedCount = "acknowledged_count"
    }
}
