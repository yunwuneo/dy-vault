import Foundation

public enum JobInput: Encodable, Sendable {
    case all(accountID: RecordID, mode: SyncJobMode)
    case like(accountID: RecordID, mode: SyncJobMode)
    case bookmark(accountID: RecordID, mode: SyncJobMode)
    case collections(accountID: RecordID, mode: SyncJobMode)
    case singleCollection(accountID: RecordID, collectionID: RecordID, mode: SyncJobMode)
    case retryDownloads(accountID: RecordID)

    private enum CodingKeys: String, CodingKey {
        case accountID = "account_id"
        case collectionID = "collection_id"
        case mode, scope
    }

    public func encode(to encoder: Encoder) throws {
        let fields: (RecordID, JobTriggerScope, String, RecordID?)
        switch self {
        case .all(let id, let mode): fields = (id, .all, mode.rawValue, nil)
        case .like(let id, let mode): fields = (id, .like, mode.rawValue, nil)
        case .bookmark(let id, let mode): fields = (id, .bookmark, mode.rawValue, nil)
        case .collections(let id, let mode): fields = (id, .collections, mode.rawValue, nil)
        case .singleCollection(let id, let collection, let mode): fields = (id, .singleCollection, mode.rawValue, collection)
        case .retryDownloads(let id): fields = (id, .retryDownloads, JobMode.single.rawValue, nil)
        }
        try validate(fields.0 > 0 && (fields.3.map { $0 > 0 } ?? true), "Invalid job record ID")
        var values = encoder.container(keyedBy: CodingKeys.self)
        try values.encode(fields.0, forKey: .accountID)
        try values.encode(fields.1, forKey: .scope)
        try values.encode(fields.2, forKey: .mode)
        try values.encodeIfPresent(fields.3, forKey: .collectionID)
    }
}
