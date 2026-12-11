import Foundation

public enum WorksPagination: Equatable, Sendable {
    case firstPage
    case page(RecordID)
    case cursor(String)
}

public struct WorksFilter: Equatable, Sendable {
    public var q: String?
    public var accountID: RecordID?
    public var source: WorkSourceFilter = .all
    public var collectionID: RecordID?
    public var includeRemovedRelations = true
    public var availability: AvailabilityFilter = .all
    public var archiveStatus: ArchiveStatus?
    public var workType: WorkType?
    public var codec: WorksCodecFilter = .all
    public var authorSecUID: String?
    public var publishedFrom: Date?
    public var publishedTo: Date?
    public var sort: WorkSort = .firstSeenDesc
    public var pageSize = 24

    public init() {}

    public func validatedQuery(
        pagination: WorksPagination = .firstPage,
        allAccountsCount: Int
    ) throws -> WorksQuery {
        try WorksQuery(filter: self, pagination: pagination, allAccountsCount: allAccountsCount)
    }
}

public struct WorksQuery: Equatable, Sendable {
    public let filter: WorksFilter
    public let pagination: WorksPagination

    public init(filter: WorksFilter, pagination: WorksPagination = .firstPage, allAccountsCount: Int) throws {
        try validate((1...100).contains(filter.pageSize), "page_size must be 1...100")
        try validate(filter.accountID.map { $0 > 0 } ?? true, "Invalid account_id")
        try validate(filter.collectionID.map { $0 > 0 } ?? true, "Invalid collection_id")
        if let q = filter.q {
            try validate(q.unicodeScalars.count <= 256 && q.split(whereSeparator: \.isWhitespace).count <= 12,
                         "Search supports at most 256 characters and 12 terms")
        }
        try validate((filter.authorSecUID?.unicodeScalars.count ?? 0) <= 256, "author_sec_uid is too long")
        try validate([filter.publishedFrom, filter.publishedTo].compactMap { $0 }.allSatisfy(APICoding.validTimestamp),
                     "Invalid publication timestamp")
        if let from = filter.publishedFrom, let to = filter.publishedTo {
            try validate(from <= to, "published_from must precede published_to")
        }
        try validate(filter.source != .localImport || filter.accountID == nil, "Local imports have no source account")
        if filter.sort == .sourceOrder {
            try validate(filter.source != .localImport && ((filter.collectionID != nil) != (filter.source != .all)),
                         "source_order requires exactly one remote source or collection_id")
            try validate(filter.collectionID != nil || filter.accountID != nil || allAccountsCount <= 1,
                         "source_order requires account_id when multiple accounts exist")
        }
        switch pagination {
        case .firstPage: break
        case .page(let page):
            try validate(page > 0 && page - 1 <= (Int64.max - 1) / Int64(filter.pageSize), "Invalid page")
        case .cursor(let cursor):
            try validate(!cursor.isEmpty && cursor.unicodeScalars.count <= 512, "Invalid cursor")
        }
        self.filter = filter
        self.pagination = pagination
    }

    public var queryItems: [URLQueryItem] {
        var items = query([
            ("q", filter.q), ("account_id", filter.accountID), ("source", filter.source.rawValue),
            ("collection_id", filter.collectionID), ("include_removed_relations", filter.includeRemovedRelations),
            ("availability", filter.availability.rawValue), ("archive_status", filter.archiveStatus?.rawValue),
            ("work_type", filter.workType?.rawValue), ("codec", filter.codec.rawValue),
            ("author_sec_uid", filter.authorSecUID), ("published_from", filter.publishedFrom.map(APICoding.formatDate)),
            ("published_to", filter.publishedTo.map(APICoding.formatDate)), ("sort", filter.sort.rawValue),
            ("page_size", filter.pageSize),
        ])
        switch pagination {
        case .firstPage: break
        case .page(let page): items.append(.init(name: "page", value: String(page)))
        case .cursor(let cursor): items.append(.init(name: "cursor", value: cursor))
        }
        return items
    }
}

func query(_ pairs: [(String, (any CustomStringConvertible)?)]) -> [URLQueryItem] {
    pairs.compactMap { name, value in value.map { URLQueryItem(name: name, value: $0.description) } }
}

func validate(_ condition: Bool, _ message: String) throws {
    guard condition else { throw DyVaultError.clientValidation(message) }
}
