import Foundation
import Testing
@testable import DyVaultCore

private actor MockFeed: FeedDataSource {
    var pages: [WorksPage]
    var asks: [RecordID] = []
    var canceled: Set<RecordID> = []
    var queries: [WorksQuery] = []
    let block: Set<RecordID>
    let details: [RecordID: WorkDetail]
    private(set) var pageWasCanceled = false
    let blocksPage: Bool

    init(page: WorksPage, block: Set<RecordID> = [], blocksPage: Bool = false) {
        pages = [page]
        self.block = block
        self.blocksPage = blocksPage
        details = [:]
    }

    init(pages: [WorksPage], details: [RecordID: WorkDetail]) {
        self.pages = pages
        self.details = details
        block = []
        blocksPage = false
    }

    func works(_ query: WorksQuery) async throws -> WorksPage {
        queries.append(query)
        if blocksPage {
            do { try await Task.sleep(for: .seconds(60)) }
            catch { pageWasCanceled = true; throw error }
        }
        guard !pages.isEmpty else { throw DyVaultError.clientValidation("Unexpected cursor request") }
        return pages.removeFirst()
    }

    func work(_ id: RecordID) async throws -> WorkDetail {
        asks.append(id)
        if block.contains(id) {
            do { try await Task.sleep(for: .seconds(60)) }
            catch { canceled.insert(id); throw error }
        }
        if id == 14 { return try detailFixture(id, assets: [assetFixture(id, codec: "vvc")]) }
        if id == 15 { return try detailFixture(id, status: .metadataOnly) }
        if let detail = details[id] { return detail }
        return try detailFixture(id)
    }
}

@Test @MainActor func releasingFeedCancelsInFlightPageAndDetails() async throws {
    let first: WorkSummary = try fixture(summaryFixture(1))
    let seed = FeedSeed(filter: .init(), initialItems: [first], anchorWorkID: 1,
                        nextCursor: "next", totalCount: 2, allAccountsCount: 1)
    let source = MockFeed(page: .init(items: [], total: 2, page: nil, pageSize: 24, nextCursor: nil),
                          block: [1], blocksPage: true)
    var engine: ImmersiveFeedEngine? = try ImmersiveFeedEngine(seed: seed, source: source, authEpoch: 0,
                                                             makeSlot: { FakePlayerSlot() }, makeBGM: { FakePlayerSlot() })
    engine?.start()
    try #require(await eventual { await source.asks == [1] })
    try #require(await eventual { await source.queries.map(\.pagination) == [.cursor("next")] })
    engine = nil
    try #require(await eventual { await source.pageWasCanceled })
    try #require(await eventual { await source.canceled == [1] })
}

@Test @MainActor func backgroundReleasesLiveAndBGMWhileCursorMergeKeepsPausedAnchor() async throws {
    let anchor: RecordID = 2
    let live = try detailFixture(anchor, type: .liveAlbum, assets: [
        assetFixture(21, role: .imageSlide), assetFixture(22, role: .livePhotoVideo), assetFixture(23, role: .audioBgm),
    ])
    let first: WorkSummary = try fixture(summaryFixture(1))
    let third: WorkSummary = try fixture(summaryFixture(3))
    let fourth: WorkSummary = try fixture(summaryFixture(4))
    let seed = FeedSeed(filter: .init(), initialItems: [first, live.summary, live.summary], anchorWorkID: anchor,
                        nextCursor: "page-2", totalCount: 4, allAccountsCount: 1)
    let source = MockFeed(pages: [
        .init(items: [live.summary, third, third], total: 4, page: nil, pageSize: 24, nextCursor: "page-3"),
        .init(items: [third, fourth], total: 4, page: nil, pageSize: 24, nextCursor: "page-2"),
    ], details: [anchor: live])
    let bgm = FakePlayerSlot()
    let engine = try ImmersiveFeedEngine(seed: seed, source: source, authEpoch: 0,
                                         makeSlot: { FakePlayerSlot() }, makeBGM: { bgm }, codecCanPlay: { _, _ in true })
    defer { engine.teardown() }
    engine.start()
    try #require(await eventual { engine.items.count == 3 && bgm.playing })
    engine.setLiveActive(true)
    let liveSlot = try #require(engine.playerSlot(for: anchor) as? FakePlayerSlot)
    #expect(liveSlot.playing && bgm.playing)
    engine.setUserPaused(true)
    engine.setBackgrounded(true)
    #expect(engine.bgmSlot == nil && engine.playerSlot(for: anchor) == nil)
    #expect(!liveSlot.playing && liveSlot.workID == nil && !bgm.playing && bgm.workID == nil)
    engine.loadNextPage()
    #expect(!engine.isLoadingMore)
    #expect(await source.queries.map(\.pagination) == [.cursor("page-2")])

    engine.setBackgrounded(false)
    try #require(await eventual { engine.items.count == 4 && !engine.isLoadingMore && engine.bgmSlot != nil })
    #expect(await source.queries.map(\.pagination) == [.cursor("page-2"), .cursor("page-3")])
    #expect(engine.items.map(\.id) == [1, 2, 3, 4])
    #expect(engine.nextCursor == nil)
    #expect(engine.rawIndex == 1 && engine.settledIndex == 1 && engine.currentWorkID == anchor)
    #expect(engine.isUserPaused && !bgm.playing && engine.playerSlot(for: anchor) == nil)
    engine.setUserPaused(false)
    #expect(bgm.playing)
}

@MainActor private final class FakePlayerSlot: PlayerSlotManaging {
    var workID: RecordID?
    var bindCount = 0
    var resetCount = 0
    var position: PlayerSlotPosition?
    var playing = false
    var muted = true

    func bind(workID: RecordID, asset: AssetView, authEpoch: UInt64) {
        bindCount += 1
        self.workID = workID
    }

    func configure(position: PlayerSlotPosition, muted: Bool, playing: Bool) {
        self.position = position
        self.muted = muted
        self.playing = playing
    }

    func reset() {
        resetCount += 1
        workID = nil
        playing = false
    }
}

@Test @MainActor func immersiveCursorAndStableSlotPromotion() async throws {
    let works: [WorkSummary] = try (1...23).map { try fixture(summaryFixture(Int64($0))) }
    let seed = FeedSeed(filter: .init(), initialItems: Array(works.prefix(7)), anchorWorkID: 2,
                        nextCursor: "tail", totalCount: 23, allAccountsCount: 2)
    let source = MockFeed(page: .init(items: Array(works.dropFirst(6)), total: 23, page: nil, pageSize: 24, nextCursor: nil))
    let slots = [FakePlayerSlot(), FakePlayerSlot(), FakePlayerSlot()]
    let bgm = FakePlayerSlot()
    var created = 0
    let engine = try ImmersiveFeedEngine(seed: seed, source: source, authEpoch: 0,
                                         clock: .init(sleep: { _ in try Task.checkCancellation() }),
                                         makeSlot: { defer { created += 1 }; return slots[created] },
                                         makeBGM: { bgm },
                                         codecCanPlay: { asset, _ in asset.videoCodec != "vvc" })
    engine.start()
    #expect(await eventual { engine.items.count == 23 && engine.playerSlot(for: 3) != nil })
    #expect(await source.queries.map(\.pagination) == [.cursor("tail")])
    #expect(Set(engine.items.map(\.id)).count == 23)
    let next = try #require(engine.playerSlot(for: 3) as? FakePlayerSlot)
    let bindCount = next.bindCount
    engine.select(index: 2)
    #expect(await eventual { engine.currentWorkID == 3 && next.position == .current })
    #expect(next.bindCount == bindCount)
    #expect(next.playing)
    for index in 3...21 {
        engine.select(index: index)
        #expect(await eventual { engine.settledIndex == index && engine.details[engine.currentWorkID] != nil })
        #expect(slots.filter { $0.workID != nil }.count <= 3)
        #expect(slots.filter(\.playing).count <= 1)
        if [14, 15].contains(engine.currentWorkID) { #expect(engine.playerSlot(for: engine.currentWorkID) == nil) }
    }
    #expect(created == 3)
    engine.setUserPaused(true)
    engine.setBackgrounded(true)
    #expect(slots.allSatisfy { $0.workID == nil && !$0.playing })
    #expect(bgm.workID == nil && !bgm.playing)
    engine.invalidate(workID: engine.currentWorkID)
    #expect(slots.allSatisfy { $0.workID == nil })
    engine.setBackgrounded(false)
    #expect(await eventual { engine.playerSlot(for: engine.currentWorkID) != nil })
    #expect(slots.allSatisfy { !$0.playing })
    engine.trimForMemoryPressure()
    #expect(slots.filter { $0.workID != nil }.count <= 1)
    engine.teardown()
    #expect(slots.allSatisfy { $0.workID == nil && !$0.playing } && bgm.resetCount > 0)
}

@Test @MainActor func detailWindowCancelsOutOfRangeLoads() async throws {
    let works: [WorkSummary] = try (1...19).map { try fixture(summaryFixture(Int64($0))) }
    let seed = FeedSeed(filter: .init(), initialItems: works, anchorWorkID: 5, nextCursor: nil, totalCount: 19, allAccountsCount: 1)
    let source = MockFeed(page: .init(items: [], total: 19, page: nil, pageSize: 24, nextCursor: nil), block: [5, 6])
    let engine = try ImmersiveFeedEngine(seed: seed, source: source, authEpoch: 0,
                                         clock: .init(sleep: { _ in try Task.checkCancellation() }),
                                         makeSlot: { FakePlayerSlot() }, makeBGM: { FakePlayerSlot() })
    engine.start()
    #expect(await eventual { await source.asks.count == 2 })
    #expect(await source.asks == [5, 6])
    engine.select(index: 12)
    #expect(await eventual { await source.canceled == [5, 6] })
    #expect(await eventual { engine.details[13] != nil && engine.details[16] != nil && engine.details[11] != nil })
    #expect(Set(await source.asks.dropFirst(2)) == Set([11, 12, 13, 14, 15, 16]))
    engine.teardown()
}

@Test func randomSortQuerySerializationAndValidation() throws {
    #expect(WorkSort.random.rawValue == "random")

    var filter = WorksFilter()
    filter.sort = .random
    filter.randomSeed = 42
    let query = try filter.validatedQuery(allAccountsCount: 1)
    #expect(query.queryItems.first { $0.name == "sort" }?.value == "random")
    #expect(query.queryItems.first { $0.name == "seed" }?.value == "42")

    // Switching sort away from .random clears randomSeed automatically.
    filter.sort = .firstSeenDesc
    #expect(filter.randomSeed == nil)

    // Explicit invalid seed / sort combinations throw validation error.
    var badSort = WorksFilter()
    badSort.sort = .firstSeenDesc
    badSort.randomSeed = 42
    #expect(throws: DyVaultError.self) {
        _ = try badSort.validatedQuery(allAccountsCount: 1)
    }

    for invalidSeed: Int64 in [0, -1, 9_007_199_254_740_992] {
        var badSeed = WorksFilter()
        badSeed.sort = .random
        badSeed.randomSeed = invalidSeed
        #expect(throws: DyVaultError.self) {
            _ = try badSeed.validatedQuery(allAccountsCount: 1)
        }
    }

    for _ in 0..<20 {
        let generated = WorksFilter.generateRandomSeed(excluding: 123)
        #expect((1...2_147_483_647).contains(generated))
        #expect(generated != 123)
    }
}
