import Foundation

public enum CreatorKind: OpenWireEnum {
    case online
    case local
    case unknown(String)

    public init(rawValue: String) {
        self = switch rawValue {
        case "online": .online
        case "local": .local
        default: .unknown(rawValue)
        }
    }

    public var rawValue: String {
        switch self {
        case .online: "online"
        case .local: "local"
        case .unknown(let value): value
        }
    }
}

public enum CreatorOrigin: OpenWireEnum {
    case manualURL
    case following
    case localImport
    case unknown(String)

    public init(rawValue: String) {
        self = switch rawValue {
        case "manual_url": .manualURL
        case "following": .following
        case "local_import": .localImport
        default: .unknown(rawValue)
        }
    }

    public var rawValue: String {
        switch self {
        case .manualURL: "manual_url"
        case .following: "following"
        case .localImport: "local_import"
        case .unknown(let value): value
        }
    }
}

public enum CreatorState: OpenWireEnum {
    case active
    case unsubscribed
    case merged
    case unknown(String)

    public init(rawValue: String) {
        self = switch rawValue {
        case "active": .active
        case "unsubscribed": .unsubscribed
        case "merged": .merged
        default: .unknown(rawValue)
        }
    }

    public var rawValue: String {
        switch self {
        case .active: "active"
        case .unsubscribed: "unsubscribed"
        case .merged: "merged"
        case .unknown(let value): value
        }
    }
}

public enum CreatorUpstreamStatus: OpenWireEnum {
    case unknown
    case normal
    case `private`
    case banned
    case notFound
    case other(String)

    public init(rawValue: String) {
        self = switch rawValue {
        case "unknown": .unknown
        case "normal": .normal
        case "private": .`private`
        case "banned": .banned
        case "not_found": .notFound
        default: .other(rawValue)
        }
    }

    public var rawValue: String {
        switch self {
        case .unknown: "unknown"
        case .normal: "normal"
        case .`private`: "private"
        case .banned: "banned"
        case .notFound: "not_found"
        case .other(let value): value
        }
    }
}

public enum CreatorFilterKind: String, Codable, CaseIterable, Sendable {
    case all, online, remote, local
}

public enum CreatorSort: String, Codable, CaseIterable, Sendable {
    case lastSyncDesc = "last_sync_desc"
    case worksDesc = "works_desc"
    case nameAsc = "name_asc"
    case createdDesc = "created_desc"
}

public enum CreatorCreateStatus: OpenWireEnum {
    case created
    case reactivated
    case alreadyExists
    case unknown(String)

    public init(rawValue: String) {
        self = switch rawValue {
        case "created": .created
        case "reactivated": .reactivated
        case "already_exists": .alreadyExists
        default: .unknown(rawValue)
        }
    }

    public var rawValue: String {
        switch self {
        case .created: "created"
        case .reactivated: "reactivated"
        case .alreadyExists: "already_exists"
        case .unknown(let value): value
        }
    }
}

public enum CreatorBindAction: OpenWireEnum {
    case bound
    case merged
    case unknown(String)

    public init(rawValue: String) {
        self = switch rawValue {
        case "bound": .bound
        case "merged": .merged
        default: .unknown(rawValue)
        }
    }

    public var rawValue: String {
        switch self {
        case .bound: "bound"
        case .merged: "merged"
        case .unknown(let value): value
        }
    }
}

public enum FollowingSourceType: Int, Codable, CaseIterable, Sendable {
    case latest = 1
    case earliest = 3
    case comprehensive = 4
}

public struct CreatorView: Codable, Equatable, Sendable, Identifiable {
    public let id: RecordID
    public let accountID: RecordID
    public let accountLabel: String
    public let accountNickname: String?
    public let accountArchivedAt: Date?
    public let platform: String
    public let kind: CreatorKind
    public let secUID: String?
    public let uid: String?
    public let uniqueID: String?
    public let nickname: String
    public let signature: String?
    public let origin: CreatorOrigin
    public let state: CreatorState
    public let upstreamStatus: CreatorUpstreamStatus
    public let syncEnabled: Bool
    public let isPrivate: Bool
    public let reportedAwemeCount: Int64?
    public let followerCount: Int64?
    public let note: String?
    public let avatarURL: String?
    public let coverThumbURLs: [String]
    public let totalWorks: Int64
    public let archivedWorks: Int64
    public let remoteWorks: Int64
    public let localWorks: Int64
    public let unavailableWorks: Int64
    public let profileSyncedAt: Date?
    public let lastIncrementalAt: Date?
    public let lastDeepSyncAt: Date?
    public let backfillCompleted: Bool
    public let lastImportAt: Date?
    public let unsubscribedAt: Date?
    public let mergedIntoCreatorID: RecordID?
    public let mergedAt: Date?
    public let createdAt: Date
    public let updatedAt: Date

    private enum CodingKeys: String, CodingKey {
        case id
        case accountID = "account_id"
        case accountLabel = "account_label"
        case accountNickname = "account_nickname"
        case accountArchivedAt = "account_archived_at"
        case platform
        case kind
        case secUID = "sec_uid"
        case uid
        case uniqueID = "unique_id"
        case nickname
        case signature
        case origin
        case state
        case upstreamStatus = "upstream_status"
        case syncEnabled = "sync_enabled"
        case isPrivate = "is_private"
        case reportedAwemeCount = "reported_aweme_count"
        case followerCount = "follower_count"
        case note
        case avatarURL = "avatar_url"
        case coverThumbURLs = "cover_thumb_urls"
        case totalWorks = "total_works"
        case archivedWorks = "archived_works"
        case remoteWorks = "remote_works"
        case localWorks = "local_works"
        case unavailableWorks = "unavailable_works"
        case profileSyncedAt = "profile_synced_at"
        case lastIncrementalAt = "last_incremental_at"
        case lastDeepSyncAt = "last_deep_sync_at"
        case backfillCompleted = "backfill_completed"
        case lastImportAt = "last_import_at"
        case unsubscribedAt = "unsubscribed_at"
        case mergedIntoCreatorID = "merged_into_creator_id"
        case mergedAt = "merged_at"
        case createdAt = "created_at"
        case updatedAt = "updated_at"
    }
}

public struct CreatorProfileView: Codable, Equatable, Sendable {
    public let secUID: String
    public let uid: String?
    public let uniqueID: String?
    public let nickname: String
    public let signature: String?
    public let avatarPreviewURL: String?
    public let awemeCount: Int64?
    public let followerCount: Int64?
    public let isPrivate: Bool
    public let isBanned: Bool

    private enum CodingKeys: String, CodingKey {
        case secUID = "sec_uid"
        case uid
        case uniqueID = "unique_id"
        case nickname
        case signature
        case avatarPreviewURL = "avatar_preview_url"
        case awemeCount = "aweme_count"
        case followerCount = "follower_count"
        case isPrivate = "is_private"
        case isBanned = "is_banned"
    }
}

public struct FollowingCreatorItem: Codable, Equatable, Sendable {
    public let secUID: String
    public let uid: String?
    public let uniqueID: String?
    public let nickname: String
    public let signature: String?
    public let avatarPreviewURL: String?
    public let awemeCount: Int64?
    public let followerCount: Int64?
    public let isPrivate: Bool
    public let isBanned: Bool
    public let alreadySubscribed: Bool
    public let creatorID: RecordID?
    public let creatorState: CreatorState?
    public let localMatchCreatorID: RecordID?


    public var profile: CreatorProfileView {
        .init(secUID: secUID, uid: uid, uniqueID: uniqueID, nickname: nickname, signature: signature,
              avatarPreviewURL: avatarPreviewURL, awemeCount: awemeCount, followerCount: followerCount,
              isPrivate: isPrivate, isBanned: isBanned)
    }


    private enum CodingKeys: String, CodingKey {
        case secUID = "sec_uid"
        case uid
        case uniqueID = "unique_id"
        case nickname
        case signature
        case avatarPreviewURL = "avatar_preview_url"
        case awemeCount = "aweme_count"
        case followerCount = "follower_count"
        case isPrivate = "is_private"
        case isBanned = "is_banned"
        case alreadySubscribed = "already_subscribed"
        case creatorID = "creator_id"
        case creatorState = "creator_state"
        case localMatchCreatorID = "local_match_creator_id"
    }
}

public struct FollowingView: Codable, Equatable, Sendable {
    public let accountID: RecordID
    public let items: [FollowingCreatorItem]
    public let nextCursor: String?
    public let hasMore: Bool
    public let total: Int64?

    private enum CodingKeys: String, CodingKey {
        case accountID = "account_id"
        case items
        case nextCursor = "next_cursor"
        case hasMore = "has_more"
        case total
    }
}

public struct CreatorCreateView: Codable, Equatable, Sendable {
    public let status: CreatorCreateStatus
    public let creator: CreatorView
    public let jobID: RecordID?
    public let syncEnqueueError: String?

    private enum CodingKeys: String, CodingKey {
        case status
        case creator
        case jobID = "job_id"
        case syncEnqueueError = "sync_enqueue_error"
    }
}

public struct CreatorResolveView: Codable, Equatable, Sendable {
    public let secUID: String
    public let uid: String?
    public let uniqueID: String?
    public let nickname: String
    public let signature: String?
    public let avatarPreviewURL: String?
    public let awemeCount: Int64?
    public let followerCount: Int64?
    public let isPrivate: Bool
    public let isBanned: Bool
    public let existingCreator: CreatorView?
    public let localMatchCreator: CreatorView?
    public let sourceWorksCount: Int64?
    public let overlapWorksCount: Int64?


    public var profile: CreatorProfileView {
        .init(secUID: secUID, uid: uid, uniqueID: uniqueID, nickname: nickname, signature: signature,
              avatarPreviewURL: avatarPreviewURL, awemeCount: awemeCount, followerCount: followerCount,
              isPrivate: isPrivate, isBanned: isBanned)
    }


    private enum CodingKeys: String, CodingKey {
        case secUID = "sec_uid"
        case uid
        case uniqueID = "unique_id"
        case nickname
        case signature
        case avatarPreviewURL = "avatar_preview_url"
        case awemeCount = "aweme_count"
        case followerCount = "follower_count"
        case isPrivate = "is_private"
        case isBanned = "is_banned"
        case existingCreator = "existing_creator"
        case localMatchCreator = "local_match_creator"
        case sourceWorksCount = "source_works_count"
        case overlapWorksCount = "overlap_works_count"
    }
}

public struct CreatorBatchView: Codable, Equatable, Sendable {
    public let createdCount: Int64
    public let reactivatedCount: Int64
    public let alreadyExistsCount: Int64
    public let items: [CreatorView]
    public let jobID: RecordID?
    public let syncEnqueueError: String?

    private enum CodingKeys: String, CodingKey {
        case createdCount = "created_count"
        case reactivatedCount = "reactivated_count"
        case alreadyExistsCount = "already_exists_count"
        case items
        case jobID = "job_id"
        case syncEnqueueError = "sync_enqueue_error"
    }
}

public struct CreatorBindView: Codable, Equatable, Sendable {
    public let action: CreatorBindAction
    public let creator: CreatorView
    public let mergedFromCreatorID: RecordID?
    public let movedWorks: Int64
    public let deduplicatedWorks: Int64
    public let jobID: RecordID?
    public let syncEnqueueError: String?

    private enum CodingKeys: String, CodingKey {
        case action
        case creator
        case mergedFromCreatorID = "merged_from_creator_id"
        case movedWorks = "moved_works"
        case deduplicatedWorks = "deduplicated_works"
        case jobID = "job_id"
        case syncEnqueueError = "sync_enqueue_error"
    }
}

public struct CreatorMergeView: Codable, Equatable, Sendable {
    public let creator: CreatorView
    public let mergedFromCreatorID: RecordID
    public let movedWorks: Int64
    public let deduplicatedWorks: Int64
    public let reactivatedTarget: Bool

    private enum CodingKeys: String, CodingKey {
        case creator
        case mergedFromCreatorID = "merged_from_creator_id"
        case movedWorks = "moved_works"
        case deduplicatedWorks = "deduplicated_works"
        case reactivatedTarget = "reactivated_target"
    }
}

public struct CreatorDuplicateDetails: Codable, Equatable, Sendable {
    public let existingCreatorID: RecordID
    public let existingNickname: String
    public let existingState: CreatorState
    public let existingSecUID: String?
    public let sourceWorksCount: Int64
    public let overlapWorksCount: Int64

    private enum CodingKeys: String, CodingKey {
        case existingCreatorID = "existing_creator_id"
        case existingNickname = "existing_nickname"
        case existingState = "existing_state"
        case existingSecUID = "existing_sec_uid"
        case sourceWorksCount = "source_works_count"
        case overlapWorksCount = "overlap_works_count"
    }
}

public extension DyVaultError {
    var creatorDuplicateDetails: CreatorDuplicateDetails? {
        decodeDetails(CreatorDuplicateDetails.self, code: "CONFLICT_CREATOR_DUPLICATE", status: 409)
    }
}

public struct FollowingQuery: Equatable, Sendable {
    public var cursor: String?
    public var count: Int
    public var sourceType: FollowingSourceType

    public init(cursor: String? = nil, count: Int = 20, sourceType: FollowingSourceType = .comprehensive) {
        self.cursor = cursor
        self.count = count
        self.sourceType = sourceType
    }

    func queryItems() throws -> [URLQueryItem] {
        try validate((1...50).contains(count), "Invalid following count")
        return query([("cursor", cursor), ("count", count), ("source_type", sourceType.rawValue)])
    }
}

public struct CreatorQuery: Equatable, Sendable {
    public var accountID: RecordID?
    public var q: String?
    public var kind: CreatorFilterKind
    public var syncEnabled: Bool?
    public var includeUnsubscribed: Bool
    public var sort: CreatorSort
    public var page: Int32
    public var pageSize: Int

    public init(accountID: RecordID? = nil, q: String? = nil, kind: CreatorFilterKind = .all,
                syncEnabled: Bool? = nil, includeUnsubscribed: Bool = false,
                sort: CreatorSort = .lastSyncDesc, page: Int32 = 1, pageSize: Int = 20) {
        self.accountID = accountID
        self.q = q
        self.kind = kind
        self.syncEnabled = syncEnabled
        self.includeUnsubscribed = includeUnsubscribed
        self.sort = sort
        self.page = page
        self.pageSize = pageSize
    }

    func queryItems() throws -> [URLQueryItem] {
        try validate((q?.unicodeScalars.count ?? 0) <= 256, "Creator search is too long")
        return try query([
            ("account_id", accountID), ("q", q), ("kind", kind.rawValue),
            ("sync_enabled", syncEnabled), ("include_unsubscribed", includeUnsubscribed), ("sort", sort.rawValue),
        ]) + pageQuery(page, pageSize)
    }
}

public enum CreatorCreateInput: Encodable, Sendable {
    case online(accountID: RecordID, inputText: String, syncEnabled: Bool? = nil,
                syncNow: Bool = false, note: String? = nil)
    case local(accountID: RecordID, nickname: String, note: String? = nil)

    private enum CodingKeys: String, CodingKey {
        case accountID = "account_id"
        case inputText = "input_text"
        case localNickname = "local_nickname"
        case syncEnabled = "sync_enabled"
        case syncNow = "sync_now"
        case note
    }

    public func encode(to encoder: Encoder) throws {
        var fields = encoder.container(keyedBy: CodingKeys.self)
        switch self {
        case .online(let accountID, let inputText, let syncEnabled, let syncNow, let note):
            try validate(accountID > 0 && (1...2048).contains(inputText.unicodeScalars.count)
                && (note?.unicodeScalars.count ?? 0) <= 1024, "Invalid online creator input")
            try fields.encode(accountID, forKey: .accountID)
            try fields.encode(inputText, forKey: .inputText)
            try fields.encodeIfPresent(syncEnabled, forKey: .syncEnabled)
            try fields.encode(syncNow, forKey: .syncNow)
            try fields.encodeIfPresent(note, forKey: .note)
        case .local(let accountID, let nickname, let note):
            try validate(accountID > 0 && (1...256).contains(nickname.unicodeScalars.count)
                && (note?.unicodeScalars.count ?? 0) <= 1024, "Invalid local creator input")
            try fields.encode(accountID, forKey: .accountID)
            try fields.encode(nickname, forKey: .localNickname)
            try fields.encodeIfPresent(note, forKey: .note)
        }
    }
}

public struct CreatorResolveInput: Encodable, Sendable {
    public var accountID: RecordID
    public var inputText: String
    public var bindCreatorID: RecordID?

    private enum CodingKeys: String, CodingKey {
        case accountID = "account_id"
        case inputText = "input_text"
        case bindCreatorID = "bind_creator_id"
    }

    public init(accountID: RecordID, inputText: String, bindCreatorID: RecordID? = nil) {
        self.accountID = accountID
        self.inputText = inputText
        self.bindCreatorID = bindCreatorID
    }

    public func encode(to encoder: Encoder) throws {
        try validate(accountID > 0 && (bindCreatorID.map { $0 > 0 } ?? true)
            && (1...2048).contains(inputText.unicodeScalars.count), "Invalid creator resolution input")
        var fields = encoder.container(keyedBy: CodingKeys.self)
        try fields.encode(accountID, forKey: .accountID)
        try fields.encode(inputText, forKey: .inputText)
        try fields.encodeIfPresent(bindCreatorID, forKey: .bindCreatorID)
    }
}

public struct BatchCreatorInput: Encodable, Sendable {
    public var secUID: String
    public var nickname: String
    public var uid: String?
    public var uniqueID: String?
    public var signature: String?
    public var reportedAwemeCount: Int64?
    public var followerCount: Int64?
    public var isPrivate: Bool

    private enum CodingKeys: String, CodingKey {
        case secUID = "sec_uid"
        case nickname, uid
        case uniqueID = "unique_id"
        case signature
        case reportedAwemeCount = "reported_aweme_count"
        case followerCount = "follower_count"
        case isPrivate = "is_private"
    }

    public init(secUID: String, nickname: String, uid: String? = nil, uniqueID: String? = nil,
                signature: String? = nil, reportedAwemeCount: Int64? = nil,
                followerCount: Int64? = nil, isPrivate: Bool = false) {
        self.secUID = secUID
        self.nickname = nickname
        self.uid = uid
        self.uniqueID = uniqueID
        self.signature = signature
        self.reportedAwemeCount = reportedAwemeCount
        self.followerCount = followerCount
        self.isPrivate = isPrivate
    }

    public init(profile: CreatorProfileView) {
        self.init(secUID: profile.secUID, nickname: profile.nickname, uid: profile.uid,
                  uniqueID: profile.uniqueID, signature: profile.signature, reportedAwemeCount: profile.awemeCount,
                  followerCount: profile.followerCount, isPrivate: profile.isPrivate)
    }

    public func encode(to encoder: Encoder) throws {
        try validate(secUID.range(of: #"\A[A-Za-z0-9_-]{1,256}\z"#, options: .regularExpression) != nil
            && !["self", "detail", "profile"].contains(secUID.lowercased()), "Invalid creator sec_uid")
        try validate(uid.map { $0.range(of: #"\A[0-9]{1,32}\z"#, options: .regularExpression) != nil } ?? true,
                     "Invalid creator uid")
        try validate((1...256).contains(nickname.unicodeScalars.count)
            && (uniqueID?.unicodeScalars.count ?? 0) <= 256 && (signature?.unicodeScalars.count ?? 0) <= 2048
            && (reportedAwemeCount ?? 0) >= 0 && (followerCount ?? 0) >= 0, "Invalid creator profile fields")
        var fields = encoder.container(keyedBy: CodingKeys.self)
        try fields.encode(secUID, forKey: .secUID)
        try fields.encode(nickname, forKey: .nickname)
        try fields.encodeIfPresent(uid, forKey: .uid)
        try fields.encodeIfPresent(uniqueID, forKey: .uniqueID)
        try fields.encodeIfPresent(signature, forKey: .signature)
        try fields.encodeIfPresent(reportedAwemeCount, forKey: .reportedAwemeCount)
        try fields.encodeIfPresent(followerCount, forKey: .followerCount)
        try fields.encode(isPrivate, forKey: .isPrivate)
    }
}

public struct CreatorBatchInput: Encodable, Sendable {
    public var accountID: RecordID
    public var syncEnabled: Bool
    public var syncNow: Bool
    public var items: [BatchCreatorInput]

    private enum CodingKeys: String, CodingKey {
        case accountID = "account_id"
        case origin
        case syncEnabled = "sync_enabled"
        case syncNow = "sync_now"
        case items
    }

    public init(accountID: RecordID, items: [BatchCreatorInput], syncEnabled: Bool = true, syncNow: Bool = false) {
        self.accountID = accountID
        self.items = items
        self.syncEnabled = syncEnabled
        self.syncNow = syncNow
    }

    public func encode(to encoder: Encoder) throws {
        try validate(accountID > 0 && (1...100).contains(items.count)
            && Set(items.map(\.secUID)).count == items.count, "Invalid creator batch")
        var fields = encoder.container(keyedBy: CodingKeys.self)
        try fields.encode(accountID, forKey: .accountID)
        try fields.encode(CreatorOrigin.following, forKey: .origin)
        try fields.encode(syncEnabled, forKey: .syncEnabled)
        try fields.encode(syncNow, forKey: .syncNow)
        try fields.encode(items, forKey: .items)
    }
}

public struct CreatorPatchInput: Encodable, Sendable {
    public var syncEnabled: Bool?
    public var nickname: String?
    public var note: PatchField<String>
    public var reactivate: Bool

    private enum CodingKeys: String, CodingKey {
        case syncEnabled = "sync_enabled"
        case nickname, note, reactivate
    }

    public init(syncEnabled: Bool? = nil, nickname: String? = nil,
                note: PatchField<String> = .omitted, reactivate: Bool = false) {
        self.syncEnabled = syncEnabled
        self.nickname = nickname
        self.note = note
        self.reactivate = reactivate
    }

    public func encode(to encoder: Encoder) throws {
        try validate(nickname.map { (1...256).contains($0.unicodeScalars.count) } ?? true, "Invalid creator nickname")
        if case .value(let value) = note {
            try validate(value.unicodeScalars.count <= 1024, "Invalid creator note")
        }
        var fields = encoder.container(keyedBy: CodingKeys.self)
        try fields.encodeIfPresent(syncEnabled, forKey: .syncEnabled)
        try fields.encodeIfPresent(nickname, forKey: .nickname)
        try fields.encodePatch(note, forKey: .note)
        try fields.encode(reactivate, forKey: .reactivate)
    }
}

public struct CreatorBindInput: Encodable, Sendable {
    public var inputText: String
    public var mergeIfExists: Bool
    public var syncEnabled: Bool
    public var keepLocalNickname: Bool
    public var syncNow: Bool

    private enum CodingKeys: String, CodingKey {
        case inputText = "input_text"
        case mergeIfExists = "merge_if_exists"
        case syncEnabled = "sync_enabled"
        case keepLocalNickname = "keep_local_nickname"
        case syncNow = "sync_now"
    }

    public init(inputText: String, mergeIfExists: Bool = false, syncEnabled: Bool = true,
                keepLocalNickname: Bool = false, syncNow: Bool = false) {
        self.inputText = inputText
        self.mergeIfExists = mergeIfExists
        self.syncEnabled = syncEnabled
        self.keepLocalNickname = keepLocalNickname
        self.syncNow = syncNow
    }

    public func encode(to encoder: Encoder) throws {
        try validate((1...2048).contains(inputText.unicodeScalars.count), "Invalid creator profile input")
        var fields = encoder.container(keyedBy: CodingKeys.self)
        try fields.encode(inputText, forKey: .inputText)
        try fields.encode(mergeIfExists, forKey: .mergeIfExists)
        try fields.encode(syncEnabled, forKey: .syncEnabled)
        try fields.encode(keepLocalNickname, forKey: .keepLocalNickname)
        try fields.encode(syncNow, forKey: .syncNow)
    }
}

public struct CreatorMergeInput: Encodable, Sendable {
    public var targetCreatorID: RecordID

    private enum CodingKeys: String, CodingKey {
        case targetCreatorID = "target_creator_id"
    }

    public init(targetCreatorID: RecordID) {
        self.targetCreatorID = targetCreatorID
    }

    public func encode(to encoder: Encoder) throws {
        try validate(targetCreatorID > 0, "Invalid target creator ID")
        var fields = encoder.container(keyedBy: CodingKeys.self)
        try fields.encode(targetCreatorID, forKey: .targetCreatorID)
    }
}
