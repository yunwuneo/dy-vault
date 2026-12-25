import Foundation

public enum WorksPagination: Equatable, Sendable {
    case firstPage
    case page(RecordID)
    case cursor(String)
}

public enum SourceOrderValidationIssue: String, Error, Sendable {
    case requiresSingleRemoteDimension = "source_order requires exactly one remote source, collection, or creator"
    case accountRequired = "source_order requires an account ID for this source"
}

public struct WorksFilter: Equatable, Sendable {
    public var q: String?
    public var accountID: RecordID?
    public var source: WorkSourceFilter = .all
    public var collectionID: RecordID?
    public var creatorID: RecordID?
    public var includeRemovedRelations = true
    public var availability: AvailabilityFilter = .all
    public var archiveStatus: ArchiveStatus?
    public var workType: WorkType?
    public var codec: WorksCodecFilter = .all
    public var authorSecUID: String?
    public var publishedFrom: Date?
    public var publishedTo: Date?
    public var sort: WorkSort = .firstSeenDesc {
        didSet {
            if sort != .random { randomSeed = nil }
        }
    }
    public var randomSeed: Int64?
    public var pageSize = 24

    public init() {}

    public static func generateRandomSeed(excluding previous: Int64? = nil) -> Int64 {
        let maxSeed: Int64 = 2_147_483_647
        var candidate = Int64.random(in: 1...maxSeed)
        if let previous, candidate == previous {
            candidate = (candidate % maxSeed) + 1
        }
        return candidate
    }

    public func sourceOrderIssue(allAccountsCount: Int) -> SourceOrderValidationIssue? {
        guard sort == .sourceOrder else { return nil }
        let hasRemoteSource = source != .all && source != .creator
        let dimensions = [collectionID != nil, creatorID != nil, hasRemoteSource].filter { $0 }.count
        if source == .localImport || dimensions != 1 || (source == .creator && creatorID == nil) {
            return .requiresSingleRemoteDimension
        }
        if hasRemoteSource && accountID == nil && allAccountsCount > 1 { return .accountRequired }
        return nil
    }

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
        try validate(filter.creatorID.map { $0 > 0 } ?? true, "Invalid creator_id")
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
        if let seed = filter.randomSeed {
            try validate(filter.sort == .random, "seed is only valid with random sort")
            try validate((1...9_007_199_254_740_991).contains(seed), "Invalid random seed")
        }
        if let issue = filter.sourceOrderIssue(allAccountsCount: allAccountsCount) {
            throw DyVaultError.clientValidation(issue.rawValue)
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
            ("collection_id", filter.collectionID), ("creator_id", filter.creatorID), ("include_removed_relations", filter.includeRemovedRelations),
            ("availability", filter.availability.rawValue), ("archive_status", filter.archiveStatus?.rawValue),
            ("work_type", filter.workType?.rawValue), ("codec", filter.codec.rawValue),
            ("author_sec_uid", filter.authorSecUID), ("published_from", filter.publishedFrom.map(APICoding.formatDate)),
            ("published_to", filter.publishedTo.map(APICoding.formatDate)), ("sort", filter.sort.rawValue),
            ("seed", filter.sort == .random ? filter.randomSeed : nil),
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
