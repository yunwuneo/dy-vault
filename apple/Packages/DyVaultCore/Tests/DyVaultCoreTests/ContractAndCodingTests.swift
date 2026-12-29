import Foundation
import Testing
@testable import DyVaultCore

@Test func workAccountSourcesDecodeLocalImportsAndFutureValues() throws {
    let work = summaryFixture(2).replacingOccurrences(of: #""accounts":[]"#, with: """
    "accounts":[{"id":1,"label":"主账号","sources":["like","local_import","future_source"],"has_present_relation":true}]
    """)
    let page: WorksPage = try fixture("""
    {"items":[\(summaryFixture(1)),\(work)],"total":2,"page_size":20}
    """)
    #expect(page.items.count == 2)
    let sources = try #require(page.items.last?.accounts.first?.sources)
    #expect(sources == [.like, .localImport, .unknown("future_source")])
    #expect(sources.map(\.rawValue) == ["like", "local_import", "future_source"])
    let encoded = try APICoding.encoder().encode(page)
    #expect(try APICoding.decoder().decode(WorksPage.self, from: encoded) == page)
}

@Test func accountViewAndWriteBoundaries() throws {
    let account: AccountView = try fixture("""
    {"id":9007199254740993,"platform":"douyin","label":"归档账号","adapter_name":"f2",
     "is_archived":true,"archived_at":"\(testTime)","works_count":9007199254740993,
     "collections_count":2,"can_delete":false,"credentials_meta":{"present_keys":["sample"],"missing_recommended_keys":[]},
     "auth_status":"verification_required","sync_enabled":false,"sync_scopes":["like","collections"],
     "poll_interval_minutes":43200,"deep_sync_interval_days":365,"sync_cursors":[
       {"scope_key":"like","backfill_completed":false,"backfill_cursor":"42","last_deep_sync_at":"\(testTime)"}],
     "created_at":"\(testTime)","updated_at":"\(testTime)"}
    """)
    let encoder = APICoding.encoder()
    let decoder = APICoding.decoder()
    #expect(account.id == 9_007_199_254_740_993 && account.worksCount == account.id)
    #expect(account.isArchived && !account.canDelete && account.secUID == nil)
    #expect(account.creatorsCount == 0 && !account.syncCreatorsEnabled)
    #expect(account.syncCursors.first?.lastDeepSyncAt == account.archivedAt)
    #expect(try decoder.decode(AccountView.self, from: encoder.encode(account)) == account)

    var create = AccountCreate()
    create.label = String(repeating: "中", count: 128)
    create.secUID = .null
    create.adapterName = String(repeating: "a", count: 64)
    create.syncScopes = [.like, .bookmark, .collections]
    create.pollIntervalMinutes = 15
    create.deepSyncIntervalDays = 365
    let payload = try decoder.decode([String: JSONValue].self, from: encoder.encode(create))
    #expect(payload["sec_uid"] == .null && payload["poll_interval_minutes"] == .integer(15))
    #expect(payload["deep_sync_interval_days"] == .integer(365))
    create.adapterName = String(repeating: "a", count: 65)
    #expect(throws: DyVaultError.self) { try encoder.encode(create) }
    create.adapterName = nil
    create.label = String(repeating: "中", count: 129)
    #expect(throws: DyVaultError.self) { try encoder.encode(create) }

    var patch = AccountPatch()
    patch.pollIntervalMinutes = 43_200
    patch.deepSyncIntervalDays = 1
    patch.secUID = .value(String(repeating: "u", count: 2048))
    _ = try encoder.encode(patch)
    patch.secUID = .value(String(repeating: "u", count: 2049))
    #expect(throws: DyVaultError.self) { try encoder.encode(patch) }
    patch.secUID = .omitted
    for minutes in [14, 43_201] {
        patch.pollIntervalMinutes = minutes
        #expect(throws: DyVaultError.self) { try encoder.encode(patch) }
    }
    patch.pollIntervalMinutes = nil
    patch.deepSyncIntervalDays = 0
    #expect(throws: DyVaultError.self) { try encoder.encode(patch) }
    patch.deepSyncIntervalDays = nil
    patch.syncScopes = [.like, .like]
    #expect(throws: DyVaultError.self) { try encoder.encode(patch) }
}

@Test func telegramNotificationChannelPreservesThreadIDAndPatchIntent() throws {
    let threadID: Int64 = 9_007_199_254_740_993
    let encoder = APICoding.encoder()
    let decoder = APICoding.decoder()
    let view: NotificationChannelView = try fixture("""
    {"id":1,"name":"Fixture","channel_type":"telegram","enabled":true,
     "config_meta":{"message_thread_id":\(threadID),"has_bot_token":true},"levels":["warning"],"categories":["import"],
     "account_id":9223372036854775807,"cooldown_seconds":86400,"last_status":"failed","consecutive_failures":2,
     "created_at":"\(testTime)","updated_at":"\(testTime)"}
    """)
    #expect(view.configMeta["message_thread_id"] == .integer(threadID))
    #expect(view.accountID == .max && view.categories == [.import])
    #expect(try decoder.decode(NotificationChannelView.self, from: encoder.encode(view)) == view)

    var telegram = TelegramConfig(botToken: "12345:" + String(repeating: "a", count: 20), chatID: "-100", messageThreadID: .max)
    var create = NotificationChannelCreate(name: "Fixture", config: .telegram(telegram))
    create.cooldownSeconds = 86_400
    let payload = try decoder.decode([String: JSONValue].self, from: encoder.encode(create))
    #expect(payload["channel_type"] == .string("telegram"))
    guard case .object(let config) = payload["config"] else { Issue.record("Telegram config missing"); return }
    #expect(config["message_thread_id"] == .integer(.max))
    telegram.messageThreadID = 0
    create.config = .telegram(telegram)
    #expect(throws: DyVaultError.self) { try encoder.encode(create) }

    var patch = NotificationChannelPatch(channelType: .telegram)
    patch.accountID = .null
    patch.config = ["message_thread_id": .null]
    #expect(try decoder.decode(JSONValue.self, from: encoder.encode(patch)) == .object([
        "account_id": .null, "config": .object(["message_thread_id": .null]),
    ]))
    for invalid: JSONValue in [.integer(0), .integer(-1), .string(String(threadID)), .bool(true)] {
        patch.config = ["message_thread_id": invalid]
        #expect(throws: DyVaultError.self) { try encoder.encode(patch) }
    }
    patch.config = nil
    patch.cooldownSeconds = 86_401
    #expect(throws: DyVaultError.self) { try encoder.encode(patch) }
}

@Test func runtimeSettingsRoundTripAndRejectReversedRanges() throws {
    let encoder = APICoding.encoder()
    let decoder = APICoding.decoder()
    let settings: RuntimeSettings = try fixture("""
    {"request_delay_min_sec":1.5,"request_delay_max_sec":300,"download_concurrency":4,
     "incremental_stop_threshold":9007199254740993,"backfill_max_pages_per_run":500,"deep_max_pages_safety_limit":2000,
     "max_video_size_mb":2147483647,"max_other_asset_size_mb":1,"min_free_disk_mb":64,
     "download_video_audio_track":false,"download_author_avatar":true,"jitter_minutes":0,"max_concurrent_sync_accounts":1,
     "account_sync_stagger_sec":3600,"global_request_delay_min_sec":0,"global_request_delay_max_sec":300,
     "download_auto_retry_enabled":false,"download_max_attempts":10,"download_retry_base_delay_sec":10,
     "download_retry_max_delay_sec":604800}
    """)
    #expect(settings.incrementalStopThreshold == 9_007_199_254_740_993)
    #expect(settings.requestDelayMinSec == 1.5 && !settings.downloadAutoRetryEnabled)
    #expect(!settings.interactionUpstreamSyncEnabled)
    #expect(try decoder.decode(RuntimeSettings.self, from: encoder.encode(settings)) == settings)

    var patch = RuntimeSettingsPatch()
    patch.downloadConcurrency = 4
    patch.downloadAutoRetryEnabled = false
    patch.interactionUpstreamSyncEnabled = true
    patch.downloadRetryBaseDelaySec = 10
    patch.downloadRetryMaxDelaySec = 10
    #expect(try decoder.decode(JSONValue.self, from: encoder.encode(patch)) == .object([
        "download_concurrency": .integer(4), "download_auto_retry_enabled": .bool(false),
        "interaction_upstream_sync_enabled": .bool(true),
        "download_retry_base_delay_sec": .integer(10), "download_retry_max_delay_sec": .integer(10),
    ]))
    patch.downloadRetryBaseDelaySec = 11
    #expect(throws: DyVaultError.self) { try encoder.encode(patch) }
    patch.downloadRetryBaseDelaySec = nil
    patch.globalRequestDelayMinSec = 1
    patch.globalRequestDelayMaxSec = 0
    #expect(throws: DyVaultError.self) { try encoder.encode(patch) }
    patch.globalRequestDelayMinSec = nil
    patch.requestDelayMinSec = 2
    patch.requestDelayMaxSec = 1
    #expect(throws: DyVaultError.self) { try encoder.encode(patch) }
    patch.requestDelayMinSec = nil
    patch.downloadConcurrency = 5
    #expect(throws: DyVaultError.self) { try encoder.encode(patch) }
}

@Test func jobTriggersRoundTripAndCancellationUsesCurrentAccountScope() throws {
    let encoder = APICoding.encoder()
    let decoder = APICoding.decoder()
    for trigger in JobTrigger.allCases {
        #expect(try decoder.decode(JobTrigger.self, from: encoder.encode(trigger)) == trigger)
    }
    #expect(try decoder.decode(JSONValue.self, from: encoder.encode(JobTrigger.startupRecovery)) == .string("startup_recovery"))
    #expect(throws: DecodingError.self) { try fixture(#""unknown_trigger""#, as: JobTrigger.self) }
    for input: JobInput in [.all(accountID: 0, mode: .deep), .retryDownloads(accountID: -1),
                           .singleCollection(accountID: 1, collectionID: 0, mode: .incremental)] {
        #expect(throws: DyVaultError.self) { try encoder.encode(input) }
    }

    func job(status: JobStatus, extra: String = "") throws -> JobView {
        try fixture("""
        {"id":3,"account_id":1,"account_label":"Fixture","scope":"like","mode":"deep","trigger":"manual","status":"\(status.rawValue)",
         "pages_fetched":0,"works_seen":0,"works_created":0,"works_updated":0,"works_disappeared":0,
         "assets_downloaded":0,"assets_failed":0,"created_at":"\(testTime)"\(extra)}
        """)
    }
    let running = try job(status: .running)
    #expect(running.canCancel(authState: .authenticated, selectedAccountID: nil, accountIsArchived: false))
    #expect(running.canCancel(authState: .authenticated, selectedAccountID: 1, accountIsArchived: false))
    #expect(!running.canCancel(authState: .authenticated, selectedAccountID: 2, accountIsArchived: false))
    #expect(!running.canCancel(authState: .authenticated, selectedAccountID: 1, accountIsArchived: true))
    #expect(!running.canCancel(authState: .unauthenticated(.sessionExpired), selectedAccountID: 1, accountIsArchived: false))
    for blocked in [try job(status: .succeeded), try job(status: .running, extra: #", "current_stage":"canceling""#),
                    try job(status: .queued, extra: ", \"account_archived_at\":\"\(testTime)\"")] {
        #expect(!blocked.canCancel(authState: .authenticated, selectedAccountID: nil, accountIsArchived: false))
    }
}

@Test func integerAndDates() throws {
    let id: Int64 = 9_007_199_254_740_993
    let config = TelegramConfig(botToken: "fixture", chatID: "1", messageThreadID: id)
    let bytes = try APICoding.encoder().encode(config)
    #expect(try APICoding.decoder().decode(TelegramConfig.self, from: bytes).messageThreadID == id)
    #expect(try JSONDecoder().decode(JSONValue.self, from: Data("9223372036854775807".utf8)) == .integer(.max))
    let whole = try #require(APICoding.parseDate("2026-12-10T14:00:00Z"))
    let fraction = try #require(APICoding.parseDate("2026-12-10T14:00:00.123456Z"))
    #expect(abs(fraction.timeIntervalSince(whole) - 0.123456) < 0.000001)
    #expect(APICoding.formatDate(fraction) == "2026-12-10T14:00:00.123456Z")
}

@Test func preservePatchNullAndErrorLocation() throws {
    var patch = AccountPatch()
    let encoder = APICoding.encoder()
    #expect(String(decoding: try encoder.encode(patch), as: UTF8.self) == "{}")
    patch.secUID = .null
    #expect(try APICoding.decoder().decode(JSONValue.self, from: encoder.encode(patch)) == .object(["sec_uid": .null]))
    patch.secUID = .value("fixture")
    #expect(try APICoding.decoder().decode(JSONValue.self, from: encoder.encode(patch)) == .object(["sec_uid": .string("fixture")]))
    let envelope: APIErrorEnvelope = try fixture("""
    {"error":{"code":"VALIDATION_ERROR","message":"Invalid","details":{"issues":[{"type":"invalid","loc":["body","files",0]}]}}}
    """)
    #expect(envelope.error.validationIssues.first?.loc == [.key("body"), .key("files"), .index(0)])
}

@Test func runtimeAndNotificationPatches() throws {
    let encoder = APICoding.encoder()
    var settings = RuntimeSettingsPatch()
    settings.downloadConcurrency = 2
    #expect(try JSONDecoder().decode(JSONValue.self, from: encoder.encode(settings)) == .object(["download_concurrency": .integer(2)]))
    for invalid in [Double.nan, Double.infinity, -Double.infinity] {
        settings.requestDelayMinSec = invalid
        #expect(throws: (any Error).self) { try encoder.encode(settings) }
    }
    var channel = NotificationChannelPatch(channelType: .webhook)
    channel.accountID = .null
    channel.config = ["clear_signing_secret": .bool(true), "signing_secret": .string("new")]
    #expect(throws: DyVaultError.self) { try encoder.encode(channel) }
    channel.config = ["clear_signing_secret": .bool(true), "signing_secret": .null]
    _ = try encoder.encode(channel)
    let telegram = TelegramConfig(botToken: "fixture", chatID: "1", messageThreadID: .max)
    #expect(try JSONDecoder().decode(TelegramConfig.self, from: encoder.encode(telegram)).messageThreadID == .max)
}

@Test func worksAndJobsQueryValidation() throws {
    var filter = WorksFilter()
    filter.q = Array(repeating: "a", count: 13).joined(separator: " ")
    #expect(throws: DyVaultError.self) { try filter.validatedQuery(allAccountsCount: 1) }
    filter.q = nil
    filter.source = .localImport
    filter.accountID = 1
    #expect(throws: DyVaultError.self) { try filter.validatedQuery(allAccountsCount: 1) }
    filter.source = .bookmark
    filter.sort = .sourceOrder
    filter.accountID = nil
    #expect(throws: DyVaultError.self) { try filter.validatedQuery(allAccountsCount: 2) }
    filter.accountID = 3
    filter.collectionID = 2
    #expect(throws: DyVaultError.self) { try filter.validatedQuery(allAccountsCount: 2) }
    filter.collectionID = nil
    let query = try filter.validatedQuery(pagination: .cursor("a+b"), allAccountsCount: 2)
    #expect(query.queryItems.contains { $0.name == "cursor" && $0.value == "a+b" })
    #expect(!query.queryItems.contains { $0.name == "page" })
    #expect(throws: DyVaultError.self) { try filter.validatedQuery(pagination: .page(.max), allAccountsCount: 2) }
    let retry = try APICoding.encoder().encode(JobInput.retryDownloads(accountID: 8))
    #expect(try JSONDecoder().decode(JSONValue.self, from: retry) == .object([
        "account_id": .integer(8), "scope": .string("retry_downloads"), "mode": .string("single"),
    ]))
    let collection = try APICoding.encoder().encode(JobInput.singleCollection(accountID: 8, collectionID: .max, mode: .deep))
    #expect(try JSONDecoder().decode(JSONValue.self, from: collection) == .object([
        "account_id": .integer(8), "scope": .string("single_collection"), "mode": .string("deep"), "collection_id": .integer(.max),
    ]))
}

@Test func specialEndpointWireContracts() async throws {
    let profile = try testProfile()
    let raw = #" { "id": 9007199254740993, "first":true } "#
    let mock = MockHTTP(indexed: { request, index in
        let path = request.url?.path ?? ""
        if path.hasSuffix("/downloads") { return .json(#"{"items":[],"total":0,"page":1,"page_size":20}"#) }
        if path.hasSuffix("/raw") { return .json(raw) }
        if index == 4 { return .json(#"{"status":"queued","work_id":9007199254740993,"aweme_id":"9","job_id":3}"#, status: 202) }
        return .json(#"{"status":"already_archived","work_id":9007199254740993,"aweme_id":"9","job_id":null}"#)
    })
    MockURLProtocol.register(mock, for: profile.baseURL)
    defer { MockURLProtocol.unregister(profile.baseURL) }
    let api = try APIClient(profile: profile, secrets: InMemorySecretStore(), protocolClasses: [MockURLProtocol.self])
    _ = try await api.downloads(status: [.failed, .urlExpired])
    #expect(mock.requests.first?.url?.query()?.contains("status=failed&status=url_expired") == true)
    #expect(try await api.rawWork(1, variant: .importSource) == Data(raw.utf8))
    #expect(mock.requests.last?.url?.query() == "variant=import_source")
    #expect(try await api.ingest(.init(accountID: 1, inputText: "existing")).workID == 9_007_199_254_740_993)
    #expect(try await api.ingest(.init(accountID: 1, inputText: "queue")).status == .queued)
    let credentials = CredentialsInput(raw: String(repeating: "x", count: 512 * 1024))
    await #expect(throws: DyVaultError.self) { try await api.importCredentials(1, credentials) }
    #expect(mock.requests.count == 4)
}

@Test func redactorMatchesCredentialSurfaces() {
    let inputs = [
        "Bearer smallSecret", "dyv_smallSecret", "dy_vault_session=smallSecret", "sessionid=smallSecret",
        "Authorization: smallSecret", "Set-Cookie: smallSecret\n continuation",
        #"{"authorization":"smallSecret","user":"visible"}"#, #"("cookie", b"smallSecret")"#,
        "https://fixture.example?%61pi_key=smallSecret&ok=1", "https://api.telegram.org/bot12345%3AsmallSecret/send",
        "https://provider.example/open-apis/bot/v2/hook/smallSecret", "https://api.day.app/smallSecret/text",
    ]
    for input in inputs {
        let result = Redactor.redact(input)
        #expect(!result.contains("smallSecret"))
        #expect(result.contains("[REDACTED]"))
    }
    let object = "{\"authorization\": {\n \"nested\": \"smallSecret\"\n }, \"public\": true}"
    #expect(!Redactor.redact(object).contains("smallSecret"))
    #expect(Redactor.redact(["password": .object(["value": .string("private")]), "status": .integer(200)])
            == ["password": .string("[REDACTED]"), "status": .integer(200)])
}

@Test func eventFoldingFieldsAndErrorCatalogDecoding() throws {
    let decoder = APICoding.decoder()

    let foldedJSON = Data(#"""
    {
      "id": 42,
      "account_id": 1,
      "level": "warning",
      "category": "sync",
      "code": "UPSTREAM_ERROR",
      "message": "Douyin could not complete the request",
      "detail": {"occurrence_count": 7, "cooldown_minutes": 15, "upstream_code": "ARGUS_REJECTED"},
      "occurrence_count": 12,
      "first_seen_at": "2026-12-19T08:00:00Z",
      "last_seen_at": "2026-12-19T12:30:00Z",
      "created_at": "2026-12-19T12:30:00Z"
    }
    """#.utf8)
    let folded = try decoder.decode(EventView.self, from: foldedJSON)
    #expect(folded.occurrenceCount == 12)
    #expect(folded.firstSeenAt != nil)
    #expect(folded.lastSeenAt != nil)
    #expect(folded.detail?["cooldown_minutes"]?.intValue == 15)

    let detailFallbackJSON = Data(#"""
    {
      "id": 43,
      "level": "warning",
      "category": "sync",
      "code": "UPSTREAM_RATE_LIMITED",
      "message": "Rate limited",
      "detail": {
        "occurrence_count": 5,
        "first_seen_at": "2026-12-19T09:00:00Z",
        "last_seen_at": "2026-12-19T10:00:00Z"
      },
      "created_at": "2026-12-19T10:00:00Z"
    }
    """#.utf8)
    let fallback = try decoder.decode(EventView.self, from: detailFallbackJSON)
    #expect(fallback.occurrenceCount == 5)
    #expect(fallback.firstSeenAt != nil)
    #expect(fallback.lastSeenAt != nil)

    let legacyJSON = Data(#"""
    {
      "id": 44,
      "level": "error",
      "category": "sync",
      "code": "INTERNAL_ERROR",
      "message": "Sync failed",
      "created_at": "2026-12-19T10:00:00Z"
    }
    """#.utf8)
    let legacy = try decoder.decode(EventView.self, from: legacyJSON)
    #expect(legacy.occurrenceCount == 1)
    #expect(legacy.firstSeenAt == nil)
    #expect(legacy.lastSeenAt == nil)

    for code in ["UPSTREAM_ERROR", "INTERNAL_ERROR", "ARGUS_REJECTED", "UPSTREAM_RATE_LIMITED", "DOWNLOAD_REFRESH_FAILED"] {
        let localized = ErrorMessageCatalog.message(for: code, fallback: "RAW_FALLBACK")
        #expect(localized != "RAW_FALLBACK")
        #expect(!localized.isEmpty)
    }
    let unknown = ErrorMessageCatalog.message(for: "UNKNOWN_CODE_999", fallback: "Bearer secretTokenValue")
    #expect(!unknown.contains("secretTokenValue"))
    #expect(unknown.contains("[REDACTED]"))
}

@Test func workInteractionDecodingOptimisticAndWireContracts() async throws {
    let legacySummary: WorkSummary = try fixture(summaryFixture(1))
    #expect(!legacySummary.liked && !legacySummary.bookmarked && legacySummary.interactions.isEmpty)

    let optimistic = legacySummary.applyingOptimistic(liked: true, bookmarked: nil, accountID: 7)
    let resolvedScoped = optimistic.resolvedInteraction(accountID: 7)
    #expect(resolvedScoped.liked && !resolvedScoped.bookmarked)
    #expect(resolvedScoped.likedSyncStatus == .pendingSync)
    #expect(!optimistic.resolvedInteraction(accountID: 9).liked)

    let resultJSON = """
    {
      "work_id": 1,
      "aweme_id": "1",
      "availability": "active",
      "account_id": 7,
      "liked": true,
      "bookmarked": false,
      "liked_sync_status": "synced",
      "bookmarked_sync_status": "local_only",
      "digg_count": 120,
      "collect_count": 30,
      "sync_outcome": "synced",
      "video_available": true,
      "sync_error_code": null,
      "message": "ok",
      "interaction": {
        "account_id": 7,
        "account_label": "主号",
        "account_nickname": "测试",
        "account_archived_at": null,
        "liked": true,
        "bookmarked": false,
        "liked_updated_at": "\(testTime)",
        "bookmarked_updated_at": null,
        "liked_sync_status": "synced",
        "bookmarked_sync_status": "local_only",
        "liked_synced_at": "\(testTime)",
        "bookmarked_synced_at": null,
        "last_sync_error": null,
        "updated_at": "\(testTime)"
      },
      "interactions": [{
        "account_id": 7,
        "account_label": "主号",
        "account_nickname": "测试",
        "account_archived_at": null,
        "liked": true,
        "bookmarked": false,
        "liked_updated_at": "\(testTime)",
        "bookmarked_updated_at": null,
        "liked_sync_status": "synced",
        "bookmarked_sync_status": "local_only",
        "liked_synced_at": "\(testTime)",
        "bookmarked_synced_at": null,
        "last_sync_error": null,
        "updated_at": "\(testTime)"
      }]
    }
    """
    let interactionResult: WorkInteractionResult = try fixture(resultJSON)
    let applied = optimistic.applying(interactionResult, accountID: 7)
    #expect(applied.liked && !applied.bookmarked)
    #expect(applied.diggCount == 120 && applied.collectCount == 30)
    #expect(applied.likedSyncStatus == .synced)

    let profile = try testProfile()
    let detailPayload = """
    \(summaryFixture(1).dropLast()),
    "storage_rel_dir":"works/1","author":{"nickname":"Sample"},"music":{},"statistics":{},
    "relations":[],"collections":[],"media_assets":[],"snapshots":[]}
    """
    let mock = MockHTTP { request in
        let path = request.url?.path ?? ""
        if path.hasSuffix("/interaction") || path.hasSuffix("/interaction/sync") {
            return .json(resultJSON)
        }
        return .json(detailPayload)
    }
    MockURLProtocol.register(mock, for: profile.baseURL)
    defer { MockURLProtocol.unregister(profile.baseURL) }
    let api = try APIClient(profile: profile, secrets: InMemorySecretStore(), protocolClasses: [MockURLProtocol.self])

    _ = try await api.work(1, accountID: 7)
    let setRes = try await api.setWorkInteraction(1, .init(accountID: 7, liked: true))
    let syncRes = try await api.syncWorkInteraction(1, .init(accountID: 7, direction: .auto))
    #expect(setRes.syncOutcome == .synced && syncRes.syncOutcome == .synced)
    #expect(mock.requests.count == 3)
    #expect(mock.requests[0].httpMethod == "GET")
    #expect(mock.requests[0].url?.query() == "account_id=7")
    #expect(mock.requests[1].httpMethod == "PUT")
    #expect(mock.requests[1].url?.path.hasSuffix("/works/1/interaction") == true)
    #expect(mock.requests[2].httpMethod == "POST")
    #expect(mock.requests[2].url?.path.hasSuffix("/works/1/interaction/sync") == true)
}
