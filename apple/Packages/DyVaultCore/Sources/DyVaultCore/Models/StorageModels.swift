import Foundation

public enum StorageSource: OpenWireEnum {
    case envDefault
    case database
    case unknown(String)

    public init(rawValue: String) {
        self = switch rawValue {
        case "env_default": .envDefault
        case "database": .database
        default: .unknown(rawValue)
        }
    }

    public var rawValue: String {
        switch self {
        case .envDefault: "env_default"
        case .database: "database"
        case .unknown(let value): value
        }
    }
}

public enum StorageHealth: OpenWireEnum {
    case online
    case readOnly
    case offline
    case unknown(String)

    public init(rawValue: String) {
        self = switch rawValue {
        case "online": .online
        case "read_only": .readOnly
        case "offline": .offline
        default: .unknown(rawValue)
        }
    }

    public var rawValue: String {
        switch self {
        case .online: "online"
        case .readOnly: "read_only"
        case .offline: "offline"
        case .unknown(let value): value
        }
    }
}

public enum StorageMigrationMode: OpenWireEnum {
    case migrate
    case switchOnly
    case unknown(String)

    public init(rawValue: String) {
        self = switch rawValue {
        case "migrate": .migrate
        case "switch_only": .switchOnly
        default: .unknown(rawValue)
        }
    }

    public var rawValue: String {
        switch self {
        case .migrate: "migrate"
        case .switchOnly: "switch_only"
        case .unknown(let value): value
        }
    }
}

public enum StorageMigrationStatus: OpenWireEnum {
    case running
    case switching
    case succeeded
    case failed
    case canceled
    case interrupted
    case unknown(String)

    public init(rawValue: String) {
        self = switch rawValue {
        case "running": .running
        case "switching": .switching
        case "succeeded": .succeeded
        case "failed": .failed
        case "canceled": .canceled
        case "interrupted": .interrupted
        default: .unknown(rawValue)
        }
    }

    public var rawValue: String {
        switch self {
        case .running: "running"
        case .switching: "switching"
        case .succeeded: "succeeded"
        case .failed: "failed"
        case .canceled: "canceled"
        case .interrupted: "interrupted"
        case .unknown(let value): value
        }
    }
}

public enum StorageMigrationStage: OpenWireEnum {
    case preparing
    case scanning
    case copying
    case switching
    case cleaning
    case unknown(String)

    public init(rawValue: String) {
        self = switch rawValue {
        case "preparing": .preparing
        case "scanning": .scanning
        case "copying": .copying
        case "switching": .switching
        case "cleaning": .cleaning
        default: .unknown(rawValue)
        }
    }

    public var rawValue: String {
        switch self {
        case .preparing: "preparing"
        case .scanning: "scanning"
        case .copying: "copying"
        case .switching: "switching"
        case .cleaning: "cleaning"
        case .unknown(let value): value
        }
    }
}

public enum StorageSourcePolicy: OpenWireEnum {
    case keepSource
    case deleteSource
    case unknown(String)

    public init(rawValue: String) {
        self = switch rawValue {
        case "keep_source": .keepSource
        case "delete_source": .deleteSource
        default: .unknown(rawValue)
        }
    }

    public var rawValue: String {
        switch self {
        case .keepSource: "keep_source"
        case .deleteSource: "delete_source"
        case .unknown(let value): value
        }
    }
}

public enum StorageConflictPolicy: OpenWireEnum {
    case abort
    case skip
    case unknown(String)

    public init(rawValue: String) {
        self = switch rawValue {
        case "abort": .abort
        case "skip": .skip
        default: .unknown(rawValue)
        }
    }

    public var rawValue: String {
        switch self {
        case .abort: "abort"
        case .skip: "skip"
        case .unknown(let value): value
        }
    }
}

public enum StorageCleanupStatus: OpenWireEnum {
    case notRequested
    case pending
    case running
    case succeeded
    case partial
    case failed
    case interrupted
    case unknown(String)

    public init(rawValue: String) {
        self = switch rawValue {
        case "not_requested": .notRequested
        case "pending": .pending
        case "running": .running
        case "succeeded": .succeeded
        case "partial": .partial
        case "failed": .failed
        case "interrupted": .interrupted
        default: .unknown(rawValue)
        }
    }

    public var rawValue: String {
        switch self {
        case .notRequested: "not_requested"
        case .pending: "pending"
        case .running: "running"
        case .succeeded: "succeeded"
        case .partial: "partial"
        case .failed: "failed"
        case .interrupted: "interrupted"
        case .unknown(let value): value
        }
    }
}

public enum StorageAccessState: Equatable, Sendable {
    case unknown, allowed, forbidden
}

public struct StorageLibrarySummary: Codable, Equatable, Sendable {
    public let root: String?
    public let available: Bool
    public let writable: Bool

    private enum CodingKeys: String, CodingKey {
        case root
        case available
        case writable
    }
}

public struct StorageDiskView: Codable, Equatable, Sendable {
    public let totalBytes: Int64?
    public let usedBytes: Int64?
    public let freeBytes: Int64?

    private enum CodingKeys: String, CodingKey {
        case totalBytes = "total_bytes"
        case usedBytes = "used_bytes"
        case freeBytes = "free_bytes"
    }
}

public struct StorageBlockersView: Codable, Equatable, Sendable {
    public let activeSyncJobs: Int64
    public let activeDownloadTasks: Int64
    public let activeImportBatches: Int64
    public let stagedUploadBatches: [RecordID]

    private enum CodingKeys: String, CodingKey {
        case activeSyncJobs = "active_sync_jobs"
        case activeDownloadTasks = "active_download_tasks"
        case activeImportBatches = "active_import_batches"
        case stagedUploadBatches = "staged_upload_batches"
    }
}

public struct StorageFailureView: Codable, Equatable, Sendable {
    public let code: String
    public let rel: String
    public let message: String

    private enum CodingKeys: String, CodingKey {
        case code
        case rel
        case message
    }
}

public struct StorageMigrationView: Codable, Equatable, Sendable, Identifiable {
    public let id: RecordID
    public let mode: StorageMigrationMode
    public let status: StorageMigrationStatus
    public let sourcePolicy: StorageSourcePolicy
    public let conflictPolicy: StorageConflictPolicy
    public let verifyReadback: Bool
    public let allowMissingSourceFiles: Bool
    public let sameFilesystem: Bool?
    public let targetVaultID: String?
    public let currentStage: StorageMigrationStage?
    public let cancelRequested: Bool
    public let worksTotal: Int64
    public let worksProcessed: Int64
    public let worksCopied: Int64
    public let worksSkipped: Int64
    public let worksFailed: Int64
    public let orphanWorksCount: Int64
    public let filesTotal: Int64
    public let filesCopied: Int64
    public let filesSkipped: Int64
    public let filesFailed: Int64
    public let bytesTotal: Int64
    public let bytesCopied: Int64
    public let bytesSkipped: Int64
    public let bytesVerified: Int64
    public let failuresTruncated: Bool
    public let errorCode: String?
    public let errorMessage: String?
    public let startedAtRaw: String
    public let switchedAtRaw: String?
    public let finishedAt: Date?
    public let createdAt: Date
    public let updatedAtRaw: String
    public let cleanupStatus: StorageCleanupStatus
    public let cleanupFilesDeleted: Int64
    public let cleanupFilesSkipped: Int64
    public let cleanupFilesFailed: Int64
    public let cleanupBytesFreed: Int64
    public let cleanupErrorMessage: String?
    public let cleanupStartedAtRaw: String?
    public let cleanupFinishedAt: Date?
    public let canCleanupSource: Bool
    public let cleanupBlockedReason: String?

    public var startedAt: Date? { APICoding.parseDate(startedAtRaw) }
    public var switchedAt: Date? { switchedAtRaw.flatMap(APICoding.parseDate) }
    public var updatedAt: Date? { APICoding.parseDate(updatedAtRaw) }
    public var cleanupStartedAt: Date? { cleanupStartedAtRaw.flatMap(APICoding.parseDate) }
    public var isInitialSwitchCompletion: Bool {
        status == .succeeded && switchedAtRaw?.isEmpty == false && switchedAtRaw == updatedAtRaw
            && (cleanupStatus == .pending || cleanupStatus == .notRequested)
    }
    public var isMigrating: Bool { status == .running || status == .switching }
    public var isOperationActive: Bool { isMigrating || cleanupStatus == .running }

    public init(from decoder: Decoder) throws {
        let fields = try decoder.container(keyedBy: CodingKeys.self)
        id = try fields.decode(RecordID.self, forKey: .id)
        mode = try fields.decode(StorageMigrationMode.self, forKey: .mode)
        status = try fields.decode(StorageMigrationStatus.self, forKey: .status)
        sourcePolicy = try fields.decode(StorageSourcePolicy.self, forKey: .sourcePolicy)
        conflictPolicy = try fields.decode(StorageConflictPolicy.self, forKey: .conflictPolicy)
        verifyReadback = try fields.decode(Bool.self, forKey: .verifyReadback)
        allowMissingSourceFiles = try fields.decode(Bool.self, forKey: .allowMissingSourceFiles)
        sameFilesystem = try fields.decodeIfPresent(Bool.self, forKey: .sameFilesystem)
        targetVaultID = try fields.decodeIfPresent(String.self, forKey: .targetVaultID)
        currentStage = try fields.decodeIfPresent(StorageMigrationStage.self, forKey: .currentStage)
        cancelRequested = try fields.decodeIfPresent(Bool.self, forKey: .cancelRequested) ?? false
        worksTotal = try fields.decode(Int64.self, forKey: .worksTotal)
        worksProcessed = try fields.decode(Int64.self, forKey: .worksProcessed)
        worksCopied = try fields.decode(Int64.self, forKey: .worksCopied)
        worksSkipped = try fields.decode(Int64.self, forKey: .worksSkipped)
        worksFailed = try fields.decode(Int64.self, forKey: .worksFailed)
        orphanWorksCount = try fields.decode(Int64.self, forKey: .orphanWorksCount)
        filesTotal = try fields.decode(Int64.self, forKey: .filesTotal)
        filesCopied = try fields.decode(Int64.self, forKey: .filesCopied)
        filesSkipped = try fields.decode(Int64.self, forKey: .filesSkipped)
        filesFailed = try fields.decode(Int64.self, forKey: .filesFailed)
        bytesTotal = try fields.decode(Int64.self, forKey: .bytesTotal)
        bytesCopied = try fields.decode(Int64.self, forKey: .bytesCopied)
        bytesSkipped = try fields.decode(Int64.self, forKey: .bytesSkipped)
        bytesVerified = try fields.decode(Int64.self, forKey: .bytesVerified)
        failuresTruncated = try fields.decode(Bool.self, forKey: .failuresTruncated)
        errorCode = try fields.decodeIfPresent(String.self, forKey: .errorCode)
        errorMessage = try fields.decodeIfPresent(String.self, forKey: .errorMessage)
        startedAtRaw = try fields.decode(String.self, forKey: .startedAtRaw)
        switchedAtRaw = try fields.decodeIfPresent(String.self, forKey: .switchedAtRaw)
        finishedAt = try fields.decodeIfPresent(Date.self, forKey: .finishedAt)
        createdAt = try fields.decode(Date.self, forKey: .createdAt)
        updatedAtRaw = try fields.decode(String.self, forKey: .updatedAtRaw)
        cleanupStatus = try fields.decode(StorageCleanupStatus.self, forKey: .cleanupStatus)
        cleanupFilesDeleted = try fields.decode(Int64.self, forKey: .cleanupFilesDeleted)
        cleanupFilesSkipped = try fields.decode(Int64.self, forKey: .cleanupFilesSkipped)
        cleanupFilesFailed = try fields.decode(Int64.self, forKey: .cleanupFilesFailed)
        cleanupBytesFreed = try fields.decode(Int64.self, forKey: .cleanupBytesFreed)
        cleanupErrorMessage = try fields.decodeIfPresent(String.self, forKey: .cleanupErrorMessage)
        cleanupStartedAtRaw = try fields.decodeIfPresent(String.self, forKey: .cleanupStartedAtRaw)
        cleanupFinishedAt = try fields.decodeIfPresent(Date.self, forKey: .cleanupFinishedAt)
        canCleanupSource = try fields.decode(Bool.self, forKey: .canCleanupSource)
        cleanupBlockedReason = try fields.decodeIfPresent(String.self, forKey: .cleanupBlockedReason)
    }

    private enum CodingKeys: String, CodingKey {
        case id
        case mode
        case status
        case sourcePolicy = "source_policy"
        case conflictPolicy = "conflict_policy"
        case verifyReadback = "verify_readback"
        case allowMissingSourceFiles = "allow_missing_source_files"
        case sameFilesystem = "same_filesystem"
        case targetVaultID = "target_vault_id"
        case currentStage = "current_stage"
        case cancelRequested = "cancel_requested"
        case worksTotal = "works_total"
        case worksProcessed = "works_processed"
        case worksCopied = "works_copied"
        case worksSkipped = "works_skipped"
        case worksFailed = "works_failed"
        case orphanWorksCount = "orphan_works_count"
        case filesTotal = "files_total"
        case filesCopied = "files_copied"
        case filesSkipped = "files_skipped"
        case filesFailed = "files_failed"
        case bytesTotal = "bytes_total"
        case bytesCopied = "bytes_copied"
        case bytesSkipped = "bytes_skipped"
        case bytesVerified = "bytes_verified"
        case failuresTruncated = "failures_truncated"
        case errorCode = "error_code"
        case errorMessage = "error_message"
        case startedAtRaw = "started_at"
        case switchedAtRaw = "switched_at"
        case finishedAt = "finished_at"
        case createdAt = "created_at"
        case updatedAtRaw = "updated_at"
        case cleanupStatus = "cleanup_status"
        case cleanupFilesDeleted = "cleanup_files_deleted"
        case cleanupFilesSkipped = "cleanup_files_skipped"
        case cleanupFilesFailed = "cleanup_files_failed"
        case cleanupBytesFreed = "cleanup_bytes_freed"
        case cleanupErrorMessage = "cleanup_error_message"
        case cleanupStartedAtRaw = "cleanup_started_at"
        case cleanupFinishedAt = "cleanup_finished_at"
        case canCleanupSource = "can_cleanup_source"
        case cleanupBlockedReason = "cleanup_blocked_reason"
    }
}

public struct StorageMigrationDetailView: Codable, Equatable, Sendable, Identifiable {
    public let summary: StorageMigrationView
    public let sourcePath: String
    public let targetPath: String
    public let failures: [StorageFailureView]
    public let cleanupFailures: [StorageFailureView]
    public let manifestRelName: String?
    public let manifestSha256: String?

    public var id: RecordID { summary.id }

    private enum CodingKeys: String, CodingKey {
        case sourcePath = "source_path"
        case targetPath = "target_path"
        case failures
        case cleanupFailures = "cleanup_failures"
        case manifestRelName = "manifest_rel_name"
        case manifestSha256 = "manifest_sha256"
    }

    public init(from decoder: Decoder) throws {
        summary = try StorageMigrationView(from: decoder)
        let fields = try decoder.container(keyedBy: CodingKeys.self)
        sourcePath = try fields.decode(String.self, forKey: .sourcePath)
        targetPath = try fields.decode(String.self, forKey: .targetPath)
        failures = try fields.decode([StorageFailureView].self, forKey: .failures)
        cleanupFailures = try fields.decode([StorageFailureView].self, forKey: .cleanupFailures)
        manifestRelName = try fields.decodeIfPresent(String.self, forKey: .manifestRelName)
        manifestSha256 = try fields.decodeIfPresent(String.self, forKey: .manifestSha256)
    }

    public func encode(to encoder: Encoder) throws {
        try summary.encode(to: encoder)
        var fields = encoder.container(keyedBy: CodingKeys.self)
        try fields.encode(sourcePath, forKey: .sourcePath)
        try fields.encode(targetPath, forKey: .targetPath)
        try fields.encode(failures, forKey: .failures)
        try fields.encode(cleanupFailures, forKey: .cleanupFailures)
        try fields.encodeIfPresent(manifestRelName, forKey: .manifestRelName)
        try fields.encodeIfPresent(manifestSha256, forKey: .manifestSha256)
    }
}

public struct StorageStatusView: Codable, Equatable, Sendable {
    public let source: StorageSource
    public let health: StorageHealth
    public let healthCode: String?
    public let healthMessage: String?
    public let checkedAt: Date
    public let configured: Bool
    public let configuredPath: String
    public let defaultPath: String
    public let vaultID: String?
    public let fsType: String?
    public let dataFSType: String?
    public let mountPoint: String?
    public let isNetworkFS: Bool?
    public let supportsHardlink: Bool?
    public let library: StorageLibrarySummary
    public let data: StorageDiskView
    public let libraryDisk: StorageDiskView
    public let sameFilesystemAsData: Bool?
    public let worksCount: Int64
    public let mediaFilesCount: Int64
    public let mediaTotalBytes: Int64
    public let serviceUID: Int64
    public let serviceGID: Int64
    public let blockers: StorageBlockersView
    public let activeMigration: StorageMigrationDetailView?
    public let latestMigration: StorageMigrationDetailView?

    public var isExternalStorage: Bool { source == .database || configuredPath != defaultPath }

    private enum CodingKeys: String, CodingKey {
        case source
        case health
        case healthCode = "health_code"
        case healthMessage = "health_message"
        case checkedAt = "checked_at"
        case configured
        case configuredPath = "configured_path"
        case defaultPath = "default_path"
        case vaultID = "vault_id"
        case fsType = "fs_type"
        case dataFSType = "data_fs_type"
        case mountPoint = "mount_point"
        case isNetworkFS = "is_network_fs"
        case supportsHardlink = "supports_hardlink"
        case library
        case data
        case libraryDisk = "library_disk"
        case sameFilesystemAsData = "same_filesystem_as_data"
        case worksCount = "works_count"
        case mediaFilesCount = "media_files_count"
        case mediaTotalBytes = "media_total_bytes"
        case serviceUID = "service_uid"
        case serviceGID = "service_gid"
        case blockers
        case activeMigration = "active_migration"
        case latestMigration = "latest_migration"
    }
}

public struct StorageMountCandidateView: Codable, Equatable, Sendable {
    public let path: String
    public let fsType: String
    public let isNetworkFS: Bool
    public let readOnly: Bool
    public let isCurrent: Bool
    public let isSameFSAsCurrent: Bool?
    public let hasExistingLibrary: Bool
    public let writableHint: Bool
    public let warnings: [String]
    public let totalBytes: Int64?
    public let usedBytes: Int64?
    public let freeBytes: Int64?

    private enum CodingKeys: String, CodingKey {
        case path
        case fsType = "fs_type"
        case isNetworkFS = "is_network_fs"
        case readOnly = "read_only"
        case isCurrent = "is_current"
        case isSameFSAsCurrent = "is_same_fs_as_current"
        case hasExistingLibrary = "has_existing_library"
        case writableHint = "writable_hint"
        case warnings
        case totalBytes = "total_bytes"
        case usedBytes = "used_bytes"
        case freeBytes = "free_bytes"
    }
}

public struct StorageMountsResponse: Codable, Equatable, Sendable {
    public let mounts: [StorageMountCandidateView]
    public let allowedRoots: [String]
    public let checkedAt: Date

    private enum CodingKeys: String, CodingKey {
        case mounts
        case allowedRoots = "allowed_roots"
        case checkedAt = "checked_at"
    }
}

public struct StorageProbeView: Codable, Equatable, Sendable {
    public let valid: Bool
    public let checkedAt: Date
    public let path: String?
    public let exists: Bool
    public let creatable: Bool
    public let writable: Bool
    public let readOnlyFS: Bool
    public let errorCode: String?
    public let errorMessage: String?
    public let fsType: String?
    public let mountPoint: String?
    public let isNetworkFS: Bool?
    public let supportsHardlink: Bool?
    public let maxFileBytes: Int64?
    public let totalBytes: Int64?
    public let usedBytes: Int64?
    public let freeBytes: Int64?
    public let vaultID: String?
    public let isEmpty: Bool?
    public let hasUnrelatedEntries: Bool?
    public let existingWorksCount: Int64
    public let worksCountTruncated: Bool
    public let dbReadyWorksCount: Int64
    public let sampleCheckedWorks: Int64
    public let sampleMatchedWorks: Int64
    public let estimatedRequiredBytes: Int64?
    public let reserveBytes: Int64?
    public let sufficientSpaceForMigrate: Bool?
    public let requiresNonEmptyConfirmation: Bool
    public let requiresMismatchConfirmation: Bool
    public let serviceUID: Int64
    public let serviceGID: Int64
    public let warnings: [String]

    public init(from decoder: Decoder) throws {
        let fields = try decoder.container(keyedBy: CodingKeys.self)
        valid = try fields.decode(Bool.self, forKey: .valid)
        checkedAt = try fields.decode(Date.self, forKey: .checkedAt)
        path = try fields.decodeIfPresent(String.self, forKey: .path)
        exists = try fields.decodeIfPresent(Bool.self, forKey: .exists) ?? false
        creatable = try fields.decodeIfPresent(Bool.self, forKey: .creatable) ?? false
        writable = try fields.decodeIfPresent(Bool.self, forKey: .writable) ?? false
        readOnlyFS = try fields.decodeIfPresent(Bool.self, forKey: .readOnlyFS) ?? false
        errorCode = try fields.decodeIfPresent(String.self, forKey: .errorCode)
        errorMessage = try fields.decodeIfPresent(String.self, forKey: .errorMessage)
        fsType = try fields.decodeIfPresent(String.self, forKey: .fsType)
        mountPoint = try fields.decodeIfPresent(String.self, forKey: .mountPoint)
        isNetworkFS = try fields.decodeIfPresent(Bool.self, forKey: .isNetworkFS)
        supportsHardlink = try fields.decodeIfPresent(Bool.self, forKey: .supportsHardlink)
        maxFileBytes = try fields.decodeIfPresent(Int64.self, forKey: .maxFileBytes)
        totalBytes = try fields.decodeIfPresent(Int64.self, forKey: .totalBytes)
        usedBytes = try fields.decodeIfPresent(Int64.self, forKey: .usedBytes)
        freeBytes = try fields.decodeIfPresent(Int64.self, forKey: .freeBytes)
        vaultID = try fields.decodeIfPresent(String.self, forKey: .vaultID)
        isEmpty = try fields.decodeIfPresent(Bool.self, forKey: .isEmpty)
        hasUnrelatedEntries = try fields.decodeIfPresent(Bool.self, forKey: .hasUnrelatedEntries)
        existingWorksCount = try fields.decodeIfPresent(Int64.self, forKey: .existingWorksCount) ?? 0
        worksCountTruncated = try fields.decodeIfPresent(Bool.self, forKey: .worksCountTruncated) ?? false
        dbReadyWorksCount = try fields.decodeIfPresent(Int64.self, forKey: .dbReadyWorksCount) ?? 0
        sampleCheckedWorks = try fields.decodeIfPresent(Int64.self, forKey: .sampleCheckedWorks) ?? 0
        sampleMatchedWorks = try fields.decodeIfPresent(Int64.self, forKey: .sampleMatchedWorks) ?? 0
        estimatedRequiredBytes = try fields.decodeIfPresent(Int64.self, forKey: .estimatedRequiredBytes)
        reserveBytes = try fields.decodeIfPresent(Int64.self, forKey: .reserveBytes)
        sufficientSpaceForMigrate = try fields.decodeIfPresent(Bool.self, forKey: .sufficientSpaceForMigrate)
        requiresNonEmptyConfirmation = try fields.decodeIfPresent(Bool.self, forKey: .requiresNonEmptyConfirmation) ?? false
        requiresMismatchConfirmation = try fields.decodeIfPresent(Bool.self, forKey: .requiresMismatchConfirmation) ?? false
        serviceUID = try fields.decode(Int64.self, forKey: .serviceUID)
        serviceGID = try fields.decode(Int64.self, forKey: .serviceGID)
        warnings = try fields.decodeIfPresent([String].self, forKey: .warnings) ?? []
    }

    public func isUsable(for mode: StorageMigrationMode) -> Bool {
        valid && path?.isEmpty == false && !readOnlyFS
            && (exists ? writable : mode == .migrate && creatable)
            && (mode != .migrate || sufficientSpaceForMigrate != false)
    }

    private enum CodingKeys: String, CodingKey {
        case valid
        case checkedAt = "checked_at"
        case path
        case exists
        case creatable
        case writable
        case readOnlyFS = "read_only_fs"
        case errorCode = "error_code"
        case errorMessage = "error_message"
        case fsType = "fs_type"
        case mountPoint = "mount_point"
        case isNetworkFS = "is_network_fs"
        case supportsHardlink = "supports_hardlink"
        case maxFileBytes = "max_file_bytes"
        case totalBytes = "total_bytes"
        case usedBytes = "used_bytes"
        case freeBytes = "free_bytes"
        case vaultID = "vault_id"
        case isEmpty = "is_empty"
        case hasUnrelatedEntries = "has_unrelated_entries"
        case existingWorksCount = "existing_works_count"
        case worksCountTruncated = "works_count_truncated"
        case dbReadyWorksCount = "db_ready_works_count"
        case sampleCheckedWorks = "sample_checked_works"
        case sampleMatchedWorks = "sample_matched_works"
        case estimatedRequiredBytes = "estimated_required_bytes"
        case reserveBytes = "reserve_bytes"
        case sufficientSpaceForMigrate = "sufficient_space_for_migrate"
        case requiresNonEmptyConfirmation = "requires_non_empty_confirmation"
        case requiresMismatchConfirmation = "requires_mismatch_confirmation"
        case serviceUID = "service_uid"
        case serviceGID = "service_gid"
        case warnings
    }
}

public struct StorageSwitchResponse: Codable, Equatable, Sendable {
    public let storage: StorageStatusView
    public let migration: StorageMigrationDetailView?

    private enum CodingKeys: String, CodingKey {
        case storage
        case migration
    }
}

public struct StorageProbeInput: Encodable, Sendable {
    public var path: String

    private enum CodingKeys: String, CodingKey { case path }

    public init(path: String) { self.path = path }
}

public struct StorageMigrationInput: Encodable, Sendable {
    public var targetPath: String
    public var sourcePolicy: StorageSourcePolicy
    public var conflictPolicy: StorageConflictPolicy
    public var verifyReadback: Bool
    public var allowMissingSourceFiles: Bool
    public var confirmNonEmpty: Bool
    public var confirmMismatch: Bool
    public var discardStagedUploads: Bool

    private enum CodingKeys: String, CodingKey {
        case targetPath = "target_path"
        case sourcePolicy = "source_policy"
        case conflictPolicy = "conflict_policy"
        case verifyReadback = "verify_readback"
        case allowMissingSourceFiles = "allow_missing_source_files"
        case confirmNonEmpty = "confirm_non_empty"
        case confirmMismatch = "confirm_mismatch"
        case discardStagedUploads = "discard_staged_uploads"
    }

    public init(targetPath: String, sourcePolicy: StorageSourcePolicy = .keepSource,
                conflictPolicy: StorageConflictPolicy = .abort, verifyReadback: Bool = true,
                allowMissingSourceFiles: Bool = false, confirmNonEmpty: Bool = false,
                confirmMismatch: Bool = false, discardStagedUploads: Bool = false) {
        self.targetPath = targetPath
        self.sourcePolicy = sourcePolicy
        self.conflictPolicy = conflictPolicy
        self.verifyReadback = verifyReadback
        self.allowMissingSourceFiles = allowMissingSourceFiles
        self.confirmNonEmpty = confirmNonEmpty
        self.confirmMismatch = confirmMismatch
        self.discardStagedUploads = discardStagedUploads
    }
}

public struct StorageSwitchInput: Encodable, Sendable {
    public var targetPath: String
    public var confirmNonEmpty: Bool
    public var confirmMismatch: Bool
    public var discardStagedUploads: Bool

    private enum CodingKeys: String, CodingKey {
        case targetPath = "target_path"
        case confirmNonEmpty = "confirm_non_empty"
        case confirmMismatch = "confirm_mismatch"
        case discardStagedUploads = "discard_staged_uploads"
    }

    public init(targetPath: String, confirmNonEmpty: Bool = false, confirmMismatch: Bool = false,
                discardStagedUploads: Bool = false) {
        self.targetPath = targetPath
        self.confirmNonEmpty = confirmNonEmpty
        self.confirmMismatch = confirmMismatch
        self.discardStagedUploads = discardStagedUploads
    }
}

public struct StorageResetInput: Encodable, Sendable {
    public var confirmNonEmpty: Bool?
    public var confirmMismatch: Bool?
    public var discardStagedUploads: Bool?

    private enum CodingKeys: String, CodingKey {
        case confirmNonEmpty = "confirm_non_empty"
        case confirmMismatch = "confirm_mismatch"
        case discardStagedUploads = "discard_staged_uploads"
    }

    public init(confirmNonEmpty: Bool? = nil, confirmMismatch: Bool? = nil, discardStagedUploads: Bool? = nil) {
        self.confirmNonEmpty = confirmNonEmpty
        self.confirmMismatch = confirmMismatch
        self.discardStagedUploads = discardStagedUploads
    }
}

public struct StorageCleanupInput: Encodable, Sendable {
    public var confirmSourcePath: String

    private enum CodingKeys: String, CodingKey {
        case confirmSourcePath = "confirm_source_path"
    }

    public init(confirmSourcePath: String) { self.confirmSourcePath = confirmSourcePath }
}
