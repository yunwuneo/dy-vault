public enum AuthMode: String, Codable, Sendable, CaseIterable {
    case local
    case password
}

public enum AccountStatus: String, Codable, Sendable, CaseIterable {
    case active
    case unconfigured
    case sessionExpired = "session_expired"
    case verificationRequired = "verification_required"
    case pausedManual = "paused_manual"
    case error
}

public enum SyncScope: String, Codable, Sendable, CaseIterable {
    case like
    case bookmark
    case collections
    case creators

    public static let defaultScopes: [SyncScope] = [.like, .bookmark, .collections]
}

public enum CookieFormat: String, Codable, Sendable, CaseIterable {
    case auto
    case header
    case cookieEditorJson = "cookie_editor_json"
    case storageStateJson = "storage_state_json"
    case netscapeTxt = "netscape_txt"
}

public enum WorkSource: String, Codable, Sendable, CaseIterable {
    case like
    case bookmark
    case manualURL = "manual_url"
    case localImport = "local_import"
}

public enum WorkAccountSource: RawRepresentable, Codable, Sendable, Hashable, CaseIterable {
    case like
    case bookmark
    case collection
    case manualURL
    case localImport
    case creator
    case unknown(String)

    public static let allCases: [Self] = [.like, .bookmark, .collection, .manualURL, .localImport, .creator]

    public init(rawValue: String) {
        self = switch rawValue {
        case "like": .like
        case "bookmark": .bookmark
        case "collection": .collection
        case "manual_url": .manualURL
        case "local_import": .localImport
        case "creator": .creator
        default: .unknown(rawValue)
        }
    }

    public var rawValue: String {
        switch self {
        case .like: "like"
        case .bookmark: "bookmark"
        case .collection: "collection"
        case .manualURL: "manual_url"
        case .localImport: "local_import"
        case .creator: "creator"
        case .unknown(let value): value
        }
    }

    public init(from decoder: Decoder) throws {
        self.init(rawValue: try decoder.singleValueContainer().decode(String.self))
    }

    public func encode(to encoder: Encoder) throws {
        var container = encoder.singleValueContainer()
        try container.encode(rawValue)
    }
}

public enum SourceBucket: String, Codable, Sendable, CaseIterable {
    case creator
    case like
    case bookmark
    case collection
    case manualURL = "manual_url"
    case localImport = "local_import"
}

public enum WorkType: String, Codable, Sendable, CaseIterable {
    case video
    case imageAlbum = "image_album"
    case liveAlbum = "live_album"
    case unknown
}

public enum Availability: String, Codable, Sendable, CaseIterable {
    case active
    case missingFromSource = "missing_from_source"
    case deletedUpstream = "deleted_upstream"
    case privateUpstream = "private_upstream"
    case story25Filtered = "story_25_filtered"
    case restrictedUpstream = "restricted_upstream"
    case unknown
}

public enum ArchiveStatus: String, Codable, Sendable, CaseIterable {
    case archived
    case pending
    case downloading
    case partial
    case metadataOnly = "metadata_only"
    case failed
}

public enum RelationState: String, Codable, Sendable, CaseIterable {
    case present
    case removedFromSource = "removed_from_source"
}

public enum InteractionSyncStatus: String, Codable, Sendable, CaseIterable {
    case synced
    case localOnly = "local_only"
    case pendingSync = "pending_sync"
    case syncFailed = "sync_failed"
    case upstreamUnavailable = "upstream_unavailable"
}

public enum InteractionSyncOutcome: String, Codable, Sendable, CaseIterable {
    case synced
    case localOnly = "local_only"
    case upstreamUnavailable = "upstream_unavailable"
    case syncFailed = "sync_failed"
}

public enum InteractionSyncDirection: String, Codable, Sendable, CaseIterable {
    case auto
    case pull
    case push
}

public enum AssetRole: String, Codable, Sendable, CaseIterable {
    case videoPrimary = "video_primary"
    case imageSlide = "image_slide"
    case livePhotoVideo = "live_photo_video"
    case audioBgm = "audio_bgm"
    case coverOrigin = "cover_origin"
    case coverThumb = "cover_thumb"
    case authorAvatar = "author_avatar"
}

public enum AssetStatus: String, Codable, Sendable, CaseIterable {
    case pending
    case downloading
    case ready
    case failed
    case unavailable
}

public enum WorkSort: String, Codable, Sendable, CaseIterable {
    case firstSeenDesc = "first_seen_desc"
    case publishedDesc = "published_desc"
    case publishedAsc = "published_asc"
    case disappearedDesc = "disappeared_desc"
    case sizeDesc = "size_desc"
    case sourceOrder = "source_order"
    case random
}

public enum WorksCodecFilter: String, Codable, Sendable, CaseIterable {
    case all
    case h264
    case hevc
    case other
}

public enum CodecBucket: String, Codable, Sendable, CaseIterable {
    case h264
    case hevc
    case other
    case unknown
}

public enum SnapshotReason: String, Codable, Sendable, CaseIterable {
    case initial
    case metadataChanged = "metadata_changed"
    case availabilityChanged = "availability_changed"
    case tombstone
}

public enum RawVariant: String, Codable, Sendable, CaseIterable {
    case initial
    case latest
    case tombstone
    case importSource = "import_source"
}

public enum IngestStatus: String, Codable, Sendable, CaseIterable {
    case alreadyArchived = "already_archived"
    case relationAdded = "relation_added"
    case queued
}

public enum JobScope: String, Codable, Sendable, CaseIterable {
    case all
    case like
    case bookmark
    case collections
    case singleCollection = "single_collection"
    case creators
    case singleCreator = "single_creator"
    case manualURL = "manual_url"
    case retryDownloads = "retry_downloads"
}

public enum JobTriggerScope: String, Codable, Sendable, CaseIterable {
    case all
    case like
    case bookmark
    case collections
    case singleCollection = "single_collection"
    case creators
    case singleCreator = "single_creator"
    case retryDownloads = "retry_downloads"
}

public enum JobMode: String, Codable, Sendable, CaseIterable {
    case incremental
    case deep
    case single
}

public enum SyncJobMode: String, Codable, Sendable, CaseIterable {
    case incremental
    case deep
}

public enum JobTrigger: String, Codable, Sendable, CaseIterable {
    case scheduled
    case manual
    case startupRecovery = "startup_recovery"
}

public enum JobStatus: String, Codable, Sendable, CaseIterable {
    case queued
    case running
    case pausedAuth = "paused_auth"
    case pausedVerification = "paused_verification"
    case succeeded
    case partialSucceeded = "partial_succeeded"
    case failed
    case canceled
}

public enum DownloadStatus: String, Codable, Sendable, CaseIterable {
    case queued
    case running
    case succeeded
    case failed
    case urlExpired = "url_expired"
    case canceled
}

public enum RetryState: String, Codable, Sendable, CaseIterable {
    case none
    case scheduled
    case pausedAccount = "paused_account"
    case exhausted
    case nonRetryable = "non_retryable"
}

public enum AttentionRetryState: String, Codable, Sendable, CaseIterable {
    case pausedAccount = "paused_account"
    case exhausted
    case nonRetryable = "non_retryable"
}

public enum AttentionDownloadStatus: String, Codable, Sendable, CaseIterable {
    case failed
    case urlExpired = "url_expired"
}

public enum EventLevel: String, Codable, Sendable, CaseIterable {
    case info
    case warning
    case error
}

public enum EventCategory: String, Codable, Sendable, CaseIterable {
    case auth
    case verification
    case sync
    case download
    case availability
    case system
    case `import`
}

public enum ImportMode: String, Codable, Sendable, CaseIterable {
    case upload
    case directory
}

public enum ImportStatus: String, Codable, Sendable, CaseIterable {
    case uploading
    case scanning
    case previewReady = "preview_ready"
    case queued
    case running
    case succeeded
    case partialSucceeded = "partial_succeeded"
    case failed
    case canceled
    case expired
}

public enum ImportFormat: String, Codable, Sendable, CaseIterable {
    case dyVault = "dy_vault"
    case douyinRaw = "douyin_raw"
    case ytdlpInfo = "ytdlp_info"
    case flatJson = "flat_json"
    case nfoXml = "nfo_xml"
    case sidecarTxt = "sidecar_txt"
    case pureMedia = "pure_media"
    case unknown
}

public enum ImportMatch: String, Codable, Sendable, CaseIterable {
    case `new`
    case mergeMissing = "merge_missing"
    case duplicateSkip = "duplicate_skip"
    case conflict
    case error
}

public enum ImportCommitStatus: String, Codable, Sendable, CaseIterable {
    case pending
    case running
    case imported
    case merged
    case skipped
    case failed
    case canceled
}

public enum ImportBulkAction: String, Codable, Sendable, CaseIterable {
    case selectAll = "select_all"
    case deselectAll = "deselect_all"
    case selectNew = "select_new"
    case selectImportable = "select_importable"
}

public enum NotificationChannelType: String, Codable, Sendable, CaseIterable {
    case webhook
    case bark
    case telegram
    case feishu
    case wecom
}

public enum NotificationLastStatus: String, Codable, Sendable, CaseIterable {
    case succeeded
    case failed
}

public enum BarkLevel: String, Codable, Sendable, CaseIterable {
    case active
    case timeSensitive
    case passive
    case critical
}

public enum WorkSourceFilter: String, Codable, Sendable, CaseIterable {
    case creator
    case all
    case like
    case bookmark
    case manualURL = "manual_url"
    case localImport = "local_import"
}

public enum AvailabilityFilter: String, Codable, Sendable, CaseIterable {
    case all
    case unavailable
    case active
    case missingFromSource = "missing_from_source"
    case deletedUpstream = "deleted_upstream"
    case privateUpstream = "private_upstream"
    case story25Filtered = "story_25_filtered"
    case restrictedUpstream = "restricted_upstream"
    case unknown
}

public enum ImportMatchFilter: String, Codable, Sendable, CaseIterable {
    case `new`
    case mergeMissing = "merge_missing"
    case duplicateSkip = "duplicate_skip"
    case conflict
    case error
    case importable
    case issue
}
