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
    public let parentSubpath: String?
    public let entries: [ImportDirectoryEntry]

    private enum CodingKeys: String, CodingKey {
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

    private enum CodingKeys: String, CodingKey {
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
    public let existingAwemeID: String?
    public let missingAssets: [ImportAssetKey]
    public let existingAssets: [ImportAssetKey]
    public let missingFields: [String]
    public let willWriteRawInitial: Bool
    public let willWriteRawLatest: Bool
    public let willWriteImportSource: Bool

    private enum CodingKeys: String, CodingKey {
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

    private enum CodingKeys: String, CodingKey {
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
