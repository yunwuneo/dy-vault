import Foundation
import Testing
@testable import DyVaultCore

@Test func creatorModelsPreserveFlatProfilesAndUnknownWireValues() throws {
    let creator: CreatorView = try fixture(creatorJSON(kind: "future_kind", state: "future_state", upstream: "future_health"))
    #expect(creator.id == 9_007_199_254_740_993)
    #expect(creator.kind == .unknown("future_kind"))
    #expect(creator.state == .unknown("future_state"))
    #expect(creator.upstreamStatus == .other("future_health"))
    #expect(creator.origin == .manualURL)
    #expect(try roundTrip(CreatorView.self, creator) == creator)
    #expect(try fixture(#""unknown""#, as: CreatorUpstreamStatus.self) == .unknown)
    #expect(try fixture(#""future""#, as: CreatorOrigin.self) == .unknown("future"))
    #expect(try fixture(#""future""#, as: CreatorBindAction.self) == .unknown("future"))
    #expect(try fixture(#""future""#, as: CreatorCreateStatus.self) == .unknown("future"))

    let following: FollowingView = try fixture("""
    {"account_id":2,"items":[{\(creatorProfileFields),"already_subscribed":true,"creator_id":\(creator.id),
      "creator_state":"active","local_match_creator_id":9}],"next_cursor":"a+b","has_more":true,"total":40}
    """)
    let followingItem = try #require(following.items.first)
    #expect(followingItem.creatorID == creator.id && followingItem.localMatchCreatorID == 9)
    #expect(followingItem.profile.avatarPreviewURL == "https://example.douyinpic.com/avatar")
    #expect(following.nextCursor == "a+b" && following.total == 40)

    let resolved: CreatorResolveView = try fixture("""
    {\(creatorProfileFields),"existing_creator":\(creatorJSON()),"source_works_count":4,"overlap_works_count":2}
    """)
    #expect(resolved.profile == followingItem.profile)
    #expect(resolved.existingCreator?.id == creator.id)
    #expect(resolved.sourceWorksCount == 4 && resolved.overlapWorksCount == 2)
    let profileFields = try encodedObject(resolved)
    #expect(profileFields["profile"] == nil && profileFields["sec_uid"] == .string("fixture_creator"))
}

@Test func creatorInputsValidateWireChoicesAndIdentifiers() throws {
    let id: RecordID = 9_007_199_254_740_993
    let local = try encodedObject(CreatorCreateInput.local(accountID: id, nickname: "Example"))
    #expect(local == ["account_id": .integer(id), "local_nickname": .string("Example")])
    let online = try encodedObject(CreatorCreateInput.online(accountID: id, inputText: "https://www.douyin.com/user/example",
                                                           syncEnabled: false, syncNow: true, note: "Example note"))
    #expect(online["input_text"] != nil && online["local_nickname"] == nil && online["sync_now"] == .bool(true))
    #expect(online["sync_enabled"] == .bool(false) && online["note"] == .string("Example note"))
    #expect(throws: DyVaultError.self) { try encodedObject(CreatorCreateInput.local(accountID: id, nickname: "")) }
    #expect(throws: DyVaultError.self) { try encodedObject(CreatorCreateInput.online(accountID: id, inputText: "")) }
    #expect(try encodedObject(CreatorResolveInput(accountID: id, inputText: "Example", bindCreatorID: 2)) ==
            ["account_id": .integer(id), "input_text": .string("Example"), "bind_creator_id": .integer(2)])
    #expect(try encodedObject(CreatorPatchInput(note: .null))["note"] == .null)
    #expect(try encodedObject(CreatorPatchInput())["note"] == nil)
    #expect(try encodedObject(CreatorPatchInput(note: .value("Example")))["note"] == .string("Example"))
    #expect(try encodedObject(CreatorBindInput(inputText: "Example", mergeIfExists: true))["merge_if_exists"] == .bool(true))
    #expect(try encodedObject(CreatorMergeInput(targetCreatorID: id)) == ["target_creator_id": .integer(id)])
    #expect(throws: DyVaultError.self) { try encodedObject(CreatorMergeInput(targetCreatorID: 0)) }

    for invalid in ["self", "Detail", "PROFILE", "with spaces", "x/y", "x\n", String(repeating: "x", count: 257)] {
        #expect(throws: DyVaultError.self) { try encodedObject(BatchCreatorInput(secUID: invalid, nickname: "Example")) }
    }
    for invalid in ["", "42\n", "４２", String(repeating: "9", count: 33)] {
        #expect(throws: DyVaultError.self) {
            try encodedObject(BatchCreatorInput(secUID: "sample_-42", nickname: "Example", uid: invalid))
        }
    }

    let item = BatchCreatorInput(secUID: "sample_-42", nickname: "Example", uid: "42", reportedAwemeCount: 2)
    #expect(try encodedObject(item)["reported_aweme_count"] == .integer(2))
    #expect(try encodedObject(CreatorBatchInput(accountID: id, items: [item]))["origin"] == .string("following"))
    for items in [[], [item, item], (1...101).map { BatchCreatorInput(secUID: "c_\($0)", nickname: "Example") }] {
        #expect(throws: DyVaultError.self) { try encodedObject(CreatorBatchInput(accountID: id, items: items)) }
    }
    #expect(throws: DyVaultError.self) { try FollowingQuery(count: 51).queryItems() }
    #expect(throws: DyVaultError.self) { try CreatorQuery(q: String(repeating: "文", count: 257)).queryItems() }
}

@Test func creatorScopesAndWorkMembershipsPreserveLegacyDefaults() throws {
    #expect(SyncScope.defaultScopes == [.like, .bookmark, .collections])
    #expect(SyncScope.allCases.contains(.creators))
    var account = AccountCreate()
    account.syncScopes = SyncScope.allCases
    account.syncCreatorsEnabled = true
    #expect(try encodedObject(account)["sync_creators_enabled"] == .bool(true))
    account.syncCreatorsEnabled = false
    #expect(throws: DyVaultError.self) { try encodedObject(account) }
    var patch = AccountPatch()
    patch.syncCreatorsEnabled = true
    #expect(try encodedObject(patch) == ["sync_creators_enabled": .bool(true)])
    patch.syncScopes = []
    #expect(throws: DyVaultError.self) { try encodedObject(patch) }

    let id: RecordID = 9_007_199_254_740_993
    #expect(try encodedObject(JobInput.singleCreator(accountID: 2, creatorID: id, mode: .incremental)) ==
            ["account_id": .integer(2), "creator_id": .integer(id), "scope": .string("single_creator"), "mode": .string("incremental")])
    #expect(try encodedObject(JobInput.creators(accountID: 2, mode: .deep))["scope"] == .string("creators"))
    #expect(throws: DyVaultError.self) { try encodedObject(JobInput.singleCreator(accountID: 1, creatorID: 0, mode: .deep)) }
    let job: JobView = try fixture(creatorJobJSON)
    let legacyJob: JobView = try fixture(creatorJobJSON.replacingOccurrences(of: #""target_creator_nickname":"Example","#, with: ""))
    #expect(job.scope == .singleCreator && job.targetCreatorNickname == "Example")
    #expect(legacyJob.targetCreatorNickname == nil)
    let dashboardJob: DashboardJobItem = try fixture(creatorJobJSON)
    #expect(dashboardJob.targetCreatorNickname == "Example")

    let oldDetail = try detailFixture(1)
    #expect(oldDetail.creators.isEmpty)
    var fields = try encodedObject(oldDetail)
    fields["creators"] = try fixture("""
    [{"id":1,"creator_id":\(id),"account_id":2,"nickname":"Example","creator_state":"active",
      "origin":"hybrid","state":"present","is_local":false,"has_remote_source":true,"has_local_source":true,
      "is_pinned":false,"first_seen_at":"\(testTime)","last_seen_at":"\(testTime)"}]
    """, as: JSONValue.self)
    let detail = try APICoding.decoder().decode(WorkDetail.self, from: APICoding.encoder().encode(fields))
    #expect(detail.creators.first?.creatorID == id && detail.creators.first?.origin == .hybrid)
    #expect(try roundTrip(WorkDetail.self, detail) == detail)
    #expect(try fixture(#""creator""#, as: WorkAccountSource.self) == .creator)
    #expect(try fixture(#""creator""#, as: SourceBucket.self) == .creator)
}

@Test(arguments: WorkSourceFilter.allCases, [0, 1, 2])
func sourceOrderRequiresExactlyOneBackendDimension(source: WorkSourceFilter, allAccountsCount: Int) throws {
    let dimensions: [(creator: RecordID?, collection: RecordID?)] = [
        (nil, nil), (.max, nil), (nil, 3), (.max, 3),
    ]
    let validDimensions: [Bool] = switch source {
    case .all: [false, true, true, false]
    case .creator: [false, true, false, false]
    case .like, .bookmark, .manualURL: [true, false, false, false]
    case .localImport: [false, false, false, false]
    }
    for ((creator, collection), validDimension) in zip(dimensions, validDimensions) {
        for accountID: RecordID? in [nil, 1] {
            var filter = WorksFilter()
            filter.sort = .sourceOrder
            filter.source = source
            filter.creatorID = creator
            filter.collectionID = collection
            filter.accountID = accountID
            let expectedIssue: SourceOrderValidationIssue? = if !validDimension {
                .requiresSingleRemoteDimension
            } else if creator == nil && collection == nil && accountID == nil && allAccountsCount > 1 {
                .accountRequired
            } else {
                nil
            }
            #expect(filter.sourceOrderIssue(allAccountsCount: allAccountsCount) == expectedIssue)
            if expectedIssue == nil {
                let query = try filter.validatedQuery(allAccountsCount: allAccountsCount).queryItems
                #expect(query.first { $0.name == "sort" }?.value == "source_order")
                #expect(query.first { $0.name == "source" }?.value == source.rawValue)
                #expect(query.first { $0.name == "creator_id" }?.value == creator.map(String.init))
                #expect(query.first { $0.name == "collection_id" }?.value == collection.map(String.init))
                #expect(query.first { $0.name == "account_id" }?.value == accountID.map(String.init))
            } else {
                #expect(throws: DyVaultError.self) { try filter.validatedQuery(allAccountsCount: allAccountsCount) }
            }
        }
    }
}

@Test func sourceOrderRejectsInvalidCreatorID() {
    var filter = WorksFilter()
    filter.sort = .sourceOrder
    filter.source = .creator
    filter.creatorID = 0
    #expect(throws: DyVaultError.self) { try filter.validatedQuery(allAccountsCount: 1) }
}

@Test func creatorImportsDecodeBothVersionsAndEncodeFlatOptions() throws {
    let legacyBatch: ImportBatchView = try fixture(importBatchJSON())
    #expect(legacyBatch.targetMode == .library && legacyBatch.itemsUnassignedCreator == 0
            && legacyBatch.creatorGroupsCount == 0 && legacyBatch.committedCreators.isEmpty)
    let batch: ImportBatchView = try fixture(importBatchJSON(extra: """
    ,"target_mode":"creator","target_account_id":2,"target_account_label":"Personal","creator_strategy":"auto_dir",
     "default_creator_id":3,"default_creator_name":"Example","strip_upload_root":true,
     "items_unassigned_creator":1,"creator_groups_count":2,"committed_creators":[
       {"id":3,"nickname":"Example","is_local":true,"kind":"local","state":"active","works_attached":4}]
    """))
    #expect(batch.targetMode == .creator && batch.targetAccountID == 2 && batch.creatorStrategy == .autoDir)
    #expect(batch.stripUploadRoot == true && batch.committedCreators.first?.worksAttached == 4)
    #expect(try roundTrip(ImportBatchView.self, batch) == batch)

    let legacyItem: ImportItemView = try fixture(importItemJSON())
    #expect(legacyItem.creatorAction == nil && !legacyItem.hasCreatorOverride && !legacyItem.diff.willAttachCreator)
    let item: ImportItemView = try fixture(importItemJSON(extra: """
    ,"detected_creator_source":"sidecar_sec_uid","detected_creator_sec_uid":"example","detected_creator_name":"Example",
    "creator_group_key":"group+1","creator_action":"future","target_creator_id":3,"target_creator_name":"Local",
    "target_creator_nickname":"Example","has_creator_override":true
    """, diffExtra: #", "will_attach_creator":true"#))
    #expect(item.creatorAction == .unknown("future") && item.detectedCreatorSource == .sidecarSecUID)
    #expect(item.targetCreatorNickname == "Example" && item.hasCreatorOverride && item.diff.willAttachCreator)
    #expect(try roundTrip(ImportItemView.self, item) == item)
    #expect(try fixture(#"{"subpath":"","entries":[]}"#, as: ImportDirectoriesView.self).directFileCount == 0)
    #expect(try fixture(#"{"subpath":"","entries":[],"direct_file_count":5}"#, as: ImportDirectoriesView.self).directFileCount == 5)

    let options = ImportCreatorOptions(targetMode: .creator, targetAccountID: 2, creatorStrategy: .singleCreator,
                                       defaultCreatorName: "Example")
    let upload = try encodedObject(ImportUploadInput(note: "Example note", options: options))
    let scan = try encodedObject(ImportScanInput(subpath: "Example", options: options))
    #expect(upload["target_mode"] == .string("creator") && upload["note"] == .string("Example note"))
    #expect(scan["creator_strategy"] == .string("single_creator") && scan["subpath"] == .string("Example"))
    #expect(scan["default_creator_name"] == .string("Example") && scan["options"] == nil)
    #expect(try encodedObject(ImportCreatorOptions()) == [:])
    #expect(try encodedObject(ImportCreatorOptions(targetMode: .library)) == ["target_mode": .string("library")])

    for (action, wire): (ImportCreatorOverride, [String: JSONValue]) in [
        (.creator(9), ["creator_id": .integer(9)]), (.createName("Example"), ["create_name": .string("Example")]),
        (.unassigned, ["unassigned": .bool(true)]), (.reset, ["reset": .bool(true)]),
    ] {
        #expect(try encodedObject(ImportItemPatch(creatorOverride: action))["creator_override"] == .object(wire))
    }
    #expect(try encodedObject(ImportCreatorRemap(selector: .group("g"), action: .creator(9), autoSelect: true)) ==
            ["source_group_key": .string("g"), "target_creator_id": .integer(9), "auto_select": .bool(true)])
    #expect(try encodedObject(ImportCreatorRemap(selector: .items([3, 4]), action: .reset))["item_ids"] ==
            .array([.integer(3), .integer(4)]))
    #expect(throws: DyVaultError.self) { try encodedObject(ImportCreatorRemap(selector: .items([]), action: .reset)) }
    var bulk = ImportBulkSelect(action: .selectAll)
    bulk.creatorGroupKey = "creator/g"
    #expect(try encodedObject(bulk)["creator_group_key"] == .string("creator/g"))
    #expect(try encodedObject(ImportCommitInput(attachCreatorOnDuplicate: true))["attach_creator_on_duplicate"] == .bool(true))
}

@Test func importCreatorConfigPatchDistinguishesOmittedNullAndValue() throws {
    #expect(try encodedObject(ImportCreatorConfigPatch()) == [:])
    let name = ImportCreatorConfigPatch(defaultCreatorID: .null, defaultCreatorName: .value("Example"),
                                        stripUploadRoot: .null)
    #expect(try encodedObject(name) ==
            ["default_creator_id": .null, "default_creator_name": .string("Example"), "strip_upload_root": .null])
    let id = ImportCreatorConfigPatch(defaultCreatorID: .value(9), defaultCreatorName: .null,
                                      stripUploadRoot: .value(false))
    #expect(try encodedObject(id) ==
            ["default_creator_id": .integer(9), "default_creator_name": .null, "strip_upload_root": .bool(false)])
    #expect(throws: DyVaultError.self) {
        try encodedObject(ImportCreatorConfigPatch(defaultCreatorID: .value(1), defaultCreatorName: .value("Example")))
    }
}
