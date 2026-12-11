import Foundation

public struct TelegramConfig: Codable, Equatable, Sendable {
    public var botToken: String
    public var chatID: String
    public var apiBaseURL: String?
    public var messageThreadID: Int64?
    public var disableNotification: Bool?

    public init(botToken: String, chatID: String, messageThreadID: Int64? = nil) {
        self.botToken = botToken
        self.chatID = chatID
        self.messageThreadID = messageThreadID
    }

    private enum CodingKeys: String, CodingKey {
        case botToken = "bot_token"
        case chatID = "chat_id"
        case apiBaseURL = "api_base_url"
        case messageThreadID = "message_thread_id"
        case disableNotification = "disable_notification"
    }
}

public enum NotificationConfig: Encodable, Sendable {
    case webhook(url: String, signingSecret: String? = nil, authorization: String? = nil)
    case bark(deviceKey: String, serverURL: String? = nil, group: String? = nil,
              sound: String? = nil, icon: String? = nil, level: BarkLevel? = nil)
    case telegram(TelegramConfig)
    case feishu(webhookURL: String, signingSecret: String? = nil)
    case wecom(webhookURL: String)

    public var channelType: NotificationChannelType {
        switch self {
        case .webhook: .webhook
        case .bark: .bark
        case .telegram: .telegram
        case .feishu: .feishu
        case .wecom: .wecom
        }
    }

    public func encode(to encoder: Encoder) throws {
        let fields: [String: String?]
        switch self {
        case .webhook(let url, let secret, let auth):
            fields = ["url": url, "signing_secret": secret, "authorization": auth]
        case .bark(let key, let url, let group, let sound, let icon, let level):
            fields = ["device_key": key, "server_url": url, "group": group, "sound": sound,
                      "icon": icon, "level": level?.rawValue]
        case .telegram(let config):
            let parameters = ["bot_token": config.botToken, "chat_id": config.chatID, "api_base_url": config.apiBaseURL]
            for (key, value) in parameters.compactMapValues({ $0 }) {
                try NotificationConfigRules.validateField(key, value, kind: channelType)
            }
            try validate(config.messageThreadID.map { $0 > 0 } ?? true, "Invalid Telegram thread ID")
            try config.encode(to: encoder)
            return
        case .feishu(let url, let secret):
            fields = ["webhook_url": url, "signing_secret": secret]
        case .wecom(let url):
            fields = ["webhook_url": url]
        }
        let parameters = fields.compactMapValues { $0 }
        for (key, value) in parameters { try NotificationConfigRules.validateField(key, value, kind: channelType) }
        try parameters.encode(to: encoder)
    }
}

public struct NotificationChannelCreate: Encodable, Sendable {
    public var name: String
    public var config: NotificationConfig
    public var enabled: Bool?
    public var levels: [EventLevel]?
    public var categories: [EventCategory]?
    public var accountID: RecordID?
    public var cooldownSeconds: Int?

    public init(name: String, config: NotificationConfig) {
        self.name = name
        self.config = config
    }

    private enum CodingKeys: String, CodingKey {
        case name, config, enabled, levels, categories
        case channelType = "channel_type"
        case accountID = "account_id"
        case cooldownSeconds = "cooldown_seconds"
    }

    public func encode(to encoder: Encoder) throws {
        try validateChannelFields(name: name, levels: levels, categories: categories, cooldown: cooldownSeconds)
        try validate(accountID.map { $0 > 0 } ?? true, "Invalid notification account")
        var fields = encoder.container(keyedBy: CodingKeys.self)
        try fields.encode(name, forKey: .name)
        try fields.encode(config.channelType, forKey: .channelType)
        try fields.encode(config, forKey: .config)
        try fields.encodeIfPresent(enabled, forKey: .enabled)
        try fields.encodeIfPresent(levels, forKey: .levels)
        try fields.encodeIfPresent(categories, forKey: .categories)
        try fields.encodeIfPresent(accountID, forKey: .accountID)
        try fields.encodeIfPresent(cooldownSeconds, forKey: .cooldownSeconds)
    }
}

public struct NotificationChannelPatch: Encodable, Sendable {
    public var name: String?
    public var config: [String: JSONValue]?
    public var enabled: Bool?
    public var levels: [EventLevel]?
    public var categories: [EventCategory]?
    public var accountID: PatchField<RecordID> = .omitted
    public var cooldownSeconds: Int?
    public let channelType: NotificationChannelType

    public init(channelType: NotificationChannelType) {
        self.channelType = channelType
    }

    private enum CodingKeys: String, CodingKey {
        case name, config, enabled, levels, categories
        case accountID = "account_id"
        case cooldownSeconds = "cooldown_seconds"
    }

    public func encode(to encoder: Encoder) throws {
        try validateChannelFields(name: name, levels: levels, categories: categories, cooldown: cooldownSeconds)
        if case .value(let id) = accountID { try validate(id > 0, "Invalid notification account") }
        if let config { try validateConfig(config) }
        var fields = encoder.container(keyedBy: CodingKeys.self)
        try fields.encodeIfPresent(name, forKey: .name)
        try fields.encodeIfPresent(config, forKey: .config)
        try fields.encodeIfPresent(enabled, forKey: .enabled)
        try fields.encodeIfPresent(levels, forKey: .levels)
        try fields.encodeIfPresent(categories, forKey: .categories)
        try fields.encodePatch(accountID, forKey: .accountID)
        try fields.encodeIfPresent(cooldownSeconds, forKey: .cooldownSeconds)
    }

    private func validateConfig(_ config: [String: JSONValue]) throws {
        let allowed: Set<String>
        switch channelType {
        case .webhook: allowed = ["url", "signing_secret", "authorization", "clear_signing_secret", "clear_authorization"]
        case .bark: allowed = ["device_key", "server_url", "group", "sound", "icon", "level"]
        case .telegram: allowed = ["bot_token", "chat_id", "api_base_url", "message_thread_id", "disable_notification"]
        case .feishu: allowed = ["webhook_url", "signing_secret", "clear_signing_secret"]
        case .wecom: allowed = ["webhook_url"]
        }
        try validate(Set(config.keys).isSubset(of: allowed), "Unknown notification config field")
        for (key, value) in config {
            switch (key, value) {
            case ("clear_signing_secret", .bool(let clear)), ("clear_authorization", .bool(let clear)):
                let original = config[String(key.dropFirst(6))]
                try validate(!clear || original == nil || original == .null || original == .string(""),
                             "Cannot clear and replace a notification secret together")
            case ("message_thread_id", .integer(let id)):
                try validate(id > 0, "Invalid Telegram thread ID")
            case ("message_thread_id", .null), ("disable_notification", .bool): break
            case ("clear_signing_secret", _), ("clear_authorization", _),
                 ("message_thread_id", _), ("disable_notification", _):
                throw DyVaultError.clientValidation("Invalid notification config field type")
            case (_, .string(let value)):
                if !value.isEmpty { try NotificationConfigRules.validateField(key, value, kind: channelType) }
            case (_, .null): break
            default: throw DyVaultError.clientValidation("Invalid notification config field type")
            }
        }
    }
}

private func validateChannelFields(
    name: String?, levels: [EventLevel]?, categories: [EventCategory]?, cooldown: Int?
) throws {
    try validate(name.map { $0.unicodeScalars.count <= 128 && !$0.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty } ?? true,
                 "Invalid channel name")
    try validate(levels.map { !$0.isEmpty && Set($0).count == $0.count } ?? true, "Invalid notification levels")
    try validate(categories.map { !$0.isEmpty && Set($0).count == $0.count } ?? true, "Invalid notification categories")
    try validate(cooldown.map { (0...86400).contains($0) } ?? true, "Invalid notification cooldown")
}


private enum NotificationConfigRules {
    static func validateField(_ key: String, _ value: String, kind: NotificationChannelType) throws {
        let valid: Bool
        switch key {
        case "url", "webhook_url":
            valid = endpoint(value, limit: 2048, baseURL: false)
        case "server_url", "api_base_url":
            valid = endpoint(value, limit: 1024, baseURL: true)
        case "icon":
            valid = value.hasPrefix("https://") && endpoint(value, limit: 2048, baseURL: false)
        case "signing_secret":
            valid = (1...(kind == .feishu ? 256 : 512)).contains(value.unicodeScalars.count)
        case "authorization":
            valid = (1...1024).contains(value.utf8.count)
                && value.utf8.allSatisfy { (32...126).contains($0) }
                && value == value.trimmingCharacters(in: .whitespaces)
        case "device_key":
            valid = matches(value, #"\A[A-Za-z0-9_-]{1,256}\z"#)
        case "bot_token":
            valid = matches(value, #"\A[0-9]{5,20}:[A-Za-z0-9_-]{20,128}\z"#)
        case "chat_id":
            valid = matches(value, #"\A(?:-?[0-9]{1,32}|@[A-Za-z0-9_]{5,64})\z"#)
        case "group", "sound":
            valid = value.unicodeScalars.count <= 64
        case "level":
            valid = BarkLevel(rawValue: value) != nil
        default:
            valid = false
        }
        try validate(valid, "Invalid notification config field: " + key)
    }

    private static func matches(_ value: String, _ pattern: String) -> Bool {
        value.range(of: pattern, options: .regularExpression) != nil
    }

    private static func endpoint(_ value: String, limit: Int, baseURL: Bool) -> Bool {
        guard value.unicodeScalars.count <= limit,
              value.rangeOfCharacter(from: .whitespacesAndNewlines.union(.controlCharacters)) == nil,
              !value.contains("\\"),
              let parts = URLComponents(string: value), let scheme = parts.scheme?.lowercased(),
              scheme == "http" || scheme == "https", parts.host?.isEmpty == false,
              parts.user == nil, parts.password == nil,
              parts.port.map({ (1...65535).contains($0) }) ?? true,
              let separator = value.range(of: "://") else { return false }
        let authority = value[separator.upperBound...].prefix { !"/?#".contains($0) }
        return !authority.hasSuffix(":") && (!baseURL || (!value.contains("?") && !value.contains("#")))
    }
}
