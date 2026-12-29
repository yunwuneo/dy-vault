import Foundation

public struct RuntimeSettings: Codable, Equatable, Sendable {
    public let requestDelayMinSec: Double
    public let requestDelayMaxSec: Double
    public let downloadConcurrency: Int64
    public let incrementalStopThreshold: Int64
    public let backfillMaxPagesPerRun: Int64
    public let deepMaxPagesSafetyLimit: Int64
    public let maxVideoSizeMB: Int64
    public let maxOtherAssetSizeMB: Int64
    public let minFreeDiskMB: Int64
    public let downloadVideoAudioTrack: Bool
    public let downloadAuthorAvatar: Bool
    public let interactionUpstreamSyncEnabled: Bool
    public let jitterMinutes: Int64
    public let maxConcurrentSyncAccounts: Int64
    public let accountSyncStaggerSec: Int64
    public let globalRequestDelayMinSec: Double
    public let globalRequestDelayMaxSec: Double
    public let downloadAutoRetryEnabled: Bool
    public let downloadMaxAttempts: Int64
    public let downloadRetryBaseDelaySec: Int64
    public let downloadRetryMaxDelaySec: Int64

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

    public init(from decoder: Decoder) throws {
        let values = try decoder.container(keyedBy: CodingKeys.self)
        requestDelayMinSec = try values.decode(Double.self, forKey: .requestDelayMinSec)
        requestDelayMaxSec = try values.decode(Double.self, forKey: .requestDelayMaxSec)
        downloadConcurrency = try values.decode(Int64.self, forKey: .downloadConcurrency)
        incrementalStopThreshold = try values.decode(Int64.self, forKey: .incrementalStopThreshold)
        backfillMaxPagesPerRun = try values.decode(Int64.self, forKey: .backfillMaxPagesPerRun)
        deepMaxPagesSafetyLimit = try values.decode(Int64.self, forKey: .deepMaxPagesSafetyLimit)
        maxVideoSizeMB = try values.decode(Int64.self, forKey: .maxVideoSizeMB)
        maxOtherAssetSizeMB = try values.decode(Int64.self, forKey: .maxOtherAssetSizeMB)
        minFreeDiskMB = try values.decode(Int64.self, forKey: .minFreeDiskMB)
        downloadVideoAudioTrack = try values.decode(Bool.self, forKey: .downloadVideoAudioTrack)
        downloadAuthorAvatar = try values.decode(Bool.self, forKey: .downloadAuthorAvatar)
        interactionUpstreamSyncEnabled =
            try values.decodeIfPresent(Bool.self, forKey: .interactionUpstreamSyncEnabled) ?? false
        jitterMinutes = try values.decode(Int64.self, forKey: .jitterMinutes)
        maxConcurrentSyncAccounts = try values.decode(Int64.self, forKey: .maxConcurrentSyncAccounts)
        accountSyncStaggerSec = try values.decode(Int64.self, forKey: .accountSyncStaggerSec)
        globalRequestDelayMinSec = try values.decode(Double.self, forKey: .globalRequestDelayMinSec)
        globalRequestDelayMaxSec = try values.decode(Double.self, forKey: .globalRequestDelayMaxSec)
        downloadAutoRetryEnabled = try values.decode(Bool.self, forKey: .downloadAutoRetryEnabled)
        downloadMaxAttempts = try values.decode(Int64.self, forKey: .downloadMaxAttempts)
        downloadRetryBaseDelaySec = try values.decode(Int64.self, forKey: .downloadRetryBaseDelaySec)
        downloadRetryMaxDelaySec = try values.decode(Int64.self, forKey: .downloadRetryMaxDelaySec)
    }
}

public struct NotificationChannelView: Codable, Equatable, Sendable, Identifiable {
    public let id: RecordID
    public let name: String
    public let channelType: NotificationChannelType
    public let enabled: Bool
    public let configMeta: [String: JSONValue]
    public let levels: [EventLevel]
    public let categories: [EventCategory]
    public let accountID: RecordID?
    public let cooldownSeconds: Int64
    public let lastAttemptAt: Date?
    public let lastSentAt: Date?
    public let lastStatus: NotificationLastStatus?
    public let lastErrorCode: String?
    public let lastError: String?
    public let consecutiveFailures: Int64
    public let createdAt: Date
    public let updatedAt: Date

    private enum CodingKeys: String, CodingKey {
        case id
        case name
        case channelType = "channel_type"
        case enabled
        case configMeta = "config_meta"
        case levels
        case categories
        case accountID = "account_id"
        case cooldownSeconds = "cooldown_seconds"
        case lastAttemptAt = "last_attempt_at"
        case lastSentAt = "last_sent_at"
        case lastStatus = "last_status"
        case lastErrorCode = "last_error_code"
        case lastError = "last_error"
        case consecutiveFailures = "consecutive_failures"
        case createdAt = "created_at"
        case updatedAt = "updated_at"
    }
}

public struct NotificationTestResult: Codable, Equatable, Sendable {
    public let ok: Bool
    public let errorCode: String?
    public let message: String
    public let sentAt: Date?

    private enum CodingKeys: String, CodingKey {
        case ok
        case errorCode = "error_code"
        case message
        case sentAt = "sent_at"
    }
}
