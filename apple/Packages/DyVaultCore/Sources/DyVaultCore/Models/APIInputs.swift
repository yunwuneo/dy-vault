import Foundation

public struct LoginInput: Encodable, Sendable {
    public var password: String

    private enum CodingKeys: String, CodingKey {
        case password
    }

    public init(password: String) {
        self.password = password
    }

    public func encode(to encoder: Encoder) throws {
        try validate((1...4096).contains(password.unicodeScalars.count), "Invalid password length")
        var values = encoder.container(keyedBy: CodingKeys.self)
        try values.encode(password, forKey: .password)
    }
}

public struct ApiKeyInput: Encodable, Sendable {
    public var name: String

    private enum CodingKeys: String, CodingKey {
        case name
    }

    public init(name: String) {
        self.name = name
    }

    public func encode(to encoder: Encoder) throws {
        try validate((1...128).contains(name.unicodeScalars.count) && !name.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty, "Invalid API key name")
        var values = encoder.container(keyedBy: CodingKeys.self)
        try values.encode(name, forKey: .name)
    }
}

public struct AccountPatch: Encodable, Sendable {
    public var label: String?
    public var secUID: PatchField<String> = .omitted
    public var syncEnabled: Bool?
    public var syncScopes: [SyncScope]?
    public var syncCreatorsEnabled: Bool?
    public var pollIntervalMinutes: Int?
    public var deepSyncIntervalDays: Int?

    private enum CodingKeys: String, CodingKey {
        case label
        case secUID = "sec_uid"
        case syncEnabled = "sync_enabled"
        case syncScopes = "sync_scopes"
        case syncCreatorsEnabled = "sync_creators_enabled"
        case pollIntervalMinutes = "poll_interval_minutes"
        case deepSyncIntervalDays = "deep_sync_interval_days"
    }

    public init() {}

    public func encode(to encoder: Encoder) throws {
        try validate(label.map { (1...128).contains($0.unicodeScalars.count) } ?? true, "Invalid account label")
        if case .value(let uid) = secUID { try validate(uid.unicodeScalars.count <= 2048, "Invalid sec_uid") }
        try validate(syncScopes.map { $0.count <= 4 && Set($0).count == $0.count } ?? true, "Invalid sync scopes")
        if let syncCreatorsEnabled, let syncScopes {
            try validate(syncCreatorsEnabled == syncScopes.contains(.creators), "Conflicting creator scope settings")
        }
        try validate(pollIntervalMinutes.map { (15...43200).contains($0) } ?? true, "Invalid poll interval")
        try validate(deepSyncIntervalDays.map { (1...365).contains($0) } ?? true, "Invalid deep sync interval")
        var values = encoder.container(keyedBy: CodingKeys.self)
        try values.encodeIfPresent(label, forKey: .label)
        try values.encodePatch(secUID, forKey: .secUID)
        try values.encodeIfPresent(syncEnabled, forKey: .syncEnabled)
        try values.encodeIfPresent(syncScopes, forKey: .syncScopes)
        try values.encodeIfPresent(syncCreatorsEnabled, forKey: .syncCreatorsEnabled)
        try values.encodeIfPresent(pollIntervalMinutes, forKey: .pollIntervalMinutes)
        try values.encodeIfPresent(deepSyncIntervalDays, forKey: .deepSyncIntervalDays)
    }
}

public struct AccountCreate: Encodable, Sendable {
    public var label: String?
    public var secUID: PatchField<String> = .omitted
    public var syncEnabled: Bool?
    public var syncScopes: [SyncScope]?
    public var syncCreatorsEnabled: Bool?
    public var pollIntervalMinutes: Int?
    public var deepSyncIntervalDays: Int?
    public var adapterName: String?

    private enum CodingKeys: String, CodingKey {
        case label
        case secUID = "sec_uid"
        case syncEnabled = "sync_enabled"
        case syncScopes = "sync_scopes"
        case syncCreatorsEnabled = "sync_creators_enabled"
        case pollIntervalMinutes = "poll_interval_minutes"
        case deepSyncIntervalDays = "deep_sync_interval_days"
        case adapterName = "adapter_name"
    }

    public init() {}

    public func encode(to encoder: Encoder) throws {
        try validate(label.map { (1...128).contains($0.unicodeScalars.count) } ?? true, "Invalid account label")
        if case .value(let uid) = secUID { try validate(uid.unicodeScalars.count <= 2048, "Invalid sec_uid") }
        try validate(syncScopes.map { $0.count <= 4 && Set($0).count == $0.count } ?? true, "Invalid sync scopes")
        if let syncCreatorsEnabled, let syncScopes {
            try validate(syncCreatorsEnabled == syncScopes.contains(.creators), "Conflicting creator scope settings")
        }
        try validate(pollIntervalMinutes.map { (15...43200).contains($0) } ?? true, "Invalid poll interval")
        try validate(deepSyncIntervalDays.map { (1...365).contains($0) } ?? true, "Invalid deep sync interval")
        try validate(adapterName.map { (1...64).contains($0.unicodeScalars.count) } ?? true, "Invalid adapter name")
        var values = encoder.container(keyedBy: CodingKeys.self)
        try values.encodeIfPresent(label, forKey: .label)
        try values.encodePatch(secUID, forKey: .secUID)
        try values.encodeIfPresent(syncEnabled, forKey: .syncEnabled)
        try values.encodeIfPresent(syncScopes, forKey: .syncScopes)
        try values.encodeIfPresent(syncCreatorsEnabled, forKey: .syncCreatorsEnabled)
        try values.encodeIfPresent(pollIntervalMinutes, forKey: .pollIntervalMinutes)
        try values.encodeIfPresent(deepSyncIntervalDays, forKey: .deepSyncIntervalDays)
        try values.encodeIfPresent(adapterName, forKey: .adapterName)
    }
}

public struct CredentialsInput: Encodable, Sendable {
    public var raw: String
    public var format: CookieFormat = .auto
    public var userAgent: String?
    public var secUID: String?
    public var verifyNow: Bool = true

    private enum CodingKeys: String, CodingKey {
        case raw
        case format
        case userAgent = "user_agent"
        case secUID = "sec_uid"
        case verifyNow = "verify_now"
    }

    public init(raw: String, format: CookieFormat = .auto, userAgent: String? = nil, secUID: String? = nil, verifyNow: Bool = true) {
        self.raw = raw
        self.format = format
        self.userAgent = userAgent
        self.secUID = secUID
        self.verifyNow = verifyNow
    }

    public func encode(to encoder: Encoder) throws {
        try validate(!raw.isEmpty && raw.utf8.count <= 512 * 1024, "Invalid credentials size")
        try validate((userAgent?.unicodeScalars.count ?? 0) <= 1024 && (secUID?.unicodeScalars.count ?? 0) <= 2048, "Invalid credential metadata")
        var values = encoder.container(keyedBy: CodingKeys.self)
        try values.encode(raw, forKey: .raw)
        try values.encode(format, forKey: .format)
        try values.encodeIfPresent(userAgent, forKey: .userAgent)
        try values.encodeIfPresent(secUID, forKey: .secUID)
        try values.encode(verifyNow, forKey: .verifyNow)
    }
}

public struct IngestInput: Encodable, Sendable {
    public var accountID: RecordID
    public var inputText: String

    private enum CodingKeys: String, CodingKey {
        case accountID = "account_id"
        case inputText = "input_text"
    }

    public init(accountID: RecordID, inputText: String) {
        self.accountID = accountID
        self.inputText = inputText
    }

    public func encode(to encoder: Encoder) throws {
        try validate(accountID > 0 && (1...16384).contains(inputText.unicodeScalars.count), "Invalid ingest input")
        var values = encoder.container(keyedBy: CodingKeys.self)
        try values.encode(accountID, forKey: .accountID)
        try values.encode(inputText, forKey: .inputText)
    }
}

public struct RetryInput: Encodable, Sendable {
    public var accountID: RecordID?

    private enum CodingKeys: String, CodingKey {
        case accountID = "account_id"
    }

    public init(accountID: RecordID? = nil) {
        self.accountID = accountID
    }

    public func encode(to encoder: Encoder) throws {
        try validate(accountID.map { $0 > 0 } ?? true, "Invalid account_id")
        var values = encoder.container(keyedBy: CodingKeys.self)
        try values.encodeIfPresent(accountID, forKey: .accountID)
    }
}

public struct WorkInteractionInput: Encodable, Sendable {
    public var accountID: RecordID?
    public var liked: Bool?
    public var bookmarked: Bool?

    private enum CodingKeys: String, CodingKey {
        case accountID = "account_id"
        case liked
        case bookmarked
    }

    public init(accountID: RecordID? = nil, liked: Bool? = nil, bookmarked: Bool? = nil) {
        self.accountID = accountID
        self.liked = liked
        self.bookmarked = bookmarked
    }

    public func encode(to encoder: Encoder) throws {
        try validate(accountID.map { $0 > 0 } ?? true, "Invalid account_id")
        try validate(liked != nil || bookmarked != nil, "Specify liked or bookmarked")
        var values = encoder.container(keyedBy: CodingKeys.self)
        try values.encodeIfPresent(accountID, forKey: .accountID)
        try values.encodeIfPresent(liked, forKey: .liked)
        try values.encodeIfPresent(bookmarked, forKey: .bookmarked)
    }
}

public struct WorkInteractionSyncInput: Encodable, Sendable {
    public var accountID: RecordID?
    public var direction: InteractionSyncDirection

    private enum CodingKeys: String, CodingKey {
        case accountID = "account_id"
        case direction
    }

    public init(accountID: RecordID? = nil, direction: InteractionSyncDirection = .auto) {
        self.accountID = accountID
        self.direction = direction
    }

    public func encode(to encoder: Encoder) throws {
        try validate(accountID.map { $0 > 0 } ?? true, "Invalid account_id")
        var values = encoder.container(keyedBy: CodingKeys.self)
        try values.encodeIfPresent(accountID, forKey: .accountID)
        try values.encode(direction, forKey: .direction)
    }
}

public struct AckAllInput: Encodable, Sendable {
    public var accountID: RecordID?
    public var level: EventLevel?
    public var category: EventCategory?

    private enum CodingKeys: String, CodingKey {
        case accountID = "account_id"
        case level
        case category
    }

    public init(accountID: RecordID? = nil, level: EventLevel? = nil, category: EventCategory? = nil) {
        self.accountID = accountID
        self.level = level
        self.category = category
    }
}

public struct ImportUploadInput: Encodable, Sendable {
    public var note: String?
    public var options: ImportCreatorOptions

    private enum CodingKeys: String, CodingKey {
        case note
    }

    public init(note: String? = nil, options: ImportCreatorOptions = .init()) {
        self.note = note
        self.options = options
    }

    public func encode(to encoder: Encoder) throws {
        try validate((note?.unicodeScalars.count ?? 0) <= 1024, "Invalid import note")
        var values = encoder.container(keyedBy: CodingKeys.self)
        try values.encodeIfPresent(note, forKey: .note)
        try options.encode(to: encoder)
    }
}

public struct ImportScanInput: Encodable, Sendable {
    public var subpath: String = ""
    public var recursive: Bool = true
    public var note: String?
    public var options: ImportCreatorOptions

    private enum CodingKeys: String, CodingKey {
        case subpath
        case recursive
        case note
    }

    public init(subpath: String = "", recursive: Bool = true, note: String? = nil, options: ImportCreatorOptions = .init()) {
        self.subpath = subpath
        self.recursive = recursive
        self.note = note
        self.options = options
    }

    public func encode(to encoder: Encoder) throws {
        try validate(subpath.unicodeScalars.count <= 1024 && (note?.unicodeScalars.count ?? 0) <= 1024, "Invalid import scan input")
        var values = encoder.container(keyedBy: CodingKeys.self)
        try values.encode(subpath, forKey: .subpath)
        try values.encode(recursive, forKey: .recursive)
        try values.encodeIfPresent(note, forKey: .note)
        try options.encode(to: encoder)
    }
}

public struct ImportCommitInput: Encodable, Sendable {
    public var attachRelationOnDuplicate: Bool = false
    public var attachCreatorOnDuplicate: Bool?

    private enum CodingKeys: String, CodingKey {
        case attachRelationOnDuplicate = "attach_relation_on_duplicate"
        case attachCreatorOnDuplicate = "attach_creator_on_duplicate"
    }

    public init(attachRelationOnDuplicate: Bool = false, attachCreatorOnDuplicate: Bool? = nil) {
        self.attachRelationOnDuplicate = attachRelationOnDuplicate
        self.attachCreatorOnDuplicate = attachCreatorOnDuplicate
    }
}

public struct ImportItemOverrides: Encodable, Sendable {
    public var awemeID: PatchField<String> = .omitted
    public var title: PatchField<String> = .omitted
    public var displayTitle: PatchField<String> = .omitted
    public var descText: PatchField<String> = .omitted
    public var authorNickname: PatchField<String> = .omitted
    public var publishedAt: PatchField<String> = .omitted
    public var shareURL: PatchField<String> = .omitted
    public var hashtags: PatchField<[String]> = .omitted
    public var workType: PatchField<WorkType> = .omitted

    private enum CodingKeys: String, CodingKey {
        case awemeID = "aweme_id"
        case title
        case displayTitle = "display_title"
        case descText = "desc_text"
        case authorNickname = "author_nickname"
        case publishedAt = "published_at"
        case shareURL = "share_url"
        case hashtags
        case workType = "work_type"
    }

    public init() {}

    public func encode(to encoder: Encoder) throws {
        if case .value(let id) = awemeID { try validate(id.range(of: #"\A[0-9]{1,32}\z"#, options: .regularExpression) != nil, "Invalid remote aweme_id") }
        for (field, limit) in [(title, 4096), (displayTitle, 4096), (descText, 4096), (authorNickname, 256), (publishedAt, 64), (shareURL, 2048)] {
            if case .value(let value) = field { try validate(value.unicodeScalars.count <= limit, "Import override is too long") }
        }
        if case .value(let tags) = hashtags {
            try validate(tags.count <= 128 && tags.allSatisfy { $0.unicodeScalars.count <= 128 }, "Invalid import hashtags")
        }
        var values = encoder.container(keyedBy: CodingKeys.self)
        try values.encodePatch(awemeID, forKey: .awemeID)
        try values.encodePatch(title, forKey: .title)
        try values.encodePatch(displayTitle, forKey: .displayTitle)
        try values.encodePatch(descText, forKey: .descText)
        try values.encodePatch(authorNickname, forKey: .authorNickname)
        try values.encodePatch(publishedAt, forKey: .publishedAt)
        try values.encodePatch(shareURL, forKey: .shareURL)
        try values.encodePatch(hashtags, forKey: .hashtags)
        try values.encodePatch(workType, forKey: .workType)
    }
}

public struct ImportItemPatch: Encodable, Sendable {
    public var selected: Bool?
    public var overrides: ImportItemOverrides?
    public var resetOverrides: Bool?
    public var creatorOverride: ImportCreatorOverride?

    private enum CodingKeys: String, CodingKey {
        case selected
        case overrides
        case resetOverrides = "reset_overrides"
        case creatorOverride = "creator_override"
    }

    public init(selected: Bool? = nil, overrides: ImportItemOverrides? = nil, resetOverrides: Bool? = nil,
                creatorOverride: ImportCreatorOverride? = nil) {
        self.selected = selected
        self.overrides = overrides
        self.resetOverrides = resetOverrides
        self.creatorOverride = creatorOverride
    }

    public func encode(to encoder: Encoder) throws {
        try validate(resetOverrides != true || overrides == nil, "Choose either reset or import overrides")
        var fields = encoder.container(keyedBy: CodingKeys.self)
        try fields.encodeIfPresent(selected, forKey: .selected)
        try fields.encodeIfPresent(overrides, forKey: .overrides)
        try fields.encodeIfPresent(resetOverrides, forKey: .resetOverrides)
        try fields.encodeIfPresent(creatorOverride, forKey: .creatorOverride)
    }
}

public struct ImportBulkSelect: Encodable, Sendable {
    public var action: ImportBulkAction
    public var matchStatus: ImportMatchFilter?
    public var detectedFormat: ImportFormat?
    public var q: String?
    public var itemIDs: [RecordID]?
    public var creatorGroupKey: String?

    private enum CodingKeys: String, CodingKey {
        case action
        case matchStatus = "match_status"
        case detectedFormat = "detected_format"
        case q
        case itemIDs = "item_ids"
        case creatorGroupKey = "creator_group_key"
    }

    public init(action: ImportBulkAction) {
        self.action = action
    }

    public func encode(to encoder: Encoder) throws {
        try validate((q?.unicodeScalars.count ?? 0) <= 256 && (itemIDs?.count ?? 0) <= 500 && (itemIDs?.allSatisfy { $0 > 0 } ?? true), "Invalid import selection")
        var values = encoder.container(keyedBy: CodingKeys.self)
        try values.encode(action, forKey: .action)
        try values.encodeIfPresent(matchStatus, forKey: .matchStatus)
        try values.encodeIfPresent(detectedFormat, forKey: .detectedFormat)
        try values.encodeIfPresent(q, forKey: .q)
        try values.encodeIfPresent(itemIDs, forKey: .itemIDs)
        try validateImportCreatorGroupKey(creatorGroupKey)
        try values.encodeIfPresent(creatorGroupKey, forKey: .creatorGroupKey)
    }
}

public struct RuntimeSettingsPatch: Encodable, Sendable {
    public var requestDelayMinSec: Double?
    public var requestDelayMaxSec: Double?
    public var downloadConcurrency: Int64?
    public var incrementalStopThreshold: Int64?
    public var backfillMaxPagesPerRun: Int64?
    public var deepMaxPagesSafetyLimit: Int64?
    public var maxVideoSizeMB: Int64?
    public var maxOtherAssetSizeMB: Int64?
    public var minFreeDiskMB: Int64?
    public var downloadVideoAudioTrack: Bool?
    public var downloadAuthorAvatar: Bool?
    public var interactionUpstreamSyncEnabled: Bool?
    public var jitterMinutes: Int64?
    public var maxConcurrentSyncAccounts: Int64?
    public var accountSyncStaggerSec: Int64?
    public var globalRequestDelayMinSec: Double?
    public var globalRequestDelayMaxSec: Double?
    public var downloadAutoRetryEnabled: Bool?
    public var downloadMaxAttempts: Int64?
    public var downloadRetryBaseDelaySec: Int64?
    public var downloadRetryMaxDelaySec: Int64?

    private enum CodingKeys: String, CodingKey {
        case requestDelayMinSec = "request_delay_min_sec"
        case requestDelayMaxSec = "request_delay_max_sec"
        case downloadConcurrency = "download_concurrency"
        case incrementalStopThreshold = "incremental_stop_threshold"
        case backfillMaxPagesPerRun = "backfill_max_pages_per_run"
        case deepMaxPagesSafetyLimit = "deep_max_pages_safety_limit"
        case maxVideoSizeMB = "max_video_size_mb"
        case maxOtherAssetSizeMB = "max_other_asset_size_mb"
        case minFreeDiskMB = "min_free_disk_mb"
        case downloadVideoAudioTrack = "download_video_audio_track"
        case downloadAuthorAvatar = "download_author_avatar"
        case interactionUpstreamSyncEnabled = "interaction_upstream_sync_enabled"
        case jitterMinutes = "jitter_minutes"
        case maxConcurrentSyncAccounts = "max_concurrent_sync_accounts"
        case accountSyncStaggerSec = "account_sync_stagger_sec"
        case globalRequestDelayMinSec = "global_request_delay_min_sec"
        case globalRequestDelayMaxSec = "global_request_delay_max_sec"
        case downloadAutoRetryEnabled = "download_auto_retry_enabled"
        case downloadMaxAttempts = "download_max_attempts"
        case downloadRetryBaseDelaySec = "download_retry_base_delay_sec"
        case downloadRetryMaxDelaySec = "download_retry_max_delay_sec"
    }

    public init() {}

    public func encode(to encoder: Encoder) throws {
        try validate(requestDelayMinSec.map { (1...300).contains($0) } ?? true, "Invalid request_delay_min_sec")
        try validate(requestDelayMaxSec.map { (1...300).contains($0) } ?? true, "Invalid request_delay_max_sec")
        try validate(downloadConcurrency.map { (1...4).contains($0) } ?? true, "Invalid download_concurrency")
        try validate(incrementalStopThreshold.map { (1...Int64.max).contains($0) } ?? true, "Invalid incremental_stop_threshold")
        try validate(backfillMaxPagesPerRun.map { (1...500).contains($0) } ?? true, "Invalid backfill_max_pages_per_run")
        try validate(deepMaxPagesSafetyLimit.map { (1...2000).contains($0) } ?? true, "Invalid deep_max_pages_safety_limit")
        try validate(maxVideoSizeMB.map { (1...Int64(Int32.max)).contains($0) } ?? true, "Invalid max_video_size_mb")
        try validate(maxOtherAssetSizeMB.map { (1...Int64(Int32.max)).contains($0) } ?? true, "Invalid max_other_asset_size_mb")
        try validate(minFreeDiskMB.map { (64...Int64(Int32.max)).contains($0) } ?? true, "Invalid min_free_disk_mb")
        try validate(jitterMinutes.map { (0...1440).contains($0) } ?? true, "Invalid jitter_minutes")
        try validate(maxConcurrentSyncAccounts.map { (1...4).contains($0) } ?? true, "Invalid max_concurrent_sync_accounts")
        try validate(accountSyncStaggerSec.map { (0...3600).contains($0) } ?? true, "Invalid account_sync_stagger_sec")
        try validate(globalRequestDelayMinSec.map { (0...300).contains($0) } ?? true, "Invalid global_request_delay_min_sec")
        try validate(globalRequestDelayMaxSec.map { (0...300).contains($0) } ?? true, "Invalid global_request_delay_max_sec")
        try validate(downloadMaxAttempts.map { (1...10).contains($0) } ?? true, "Invalid download_max_attempts")
        try validate(downloadRetryBaseDelaySec.map { (10...86400).contains($0) } ?? true, "Invalid download_retry_base_delay_sec")
        try validate(downloadRetryMaxDelaySec.map { (10...604800).contains($0) } ?? true, "Invalid download_retry_max_delay_sec")
        if let lower = requestDelayMinSec, let upper = requestDelayMaxSec { try validate(lower <= upper, "Invalid delay bounds") }
        if let lower = globalRequestDelayMinSec, let upper = globalRequestDelayMaxSec { try validate(lower <= upper, "Invalid delay bounds") }
        if let lower = downloadRetryBaseDelaySec, let upper = downloadRetryMaxDelaySec { try validate(lower <= upper, "Invalid delay bounds") }
        var values = encoder.container(keyedBy: CodingKeys.self)
        try values.encodeIfPresent(requestDelayMinSec, forKey: .requestDelayMinSec)
        try values.encodeIfPresent(requestDelayMaxSec, forKey: .requestDelayMaxSec)
        try values.encodeIfPresent(downloadConcurrency, forKey: .downloadConcurrency)
        try values.encodeIfPresent(incrementalStopThreshold, forKey: .incrementalStopThreshold)
        try values.encodeIfPresent(backfillMaxPagesPerRun, forKey: .backfillMaxPagesPerRun)
        try values.encodeIfPresent(deepMaxPagesSafetyLimit, forKey: .deepMaxPagesSafetyLimit)
        try values.encodeIfPresent(maxVideoSizeMB, forKey: .maxVideoSizeMB)
        try values.encodeIfPresent(maxOtherAssetSizeMB, forKey: .maxOtherAssetSizeMB)
        try values.encodeIfPresent(minFreeDiskMB, forKey: .minFreeDiskMB)
        try values.encodeIfPresent(downloadVideoAudioTrack, forKey: .downloadVideoAudioTrack)
        try values.encodeIfPresent(downloadAuthorAvatar, forKey: .downloadAuthorAvatar)
        try values.encodeIfPresent(interactionUpstreamSyncEnabled, forKey: .interactionUpstreamSyncEnabled)
        try values.encodeIfPresent(jitterMinutes, forKey: .jitterMinutes)
        try values.encodeIfPresent(maxConcurrentSyncAccounts, forKey: .maxConcurrentSyncAccounts)
        try values.encodeIfPresent(accountSyncStaggerSec, forKey: .accountSyncStaggerSec)
        try values.encodeIfPresent(globalRequestDelayMinSec, forKey: .globalRequestDelayMinSec)
        try values.encodeIfPresent(globalRequestDelayMaxSec, forKey: .globalRequestDelayMaxSec)
        try values.encodeIfPresent(downloadAutoRetryEnabled, forKey: .downloadAutoRetryEnabled)
        try values.encodeIfPresent(downloadMaxAttempts, forKey: .downloadMaxAttempts)
        try values.encodeIfPresent(downloadRetryBaseDelaySec, forKey: .downloadRetryBaseDelaySec)
        try values.encodeIfPresent(downloadRetryMaxDelaySec, forKey: .downloadRetryMaxDelaySec)
    }
}
