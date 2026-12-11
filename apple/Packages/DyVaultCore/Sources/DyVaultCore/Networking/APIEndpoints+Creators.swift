import Foundation

public extension APIClient {
    func following(_ accountID: RecordID, _ filter: FollowingQuery = .init()) async throws -> FollowingView {
        try await json(.get, recordPath("/accounts", accountID, "/following"), query: filter.queryItems())
    }

    func creators(_ filter: CreatorQuery = .init()) async throws -> Page<CreatorView> {
        try await json(.get, "/creators", query: filter.queryItems())
    }

    func createCreator(_ input: CreatorCreateInput) async throws -> CreatorCreateView {
        try await json(.post, "/creators", input: input, accepting: [200, 201])
    }

    func resolveCreator(_ input: CreatorResolveInput) async throws -> CreatorResolveView {
        try await json(.post, "/creators/resolve", input: input)
    }

    func createCreatorBatch(_ input: CreatorBatchInput) async throws -> CreatorBatchView {
        try await json(.post, "/creators/batch", input: input)
    }

    func creator(_ id: RecordID) async throws -> CreatorView {
        try await json(.get, recordPath("/creators", id))
    }

    func patchCreator(_ id: RecordID, _ input: CreatorPatchInput) async throws -> CreatorView {
        try await json(.patch, recordPath("/creators", id), input: input)
    }

    func unsubscribeCreator(_ id: RecordID) async throws -> CreatorView {
        try await json(.delete, recordPath("/creators", id), accepting: [200])
    }

    func syncCreator(_ id: RecordID, mode: SyncJobMode = .incremental) async throws -> JobView {
        try await json(.post, recordPath("/creators", id, "/sync"), input: CreatorSyncInput(mode: mode), accepting: [202])
    }

    func bindCreator(_ id: RecordID, _ input: CreatorBindInput) async throws -> CreatorBindView {
        try await json(.post, recordPath("/creators", id, "/bind"), input: input)
    }

    func mergeCreator(_ id: RecordID, _ input: CreatorMergeInput) async throws -> CreatorMergeView {
        try await json(.post, recordPath("/creators", id, "/merge"), input: input)
    }
}

private struct CreatorSyncInput: Encodable {
    let mode: SyncJobMode
    private enum CodingKeys: String, CodingKey { case mode }
}
