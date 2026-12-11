import Foundation

public struct ImportConfigView: Codable, Equatable, Sendable {
    public let directoryScanEnabled: Bool
    public let scanRootDisplay: String?
    public let maxUploadFileMB: Int64
    public let maxUploadBatchMB: Int64
    public let maxUploadFiles: Int64
    public let maxUploadChunkFiles: Int64
    public let scanMaxFiles: Int64
    public let previewTtlHours: Int64
    public let supportedExtensions: [String]

    private enum CodingKeys: String, CodingKey {
        case directoryScanEnabled = "directory_scan_enabled"
        case scanRootDisplay = "scan_root_display"
        case maxUploadFileMB = "max_upload_file_mb"
        case maxUploadBatchMB = "max_upload_batch_mb"
        case maxUploadFiles = "max_upload_files"
        case maxUploadChunkFiles = "max_upload_chunk_files"
        case scanMaxFiles = "scan_max_files"
        case previewTtlHours = "preview_ttl_hours"
        case supportedExtensions = "supported_extensions"
    }
}

public struct ImportDirectoryEntry: Codable, Equatable, Sendable {
    public let name: String
    public let subpath: String
    public let directFileCount: Int64
    public let directSubdirCount: Int64

    private enum CodingKeys: String, CodingKey {
        case name
        case subpath
        case directFileCount = "direct_file_count"
        case directSubdirCount = "direct_subdir_count"
    }
}

public struct ImportDirectoriesView: Codable, Equatable, Sendable {
    public let subpath: String
    public let directFileCount: Int64
    public let parentSubpath: String?
    public let entries: [ImportDirectoryEntry]

    public init(from decoder: Decoder) throws {
        let fields = try decoder.container(keyedBy: CodingKeys.self)
        subpath = try fields.decode(String.self, forKey: .subpath)
        directFileCount = try fields.decodeIfPresent(Int64.self, forKey: .directFileCount) ?? 0
        parentSubpath = try fields.decodeIfPresent(String.self, forKey: .parentSubpath)
        entries = try fields.decode([ImportDirectoryEntry].self, forKey: .entries)
    }

    private enum CodingKeys: String, CodingKey {
        case directFileCount = "direct_file_count"
        case subpath
        case parentSubpath = "parent_subpath"
        case entries
    }
}

public struct ImportUploadFilesView: Codable, Equatable, Sendable {
    public let batchID: RecordID
    public let acceptedCount: Int64
    public let uploadedFiles: Int64
    public let uploadedBytes: Int64

    private enum CodingKeys: String, CodingKey {
        case batchID = "batch_id"
        case acceptedCount = "accepted_count"
        case uploadedFiles = "uploaded_files"
        case uploadedBytes = "uploaded_bytes"
    }
}

public struct ImportBatchView: Codable, Equatable, Sendable, Identifiable {
    public let id: RecordID
    public let targetMode: ImportTargetMode
    public let targetAccountID: RecordID?
    public let targetAccountLabel: String?
    public let creatorStrategy: ImportCreatorStrategy?
    public let defaultCreatorID: RecordID?
    public let defaultCreatorName: String?
    public let stripUploadRoot: Bool?
    public let itemsUnassignedCreator: Int64
    public let creatorGroupsCount: Int64
    public let committedCreators: [ImportCommittedCreatorView]
    public let mode: ImportMode
    public let status: ImportStatus
    public let sourceSubpath: String?
    public let recursive: Bool
    public let note: String?
    public let uploadedFiles: Int64
    public let uploadedBytes: Int64
    public let scannedEntries: Int64
    public let scannedFiles: Int64
    public let ignoredFiles: Int64
    public let previewTruncated: Bool
    public let truncationReason: String?
    public let itemsTotal: Int64
    public let itemsNew: Int64
    public let itemsMerge: Int64
    public let itemsDuplicate: Int64
    public let itemsConflict: Int64
    public let itemsError: Int64
    public let itemsSelected: Int64
    public let itemsProcessed: Int64
    public let itemsImported: Int64
    public let itemsMerged: Int64
    public let itemsSkipped: Int64
    public let itemsFailed: Int64
    public let bytesTotal: Int64
    public let bytesCopied: Int64
    public let currentStage: String?
    public let currentLabel: String?
    public let errorCode: String?
    public let errorMessage: String?
    public let warnings: [String]
    public let expiresAt: Date?
    public let startedAt: Date?
    public let finishedAt: Date?
    public let createdAt: Date
    public let updatedAt: Date

    public init(from decoder: Decoder) throws {
        let fields = try decoder.container(keyedBy: CodingKeys.self)
        id = try fields.decode(RecordID.self, forKey: .id)
        targetMode = try fields.decodeIfPresent(ImportTargetMode.self, forKey: .targetMode) ?? .library
        targetAccountID = try fields.decodeIfPresent(RecordID.self, forKey: .targetAccountID)
        targetAccountLabel = try fields.decodeIfPresent(String.self, forKey: .targetAccountLabel)
        creatorStrategy = try fields.decodeIfPresent(ImportCreatorStrategy.self, forKey: .creatorStrategy)
        defaultCreatorID = try fields.decodeIfPresent(RecordID.self, forKey: .defaultCreatorID)
        defaultCreatorName = try fields.decodeIfPresent(String.self, forKey: .defaultCreatorName)
        stripUploadRoot = try fields.decodeIfPresent(Bool.self, forKey: .stripUploadRoot)
        itemsUnassignedCreator = try fields.decodeIfPresent(Int64.self, forKey: .itemsUnassignedCreator) ?? 0
        creatorGroupsCount = try fields.decodeIfPresent(Int64.self, forKey: .creatorGroupsCount) ?? 0
        committedCreators = try fields.decodeIfPresent([ImportCommittedCreatorView].self, forKey: .committedCreators) ?? []
        mode = try fields.decode(ImportMode.self, forKey: .mode)
        status = try fields.decode(ImportStatus.self, forKey: .status)
        sourceSubpath = try fields.decodeIfPresent(String.self, forKey: .sourceSubpath)
        recursive = try fields.decode(Bool.self, forKey: .recursive)
        note = try fields.decodeIfPresent(String.self, forKey: .note)
        uploadedFiles = try fields.decode(Int64.self, forKey: .uploadedFiles)
        uploadedBytes = try fields.decode(Int64.self, forKey: .uploadedBytes)
        scannedEntries = try fields.decode(Int64.self, forKey: .scannedEntries)
        scannedFiles = try fields.decode(Int64.self, forKey: .scannedFiles)
        ignoredFiles = try fields.decode(Int64.self, forKey: .ignoredFiles)
        previewTruncated = try fields.decode(Bool.self, forKey: .previewTruncated)
        truncationReason = try fields.decodeIfPresent(String.self, forKey: .truncationReason)
        itemsTotal = try fields.decode(Int64.self, forKey: .itemsTotal)
        itemsNew = try fields.decode(Int64.self, forKey: .itemsNew)
        itemsMerge = try fields.decode(Int64.self, forKey: .itemsMerge)
        itemsDuplicate = try fields.decode(Int64.self, forKey: .itemsDuplicate)
        itemsConflict = try fields.decode(Int64.self, forKey: .itemsConflict)
        itemsError = try fields.decode(Int64.self, forKey: .itemsError)
        itemsSelected = try fields.decode(Int64.self, forKey: .itemsSelected)
        itemsProcessed = try fields.decode(Int64.self, forKey: .itemsProcessed)
        itemsImported = try fields.decode(Int64.self, forKey: .itemsImported)
        itemsMerged = try fields.decode(Int64.self, forKey: .itemsMerged)
        itemsSkipped = try fields.decode(Int64.self, forKey: .itemsSkipped)
        itemsFailed = try fields.decode(Int64.self, forKey: .itemsFailed)
        bytesTotal = try fields.decode(Int64.self, forKey: .bytesTotal)
        bytesCopied = try fields.decode(Int64.self, forKey: .bytesCopied)
        currentStage = try fields.decodeIfPresent(String.self, forKey: .currentStage)
        currentLabel = try fields.decodeIfPresent(String.self, forKey: .currentLabel)
        errorCode = try fields.decodeIfPresent(String.self, forKey: .errorCode)
        errorMessage = try fields.decodeIfPresent(String.self, forKey: .errorMessage)
        warnings = try fields.decode([String].self, forKey: .warnings)
        expiresAt = try fields.decodeIfPresent(Date.self, forKey: .expiresAt)
        startedAt = try fields.decodeIfPresent(Date.self, forKey: .startedAt)
        finishedAt = try fields.decodeIfPresent(Date.self, forKey: .finishedAt)
        createdAt = try fields.decode(Date.self, forKey: .createdAt)
        updatedAt = try fields.decode(Date.self, forKey: .updatedAt)
    }

    private enum CodingKeys: String, CodingKey {
        case targetMode = "target_mode"
        case targetAccountID = "target_account_id"
        case targetAccountLabel = "target_account_label"
        case creatorStrategy = "creator_strategy"
        case defaultCreatorID = "default_creator_id"
        case defaultCreatorName = "default_creator_name"
        case stripUploadRoot = "strip_upload_root"
        case itemsUnassignedCreator = "items_unassigned_creator"
        case creatorGroupsCount = "creator_groups_count"
        case committedCreators = "committed_creators"
        case id
        case mode
        case status
        case sourceSubpath = "source_subpath"
        case recursive
        case note
        case uploadedFiles = "uploaded_files"
        case uploadedBytes = "uploaded_bytes"
        case scannedEntries = "scanned_entries"
        case scannedFiles = "scanned_files"
        case ignoredFiles = "ignored_files"
        case previewTruncated = "preview_truncated"
        case truncationReason = "truncation_reason"
        case itemsTotal = "items_total"
        case itemsNew = "items_new"
        case itemsMerge = "items_merge"
        case itemsDuplicate = "items_duplicate"
        case itemsConflict = "items_conflict"
        case itemsError = "items_error"
        case itemsSelected = "items_selected"
        case itemsProcessed = "items_processed"
        case itemsImported = "items_imported"
        case itemsMerged = "items_merged"
        case itemsSkipped = "items_skipped"
        case itemsFailed = "items_failed"
        case bytesTotal = "bytes_total"
        case bytesCopied = "bytes_copied"
        case currentStage = "current_stage"
        case currentLabel = "current_label"
        case errorCode = "error_code"
        case errorMessage = "error_message"
        case warnings
        case expiresAt = "expires_at"
        case startedAt = "started_at"
        case finishedAt = "finished_at"
        case createdAt = "created_at"
        case updatedAt = "updated_at"
    }
}

public struct ImportAssetKey: Codable, Equatable, Sendable {
    public let role: AssetRole
    public let sortOrder: Int

    private enum CodingKeys: String, CodingKey {
        case role
        case sortOrder = "sort_order"
    }
}

public struct ImportFileView: Codable, Equatable, Sendable {
    public let relPath: String
    public let role: AssetRole?
    public let sortOrder: Int
    public let `extension`: String?
    public let mimeType: String?
    public let fileSizeBytes: Int64

    private enum CodingKeys: String, CodingKey {
        case relPath = "rel_path"
        case role
        case sortOrder = "sort_order"
        case `extension`
        case mimeType = "mime_type"
        case fileSizeBytes = "file_size_bytes"
    }
}

public struct ImportDiffView: Codable, Equatable, Sendable {
    public let existingWorkID: RecordID?
    public let willAttachCreator: Bool
    public let existingAwemeID: String?
    public let missingAssets: [ImportAssetKey]
    public let existingAssets: [ImportAssetKey]
    public let missingFields: [String]
    public let willWriteRawInitial: Bool
    public let willWriteRawLatest: Bool
    public let willWriteImportSource: Bool

    public init(from decoder: Decoder) throws {
        let fields = try decoder.container(keyedBy: CodingKeys.self)
        existingWorkID = try fields.decodeIfPresent(RecordID.self, forKey: .existingWorkID)
        willAttachCreator = try fields.decodeIfPresent(Bool.self, forKey: .willAttachCreator) ?? false
        existingAwemeID = try fields.decodeIfPresent(String.self, forKey: .existingAwemeID)
        missingAssets = try fields.decode([ImportAssetKey].self, forKey: .missingAssets)
        existingAssets = try fields.decode([ImportAssetKey].self, forKey: .existingAssets)
        missingFields = try fields.decode([String].self, forKey: .missingFields)
        willWriteRawInitial = try fields.decode(Bool.self, forKey: .willWriteRawInitial)
        willWriteRawLatest = try fields.decode(Bool.self, forKey: .willWriteRawLatest)
        willWriteImportSource = try fields.decode(Bool.self, forKey: .willWriteImportSource)
    }

    private enum CodingKeys: String, CodingKey {
        case willAttachCreator = "will_attach_creator"
        case existingWorkID = "existing_work_id"
        case existingAwemeID = "existing_aweme_id"
        case missingAssets = "missing_assets"
        case existingAssets = "existing_assets"
        case missingFields = "missing_fields"
        case willWriteRawInitial = "will_write_raw_initial"
        case willWriteRawLatest = "will_write_raw_latest"
        case willWriteImportSource = "will_write_import_source"
    }
}

public struct ImportItemView: Codable, Equatable, Sendable, Identifiable {
    public let id: RecordID
    public let detectedCreatorSource: ImportCreatorSource?
    public let detectedCreatorSecUID: String?
    public let detectedCreatorName: String?
    public let creatorGroupKey: String?
    public let creatorAction: ImportCreatorAction?
    public let targetCreatorID: RecordID?
    public let targetCreatorName: String?
    public let targetCreatorNickname: String?
    public let hasCreatorOverride: Bool
    public let batchID: RecordID
    public let groupKey: String
    public let detectedAwemeID: String?
    public let effectiveAwemeID: String?
    public let idSource: String?
    public let isLocalID: Bool
    public let detectedFormat: ImportFormat
    public let confidence: Double
    public let workType: WorkType
    public let matchStatus: ImportMatch
    public let matchReason: String?
    public let matchedWorkID: RecordID?
    public let selected: Bool
    public let commitStatus: ImportCommitStatus
    public let committedWorkID: RecordID?
    public let displayTitle: String
    public let authorNickname: String
    public let publishedAt: Date?
    public let totalSourceBytes: Int64
    public let primarySha256: String?
    public let parsedMetadata: [String: JSONValue]
    public let metadataOnly: Bool
    public let overrides: [String: JSONValue]?
    public let files: [ImportFileView]
    public let diff: ImportDiffView
    public let warnings: [String]
    public let errorCode: String?
    public let errorMessage: String?
    public let createdAt: Date
    public let updatedAt: Date

    public init(from decoder: Decoder) throws {
        let fields = try decoder.container(keyedBy: CodingKeys.self)
        id = try fields.decode(RecordID.self, forKey: .id)
        detectedCreatorSource = try fields.decodeIfPresent(ImportCreatorSource.self, forKey: .detectedCreatorSource)
        detectedCreatorSecUID = try fields.decodeIfPresent(String.self, forKey: .detectedCreatorSecUID)
        detectedCreatorName = try fields.decodeIfPresent(String.self, forKey: .detectedCreatorName)
        creatorGroupKey = try fields.decodeIfPresent(String.self, forKey: .creatorGroupKey)
        creatorAction = try fields.decodeIfPresent(ImportCreatorAction.self, forKey: .creatorAction)
        targetCreatorID = try fields.decodeIfPresent(RecordID.self, forKey: .targetCreatorID)
        targetCreatorName = try fields.decodeIfPresent(String.self, forKey: .targetCreatorName)
        targetCreatorNickname = try fields.decodeIfPresent(String.self, forKey: .targetCreatorNickname)
        hasCreatorOverride = try fields.decodeIfPresent(Bool.self, forKey: .hasCreatorOverride) ?? false
        batchID = try fields.decode(RecordID.self, forKey: .batchID)
        groupKey = try fields.decode(String.self, forKey: .groupKey)
        detectedAwemeID = try fields.decodeIfPresent(String.self, forKey: .detectedAwemeID)
        effectiveAwemeID = try fields.decodeIfPresent(String.self, forKey: .effectiveAwemeID)
        idSource = try fields.decodeIfPresent(String.self, forKey: .idSource)
        isLocalID = try fields.decode(Bool.self, forKey: .isLocalID)
        detectedFormat = try fields.decode(ImportFormat.self, forKey: .detectedFormat)
        confidence = try fields.decode(Double.self, forKey: .confidence)
        workType = try fields.decode(WorkType.self, forKey: .workType)
        matchStatus = try fields.decode(ImportMatch.self, forKey: .matchStatus)
        matchReason = try fields.decodeIfPresent(String.self, forKey: .matchReason)
        matchedWorkID = try fields.decodeIfPresent(RecordID.self, forKey: .matchedWorkID)
        selected = try fields.decode(Bool.self, forKey: .selected)
        commitStatus = try fields.decode(ImportCommitStatus.self, forKey: .commitStatus)
        committedWorkID = try fields.decodeIfPresent(RecordID.self, forKey: .committedWorkID)
        displayTitle = try fields.decode(String.self, forKey: .displayTitle)
        authorNickname = try fields.decode(String.self, forKey: .authorNickname)
        publishedAt = try fields.decodeIfPresent(Date.self, forKey: .publishedAt)
        totalSourceBytes = try fields.decode(Int64.self, forKey: .totalSourceBytes)
        primarySha256 = try fields.decodeIfPresent(String.self, forKey: .primarySha256)
        parsedMetadata = try fields.decode([String: JSONValue].self, forKey: .parsedMetadata)
        metadataOnly = try fields.decode(Bool.self, forKey: .metadataOnly)
        overrides = try fields.decodeIfPresent([String: JSONValue].self, forKey: .overrides)
        files = try fields.decode([ImportFileView].self, forKey: .files)
        diff = try fields.decode(ImportDiffView.self, forKey: .diff)
        warnings = try fields.decode([String].self, forKey: .warnings)
        errorCode = try fields.decodeIfPresent(String.self, forKey: .errorCode)
        errorMessage = try fields.decodeIfPresent(String.self, forKey: .errorMessage)
        createdAt = try fields.decode(Date.self, forKey: .createdAt)
        updatedAt = try fields.decode(Date.self, forKey: .updatedAt)
    }

    private enum CodingKeys: String, CodingKey {
        case detectedCreatorSource = "detected_creator_source"
        case detectedCreatorSecUID = "detected_creator_sec_uid"
        case detectedCreatorName = "detected_creator_name"
        case creatorGroupKey = "creator_group_key"
        case creatorAction = "creator_action"
        case targetCreatorID = "target_creator_id"
        case targetCreatorName = "target_creator_name"
        case targetCreatorNickname = "target_creator_nickname"
        case hasCreatorOverride = "has_creator_override"
        case id
        case batchID = "batch_id"
        case groupKey = "group_key"
        case detectedAwemeID = "detected_aweme_id"
        case effectiveAwemeID = "effective_aweme_id"
        case idSource = "id_source"
        case isLocalID = "is_local_id"
        case detectedFormat = "detected_format"
        case confidence
        case workType = "work_type"
        case matchStatus = "match_status"
        case matchReason = "match_reason"
        case matchedWorkID = "matched_work_id"
        case selected
        case commitStatus = "commit_status"
        case committedWorkID = "committed_work_id"
        case displayTitle = "display_title"
        case authorNickname = "author_nickname"
        case publishedAt = "published_at"
        case totalSourceBytes = "total_source_bytes"
        case primarySha256 = "primary_sha256"
        case parsedMetadata = "parsed_metadata"
        case metadataOnly = "metadata_only"
        case overrides
        case files
        case diff
        case warnings
        case errorCode = "error_code"
        case errorMessage = "error_message"
        case createdAt = "created_at"
        case updatedAt = "updated_at"
    }
}

public struct ImportBulkSelectView: Codable, Equatable, Sendable {
    public let itemsSelected: Int64
    public let batch: ImportBatchView

    private enum CodingKeys: String, CodingKey {
        case itemsSelected = "items_selected"
        case batch
    }
}
