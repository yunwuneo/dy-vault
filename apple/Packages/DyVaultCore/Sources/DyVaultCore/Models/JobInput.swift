import Foundation

public enum JobInput: Encodable, Sendable {
    case all(accountID: RecordID, mode: SyncJobMode)
    case like(accountID: RecordID, mode: SyncJobMode)
    case bookmark(accountID: RecordID, mode: SyncJobMode)
    case collections(accountID: RecordID, mode: SyncJobMode)
    case singleCollection(accountID: RecordID, collectionID: RecordID, mode: SyncJobMode)
    case creators(accountID: RecordID, mode: SyncJobMode)
    case singleCreator(accountID: RecordID, creatorID: RecordID, mode: SyncJobMode)
    case retryDownloads(accountID: RecordID)

    private enum CodingKeys: String, CodingKey {
        case accountID = "account_id"
        case collectionID = "collection_id"
        case creatorID = "creator_id"
        case mode, scope
    }

    public func encode(to encoder: Encoder) throws {
        let fields: (account: RecordID, scope: JobTriggerScope, mode: String, target: RecordID?)
        switch self {
        case .all(let id, let mode): fields = (id, .all, mode.rawValue, nil)
        case .like(let id, let mode): fields = (id, .like, mode.rawValue, nil)
        case .bookmark(let id, let mode): fields = (id, .bookmark, mode.rawValue, nil)
        case .collections(let id, let mode): fields = (id, .collections, mode.rawValue, nil)
        case .singleCollection(let id, let collection, let mode): fields = (id, .singleCollection, mode.rawValue, collection)
        case .creators(let id, let mode): fields = (id, .creators, mode.rawValue, nil)
        case .singleCreator(let id, let creator, let mode): fields = (id, .singleCreator, mode.rawValue, creator)
        case .retryDownloads(let id): fields = (id, .retryDownloads, JobMode.single.rawValue, nil)
        }
        try validate(fields.account > 0 && (fields.target.map { $0 > 0 } ?? true), "Invalid job record ID")
        var values = encoder.container(keyedBy: CodingKeys.self)
        try values.encode(fields.account, forKey: .accountID)
        try values.encode(fields.scope, forKey: .scope)
        try values.encode(fields.mode, forKey: .mode)
        try values.encodeIfPresent(fields.target, forKey: fields.scope == .singleCreator ? .creatorID : .collectionID)
    }
}
