import Foundation

public struct DownloadProgressEvent: Decodable, Equatable, Sendable {
    public let id: RecordID
    public let taskID: RecordID
    public let jobID: RecordID?
    public let accountID: RecordID?
    public let workID: RecordID
    public let assetID: RecordID
    public let status: DownloadStatus
    public let bytesDownloaded: Int64
    public let bytesTotal: Int64?

    fileprivate enum CodingKeys: String, CodingKey {
        case id, status
        case taskID = "task_id"
        case jobID = "job_id"
        case accountID = "account_id"
        case workID = "work_id"
        case assetID = "asset_id"
        case bytesDownloaded = "bytes_downloaded"
        case bytesTotal = "bytes_total"
    }
}

public struct DownloadUpdatedEvent: Decodable, Equatable, Sendable {
    public let progress: DownloadProgressEvent
    public let lastError: String?
    public let errorCode: String?
    public let attemptCount: Int64
    public let maxAttempts: Int64
    public let nextRetryAt: Date?
    public let retryState: RetryState
    public let retryScheduled: Bool

    private enum CodingKeys: String, CodingKey {
        case lastError = "last_error"
        case errorCode = "error_code"
        case attemptCount = "attempt_count"
        case maxAttempts = "max_attempts"
        case nextRetryAt = "next_retry_at"
        case retryState = "retry_state"
        case retryScheduled = "retry_scheduled"
    }

    public init(from decoder: Decoder) throws {
        progress = try DownloadProgressEvent(from: decoder)
        let fields = try decoder.container(keyedBy: CodingKeys.self)
        lastError = try fields.decodeIfPresent(String.self, forKey: .lastError)
        errorCode = try fields.decodeIfPresent(String.self, forKey: .errorCode)
        attemptCount = try fields.decode(Int64.self, forKey: .attemptCount)
        maxAttempts = try fields.decode(Int64.self, forKey: .maxAttempts)
        nextRetryAt = try fields.decodeIfPresent(Date.self, forKey: .nextRetryAt)
        retryState = try fields.decode(RetryState.self, forKey: .retryState)
        retryScheduled = try fields.decode(Bool.self, forKey: .retryScheduled)
    }
}

public struct ImportProgressEvent: Decodable, Equatable, Sendable {
    public enum Phase: Equatable, Sendable {
        case scanning(entries: Int64, files: Int64, ignored: Int64?)
        case running(processed: Int64, imported: Int64, merged: Int64, skipped: Int64, failed: Int64, bytesCopied: Int64)
    }

    public let id: RecordID
    public let batchID: RecordID
    public let currentStage: String?
    public let currentLabel: String?
    public let phase: Phase

    private enum CodingKeys: String, CodingKey {
        case id, status
        case batchID = "batch_id"
        case currentStage = "current_stage"
        case currentLabel = "current_label"
        case scannedEntries = "scanned_entries"
        case scannedFiles = "scanned_files"
        case ignoredFiles = "ignored_files"
        case itemsProcessed = "items_processed"
        case itemsImported = "items_imported"
        case itemsMerged = "items_merged"
        case itemsSkipped = "items_skipped"
        case itemsFailed = "items_failed"
        case bytesCopied = "bytes_copied"
    }

    public init(from decoder: Decoder) throws {
        let fields = try decoder.container(keyedBy: CodingKeys.self)
        id = try fields.decode(RecordID.self, forKey: .id)
        batchID = try fields.decode(RecordID.self, forKey: .batchID)
        currentStage = try fields.decodeIfPresent(String.self, forKey: .currentStage)
        currentLabel = try fields.decodeIfPresent(String.self, forKey: .currentLabel)
        switch try fields.decode(ImportStatus.self, forKey: .status) {
        case .scanning:
            phase = try .scanning(entries: fields.decode(Int64.self, forKey: .scannedEntries),
                                  files: fields.decode(Int64.self, forKey: .scannedFiles),
                                  ignored: fields.decodeIfPresent(Int64.self, forKey: .ignoredFiles))
        case .running:
            phase = try .running(processed: fields.decode(Int64.self, forKey: .itemsProcessed),
                                 imported: fields.decode(Int64.self, forKey: .itemsImported),
                                 merged: fields.decode(Int64.self, forKey: .itemsMerged),
                                 skipped: fields.decode(Int64.self, forKey: .itemsSkipped),
                                 failed: fields.decode(Int64.self, forKey: .itemsFailed),
                                 bytesCopied: fields.decode(Int64.self, forKey: .bytesCopied))
        default:
            throw DecodingError.dataCorruptedError(forKey: .status, in: fields, debugDescription: "Unknown import progress phase")
        }
    }
}

public struct WorkArchivedEvent: Decodable, Equatable, Sendable {
    public let id: RecordID
    public let workID: RecordID
    public let awemeID: String
    public let archiveStatus: ArchiveStatus
    public let batchID: RecordID?

    private enum CodingKeys: String, CodingKey {
        case id
        case workID = "work_id"
        case awemeID = "aweme_id"
        case archiveStatus = "archive_status"
        case batchID = "batch_id"
    }
}

public struct WorkInteractionUpdatedEvent: Decodable, Equatable, Sendable {
    public let id: RecordID
    public let workID: RecordID
    public let awemeID: String
    public let accountID: RecordID?
    public let liked: Bool
    public let bookmarked: Bool
    public let likedSyncStatus: InteractionSyncStatus
    public let bookmarkedSyncStatus: InteractionSyncStatus
    public let availability: Availability
    public let diggCount: Int64?
    public let collectCount: Int64?

    private enum CodingKeys: String, CodingKey {
        case id
        case workID = "work_id"
        case awemeID = "aweme_id"
        case accountID = "account_id"
        case liked
        case bookmarked
        case likedSyncStatus = "liked_sync_status"
        case bookmarkedSyncStatus = "bookmarked_sync_status"
        case availability
        case diggCount = "digg_count"
        case collectCount = "collect_count"
    }
}

public struct AccountStatusEvent: Decodable, Equatable, Sendable {
    public let id: RecordID
    public let accountID: RecordID
    public let authStatus: AccountStatus
    public let authStatusReason: String?
    public let archivedAt: Date?

    private enum CodingKeys: String, CodingKey {
        case id
        case accountID = "account_id"
        case authStatus = "auth_status"
        case authStatusReason = "auth_status_reason"
        case archivedAt = "archived_at"
    }
}

public struct AccountDeletedEvent: Decodable, Equatable, Sendable {
    public let id: RecordID
    public let accountID: RecordID

    private enum CodingKeys: String, CodingKey {
        case id
        case accountID = "account_id"
    }
}

public struct CreatorUpdatedEvent: Codable, Equatable, Sendable {
    public let id: RecordID
    public let creatorID: RecordID
    public let accountID: RecordID
    public let state: CreatorState

    private enum CodingKeys: String, CodingKey {
        case id
        case creatorID = "creator_id"
        case accountID = "account_id"
        case state
    }
}

public struct CreatorMergedEvent: Codable, Equatable, Sendable {
    public let id: RecordID
    public let creatorID: RecordID
    public let accountID: RecordID
    public let mergedFromCreatorID: RecordID
    public let mergedIntoCreatorID: RecordID

    private enum CodingKeys: String, CodingKey {
        case id
        case creatorID = "creator_id"
        case accountID = "account_id"
        case mergedFromCreatorID = "merged_from_creator_id"
        case mergedIntoCreatorID = "merged_into_creator_id"
    }
}

public struct StorageProgressEvent: Codable, Equatable, Sendable, Identifiable {
    public let id: RecordID
    public let currentStage: StorageMigrationStage
    public private(set) var cancelRequested: Bool
    public let filesTotal: Int64
    public let filesCopied: Int64
    public let filesSkipped: Int64
    public let filesFailed: Int64
    public let bytesTotal: Int64
    public let bytesCopied: Int64
    public let bytesSkipped: Int64
    public let bytesVerified: Int64
    public let worksProcessed: Int64
    public let worksCopied: Int64
    public let worksSkipped: Int64
    public let worksFailed: Int64

    func preservingCancellation(from previous: Self?) -> Self {
        var event = self
        event.cancelRequested = cancelRequested || previous?.cancelRequested == true
        return event
    }

    private enum CodingKeys: String, CodingKey {
        case id
        case currentStage = "current_stage"
        case cancelRequested = "cancel_requested"
        case filesTotal = "files_total"
        case filesCopied = "files_copied"
        case filesSkipped = "files_skipped"
        case filesFailed = "files_failed"
        case bytesTotal = "bytes_total"
        case bytesCopied = "bytes_copied"
        case bytesSkipped = "bytes_skipped"
        case bytesVerified = "bytes_verified"
        case worksProcessed = "works_processed"
        case worksCopied = "works_copied"
        case worksSkipped = "works_skipped"
        case worksFailed = "works_failed"
    }
}

public struct StorageLocationEvent: Codable, Equatable, Sendable {
    public let source: StorageSource
    public let health: StorageHealth
    public let code: String?
    public let vaultID: String?
    public let checkedAt: Date

    private enum CodingKeys: String, CodingKey {
        case source
        case health
        case code
        case vaultID = "vault_id"
        case checkedAt = "checked_at"
    }
}

public enum SSEEvent: Equatable, Sendable {
    case downloadProgress(DownloadProgressEvent)
    case downloadUpdated(DownloadUpdatedEvent)
    case jobUpdated(JobView)
    case importUpdated(ImportBatchView)
    case importProgress(ImportProgressEvent)
    case workArchived(WorkArchivedEvent)
    case workInteractionUpdated(WorkInteractionUpdatedEvent)
    case accountStatusChanged(AccountStatusEvent)
    case accountDeleted(AccountDeletedEvent)
    case eventCreated(EventView)
    case creatorUpdated(CreatorUpdatedEvent)
    case creatorMerged(CreatorMergedEvent)
    case storageMigrationProgress(StorageProgressEvent)
    case storageMigrationUpdated(StorageMigrationView)
    case storageLocationUpdated(StorageLocationEvent)
    case resyncRequired

    public init?(frame: SSEFrame) throws {
        let data = Data(frame.data.utf8)
        let decoder = APICoding.decoder()
        switch frame.event {
        case "download.progress": self = try .downloadProgress(decoder.decode(DownloadProgressEvent.self, from: data))
        case "download.updated": self = try .downloadUpdated(decoder.decode(DownloadUpdatedEvent.self, from: data))
        case "job.updated": self = try .jobUpdated(decoder.decode(JobView.self, from: data))
        case "import.updated": self = try .importUpdated(decoder.decode(ImportBatchView.self, from: data))
        case "import.progress": self = try .importProgress(decoder.decode(ImportProgressEvent.self, from: data))
        case "work.archived": self = try .workArchived(decoder.decode(WorkArchivedEvent.self, from: data))
        case "work.interaction_updated":
            self = try .workInteractionUpdated(decoder.decode(WorkInteractionUpdatedEvent.self, from: data))
        case "account.status_changed": self = try .accountStatusChanged(decoder.decode(AccountStatusEvent.self, from: data))
        case "account.deleted": self = try .accountDeleted(decoder.decode(AccountDeletedEvent.self, from: data))
        case "event.created": self = try .eventCreated(decoder.decode(EventView.self, from: data))
        case "creator.updated": self = try .creatorUpdated(decoder.decode(CreatorUpdatedEvent.self, from: data))
        case "creator.merged": self = try .creatorMerged(decoder.decode(CreatorMergedEvent.self, from: data))
        case "storage.migration.progress": self = try .storageMigrationProgress(decoder.decode(StorageProgressEvent.self, from: data))
        case "storage.migration.updated": self = try .storageMigrationUpdated(decoder.decode(StorageMigrationView.self, from: data))
        case "storage.location.updated": self = try .storageLocationUpdated(decoder.decode(StorageLocationEvent.self, from: data))
        case "resync.required":
            _ = try decoder.decode([String: JSONValue].self, from: data)
            self = .resyncRequired
        default: return nil
        }
    }
}
