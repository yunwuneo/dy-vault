import Foundation

public struct WorkAccountSummary: Codable, Equatable, Sendable, Identifiable {
    public let id: RecordID
    public let label: String
    public let nickname: String?
    public let archivedAt: Date?
    public let sources: [WorkAccountSource]
    public let hasPresentRelation: Bool

    private enum CodingKeys: String, CodingKey {
        case id
        case label
        case nickname
        case archivedAt = "archived_at"
        case sources
        case hasPresentRelation = "has_present_relation"
    }
}

public struct WorkInteractionView: Codable, Equatable, Sendable {
    public let accountID: RecordID?
    public let accountLabel: String?
    public let accountNickname: String?
    public let accountArchivedAt: Date?
    public let liked: Bool
    public let bookmarked: Bool
    public let likedUpdatedAt: Date?
    public let bookmarkedUpdatedAt: Date?
    public let likedSyncStatus: InteractionSyncStatus
    public let bookmarkedSyncStatus: InteractionSyncStatus
    public let likedSyncedAt: Date?
    public let bookmarkedSyncedAt: Date?
    public let lastSyncError: String?
    public let updatedAt: Date?

    private enum CodingKeys: String, CodingKey {
        case accountID = "account_id"
        case accountLabel = "account_label"
        case accountNickname = "account_nickname"
        case accountArchivedAt = "account_archived_at"
        case liked
        case bookmarked
        case likedUpdatedAt = "liked_updated_at"
        case bookmarkedUpdatedAt = "bookmarked_updated_at"
        case likedSyncStatus = "liked_sync_status"
        case bookmarkedSyncStatus = "bookmarked_sync_status"
        case likedSyncedAt = "liked_synced_at"
        case bookmarkedSyncedAt = "bookmarked_synced_at"
        case lastSyncError = "last_sync_error"
        case updatedAt = "updated_at"
    }
}

public struct WorkInteractionResult: Codable, Equatable, Sendable {
    public let workID: RecordID
    public let awemeID: String
    public let availability: Availability
    public let accountID: RecordID?
    public let liked: Bool
    public let bookmarked: Bool
    public let likedSyncStatus: InteractionSyncStatus
    public let bookmarkedSyncStatus: InteractionSyncStatus
    public let diggCount: Int64?
    public let collectCount: Int64?
    public let syncOutcome: InteractionSyncOutcome
    public let videoAvailable: Bool?
    public let syncErrorCode: String?
    public let message: String?
    public let interaction: WorkInteractionView
    public let interactions: [WorkInteractionView]

    private enum CodingKeys: String, CodingKey {
        case workID = "work_id"
        case awemeID = "aweme_id"
        case availability
        case accountID = "account_id"
        case liked
        case bookmarked
        case likedSyncStatus = "liked_sync_status"
        case bookmarkedSyncStatus = "bookmarked_sync_status"
        case diggCount = "digg_count"
        case collectCount = "collect_count"
        case syncOutcome = "sync_outcome"
        case videoAvailable = "video_available"
        case syncErrorCode = "sync_error_code"
        case message
        case interaction
        case interactions
    }
}

public struct ResolvedWorkInteraction: Equatable, Sendable {
    public let liked: Bool
    public let bookmarked: Bool
    public let likedSyncStatus: InteractionSyncStatus?
    public let bookmarkedSyncStatus: InteractionSyncStatus?
    public let diggCount: Int64?
    public let collectCount: Int64?

    public static func pickStatus(
        from items: [WorkInteractionView],
        isLike: Bool
    ) -> InteractionSyncStatus? {
        guard !items.isEmpty else { return nil }
        let active = items.filter { isLike ? $0.liked : $0.bookmarked }.map {
            isLike ? $0.likedSyncStatus : $0.bookmarkedSyncStatus
        }
        let pool = active.isEmpty ? items.map { isLike ? $0.likedSyncStatus : $0.bookmarkedSyncStatus } : active
        for priority: InteractionSyncStatus in [.syncFailed, .pendingSync, .synced, .upstreamUnavailable, .localOnly] {
            if pool.contains(priority) { return priority }
        }
        return pool.first
    }
}

public struct WorkSummary: Codable, Equatable, Sendable, Identifiable {
    public let accounts: [WorkAccountSummary]
    public let id: RecordID
    public let platform: String
    public let awemeID: String
    public let workType: WorkType
    public var availability: Availability
    public let archiveStatus: ArchiveStatus
    public let isStub: Bool
    public let descText: String
    public let hashtags: [String]
    public let authorSecUID: String?
    public let authorUID: String?
    public let authorUniqueID: String?
    public let authorNickname: String
    public let musicTitle: String?
    public let publishedAt: Date?
    public let publishedAtUnix: Int64?
    public let firstSeenAt: Date
    public let lastSeenAt: Date
    public let archivedAt: Date?
    public let disappearedAt: Date?
    public let upstreamReason: String?
    public let isLocalID: Bool
    public let hasImportSource: Bool
    public let hasRawInitial: Bool
    public let hasRawLatest: Bool
    public let hasRawTombstone: Bool
    public let coverThumbURL: String?
    public let coverOriginURL: String?
    public let authorAvatarURL: String?
    public let imageCount: Int64
    public let livePhotoCount: Int64
    public let durationMS: Int64?
    public let primaryCodec: String?
    public let primaryWidth: Int?
    public let primaryHeight: Int?
    public let primaryFps: Double?
    public let primaryBitrate: Int64?
    public let totalSizeBytes: Int64
    public let isH265: Bool
    public let shareURL: String?
    public var diggCount: Int64?
    public var collectCount: Int64?
    public var liked: Bool
    public var bookmarked: Bool
    public var likedSyncStatus: InteractionSyncStatus?
    public var bookmarkedSyncStatus: InteractionSyncStatus?
    public var interactions: [WorkInteractionView]

    private enum CodingKeys: String, CodingKey {
        case accounts
        case id
        case platform
        case awemeID = "aweme_id"
        case workType = "work_type"
        case availability
        case archiveStatus = "archive_status"
        case isStub = "is_stub"
        case descText = "desc_text"
        case hashtags
        case authorSecUID = "author_sec_uid"
        case authorUID = "author_uid"
        case authorUniqueID = "author_unique_id"
        case authorNickname = "author_nickname"
        case musicTitle = "music_title"
        case publishedAt = "published_at"
        case publishedAtUnix = "published_at_unix"
        case firstSeenAt = "first_seen_at"
        case lastSeenAt = "last_seen_at"
        case archivedAt = "archived_at"
        case disappearedAt = "disappeared_at"
        case upstreamReason = "upstream_reason"
        case isLocalID = "is_local_id"
        case hasImportSource = "has_import_source"
        case hasRawInitial = "has_raw_initial"
        case hasRawLatest = "has_raw_latest"
        case hasRawTombstone = "has_raw_tombstone"
        case coverThumbURL = "cover_thumb_url"
        case coverOriginURL = "cover_origin_url"
        case authorAvatarURL = "author_avatar_url"
        case imageCount = "image_count"
        case livePhotoCount = "live_photo_count"
        case durationMS = "duration_ms"
        case primaryCodec = "primary_codec"
        case primaryWidth = "primary_width"
        case primaryHeight = "primary_height"
        case primaryFps = "primary_fps"
        case primaryBitrate = "primary_bitrate"
        case totalSizeBytes = "total_size_bytes"
        case isH265 = "is_h265"
        case shareURL = "share_url"
        case diggCount = "digg_count"
        case collectCount = "collect_count"
        case liked
        case bookmarked
        case likedSyncStatus = "liked_sync_status"
        case bookmarkedSyncStatus = "bookmarked_sync_status"
        case interactions
    }

    public init(from decoder: Decoder) throws {
        let values = try decoder.container(keyedBy: CodingKeys.self)
        accounts = try values.decodeIfPresent([WorkAccountSummary].self, forKey: .accounts) ?? []
        id = try values.decode(RecordID.self, forKey: .id)
        platform = try values.decode(String.self, forKey: .platform)
        awemeID = try values.decode(String.self, forKey: .awemeID)
        workType = try values.decode(WorkType.self, forKey: .workType)
        availability = try values.decode(Availability.self, forKey: .availability)
        archiveStatus = try values.decode(ArchiveStatus.self, forKey: .archiveStatus)
        isStub = try values.decode(Bool.self, forKey: .isStub)
        descText = try values.decode(String.self, forKey: .descText)
        hashtags = try values.decodeIfPresent([String].self, forKey: .hashtags) ?? []
        authorSecUID = try values.decodeIfPresent(String.self, forKey: .authorSecUID)
        authorUID = try values.decodeIfPresent(String.self, forKey: .authorUID)
        authorUniqueID = try values.decodeIfPresent(String.self, forKey: .authorUniqueID)
        authorNickname = try values.decode(String.self, forKey: .authorNickname)
        musicTitle = try values.decodeIfPresent(String.self, forKey: .musicTitle)
        publishedAt = try values.decodeIfPresent(Date.self, forKey: .publishedAt)
        publishedAtUnix = try values.decodeIfPresent(Int64.self, forKey: .publishedAtUnix)
        firstSeenAt = try values.decode(Date.self, forKey: .firstSeenAt)
        lastSeenAt = try values.decode(Date.self, forKey: .lastSeenAt)
        archivedAt = try values.decodeIfPresent(Date.self, forKey: .archivedAt)
        disappearedAt = try values.decodeIfPresent(Date.self, forKey: .disappearedAt)
        upstreamReason = try values.decodeIfPresent(String.self, forKey: .upstreamReason)
        isLocalID = try values.decodeIfPresent(Bool.self, forKey: .isLocalID) ?? false
        hasImportSource = try values.decodeIfPresent(Bool.self, forKey: .hasImportSource) ?? false
        hasRawInitial = try values.decode(Bool.self, forKey: .hasRawInitial)
        hasRawLatest = try values.decode(Bool.self, forKey: .hasRawLatest)
        hasRawTombstone = try values.decodeIfPresent(Bool.self, forKey: .hasRawTombstone) ?? false
        coverThumbURL = try values.decodeIfPresent(String.self, forKey: .coverThumbURL)
        coverOriginURL = try values.decodeIfPresent(String.self, forKey: .coverOriginURL)
        authorAvatarURL = try values.decodeIfPresent(String.self, forKey: .authorAvatarURL)
        imageCount = try values.decode(Int64.self, forKey: .imageCount)
        livePhotoCount = try values.decode(Int64.self, forKey: .livePhotoCount)
        durationMS = try values.decodeIfPresent(Int64.self, forKey: .durationMS)
        primaryCodec = try values.decodeIfPresent(String.self, forKey: .primaryCodec)
        primaryWidth = try values.decodeIfPresent(Int.self, forKey: .primaryWidth)
        primaryHeight = try values.decodeIfPresent(Int.self, forKey: .primaryHeight)
        primaryFps = try values.decodeIfPresent(Double.self, forKey: .primaryFps)
        primaryBitrate = try values.decodeIfPresent(Int64.self, forKey: .primaryBitrate)
        totalSizeBytes = try values.decode(Int64.self, forKey: .totalSizeBytes)
        isH265 = try values.decode(Bool.self, forKey: .isH265)
        shareURL = try values.decodeIfPresent(String.self, forKey: .shareURL)
        diggCount = try values.decodeIfPresent(Int64.self, forKey: .diggCount)
        collectCount = try values.decodeIfPresent(Int64.self, forKey: .collectCount)
        liked = try values.decodeIfPresent(Bool.self, forKey: .liked) ?? false
        bookmarked = try values.decodeIfPresent(Bool.self, forKey: .bookmarked) ?? false
        likedSyncStatus = try values.decodeIfPresent(InteractionSyncStatus.self, forKey: .likedSyncStatus)
        bookmarkedSyncStatus = try values.decodeIfPresent(InteractionSyncStatus.self, forKey: .bookmarkedSyncStatus)
        interactions = try values.decodeIfPresent([WorkInteractionView].self, forKey: .interactions) ?? []
    }

    public func resolvedInteraction(accountID: RecordID?, detail: WorkDetail? = nil) -> ResolvedWorkInteraction {
        let source = detail?.summary ?? self
        let all = source.interactions
        let scoped = accountID.map { id in all.filter { $0.accountID == id } } ?? all
        let isLiked: Bool = if accountID != nil {
            scoped.contains(where: \.liked)
        } else {
            all.isEmpty ? source.liked : all.contains(where: \.liked)
        }
        let isBookmarked: Bool = if accountID != nil {
            scoped.contains(where: \.bookmarked)
        } else {
            all.isEmpty ? source.bookmarked : all.contains(where: \.bookmarked)
        }
        let likeStatus = accountID != nil
            ? ResolvedWorkInteraction.pickStatus(from: scoped, isLike: true)
            : (all.isEmpty ? source.likedSyncStatus : ResolvedWorkInteraction.pickStatus(from: all, isLike: true))
        let bookmarkStatus = accountID != nil
            ? ResolvedWorkInteraction.pickStatus(from: scoped, isLike: false)
            : (all.isEmpty ? source.bookmarkedSyncStatus : ResolvedWorkInteraction.pickStatus(from: all, isLike: false))
        return ResolvedWorkInteraction(
            liked: isLiked,
            bookmarked: isBookmarked,
            likedSyncStatus: likeStatus,
            bookmarkedSyncStatus: bookmarkStatus,
            diggCount: detail?.statistics.digg ?? source.diggCount,
            collectCount: detail?.statistics.collect ?? source.collectCount
        )
    }

    public func applying(_ result: WorkInteractionResult, accountID: RecordID?) -> WorkSummary {
        var copy = self
        copy.availability = result.availability
        copy.diggCount = result.diggCount ?? copy.diggCount
        copy.collectCount = result.collectCount ?? copy.collectCount
        copy.interactions = result.interactions
        let scoped = accountID.map { id in result.interactions.filter { $0.accountID == id } } ?? result.interactions
        copy.liked = scoped.contains(where: \.liked)
        copy.bookmarked = scoped.contains(where: \.bookmarked)
        copy.likedSyncStatus = ResolvedWorkInteraction.pickStatus(from: scoped, isLike: true)
        copy.bookmarkedSyncStatus = ResolvedWorkInteraction.pickStatus(from: scoped, isLike: false)
        return copy
    }

    public func applyingOptimistic(liked nextLiked: Bool?, bookmarked nextBookmarked: Bool?, accountID: RecordID?) -> WorkSummary {
        var copy = self
        let current = resolvedInteraction(accountID: accountID)
        if let nextLiked {
            let delta: Int64 = nextLiked == current.liked ? 0 : (nextLiked ? 1 : -1)
            copy.liked = nextLiked
            if let digg = copy.diggCount { copy.diggCount = max(0, digg + delta) }
        }
        if let nextBookmarked {
            let delta: Int64 = nextBookmarked == current.bookmarked ? 0 : (nextBookmarked ? 1 : -1)
            copy.bookmarked = nextBookmarked
            if let collect = copy.collectCount { copy.collectCount = max(0, collect + delta) }
        }
        if let accountID {
            if let idx = copy.interactions.firstIndex(where: { $0.accountID == accountID }) {
                let item = copy.interactions[idx]
                copy.interactions[idx] = WorkInteractionView(
                    accountID: item.accountID,
                    accountLabel: item.accountLabel,
                    accountNickname: item.accountNickname,
                    accountArchivedAt: item.accountArchivedAt,
                    liked: nextLiked ?? item.liked,
                    bookmarked: nextBookmarked ?? item.bookmarked,
                    likedUpdatedAt: item.likedUpdatedAt,
                    bookmarkedUpdatedAt: item.bookmarkedUpdatedAt,
                    likedSyncStatus: nextLiked != nil ? .pendingSync : item.likedSyncStatus,
                    bookmarkedSyncStatus: nextBookmarked != nil ? .pendingSync : item.bookmarkedSyncStatus,
                    likedSyncedAt: item.likedSyncedAt,
                    bookmarkedSyncedAt: item.bookmarkedSyncedAt,
                    lastSyncError: item.lastSyncError,
                    updatedAt: item.updatedAt
                )
            } else {
                copy.interactions.append(WorkInteractionView(
                    accountID: accountID,
                    accountLabel: nil,
                    accountNickname: nil,
                    accountArchivedAt: nil,
                    liked: nextLiked ?? false,
                    bookmarked: nextBookmarked ?? false,
                    likedUpdatedAt: nil,
                    bookmarkedUpdatedAt: nil,
                    likedSyncStatus: nextLiked != nil ? .pendingSync : .localOnly,
                    bookmarkedSyncStatus: nextBookmarked != nil ? .pendingSync : .localOnly,
                    likedSyncedAt: nil,
                    bookmarkedSyncedAt: nil,
                    lastSyncError: nil,
                    updatedAt: nil
                ))
            }
        } else if copy.interactions.isEmpty {
            copy.interactions.append(WorkInteractionView(
                accountID: nil,
                accountLabel: nil,
                accountNickname: nil,
                accountArchivedAt: nil,
                liked: nextLiked ?? false,
                bookmarked: nextBookmarked ?? false,
                likedUpdatedAt: nil,
                bookmarkedUpdatedAt: nil,
                likedSyncStatus: nextLiked != nil ? .pendingSync : .localOnly,
                bookmarkedSyncStatus: nextBookmarked != nil ? .pendingSync : .localOnly,
                likedSyncedAt: nil,
                bookmarkedSyncedAt: nil,
                lastSyncError: nil,
                updatedAt: nil
            ))
        } else {
            let targetIndex: Int = if nextLiked == false, let i = copy.interactions.firstIndex(where: \.liked) {
                i
            } else if nextBookmarked == false, let i = copy.interactions.firstIndex(where: \.bookmarked) {
                i
            } else {
                0
            }
            let item = copy.interactions[targetIndex]
            copy.interactions[targetIndex] = WorkInteractionView(
                accountID: item.accountID,
                accountLabel: item.accountLabel,
                accountNickname: item.accountNickname,
                accountArchivedAt: item.accountArchivedAt,
                liked: nextLiked ?? item.liked,
                bookmarked: nextBookmarked ?? item.bookmarked,
                likedUpdatedAt: item.likedUpdatedAt,
                bookmarkedUpdatedAt: item.bookmarkedUpdatedAt,
                likedSyncStatus: nextLiked != nil ? .pendingSync : item.likedSyncStatus,
                bookmarkedSyncStatus: nextBookmarked != nil ? .pendingSync : item.bookmarkedSyncStatus,
                likedSyncedAt: item.likedSyncedAt,
                bookmarkedSyncedAt: item.bookmarkedSyncedAt,
                lastSyncError: item.lastSyncError,
                updatedAt: item.updatedAt
            )
        }
        return copy
    }
}

public struct WorkRelationView: Codable, Equatable, Sendable, Identifiable {
    public let id: RecordID
    public let state: RelationState
    public let sortPosition: Int64?
    public let firstSeenAt: Date
    public let lastSeenAt: Date
    public let removedAt: Date?
    public let accountLabel: String?
    public let accountNickname: String?
    public let accountArchivedAt: Date?
    public let accountID: RecordID?
    public let sourceType: WorkSource
    public let sourceInputURL: String?

    private enum CodingKeys: String, CodingKey {
        case id
        case state
        case sortPosition = "sort_position"
        case firstSeenAt = "first_seen_at"
        case lastSeenAt = "last_seen_at"
        case removedAt = "removed_at"
        case accountLabel = "account_label"
        case accountNickname = "account_nickname"
        case accountArchivedAt = "account_archived_at"
        case accountID = "account_id"
        case sourceType = "source_type"
        case sourceInputURL = "source_input_url"
    }
}

public struct MembershipView: Codable, Equatable, Sendable, Identifiable {
    public let id: RecordID
    public let state: RelationState
    public let sortPosition: Int64?
    public let firstSeenAt: Date
    public let lastSeenAt: Date
    public let removedAt: Date?
    public let accountLabel: String?
    public let accountNickname: String?
    public let accountArchivedAt: Date?
    public let collectionID: RecordID
    public let accountID: RecordID
    public let remoteID: String
    public let name: String
    public let collectionState: RelationState

    private enum CodingKeys: String, CodingKey {
        case id
        case state
        case sortPosition = "sort_position"
        case firstSeenAt = "first_seen_at"
        case lastSeenAt = "last_seen_at"
        case removedAt = "removed_at"
        case accountLabel = "account_label"
        case accountNickname = "account_nickname"
        case accountArchivedAt = "account_archived_at"
        case collectionID = "collection_id"
        case accountID = "account_id"
        case remoteID = "remote_id"
        case name
        case collectionState = "collection_state"
    }
}

public struct AssetView: Codable, Equatable, Sendable, Identifiable {
    public let errorCode: String?
    public let attemptCount: Int64?
    public let maxAttempts: Int64?
    public let nextRetryAt: Date?
    public let retryScheduled: Bool
    public let retryState: RetryState
    public let id: RecordID
    public let role: AssetRole
    public let sortOrder: Int
    public let status: AssetStatus
    public let relPath: String?
    public let mimeType: String?
    public let fileSizeBytes: Int64?
    public let sha256: String?
    public let width: Int?
    public let height: Int?
    public let durationMS: Int64?
    public let videoCodec: String?
    public let audioCodec: String?
    public let bitrate: Int64?
    public let fps: Double?
    public let gearName: String?
    public let isH265: Bool
    public let lastError: String?
    public let streamURL: String?
    public let downloadURL: String?

    private enum CodingKeys: String, CodingKey {
        case errorCode = "error_code"
        case attemptCount = "attempt_count"
        case maxAttempts = "max_attempts"
        case nextRetryAt = "next_retry_at"
        case retryScheduled = "retry_scheduled"
        case retryState = "retry_state"
        case id
        case role
        case sortOrder = "sort_order"
        case status
        case relPath = "rel_path"
        case mimeType = "mime_type"
        case fileSizeBytes = "file_size_bytes"
        case sha256
        case width
        case height
        case durationMS = "duration_ms"
        case videoCodec = "video_codec"
        case audioCodec = "audio_codec"
        case bitrate
        case fps
        case gearName = "gear_name"
        case isH265 = "is_h265"
        case lastError = "last_error"
        case streamURL = "stream_url"
        case downloadURL = "download_url"
    }
}

public struct Counts: Codable, Equatable, Sendable {
    public var digg: Int64?
    public let comment: Int64?
    public var collect: Int64?
    public let share: Int64?

    private enum CodingKeys: String, CodingKey {
        case digg
        case comment
        case collect
        case share
    }
}

public struct SnapshotView: Codable, Equatable, Sendable, Identifiable {
    public let id: RecordID
    public let reason: SnapshotReason
    public let availability: Availability
    public let descText: String?
    public let authorNickname: String?
    public let statistics: Counts
    public let rawSha256: String?
    public let capturedAt: Date

    private enum CodingKeys: String, CodingKey {
        case id
        case reason
        case availability
        case descText = "desc_text"
        case authorNickname = "author_nickname"
        case statistics
        case rawSha256 = "raw_sha256"
        case capturedAt = "captured_at"
    }
}

public struct AuthorView: Codable, Equatable, Sendable {
    public let secUID: String?
    public let uid: String?
    public let uniqueID: String?
    public let nickname: String
    public let signature: String?

    private enum CodingKeys: String, CodingKey {
        case secUID = "sec_uid"
        case uid
        case uniqueID = "unique_id"
        case nickname
        case signature
    }
}

public struct MusicView: Codable, Equatable, Sendable, Identifiable {
    public let id: String?
    public let title: String?
    public let author: String?

    private enum CodingKeys: String, CodingKey {
        case id
        case title
        case author
    }
}

public enum CreatorMembershipOrigin: OpenWireEnum {
    case remoteSync
    case localImport
    case hybrid
    case unknown(String)

    public init(rawValue: String) {
        self = switch rawValue {
        case "remote_sync": .remoteSync
        case "local_import": .localImport
        case "hybrid": .hybrid
        default: .unknown(rawValue)
        }
    }

    public var rawValue: String {
        switch self {
        case .remoteSync: "remote_sync"
        case .localImport: "local_import"
        case .hybrid: "hybrid"
        case .unknown(let value): value
        }
    }
}

public struct CreatorMembershipView: Codable, Equatable, Sendable, Identifiable {
    public let id: RecordID
    public let state: RelationState
    public let sortPosition: Int64?
    public let firstSeenAt: Date
    public let lastSeenAt: Date
    public let removedAt: Date?
    public let accountID: RecordID
    public let accountLabel: String?
    public let accountNickname: String?
    public let accountArchivedAt: Date?
    public let creatorID: RecordID
    public let secUID: String?
    public let nickname: String
    public let creatorState: CreatorState
    public let origin: CreatorMembershipOrigin
    public let isLocal: Bool
    public let hasRemoteSource: Bool
    public let hasLocalSource: Bool
    public let isPinned: Bool

    private enum CodingKeys: String, CodingKey {
        case id
        case state
        case sortPosition = "sort_position"
        case firstSeenAt = "first_seen_at"
        case lastSeenAt = "last_seen_at"
        case removedAt = "removed_at"
        case accountID = "account_id"
        case accountLabel = "account_label"
        case accountNickname = "account_nickname"
        case accountArchivedAt = "account_archived_at"
        case creatorID = "creator_id"
        case secUID = "sec_uid"
        case nickname
        case creatorState = "creator_state"
        case origin
        case isLocal = "is_local"
        case hasRemoteSource = "has_remote_source"
        case hasLocalSource = "has_local_source"
        case isPinned = "is_pinned"
    }
}

public struct WorkDetail: Codable, Equatable, Sendable, Identifiable {
    public var summary: WorkSummary
    public let storageRelDir: String
    public let author: AuthorView
    public let music: MusicView
    public var statistics: Counts
    public let authorSignature: String?
    public let musicID: String?
    public let musicAuthor: String?
    public let ipLabel: String?
    public let relations: [WorkRelationView]
    public let collections: [MembershipView]
    public let creators: [CreatorMembershipView]
    public let mediaAssets: [AssetView]
    public let snapshots: [SnapshotView]
    public var id: RecordID { summary.id }

    public func applying(_ result: WorkInteractionResult, accountID: RecordID?) -> WorkDetail {
        var copy = self
        copy.summary = summary.applying(result, accountID: accountID)
        if let digg = result.diggCount { copy.statistics.digg = digg }
        if let collect = result.collectCount { copy.statistics.collect = collect }
        return copy
    }

    public func applyingOptimistic(liked nextLiked: Bool?, bookmarked nextBookmarked: Bool?, accountID: RecordID?) -> WorkDetail {
        var copy = self
        let current = summary.resolvedInteraction(accountID: accountID, detail: self)
        copy.summary = summary.applyingOptimistic(liked: nextLiked, bookmarked: nextBookmarked, accountID: accountID)
        if let nextLiked, let digg = copy.statistics.digg {
            let delta: Int64 = nextLiked == current.liked ? 0 : (nextLiked ? 1 : -1)
            copy.statistics.digg = max(0, digg + delta)
        }
        if let nextBookmarked, let collect = copy.statistics.collect {
            let delta: Int64 = nextBookmarked == current.bookmarked ? 0 : (nextBookmarked ? 1 : -1)
            copy.statistics.collect = max(0, collect + delta)
        }
        return copy
    }

    private enum CodingKeys: String, CodingKey {
        case storageRelDir = "storage_rel_dir"
        case author
        case music
        case statistics
        case authorSignature = "author_signature"
        case musicID = "music_id"
        case musicAuthor = "music_author"
        case ipLabel = "ip_label"
        case relations
        case collections
        case creators
        case mediaAssets = "media_assets"
        case snapshots
    }

    public init(from decoder: Decoder) throws {
        summary = try WorkSummary(from: decoder)
        let values = try decoder.container(keyedBy: CodingKeys.self)
        storageRelDir = try values.decode(String.self, forKey: .storageRelDir)
        author = try values.decode(AuthorView.self, forKey: .author)
        music = try values.decode(MusicView.self, forKey: .music)
        statistics = try values.decode(Counts.self, forKey: .statistics)
        authorSignature = try values.decodeIfPresent(String.self, forKey: .authorSignature)
        musicID = try values.decodeIfPresent(String.self, forKey: .musicID)
        musicAuthor = try values.decodeIfPresent(String.self, forKey: .musicAuthor)
        ipLabel = try values.decodeIfPresent(String.self, forKey: .ipLabel)
        relations = try values.decode([WorkRelationView].self, forKey: .relations)
        collections = try values.decode([MembershipView].self, forKey: .collections)
        creators = try values.decodeIfPresent([CreatorMembershipView].self, forKey: .creators) ?? []
        mediaAssets = try values.decode([AssetView].self, forKey: .mediaAssets)
        snapshots = try values.decode([SnapshotView].self, forKey: .snapshots)
    }

    public func encode(to encoder: Encoder) throws {
        try summary.encode(to: encoder)
        var values = encoder.container(keyedBy: CodingKeys.self)
        try values.encode(storageRelDir, forKey: .storageRelDir)
        try values.encode(author, forKey: .author)
        try values.encode(music, forKey: .music)
        try values.encode(statistics, forKey: .statistics)
        try values.encodeIfPresent(authorSignature, forKey: .authorSignature)
        try values.encodeIfPresent(musicID, forKey: .musicID)
        try values.encodeIfPresent(musicAuthor, forKey: .musicAuthor)
        try values.encodeIfPresent(ipLabel, forKey: .ipLabel)
        try values.encode(relations, forKey: .relations)
        try values.encode(collections, forKey: .collections)
        try values.encode(creators, forKey: .creators)
        try values.encode(mediaAssets, forKey: .mediaAssets)
        try values.encode(snapshots, forKey: .snapshots)
    }
}

public struct WorksPage: Codable, Equatable, Sendable {
    public let items: [WorkSummary]
    public let total: Int64
    public let page: Int64?
    public let pageSize: Int
    public let nextCursor: String?

    private enum CodingKeys: String, CodingKey {
        case items
        case total
        case page
        case pageSize = "page_size"
        case nextCursor = "next_cursor"
    }

    public init(items: [WorkSummary], total: Int64, page: Int64?, pageSize: Int, nextCursor: String?) {
        self.items = items
        self.total = total
        self.page = page
        self.pageSize = pageSize
        self.nextCursor = nextCursor
    }
}

public struct CollectionView: Codable, Equatable, Sendable, Identifiable {
    public let accountLabel: String
    public let accountNickname: String?
    public let accountArchivedAt: Date?
    public let id: RecordID
    public let accountID: RecordID
    public let remoteID: String
    public let name: String
    public let description: String?
    public let state: RelationState
    public let reportedItemCount: Int64?
    public let firstSeenAt: Date
    public let lastSeenAt: Date
    public let removedAt: Date?
    public let updatedAt: Date
    public let archivedWorks: Int64
    public let unavailableWorks: Int64
    public let lastSyncAt: Date?
    public let coverThumbURLs: [String]

    private enum CodingKeys: String, CodingKey {
        case accountLabel = "account_label"
        case accountNickname = "account_nickname"
        case accountArchivedAt = "account_archived_at"
        case id
        case accountID = "account_id"
        case remoteID = "remote_id"
        case name
        case description
        case state
        case reportedItemCount = "reported_item_count"
        case firstSeenAt = "first_seen_at"
        case lastSeenAt = "last_seen_at"
        case removedAt = "removed_at"
        case updatedAt = "updated_at"
        case archivedWorks = "archived_works"
        case unavailableWorks = "unavailable_works"
        case lastSyncAt = "last_sync_at"
        case coverThumbURLs = "cover_thumb_urls"
    }
}

public struct AuthorAggregate: Codable, Equatable, Sendable {
    public let secUID: String?
    public let uid: String?
    public let uniqueID: String?
    public let nickname: String
    public let signature: String?
    public let archivedWorks: Int64

    private enum CodingKeys: String, CodingKey {
        case secUID = "sec_uid"
        case uid
        case uniqueID = "unique_id"
        case nickname
        case signature
        case archivedWorks = "archived_works"
    }
}

public struct IngestView: Codable, Equatable, Sendable {
    public let status: IngestStatus
    public let workID: RecordID
    public let awemeID: String
    public let jobID: RecordID?

    private enum CodingKeys: String, CodingKey {
        case status
        case workID = "work_id"
        case awemeID = "aweme_id"
        case jobID = "job_id"
    }
}
