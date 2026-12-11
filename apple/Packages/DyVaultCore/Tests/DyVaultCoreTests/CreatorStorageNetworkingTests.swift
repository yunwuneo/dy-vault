import Foundation
import Testing
@testable import DyVaultCore

private func apiErrorJSON(_ code: String, _ message: String, details: String = "{}") -> String {
    #"{"error":{"code":"\#(code)","message":"\#(message)","details":\#(details)}}"#
}

@Test func capabilityHeadersAreReservedAndStreamsOptOut() async throws {
    let profile = try testProfile()
    let mock = MockHTTP { request in
        switch request.url?.lastPathComponent {
        case "logout": .init(status: 204)
        case "stream": .init(headers: ["Content-Type": "text/event-stream"])
        case "raw": .json(#"{"raw":true}"#)
        case "download": .init(headers: ["Content-Type": "video/mp4"], body: Data([1, 2, 3]))
        default: .init(status: 200)
        }
    }
    MockURLProtocol.register(mock, for: profile.baseURL)
    defer { MockURLProtocol.unregister(profile.baseURL) }
    let api = try APIClient(profile: profile, secrets: InMemorySecretStore(), protocolClasses: [MockURLProtocol.self])
    let header = "X-DyVault-Capabilities"
    let defaultRequest = try await api.prepare(.get, "/works", headers: [header.lowercased(): "overridden"])
    let excludedRequest = try await api.prepare(.get, "/works", headers: [header: "overridden"], includeCapabilities: false)
    #expect(defaultRequest.request.value(forHTTPHeaderField: header) == "creators")
    #expect(excludedRequest.request.value(forHTTPHeaderField: header) == nil)
    await #expect(throws: DyVaultError.self) {
        try await api.prepare(.get, "/works", query: [.init(name: "creator_id", value: "0")])
    }
    _ = try await api.rawWork(3)
    try await api.logout()
    _ = try await api.headMedia(1)
    let (bytes, _) = try await api.media(1)
    bytes.task.cancel()
    let download = try await api.downloadMedia(1)
    defer { try? FileManager.default.removeItem(at: download.temporaryURL) }
    try await api.streamEvents(lastEventID: "boot:1", opened: {}, activity: {}, signal: { _ in })
    #expect(mock.requests.map { $0.value(forHTTPHeaderField: header) } == ["creators", "creators", nil, nil, nil, nil])
    #expect(mock.requests.last?.value(forHTTPHeaderField: "Last-Event-ID") == "boot:1")

    #expect(ServerCapabilities.resolve(authMode: .local, method: .local, authenticated: true).canManageStorage)
    #expect(ServerCapabilities.resolve(authMode: .password, method: .sessionCookie, authenticated: true).canManageStorage)
    #expect(!ServerCapabilities.resolve(authMode: .password, method: .apiKey, authenticated: true).canManageStorage)
    #expect(!ServerCapabilities.resolve(authMode: .local, method: .local, authenticated: false).canManageStorage)
}

@Test func creatorEndpointsMatchMethodsPathsQueriesAndSuccessStatuses() async throws {
    let profile = try testProfile()
    let mock = MockHTTP(indexed: { request, index in
        let view = creatorJSON()
        let path = request.url?.path() ?? ""
        let route = String(path.dropFirst("/vault/api/v1".count))
        switch (request.httpMethod, route) {
        case ("GET", "/accounts/2/following"):
            return .json("""
            {"account_id":2,"items":[{\(creatorProfileFields),"already_subscribed":false}],"has_more":false}
            """)
        case ("GET", "/creators"):
            return .json("""
            {"items":[\(view)],"total":1,"page":1,"page_size":20}
            """)
        case ("POST", "/creators"):
            let isNew = index == 4
            return .json("""
            {"status":"\(isNew ? "created" : "reactivated")","creator":\(view),"job_id":4}
            """, status: isNew ? 201 : 200)
        case ("POST", "/creators/resolve"):
            return .json("{\(creatorProfileFields)}")
        case ("POST", "/creators/batch"):
            return .json("""
            {"created_count":1,"reactivated_count":0,"already_exists_count":0,"items":[\(view)]}
            """)
        case ("GET", "/creators/3"), ("PATCH", "/creators/3"), ("DELETE", "/creators/3"):
            return .json(view)
        case ("POST", "/creators/3/sync"):
            return .json(creatorJobJSON, status: 202)
        case ("POST", "/creators/3/bind"):
            return .json("""
            {"action":"merged","creator":\(view),"merged_from_creator_id":3,"moved_works":3,"deduplicated_works":2}
            """)
        case ("POST", "/creators/3/merge"):
            return .json("""
            {"creator":\(view),"merged_from_creator_id":3,"moved_works":3,"deduplicated_works":2,"reactivated_target":true}
            """)
        case ("GET", "/jobs"):
            return .json("""
            {"items":[\(creatorJobJSON)],"page":1,"page_size":20,"total":1}
            """)
        default:
            return .init(status: 404)
        }
    })
    MockURLProtocol.register(mock, for: profile.baseURL)
    defer { MockURLProtocol.unregister(profile.baseURL) }
    let api = try APIClient(profile: profile, secrets: InMemorySecretStore(), protocolClasses: [MockURLProtocol.self])
    let following = try await api.following(2, .init(cursor: "v+1", count: 5, sourceType: .earliest))
    #expect(following.items.first?.secUID == "fixture_creator")
    let creators = try await api.creators(.init(accountID: 2, q: "A+B", kind: .remote, syncEnabled: true, sort: .worksDesc))
    #expect(creators.items.count == 1)
    #expect(try await api.createCreator(.local(accountID: 2, nickname: "Example")).status == .reactivated)
    #expect(try await api.createCreator(.local(accountID: 2, nickname: "Another")).status == .created)
    #expect(try await api.resolveCreator(.init(accountID: 2, inputText: "Example")).nickname == "Example")
    #expect(try await api.createCreatorBatch(.init(accountID: 2, items: [.init(secUID: "fixture_creator", nickname: "Example")])).createdCount == 1)
    #expect(try await api.creator(3).kind == .online)
    #expect(try await api.patchCreator(3, .init(syncEnabled: false)).kind == .online)
    #expect(try await api.unsubscribeCreator(3).kind == .online)
    #expect(try await api.syncCreator(3, mode: .deep).scope == .singleCreator)
    #expect(try await api.bindCreator(3, .init(inputText: "Example")).deduplicatedWorks == 2)
    #expect(try await api.mergeCreator(3, .init(targetCreatorID: 8)).reactivatedTarget)
    #expect(try await api.jobs(includeCreatorScopes: true).items.first?.targetCreatorNickname == "Example")
    #expect(mock.requests.first?.url?.absoluteString.contains("cursor=v%2B1") == true)
    #expect(mock.requests.first?.url?.query()?.contains("source_type=3") == true)
    #expect(mock.requests[1].url?.query()?.contains("kind=remote") == true)
    #expect(mock.requests[1].url?.query()?.contains("sort=works_desc") == true)
    #expect(mock.requests.last?.url?.query()?.contains("include_creator_scopes=true") == true)
    #expect(mock.requests.allSatisfy { $0.value(forHTTPHeaderField: "X-DyVault-Capabilities") == "creators" })
}

@Test func storageAndImportEndpointsMatchMethodsPathsPayloadsAndStatuses() async throws {
    let profile = try testProfile()
    let mock = MockHTTP { request in
        let migration = migrationJSON(details: true)
        let route = String((request.url?.path() ?? "").dropFirst("/vault/api/v1".count))
        switch (request.httpMethod, route) {
        case ("GET", "/storage"), ("POST", "/storage/reload"):
            return .json(storageStatusJSON())
        case ("GET", "/storage/mounts"):
            return .json("""
            {"mounts":[{"path":"/mnt/snapshot","fs_type":"ext4","is_network_fs":false,"read_only":false,"is_current":false,
              "has_existing_library":false,"writable_hint":true,"warnings":[]}],"allowed_roots":["/mnt"],"checked_at":"\(testTime)"}
            """)
        case ("POST", "/storage/probe"):
            return .json("""
            {"valid":true,"path":"/mnt/snapshot","exists":true,"writable":true,"checked_at":"\(testTime)","service_uid":1000,"service_gid":1000}
            """)
        case ("GET", "/storage/migrations"):
            return .json("""
            {"items":[\(migration)],"total":1,"page":1,"page_size":50}
            """)
        case ("GET", "/storage/migrations/3"), ("POST", "/storage/migrations/3/cancel"):
            return .json(migration)
        case ("POST", "/storage/migrations"), ("POST", "/storage/migrations/3/cleanup-source"):
            return .json(migration, status: 202)
        case ("POST", "/storage/switch"), ("POST", "/storage/reset-to-default"):
            return .json("""
            {"storage":\(storageStatusJSON()),"migration":\(migration)}
            """)
        case ("GET", "/imports/batches/5/creator-groups"):
            return .json("""
            {"items":[{"creator_group_key":"group+1","creator_action":"match_existing","target_creator_id":3,
              "items_total":1,"items_new":1,"items_merge":0,"items_duplicate":0,"items_conflict":0,"items_error":0,
              "items_selected":1,"items_selected_importable":1,"items_attachable_duplicate":0,"detected_sec_uids":["example"]}],
             "total":1,"page":1,"page_size":25}
            """)
        case ("PATCH", "/imports/batches/5/creator-config"), ("POST", "/imports/batches/5/creator-groups/remap"):
            return .json(importBatchJSON(extra: #","target_mode":"creator""#))
        case ("POST", "/imports/uploads/5/scan"):
            return .json(importBatchJSON(), status: 202)
        case ("GET", "/imports/batches/5/items"):
            return .json("""
            {"items":[\(importItemJSON())],"total":1,"page":1,"page_size":25}
            """)
        default:
            return .init(status: 404)
        }
    }
    MockURLProtocol.register(mock, for: profile.baseURL)
    defer { MockURLProtocol.unregister(profile.baseURL) }
    let api = try APIClient(profile: profile, secrets: InMemorySecretStore(), protocolClasses: [MockURLProtocol.self])
    #expect(try await api.storageStatus().configuredPath == "/mnt/snapshot")
    #expect(try await api.reloadStorage().health == .online)
    #expect(try await api.storageMounts().mounts.first?.fsType == "ext4")
    #expect(try await api.probeStorage(.init(path: "/mnt/snapshot")).writable)
    #expect(try await api.startStorageMigration(.init(targetPath: "/mnt/snapshot")).summary.status == .running)
    #expect(try await api.switchStorage(.init(targetPath: "/mnt/snapshot")).migration?.id == 3)
    #expect(try await api.resetStorageToDefault().migration?.id == 3)
    #expect(try await api.resetStorageToDefault(.init(confirmNonEmpty: true, confirmMismatch: false)).migration?.id == 3)
    #expect(try await api.storageMigrations().items.first?.id == 3)
    #expect(try await api.storageMigration(3).id == 3)
    #expect(try await api.cancelStorageMigration(3).id == 3)
    #expect(try await api.cleanupStorageSource(3, .init(confirmSourcePath: "/library")).id == 3)
    #expect(try await api.importCreatorGroups(5).items.first?.targetCreatorID == 3)
    #expect(try await api.patchImportCreatorConfig(5, .init(defaultCreatorID: .null)).targetMode == .creator)
    #expect(try await api.remapImportCreatorGroup(5, .init(selector: .group("group+1"), action: .creator(3))).targetMode == .creator)
    #expect(try await api.scanImportUpload(5, options: .init(targetMode: .creator, targetAccountID: 2)).id == 5)
    #expect(try await api.importItems(5, creatorGroupKey: "group+1", creatorAction: .matchExisting).items.count == 1)

    #expect(mock.requests.first?.url?.absoluteString.hasSuffix("/api/v1/storage") == true)
    let resets = mock.requests.filter { $0.url?.lastPathComponent == "reset-to-default" }
    try #require(resets.count == 2)
    #expect(resets.allSatisfy { $0.value(forHTTPHeaderField: "Content-Type") == "application/json" })
    let resetBodies = try resets.map { request in
        let body = try request.httpBody ?? readRequestBodyStream(try #require(request.httpBodyStream))
        return try APICoding.decoder().decode([String: Bool].self, from: body)
    }
    #expect(resetBodies == [[:], ["confirm_non_empty": true, "confirm_mismatch": false]])
    #expect(mock.requests.last?.url?.absoluteString.contains("creator_group_key=group%2B1") == true)
    #expect(mock.requests.last?.url?.query()?.contains("creator_action=match_existing") == true)
}

private func readRequestBodyStream(_ stream: InputStream) throws -> Data {
    stream.open()
    defer { stream.close() }
    var body = Data()
    var buffer = [UInt8](repeating: 0, count: 256)
    while true {
        let count = stream.read(&buffer, maxLength: buffer.count)
        try #require(count >= 0)
        if count == 0 { return body }
        body.append(contentsOf: buffer.prefix(count))
    }
}

@Test func storageForbiddenKeepsAnAuthenticatedAPIKeySession() async throws {
    let profile = try testProfile(.apiKey)
    let mock = MockHTTP { request in
        switch request.url?.lastPathComponent {
        case "me": .json(#"{"auth_mode":"password","authenticated":true}"#)
        case "storage": .json(apiErrorJSON("FORBIDDEN", "Managing storage requires a web session"), status: 403)
        default: .init(status: 401)
        }
    }
    MockURLProtocol.register(mock, for: profile.baseURL)
    defer { MockURLProtocol.unregister(profile.baseURL) }
    let api = try APIClient(profile: profile, secrets: InMemorySecretStore(), protocolClasses: [MockURLProtocol.self])
    try await api.auth.installAPIKey("dyv_fixture")
    _ = try await api.authMe()
    let authenticated = await api.auth.snapshot()
    #expect(authenticated.state == .authenticated)
    let forbidden = try await apiError { try await api.storageStatus() }
    #expect(forbidden.isStorageForbidden)
    #expect(await api.auth.snapshot() == authenticated)
    #expect(mock.requests.map(\.url?.lastPathComponent) == ["me", "storage"])
    #expect(mock.requests.last?.value(forHTTPHeaderField: "Authorization") == "Bearer dyv_fixture")

    _ = try await apiError { try await api.reloadStorage() }
    #expect(await api.auth.snapshot() == .init(epoch: authenticated.epoch + 1, state: .unauthenticated(.apiKeyRejected)))
}

@Test func typedServerErrorsDistinguishPermissionCSRFAndConflictDetails() async throws {
    let profile = try testProfile()
    let mock = MockHTTP { request in
        switch request.url?.lastPathComponent {
        case "storage":
            .json(apiErrorJSON("FORBIDDEN", "Managing storage requires a web session"), status: 403)
        case "reload":
            .json(apiErrorJSON("FORBIDDEN", "Request must come from the same origin"), status: 403)
        case "probe":
            .json(apiErrorJSON("STORAGE_CONFIRMATION_REQUIRED", "Confirmation", details:
                #"{"requires_non_empty_confirmation":true,"requires_mismatch_confirmation":false}"#), status: 409)
        case "switch":
            .json(apiErrorJSON("STORAGE_BUSY", "Busy", details:
                #"{"active_sync_jobs":2,"active_download_tasks":0,"active_import_batches":1,"staged_batch_ids":[7,9007199254740993]}"#), status: 409)
        case "reset-to-default":
            .json(apiErrorJSON("STORAGE_IMPORT_STAGING_ACTIVE", "Staging", details: #"{"staged_batch_ids":[7]}"#), status: 409)
        case "bind":
            .json(apiErrorJSON("CONFLICT_CREATOR_DUPLICATE", "Duplicate", details:
                #"{"existing_creator_id":9007199254740993,"existing_nickname":"Example","existing_state":"active","existing_sec_uid":"example","source_works_count":5,"overlap_works_count":2}"#), status: 409)
        default:
            .init(status: 404)
        }
    }
    MockURLProtocol.register(mock, for: profile.baseURL)
    defer { MockURLProtocol.unregister(profile.baseURL) }
    let api = try APIClient(profile: profile, secrets: InMemorySecretStore(), protocolClasses: [MockURLProtocol.self])
    let forbidden = try await apiError { try await api.storageStatus() }
    let csrf = try await apiError { try await api.reloadStorage() }
    let confirmation = try await apiError { try await api.probeStorage(.init(path: "/mnt/archive")) }
    let busy = try await apiError { try await api.switchStorage(.init(targetPath: "/mnt/archive")) }
    let staging = try await apiError { try await api.resetStorageToDefault() }
    let duplicate = try await apiError { try await api.bindCreator(3, .init(inputText: "Example")) }

    #expect(forbidden.isStorageForbidden && !csrf.isStorageForbidden)
    #expect(forbidden.errorDescription?.contains("网页登录会话") == true)
    #expect(csrf.errorDescription?.contains("同源校验") == true)
    #expect(confirmation.storageConfirmationRequirement?.requiresNonEmptyConfirmation == true)
    #expect(confirmation.storageConfirmationRequirement?.requiresMismatchConfirmation == false)
    #expect(busy.storageBusyDetails?.activeSyncJobs == 2 && busy.storageStagedBatchIDs == [7, 9_007_199_254_740_993])
    #expect(staging.storageStagedBatchIDs == [7] && staging.storageBusyDetails == nil)
    #expect(duplicate.creatorDuplicateDetails?.existingCreatorID == 9_007_199_254_740_993)
    #expect(duplicate.creatorDuplicateDetails?.overlapWorksCount == 2 && duplicate.creatorDuplicateDetails?.existingSecUID == "example")
    #expect(ErrorMessageCatalog.message(for: "UNEXPECTED_SEC_UID", fallback: "") != "")
    for code in ["USER_CANCELED", "STARTUP_RECOVERY"] {
        #expect(ErrorMessageCatalog.storageMessage(for: code, fallback: "") != ErrorMessageCatalog.message(for: code, fallback: ""))
    }
}

private func apiError<T: Sendable>(_ action: () async throws -> T) async throws -> DyVaultError {
    do {
        _ = try await action()
        Issue.record("Expected an API error")
        throw CancellationError()
    } catch let error as DyVaultError {
        return error
    }
}

@Test func emptyHeadJSONAndStream503UseContextWithEnvelopePrecedence() async throws {
    let profile = try testProfile()
    let mock = MockHTTP { request in
        switch request.url?.lastPathComponent {
        case "1":
            .init(status: 503, headers: ["Content-Type": "application/json"])
        case "2":
            .init(status: 503, headers: ["Content-Type": "text/html"], body: Data("Temporary proxy failure".utf8))
        case "3":
            .json(apiErrorJSON("STORAGE_READ_ONLY", "Storage read-only"), status: 503)
        case "4":
            .json(apiErrorJSON("OTHER_503", "Storage failure"), status: 503)
        case "5":
            .json(String(repeating: " ", count: 64 * 1024) + apiErrorJSON("STORAGE_OFFLINE", "Storage offline"), status: 503)
        case "6":
            .json(apiErrorJSON("STORAGE_OFFLINE", "Storage offline"), status: 503)
        case "7":
            .init(status: 503, headers: ["Content-Type": "application/problem+json; charset=utf-8"])
        case "stream":
            if request.value(forHTTPHeaderField: "Last-Event-ID") == "boot:2" {
                .json(apiErrorJSON("OTHER_503", "Server unavailable"), status: 503)
            } else {
                .init(status: 503)
            }
        default:
            .init(status: 503)
        }
    }
    MockURLProtocol.register(mock, for: profile.baseURL)
    defer { MockURLProtocol.unregister(profile.baseURL) }
    let api = try APIClient(profile: profile, secrets: InMemorySecretStore(), protocolClasses: [MockURLProtocol.self])
    let builder = try MediaStreamRequestBuilder(api: api)
    let epoch = await api.auth.authEpoch
    #expect(await builder.diagnoseFailure(assetID: 1, assetEpoch: epoch) == .storageOffline)
    #expect(await builder.diagnoseFailure(assetID: 2, assetEpoch: epoch) == .requestFailed)
    #expect(await builder.diagnoseFailure(assetID: 7, assetEpoch: epoch) == .storageOffline)
    let loaderError = try await apiError { try await api.media(3) }
    #expect(loaderError.isStorageReadOnly && !loaderError.isStorageOffline)
    let getOffline = try await apiError { try await api.media(6) }
    #expect(getOffline.isStorageOffline && !getOffline.isStorageReadOnly)
    let getHTML = try await apiError { try await api.media(2) }
    #expect(!getHTML.isStorageOffline && !getHTML.isStorageReadOnly)
    let count = mock.requests.count
    #expect(await builder.diagnoseFailure(assetID: 2, assetEpoch: epoch, loaderError: loaderError) == .storageOffline)
    #expect(mock.requests.count == count)
    let head = try await apiError { try await api.headMedia(4) }
    guard case .api(503, "OTHER_503", _, _, _) = head else { Issue.record("HEAD envelope lost"); return }
    let sse = try await apiError { try await api.streamEvents(lastEventID: nil, opened: {}, activity: {}, signal: { _ in }) }
    guard case .api(503, "SSE_UNAVAILABLE", _, _, _) = sse else { Issue.record("Empty SSE 503 lost"); return }
    let json = try await apiError { try await api.storageStatus() }
    guard case .api(503, "HTTP_503", _, _, _) = json else { Issue.record("JSON requests need generic 503"); return }
    let bounded = try await apiError { try await api.media(5) }
    guard case .api(503, "HTTP_503", _, _, _) = bounded else { Issue.record("Media error exceeded its read limit"); return }
    let sseWithEnvelope = try await apiError {
        try await api.streamEvents(lastEventID: "boot:2", opened: {}, activity: {}, signal: { _ in })
    }
    guard case .api(503, "OTHER_503", _, _, _) = sseWithEnvelope else { Issue.record("SSE envelope lost"); return }
}

@Test func multipartUploadAdvertisesCreatorCapability() async throws {
    let profile = try testProfile()
    let paths = try testPaths()
    defer { try? FileManager.default.removeItem(at: paths.temporary) }
    let file = paths.temporary.appending(path: "example.mp4")
    try Data([1, 2, 3]).write(to: file)
    let mock = MockHTTP { _ in
        .json(#"{"batch_id":5,"accepted_count":1,"uploaded_files":1,"uploaded_bytes":3}"#)
    }
    MockURLProtocol.register(mock, for: profile.baseURL)
    defer { MockURLProtocol.unregister(profile.baseURL) }
    let api = try APIClient(profile: profile, secrets: InMemorySecretStore(), protocolClasses: [MockURLProtocol.self])
    let builder = MultipartFileBuilder(temporaryDirectory: paths.temporary, serverID: profile.id)
    let results = try await api.uploadImportFiles(5, files: [.init(url: file, relativePath: "example.mp4")], builder: builder)
    #expect(results.first?.acceptedCount == 1)
    #expect(mock.requests.first?.url?.path() == "/vault/api/v1/imports/uploads/5/files")
    #expect(mock.requests.first?.value(forHTTPHeaderField: "X-DyVault-Capabilities") == "creators")
    #expect(mock.requests.first?.value(forHTTPHeaderField: "Content-Type")?.hasPrefix("multipart/form-data;") == true)
}

@Test func dashboardOnlySendsExplicitCreatorScopeOptIn() async throws {
    let profile = try testProfile()
    let mock = MockHTTP { _ in
        .json("""
        {"generated_at":"\(testTime)","summary":{"total_works":0,"archived_works":0,"pending_or_failed_works":0,
          "metadata_only_works":0,"unavailable_works":0,"unavailable_retained_works":0,"total_collections":0,
          "total_creators":1,"unacknowledged_events":0},"downloads":{"queued":0,"running":0,"pending_retry":0,
          "scheduled_retry":0,"paused_account_retry":0,"exhausted":0,"non_retryable":0,"manual_attention":0,
          "attention_total":0,"attention_items":[]},"storage":{"total_size_bytes":0,"by_work_type":{},"storage_status":"read_only"},
          "distributions":{"by_archive_status":{},"by_work_type":{},"by_source":{"creator":2},"by_availability":{},"by_codec":{}},
          "trend":{"days":14,"tz_offset_minutes":0,"points":[]},"recent_jobs":[\(creatorJobJSON)]}
        """)
    }
    MockURLProtocol.register(mock, for: profile.baseURL)
    defer { MockURLProtocol.unregister(profile.baseURL) }
    let api = try APIClient(profile: profile, secrets: InMemorySecretStore(), protocolClasses: [MockURLProtocol.self])
    let dashboard = try await api.dashboard(timezoneOffsetMinutes: 0)
    #expect(dashboard.summary.totalCreators == 1 && dashboard.storage.storageStatus == .readOnly)
    #expect(dashboard.recentJobs.first?.targetCreatorNickname == "Example")
    _ = try await api.dashboard(timezoneOffsetMinutes: 0, includeCreatorScopes: true)
    #expect(mock.requests.first?.url?.query()?.contains("include_creator_scopes") == false)
    #expect(mock.requests.last?.url?.query()?.contains("include_creator_scopes=true") == true)
}
