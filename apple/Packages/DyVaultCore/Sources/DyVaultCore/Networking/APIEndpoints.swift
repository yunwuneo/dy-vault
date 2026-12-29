import Foundation

public extension APIClient {
    func health() async throws -> Health {
        try await json(.get, "/system/health", publicRequest: true)
    }

    func stats(accountID: RecordID? = nil) async throws -> Stats {
        try await json(.get, "/system/stats", query: query([("account_id", accountID)]))
    }

    func dashboard(accountID: RecordID? = nil, days: Int = 14,
                   timezoneOffsetMinutes: Int = TimeZone.current.secondsFromGMT() / 60,
                   includeCreatorScopes: Bool = false) async throws -> DashboardResponse {
        try validate((7...90).contains(days) && (-720...840).contains(timezoneOffsetMinutes), "Invalid dashboard period")
        return try await json(.get, "/system/dashboard", query: query([
            ("account_id", accountID), ("days", days), ("tz_offset_minutes", timezoneOffsetMinutes),
            ("include_creator_scopes", includeCreatorScopes ? true : nil),
        ]))
    }

    func authMe() async throws -> AuthView {
        let (view, epoch) = try await readAuthView()
        await auth.observe(view, requestEpoch: epoch)
        return view
    }

    internal func readAuthView() async throws -> (AuthView, UInt64) {
        let (data, epoch) = try await perform(.get, "/auth/me")
        return (try decode(AuthView.self, data), epoch)
    }

    func login(_ input: LoginInput) async throws -> AuthView {
        try await json(.post, "/auth/login", input: input, publicRequest: profile.authMethod != .sessionCookie)
    }

    func logout() async throws {
        let epoch = await auth.authEpoch
        let usesSession = profile.authMethod == .sessionCookie
        do {
            let prepared = try await prepare(.post, "/auth/logout", publicRequest: !usesSession)
            guard prepared.epoch == epoch else { throw DyVaultError.cancelled }
            let (data, header) = try await network { try await sessions.api.data(for: prepared.request) }
            _ = try await response(header, data: data, prepared: prepared, accepting: [204])
        } catch {
            if usesSession { try await auth.clearSession(requestEpoch: epoch) }
            throw error
        }
        if usesSession { try await auth.clearSession(requestEpoch: epoch) }
    }

    func apiKeys() async throws -> [ApiKeyView] {
        try await json(.get, "/auth/api-keys")
    }

    func issueAPIKey(_ input: ApiKeyInput) async throws -> IssuedKey {
        try await json(.post, "/auth/api-keys", input: input, accepting: [201])
    }

    func revokeAPIKey(_ id: RecordID) async throws {
        _ = try await perform(.delete, recordPath("/auth/api-keys", id), accepting: [204])
    }

    func accounts(includeArchived: Bool = true) async throws -> [AccountView] {
        try await json(.get, "/accounts", query: query([("include_archived", includeArchived)]))
    }

    func createAccount(_ input: AccountCreate) async throws -> AccountView {
        try await json(.post, "/accounts", input: input, accepting: [201])
    }

    func account(_ id: RecordID) async throws -> AccountView {
        try await json(.get, recordPath("/accounts", id))
    }

    func patchAccount(_ id: RecordID, _ input: AccountPatch) async throws -> AccountView {
        try await json(.patch, recordPath("/accounts", id), input: input)
    }

    func deleteAccount(_ id: RecordID) async throws {
        _ = try await perform(.delete, recordPath("/accounts", id), accepting: [204])
    }

    func archiveAccount(_ id: RecordID) async throws -> AccountView {
        try await json(.post, recordPath("/accounts", id, "/archive"))
    }

    func unarchiveAccount(_ id: RecordID) async throws -> AccountView {
        try await json(.post, recordPath("/accounts", id, "/unarchive"))
    }

    func importCredentials(_ id: RecordID, _ input: CredentialsInput) async throws -> AccountView {
        try await json(.put, recordPath("/accounts", id, "/credentials"), input: input, bodyLimit: 512 * 1024)
    }

    func checkAccountSession(_ id: RecordID) async throws -> AccountView {
        try await json(.post, recordPath("/accounts", id, "/check-session"))
    }

    func pauseAccount(_ id: RecordID) async throws -> AccountView {
        try await json(.post, recordPath("/accounts", id, "/pause"))
    }

    func resumeAccount(_ id: RecordID) async throws -> AccountView {
        try await json(.post, recordPath("/accounts", id, "/resume"))
    }

    func works(_ filter: WorksQuery) async throws -> WorksPage {
        try await json(.get, "/works", query: filter.queryItems)
    }

    func ingest(_ input: IngestInput) async throws -> IngestView {
        try await json(.post, "/works/ingest", input: input, accepting: [200, 202])
    }

    func work(_ id: RecordID) async throws -> WorkDetail {
        try await work(id, accountID: nil)
    }

    func work(_ id: RecordID, accountID: RecordID?) async throws -> WorkDetail {
        try await json(.get, recordPath("/works", id), query: query([("account_id", accountID)]))
    }

    func setWorkInteraction(_ id: RecordID, _ input: WorkInteractionInput) async throws -> WorkInteractionResult {
        try await json(.put, recordPath("/works", id, "/interaction"), input: input)
    }

    func syncWorkInteraction(_ id: RecordID, _ input: WorkInteractionSyncInput? = nil) async throws -> WorkInteractionResult {
        try await json(.post, recordPath("/works", id, "/interaction/sync"), input: input ?? .init())
    }

    func rawWork(_ id: RecordID, variant: RawVariant = .latest) async throws -> Data {
        try await perform(.get, recordPath("/works", id, "/raw"), query: query([("variant", variant.rawValue)])).0
    }

    func retryWork(_ id: RecordID, _ input: RetryInput? = nil) async throws -> JobView {
        try await json(.post, recordPath("/works", id, "/retry"), input: input, accepting: [202])
    }

    func authors(q: String? = nil, accountID: RecordID? = nil, includeRemovedRelations: Bool = true,
                 page: Int32 = 1, pageSize: Int = 24) async throws -> Page<AuthorAggregate> {
        try validate((q?.unicodeScalars.count ?? 0) <= 256, "Author search is too long")
        return try await json(.get, "/authors", query: query([
            ("q", q), ("account_id", accountID), ("include_removed_relations", includeRemovedRelations),
        ]) + pageQuery(page, pageSize))
    }

    func collections(accountID: RecordID? = nil) async throws -> [CollectionView] {
        try await json(.get, "/collections", query: query([("account_id", accountID)]))
    }

    func collection(_ id: RecordID) async throws -> CollectionView {
        try await json(.get, recordPath("/collections", id))
    }

    func jobs(status: JobStatus? = nil, scope: JobScope? = nil, accountID: RecordID? = nil,
              includeCreatorScopes: Bool = false, page: Int32 = 1, pageSize: Int = 20) async throws -> Page<JobView> {
        try await json(.get, "/jobs", query: query([
            ("status", status?.rawValue), ("scope", scope?.rawValue), ("account_id", accountID),
            ("include_creator_scopes", includeCreatorScopes ? true : nil),
        ]) + pageQuery(page, pageSize))
    }

    func triggerJob(_ input: JobInput) async throws -> JobView {
        try await json(.post, "/jobs/trigger", input: input, accepting: [202])
    }

    func job(_ id: RecordID) async throws -> JobView {
        try await json(.get, recordPath("/jobs", id))
    }

    func cancelJob(_ id: RecordID) async throws -> JobView {
        try await json(.post, recordPath("/jobs", id, "/cancel"))
    }

    func downloads(status: [DownloadStatus] = [], accountID: RecordID? = nil, jobID: RecordID? = nil,
                   retryPending: Bool? = nil, page: Int32 = 1, pageSize: Int = 20) async throws -> Page<DownloadView> {
        try await json(.get, "/downloads", query: status.map { .init(name: "status", value: $0.rawValue) } + query([
            ("account_id", accountID), ("job_id", jobID), ("retry_pending", retryPending),
        ]) + pageQuery(page, pageSize))
    }

    func retryFailedDownloads(_ input: RetryInput? = nil) async throws -> JobView {
        try await json(.post, "/downloads/retry-failed", input: input, accepting: [202])
    }

    func events(level: EventLevel? = nil, category: EventCategory? = nil, unacknowledgedOnly: Bool = false,
                accountID: RecordID? = nil, page: Int32 = 1, pageSize: Int = 50) async throws -> Page<EventView> {
        try await json(.get, "/events", query: query([
            ("level", level?.rawValue), ("category", category?.rawValue), ("unacknowledged_only", unacknowledgedOnly),
            ("account_id", accountID),
        ]) + pageQuery(page, pageSize))
    }

    func acknowledgeAll(_ input: AckAllInput? = nil) async throws -> Acknowledgment {
        try await json(.post, "/events/ack-all", input: input)
    }

    func acknowledgeEvent(_ id: RecordID) async throws -> EventView {
        try await json(.post, recordPath("/events", id, "/ack"))
    }

    func settings() async throws -> RuntimeSettings {
        try await json(.get, "/settings")
    }

    func patchSettings(_ input: RuntimeSettingsPatch) async throws -> RuntimeSettings {
        try await json(.patch, "/settings", input: input)
    }

    func importConfig() async throws -> ImportConfigView {
        try await json(.get, "/imports/config")
    }

    func importDirectories(subpath: String = "") async throws -> ImportDirectoriesView {
        try validate(subpath.unicodeScalars.count <= 1024, "Import subpath is too long")
        return try await json(.get, "/imports/directories", query: query([("subpath", subpath)]))
    }

    func createImportScan(_ input: ImportScanInput? = nil) async throws -> ImportBatchView {
        try await json(.post, "/imports/scans", input: input, accepting: [202])
    }

    func createImportUpload(_ input: ImportUploadInput? = nil) async throws -> ImportBatchView {
        try await json(.post, "/imports/uploads", input: input, accepting: [201])
    }

    func scanImportUpload(_ id: RecordID, options: ImportCreatorOptions? = nil) async throws -> ImportBatchView {
        try await json(.post, recordPath("/imports/uploads", id, "/scan"), input: options, accepting: [202])
    }

    func importBatches(status: ImportStatus? = nil, mode: ImportMode? = nil,
                       page: Int32 = 1, pageSize: Int = 20) async throws -> Page<ImportBatchView> {
        try await json(.get, "/imports/batches", query: query([
            ("status", status?.rawValue), ("mode", mode?.rawValue),
        ]) + pageQuery(page, pageSize))
    }

    func importBatch(_ id: RecordID) async throws -> ImportBatchView {
        try await json(.get, recordPath("/imports/batches", id))
    }

    func importCreatorGroups(_ id: RecordID, page: Int32 = 1, pageSize: Int = 25) async throws -> Page<ImportCreatorGroupView> {
        try await json(.get, recordPath("/imports/batches", id, "/creator-groups"), query: pageQuery(page, pageSize))
    }

    func patchImportCreatorConfig(_ id: RecordID, _ input: ImportCreatorConfigPatch) async throws -> ImportBatchView {
        try await json(.patch, recordPath("/imports/batches", id, "/creator-config"), input: input)
    }

    func remapImportCreatorGroup(_ id: RecordID, _ input: ImportCreatorRemap) async throws -> ImportBatchView {
        try await json(.post, recordPath("/imports/batches", id, "/creator-groups/remap"), input: input)
    }

    func importItems(
        _ batchID: RecordID, matchStatus: ImportMatchFilter? = nil, commitStatus: ImportCommitStatus? = nil,
        detectedFormat: ImportFormat? = nil, selected: Bool? = nil, editedOnly: Bool? = nil, q: String? = nil,
        creatorGroupKey: String? = nil, creatorAction: ImportCreatorAction? = nil, page: Int32 = 1, pageSize: Int = 25
    ) async throws -> Page<ImportItemView> {
        try validate((q?.unicodeScalars.count ?? 0) <= 256, "Import search is too long")
        try validateImportCreatorGroupKey(creatorGroupKey)
        return try await json(.get, recordPath("/imports/batches", batchID, "/items"), query: query([
            ("match_status", matchStatus?.rawValue), ("commit_status", commitStatus?.rawValue),
            ("detected_format", detectedFormat?.rawValue), ("selected", selected), ("edited_only", editedOnly), ("q", q),
            ("creator_group_key", creatorGroupKey), ("creator_action", creatorAction?.rawValue),
        ]) + pageQuery(page, pageSize))
    }

    func patchImportItem(_ batchID: RecordID, itemID: RecordID, _ input: ImportItemPatch) async throws -> ImportItemView {
        try await json(.patch, recordPath(recordPath("/imports/batches", batchID, "/items"), itemID), input: input)
    }

    func bulkSelectImportItems(_ id: RecordID, _ input: ImportBulkSelect) async throws -> ImportBulkSelectView {
        try await json(.post, recordPath("/imports/batches", id, "/items/bulk-select"), input: input)
    }

    func commitImportBatch(_ id: RecordID, _ input: ImportCommitInput? = nil) async throws -> ImportBatchView {
        try await json(.post, recordPath("/imports/batches", id, "/commit"), input: input, accepting: [202])
    }

    func cancelImportBatch(_ id: RecordID) async throws -> ImportBatchView {
        try await json(.post, recordPath("/imports/batches", id, "/cancel"))
    }

    func deleteImportBatch(_ id: RecordID) async throws {
        _ = try await perform(.delete, recordPath("/imports/batches", id), accepting: [204])
    }

    func notificationChannels() async throws -> [NotificationChannelView] {
        try await json(.get, "/notification-channels")
    }

    func createNotificationChannel(_ input: NotificationChannelCreate) async throws -> NotificationChannelView {
        try await json(.post, "/notification-channels", input: input, bodyLimit: 64 * 1024, accepting: [201])
    }

    func notificationChannel(_ id: RecordID) async throws -> NotificationChannelView {
        try await json(.get, recordPath("/notification-channels", id))
    }

    func patchNotificationChannel(_ id: RecordID, _ input: NotificationChannelPatch) async throws -> NotificationChannelView {
        try await json(.patch, recordPath("/notification-channels", id), input: input, bodyLimit: 64 * 1024)
    }

    func deleteNotificationChannel(_ id: RecordID) async throws {
        _ = try await perform(.delete, recordPath("/notification-channels", id), accepting: [204])
    }

    func testNotificationChannel(_ id: RecordID) async throws -> NotificationTestResult {
        try await json(.post, recordPath("/notification-channels", id, "/test"))
    }
}
