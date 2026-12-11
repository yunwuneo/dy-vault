import Foundation

public enum ImportTargetMode: OpenWireEnum {
    case library
    case creator
    case unknown(String)

    public init(rawValue: String) {
        self = switch rawValue {
        case "library": .library
        case "creator": .creator
        default: .unknown(rawValue)
        }
    }

    public var rawValue: String {
        switch self {
        case .library: "library"
        case .creator: "creator"
        case .unknown(let value): value
        }
    }
}

public enum ImportCreatorStrategy: OpenWireEnum {
    case autoDir
    case singleCreator
    case unknown(String)

    public init(rawValue: String) {
        self = switch rawValue {
        case "auto_dir": .autoDir
        case "single_creator": .singleCreator
        default: .unknown(rawValue)
        }
    }

    public var rawValue: String {
        switch self {
        case .autoDir: "auto_dir"
        case .singleCreator: "single_creator"
        case .unknown(let value): value
        }
    }
}

public enum ImportCreatorAction: OpenWireEnum {
    case matchExisting
    case createLocal
    case unassigned
    case unknown(String)

    public init(rawValue: String) {
        self = switch rawValue {
        case "match_existing": .matchExisting
        case "create_local": .createLocal
        case "unassigned": .unassigned
        default: .unknown(rawValue)
        }
    }

    public var rawValue: String {
        switch self {
        case .matchExisting: "match_existing"
        case .createLocal: "create_local"
        case .unassigned: "unassigned"
        case .unknown(let value): value
        }
    }
}

public enum ImportCreatorSource: OpenWireEnum {
    case sidecarSecUID
    case sidecarNickname
    case dirSecUID
    case dirName
    case unassigned
    case unknown(String)

    public init(rawValue: String) {
        self = switch rawValue {
        case "sidecar_sec_uid": .sidecarSecUID
        case "sidecar_nickname": .sidecarNickname
        case "dir_sec_uid": .dirSecUID
        case "dir_name": .dirName
        case "unassigned": .unassigned
        default: .unknown(rawValue)
        }
    }

    public var rawValue: String {
        switch self {
        case .sidecarSecUID: "sidecar_sec_uid"
        case .sidecarNickname: "sidecar_nickname"
        case .dirSecUID: "dir_sec_uid"
        case .dirName: "dir_name"
        case .unassigned: "unassigned"
        case .unknown(let value): value
        }
    }
}

public struct ImportCommittedCreatorView: Codable, Equatable, Sendable, Identifiable {
    public let id: RecordID
    public let nickname: String
    public let isLocal: Bool
    public let kind: CreatorKind
    public let state: CreatorState
    public let worksAttached: Int64

    private enum CodingKeys: String, CodingKey {
        case id
        case nickname
        case isLocal = "is_local"
        case kind
        case state
        case worksAttached = "works_attached"
    }
}

public struct ImportCreatorGroupView: Codable, Equatable, Sendable, Identifiable {
    public let creatorGroupKey: String
    public let creatorAction: ImportCreatorAction
    public let targetCreatorID: RecordID?
    public let targetCreatorName: String?
    public let targetCreatorNickname: String?
    public let targetCreatorState: CreatorState?
    public let targetCreatorIsLocal: Bool?
    public let itemsTotal: Int64
    public let itemsNew: Int64
    public let itemsMerge: Int64
    public let itemsDuplicate: Int64
    public let itemsConflict: Int64
    public let itemsError: Int64
    public let itemsSelected: Int64
    public let itemsSelectedImportable: Int64
    public let itemsAttachableDuplicate: Int64
    public let detectedSecUIDs: [String]

    public var id: String { creatorGroupKey }

    private enum CodingKeys: String, CodingKey {
        case creatorGroupKey = "creator_group_key"
        case creatorAction = "creator_action"
        case targetCreatorID = "target_creator_id"
        case targetCreatorName = "target_creator_name"
        case targetCreatorNickname = "target_creator_nickname"
        case targetCreatorState = "target_creator_state"
        case targetCreatorIsLocal = "target_creator_is_local"
        case itemsTotal = "items_total"
        case itemsNew = "items_new"
        case itemsMerge = "items_merge"
        case itemsDuplicate = "items_duplicate"
        case itemsConflict = "items_conflict"
        case itemsError = "items_error"
        case itemsSelected = "items_selected"
        case itemsSelectedImportable = "items_selected_importable"
        case itemsAttachableDuplicate = "items_attachable_duplicate"
        case detectedSecUIDs = "detected_sec_uids"
    }
}

public struct ImportCreatorOptions: Encodable, Sendable {
    public var targetMode: ImportTargetMode?
    public var targetAccountID: RecordID?
    public var creatorStrategy: ImportCreatorStrategy?
    public var defaultCreatorID: RecordID?
    public var defaultCreatorName: String?
    public var stripUploadRoot: Bool?

    private enum CodingKeys: String, CodingKey {
        case targetMode = "target_mode"
        case targetAccountID = "target_account_id"
        case creatorStrategy = "creator_strategy"
        case defaultCreatorID = "default_creator_id"
        case defaultCreatorName = "default_creator_name"
        case stripUploadRoot = "strip_upload_root"
    }

    public init(targetMode: ImportTargetMode? = nil, targetAccountID: RecordID? = nil,
                creatorStrategy: ImportCreatorStrategy? = nil, defaultCreatorID: RecordID? = nil,
                defaultCreatorName: String? = nil, stripUploadRoot: Bool? = nil) {
        self.targetMode = targetMode
        self.targetAccountID = targetAccountID
        self.creatorStrategy = creatorStrategy
        self.defaultCreatorID = defaultCreatorID
        self.defaultCreatorName = defaultCreatorName
        self.stripUploadRoot = stripUploadRoot
    }

    public func encode(to encoder: Encoder) throws {
        try validate(targetAccountID.map { $0 > 0 } ?? true, "Invalid import account ID")
        try validateImportCreatorDefault(id: defaultCreatorID, name: defaultCreatorName)
        var fields = encoder.container(keyedBy: CodingKeys.self)
        try fields.encodeIfPresent(targetMode, forKey: .targetMode)
        try fields.encodeIfPresent(targetAccountID, forKey: .targetAccountID)
        try fields.encodeIfPresent(creatorStrategy, forKey: .creatorStrategy)
        try fields.encodeIfPresent(defaultCreatorID, forKey: .defaultCreatorID)
        try fields.encodeIfPresent(defaultCreatorName, forKey: .defaultCreatorName)
        try fields.encodeIfPresent(stripUploadRoot, forKey: .stripUploadRoot)
    }
}

private func validateImportCreatorDefault(id: RecordID?, name: String?) throws {
    try validate((id.map { $0 > 0 } ?? true) && (name.map { (1...256).contains($0.unicodeScalars.count) } ?? true)
        && (id == nil || name == nil), "Invalid default import creator")
}

public struct ImportCreatorConfigPatch: Encodable, Sendable {
    public var creatorStrategy: ImportCreatorStrategy?
    public var defaultCreatorID: PatchField<RecordID>
    public var defaultCreatorName: PatchField<String>
    public var stripUploadRoot: PatchField<Bool>
    public var clearItemOverrides: Bool

    private enum CodingKeys: String, CodingKey {
        case creatorStrategy = "creator_strategy"
        case defaultCreatorID = "default_creator_id"
        case defaultCreatorName = "default_creator_name"
        case stripUploadRoot = "strip_upload_root"
        case clearItemOverrides = "clear_item_overrides"
    }

    public init(creatorStrategy: ImportCreatorStrategy? = nil, defaultCreatorID: PatchField<RecordID> = .omitted,
                defaultCreatorName: PatchField<String> = .omitted, stripUploadRoot: PatchField<Bool> = .omitted,
                clearItemOverrides: Bool = false) {
        self.creatorStrategy = creatorStrategy
        self.defaultCreatorID = defaultCreatorID
        self.defaultCreatorName = defaultCreatorName
        self.stripUploadRoot = stripUploadRoot
        self.clearItemOverrides = clearItemOverrides
    }

    public func encode(to encoder: Encoder) throws {
        let id: RecordID? = if case .value(let value) = defaultCreatorID { value } else { nil }
        let name: String? = if case .value(let value) = defaultCreatorName { value } else { nil }
        try validateImportCreatorDefault(id: id, name: name)
        var fields = encoder.container(keyedBy: CodingKeys.self)
        try fields.encodeIfPresent(creatorStrategy, forKey: .creatorStrategy)
        try fields.encodePatch(defaultCreatorID, forKey: .defaultCreatorID)
        try fields.encodePatch(defaultCreatorName, forKey: .defaultCreatorName)
        try fields.encodePatch(stripUploadRoot, forKey: .stripUploadRoot)
        if clearItemOverrides { try fields.encode(true, forKey: .clearItemOverrides) }
    }
}

public enum ImportCreatorOverride: Encodable, Equatable, Sendable {
    case creator(RecordID)
    case createName(String)
    case unassigned
    case reset

    fileprivate enum CodingKeys: String, CodingKey {
        case creatorID = "creator_id"
        case targetCreatorID = "target_creator_id"
        case createName = "create_name"
        case unassigned, reset
    }

    public func encode(to encoder: Encoder) throws {
        try encode(to: encoder, creatorKey: .creatorID)
    }

    fileprivate func encode(to encoder: Encoder, creatorKey: CodingKeys) throws {
        var fields = encoder.container(keyedBy: CodingKeys.self)
        switch self {
        case .creator(let id):
            try validateImportCreatorDefault(id: id, name: nil)
            try fields.encode(id, forKey: creatorKey)
        case .createName(let name):
            try validateImportCreatorDefault(id: nil, name: name)
            try fields.encode(name, forKey: .createName)
        case .unassigned:
            try fields.encode(true, forKey: .unassigned)
        case .reset:
            try fields.encode(true, forKey: .reset)
        }
    }
}

public struct ImportCreatorRemap: Encodable, Sendable {
    public enum Selector: Equatable, Sendable {
        case group(String)
        case items([RecordID])
    }

    public var selector: Selector
    public var action: ImportCreatorOverride
    public var autoSelect: Bool

    private enum CodingKeys: String, CodingKey {
        case sourceGroupKey = "source_group_key"
        case itemIDs = "item_ids"
        case autoSelect = "auto_select"
    }

    public init(selector: Selector, action: ImportCreatorOverride, autoSelect: Bool = false) {
        self.selector = selector
        self.action = action
        self.autoSelect = autoSelect
    }

    public func encode(to encoder: Encoder) throws {
        var fields = encoder.container(keyedBy: CodingKeys.self)
        switch selector {
        case .group(let key):
            try validateImportCreatorGroupKey(key)
            try fields.encode(key, forKey: .sourceGroupKey)
        case .items(let ids):
            try validate((1...500).contains(ids.count) && ids.allSatisfy { $0 > 0 }, "Invalid import item IDs")
            try fields.encode(ids, forKey: .itemIDs)
        }
        try fields.encode(autoSelect, forKey: .autoSelect)
        try action.encode(to: encoder, creatorKey: .targetCreatorID)
    }
}

func validateImportCreatorGroupKey(_ key: String?) throws {
    try validate(key.map { (1...8192).contains($0.unicodeScalars.count) } ?? true, "Invalid creator group key")
}
