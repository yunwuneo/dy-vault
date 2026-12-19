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
    public let occurrenceCount: Int
    public let firstSeenAt: Date?
    public let lastSeenAt: Date?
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
        case occurrenceCount = "occurrence_count"
        case firstSeenAt = "first_seen_at"
        case lastSeenAt = "last_seen_at"
        case acknowledgedAt = "acknowledged_at"
        case createdAt = "created_at"
    }

    public init(
        accountLabel: String? = nil,
        accountNickname: String? = nil,
        accountArchivedAt: Date? = nil,
        id: RecordID,
        accountID: RecordID? = nil,
        jobID: RecordID? = nil,
        workID: RecordID? = nil,
        level: EventLevel,
        category: EventCategory,
        code: String,
        message: String,
        detail: [String: JSONValue]? = nil,
        occurrenceCount: Int = 1,
        firstSeenAt: Date? = nil,
        lastSeenAt: Date? = nil,
        acknowledgedAt: Date? = nil,
        createdAt: Date
    ) {
        self.accountLabel = accountLabel
        self.accountNickname = accountNickname
        self.accountArchivedAt = accountArchivedAt
        self.id = id
        self.accountID = accountID
        self.jobID = jobID
        self.workID = workID
        self.level = level
        self.category = category
        self.code = code
        self.message = message
        self.detail = detail
        self.occurrenceCount = max(1, occurrenceCount)
        self.firstSeenAt = firstSeenAt
        self.lastSeenAt = lastSeenAt
        self.acknowledgedAt = acknowledgedAt
        self.createdAt = createdAt
    }

    public init(from decoder: any Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        accountLabel = try container.decodeIfPresent(String.self, forKey: .accountLabel)
        accountNickname = try container.decodeIfPresent(String.self, forKey: .accountNickname)
        accountArchivedAt = try container.decodeIfPresent(Date.self, forKey: .accountArchivedAt)
        id = try container.decode(RecordID.self, forKey: .id)
        accountID = try container.decodeIfPresent(RecordID.self, forKey: .accountID)
        jobID = try container.decodeIfPresent(RecordID.self, forKey: .jobID)
        workID = try container.decodeIfPresent(RecordID.self, forKey: .workID)
        level = try container.decode(EventLevel.self, forKey: .level)
        category = try container.decode(EventCategory.self, forKey: .category)
        code = try container.decode(String.self, forKey: .code)
        message = try container.decode(String.self, forKey: .message)
        detail = try container.decodeIfPresent([String: JSONValue].self, forKey: .detail)
        let decodedCount = try container.decodeIfPresent(Int.self, forKey: .occurrenceCount)
        let detailCount = detail?["occurrence_count"]?.intValue
        occurrenceCount = max(1, decodedCount ?? detailCount ?? 1)
        let decodedFirst = try container.decodeIfPresent(Date.self, forKey: .firstSeenAt)
        let detailFirst: Date? = if case .string(let raw) = detail?["first_seen_at"] { APICoding.parseDate(raw) } else { nil }
        firstSeenAt = decodedFirst ?? detailFirst
        let decodedLast = try container.decodeIfPresent(Date.self, forKey: .lastSeenAt)
        let detailLast: Date? = if case .string(let raw) = detail?["last_seen_at"] { APICoding.parseDate(raw) } else { nil }
        lastSeenAt = decodedLast ?? detailLast
        acknowledgedAt = try container.decodeIfPresent(Date.self, forKey: .acknowledgedAt)
        createdAt = try container.decode(Date.self, forKey: .createdAt)
    }
}

public struct Acknowledgment: Codable, Equatable, Sendable {
    public let acknowledgedCount: Int64

    private enum CodingKeys: String, CodingKey {
        case acknowledgedCount = "acknowledged_count"
    }
}
