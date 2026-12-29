import Foundation
import Observation

public struct FeedSeed: Sendable {
    public let filter: WorksFilter
    public let initialItems: [WorkSummary]
    public let anchorWorkID: RecordID
    public let nextCursor: String?
    public let totalCount: Int64
    public let allAccountsCount: Int

    public init(filter: WorksFilter, initialItems: [WorkSummary], anchorWorkID: RecordID,
                nextCursor: String?, totalCount: Int64, allAccountsCount: Int) {
        self.filter = filter
        self.initialItems = initialItems
        self.anchorWorkID = anchorWorkID
        self.nextCursor = nextCursor
        self.totalCount = totalCount
        self.allAccountsCount = allAccountsCount
    }
}

public protocol FeedDataSource: Sendable {
    func works(_ query: WorksQuery) async throws -> WorksPage
    func work(_ id: RecordID) async throws -> WorkDetail
}

extension APIClient: FeedDataSource {}

@MainActor @Observable
public final class ImmersiveFeedEngine {
    public private(set) var items: [WorkSummary]
    public private(set) var rawIndex: Int
    public private(set) var settledIndex: Int
    public private(set) var nextCursor: String?
    public private(set) var totalCount: Int64
    public private(set) var isLoadingMore = false
    public private(set) var loadError: DyVaultError?
    public private(set) var details: [RecordID: WorkDetail] = [:]
    public private(set) var authEpoch: UInt64
    public private(set) var isUserPaused = false
    public private(set) var slideIndex = 0
    public let audio = AlbumAudioCoordinator()

    private struct Binding: Equatable {
        let workID: RecordID
        let assetID: RecordID
        let path: String
        let epoch: UInt64
    }

    private struct Fetch {
        let id: UUID
        let task: Task<Void, Never>
    }

    private let source: any FeedDataSource
    private let filter: WorksFilter
    private let accountCount: Int
    private let clock: ClockProvider
    private let codecCanPlay: (AssetView, Bool) -> Bool
    private let players: [any PlayerSlotManaging]
    private let bgm: any PlayerSlotManaging
    private let images: AuthenticatedImageCache?
    private var bindings: [Binding?] = [nil, nil, nil]
    private var bgmBinding: Binding?
    private var wantsBGM = true
    private var accessOrder: [RecordID] = []
    private var seenIDs: Set<RecordID>
    private var fetchedCursors: Set<String> = []
    public private(set) var failedDetails: Set<RecordID> = []
    private var needsDetailRefresh: Set<RecordID> = []
    private var detailTasks: [RecordID: Fetch] = [:]
    private var activeDetailTasks = 0
    private var pageTask: Task<Void, Never>?
    private var settleTask: Task<Void, Never>?
    private var imageTasks: [String: Task<Void, Never>] = [:]
    private var overrides: Set<RecordID> = []
    private var liveSlideAsset: AssetView?
    private var backgrounded = false
    private var stopped = false
    private var constrained = false

    public init(seed: FeedSeed, source: any FeedDataSource, authEpoch: UInt64, clock: ClockProvider = .init(),
                images: AuthenticatedImageCache? = nil,
                makeSlot: () -> any PlayerSlotManaging, makeBGM: () -> any PlayerSlotManaging,
                codecCanPlay: @escaping (AssetView, Bool) -> Bool = { asset, override in
                    CodecCompatibility.check(codec: asset.videoCodec, isH265: asset.isH265, allowOverride: override).canPlay
                }) throws {
        var ids: Set<RecordID> = []
        let initial = seed.initialItems.filter { ids.insert($0.id).inserted }
        guard let anchor = initial.firstIndex(where: { $0.id == seed.anchorWorkID }) else {
            throw DyVaultError.clientValidation("Feed anchor is not in the supplied page")
        }
        items = initial
        seenIDs = ids
        rawIndex = anchor
        settledIndex = anchor
        nextCursor = seed.nextCursor
        totalCount = seed.totalCount
        self.authEpoch = authEpoch
        self.source = source
        self.clock = clock
        self.images = images
        self.codecCanPlay = codecCanPlay
        filter = seed.filter
        accountCount = seed.allAccountsCount
        players = [makeSlot(), makeSlot(), makeSlot()]
        bgm = makeBGM()
    }

    public var currentWorkID: RecordID { items[settledIndex].id }
    public var isStopped: Bool { stopped }

    public func start() { refreshWindow() }

    public func playerSlot(for workID: RecordID) -> (any PlayerSlotManaging)? {
        guard let slot = bindings.firstIndex(where: { $0?.workID == workID }) else { return nil }
        return players[slot]
    }

    public var bgmSlot: (any PlayerSlotManaging)? { bgmBinding == nil ? nil : bgm }

    public func setBGMPlaying(_ value: Bool) {
        wantsBGM = value
        audio.setBGMPlaying(value)
        syncPlayers()
    }

    public func select(index: Int) {
        guard !stopped, items.indices.contains(index), rawIndex != index else { return }
        rawIndex = index
        pauseSlots()
        settleTask?.cancel()
        let clock = clock
        settleTask = Task { [weak self] in
            do { try await clock.sleep(.milliseconds(100)) } catch { return }
            guard !Task.isCancelled else { return }
            self?.settle(index)
        }
    }

    public func setUserPaused(_ value: Bool) {
        isUserPaused = value
        syncPlayers()
    }

    public func setGlobalMuted(_ value: Bool) {
        audio.setGlobalMuted(value)
        syncPlayers()
    }

    public func selectSlide(_ index: Int) {
        guard index != slideIndex else { return }
        slideIndex = max(0, index)
        liveSlideAsset = nil
        audio.slideChanged()
        syncPlayers()
    }

    public func setLiveActive(_ active: Bool) {
        liveSlideAsset = nil
        audio.deactivateLive()
        if active, let detail = details[currentWorkID], detail.summary.workType == .liveAlbum,
           archiveCanPlay(detail.summary) {
            let slides = LiveAlbumMatcher.build(from: detail.mediaAssets).slides
            if slides.indices.contains(slideIndex), let video = slides[slideIndex].liveVideo, playable(video) {
                liveSlideAsset = video
                audio.activateLive()
            }
        }
        syncPlayers()
    }

    public func preferLiveAudio(_ preferred: Bool) {
        audio.preferLiveAudio(preferred)
        syncPlayers()
    }

    public func allowCodecOverride(_ assetID: RecordID) {
        overrides.insert(assetID)
        for index in bindings.indices where bindings[index]?.assetID == assetID
            && (players[index] as? AVPlayerSlot)?.failure != nil {
            reset(index)
        }
        syncPlayers()
    }

    public func invalidate(workID: RecordID? = nil) {
        if let workID {
            if workID == currentWorkID, details[workID] != nil {
                needsDetailRefresh.insert(workID)
            } else {
                details.removeValue(forKey: workID)
                accessOrder.removeAll { $0 == workID }
            }
            failedDetails.remove(workID)
            detailTasks.removeValue(forKey: workID)?.task.cancel()
        } else {
            details.removeAll()
            accessOrder.removeAll()
            failedDetails.removeAll()
            needsDetailRefresh.removeAll()
            cancelDetails()
        }
        refreshWindow()
    }

    public func updateAuthEpoch(_ epoch: UInt64) {
        guard authEpoch != epoch else { return }
        authEpoch = epoch
        resetPlayers()
        invalidate()
    }

    public func applyOptimisticInteraction(
        workID: RecordID,
        liked: Bool?,
        bookmarked: Bool?,
        accountID: RecordID?
    ) {
        if let index = items.firstIndex(where: { $0.id == workID }) {
            items[index] = items[index].applyingOptimistic(liked: liked, bookmarked: bookmarked, accountID: accountID)
        }
        if let detail = details[workID] {
            details[workID] = detail.applyingOptimistic(liked: liked, bookmarked: bookmarked, accountID: accountID)
        }
    }

    public func restoreWorkSnapshot(workID: RecordID, summary: WorkSummary, detail: WorkDetail?) {
        if let index = items.firstIndex(where: { $0.id == workID }) {
            items[index] = summary
        }
        if let detail {
            details[workID] = detail
        }
    }

    public func applyInteractionResult(_ result: WorkInteractionResult, accountID: RecordID?) {
        if let index = items.firstIndex(where: { $0.id == result.workID }) {
            items[index] = items[index].applying(result, accountID: accountID)
        }
        if let detail = details[result.workID] {
            details[result.workID] = detail.applying(result, accountID: accountID)
        }
    }

    public func setBackgrounded(_ value: Bool) {
        guard value != backgrounded else { return }
        backgrounded = value
        if value {
            resetPlayers()
            cancelDetails()
            imageTasks.values.forEach { $0.cancel() }
            imageTasks.removeAll()
        } else {
            refreshWindow()
        }
    }

    public func trimForMemoryPressure() {
        constrained = true
        let nearby = offsets([0, 1, -1]).map { items[$0].id }
        details = details.filter { nearby.contains($0.key) }
        accessOrder.removeAll { !nearby.contains($0) }
        for index in bindings.indices where bindings[index]?.workID != currentWorkID { reset(index) }
        for id in Array(detailTasks.keys) where id != currentWorkID { detailTasks.removeValue(forKey: id)?.task.cancel() }
        for task in imageTasks.values { task.cancel() }
        imageTasks.removeAll()
        if let images { Task { await images.clearMemory() } }
    }

    public func teardown() {
        stopped = true
        cancelLoading()
        resetPlayers()
        details.removeAll()
        accessOrder.removeAll()
    }

    isolated deinit {
        cancelLoading()
        resetPlayers()
    }

    private func cancelLoading() {
        settleTask?.cancel()
        pageTask?.cancel()
        settleTask = nil
        pageTask = nil
        isLoadingMore = false
        cancelDetails()
        for task in imageTasks.values { task.cancel() }
        imageTasks.removeAll()
    }

    public func loadNextPage() {
        guard !stopped, !backgrounded, !isLoadingMore,
              let cursor = nextCursor, !fetchedCursors.contains(cursor) else { return }
        isLoadingMore = true
        loadError = nil
        pageTask = Task { [weak self, source, filter, accountCount] in
            defer {
                self?.isLoadingMore = false
                self?.pageTask = nil
            }
            do {
                let query = try filter.validatedQuery(pagination: .cursor(cursor), allAccountsCount: accountCount)
                let page = try await source.works(query)
                guard let self, !stopped, !Task.isCancelled else { return }
                appendPage(page, cursor: cursor)
            } catch {
                guard !Task.isCancelled, (error as? DyVaultError) != .cancelled, let self, !stopped else { return }
                loadError = error as? DyVaultError ?? .decoding(redactedDescription: Redactor.redact(error.localizedDescription))
            }
        }
    }

    private func appendPage(_ page: WorksPage, cursor: String) {
        fetchedCursors.insert(cursor)
        items.append(contentsOf: page.items.filter { seenIDs.insert($0.id).inserted })
        totalCount = page.total
        nextCursor = page.nextCursor.flatMap { fetchedCursors.contains($0) ? nil : $0 }
        refreshWindow(loadMore: false)
    }

    private func settle(_ index: Int) {
        guard !stopped, index == rawIndex else { return }
        if abs(index - settledIndex) > 2 { resetPlayers() }
        if index != settledIndex {
            audio.reset()
            liveSlideAsset = nil
            slideIndex = 0
            isUserPaused = false
            bgmBinding = nil
            bgm.reset()
            wantsBGM = true
        }
        settledIndex = index
        constrained = false
        refreshWindow()
    }

    private func offsets(_ offsets: [Int]) -> [Int] {
        offsets.map { settledIndex + $0 }.filter(items.indices.contains)
    }

    private func refreshWindow(loadMore: Bool = true) {
        guard !stopped, !backgrounded else { return }
        let prioritized = offsets(constrained ? [0] : [0, 1, -1, 2, 3, -2]).map { items[$0].id }
        for id in Array(detailTasks.keys) where !prioritized.contains(id) {
            detailTasks.removeValue(forKey: id)?.task.cancel()
        }
        for id in prioritized where details[id] != nil { touch(id) }
        for id in prioritized where activeDetailTasks < 2 && detailTasks[id] == nil
            && (details[id] == nil || needsDetailRefresh.contains(id)) && !failedDetails.contains(id) { prefetch(id) }
        if loadMore && items.count - 1 - settledIndex <= 5 { loadNextPage() }
        syncPlayers()
        prefetchImages()
    }

    private func prefetch(_ id: RecordID) {
        let token = UUID()
        let source = self.source
        let task = Task { [weak self] in
            do {
                let detail = try await source.work(id)
                guard detail.id == id else { throw DyVaultError.decoding(redactedDescription: "Unexpected work ID") }
                self?.finishDetail(id, token: token, detail: detail)
            } catch {
                self?.finishDetail(id, token: token, detail: nil,
                                   cancelled: Task.isCancelled || (error as? DyVaultError) == .cancelled)
            }
        }
        detailTasks[id] = Fetch(id: token, task: task)
        activeDetailTasks += 1
    }

    private func finishDetail(_ id: RecordID, token: UUID, detail: WorkDetail?, cancelled: Bool = false) {
        activeDetailTasks -= 1
        guard !stopped else { return }
        guard detailTasks[id]?.id == token else {
            refreshWindow(loadMore: false)
            return
        }
        detailTasks.removeValue(forKey: id)
        guard !cancelled else { return }
        needsDetailRefresh.remove(id)
        if let detail {
            details[id] = detail
            if let idx = items.firstIndex(where: { $0.id == id }) {
                items[idx] = detail.summary
            }
            touch(id)
            if accessOrder.count > 24 {
                details.removeValue(forKey: accessOrder.removeFirst())
            }
        } else {
            failedDetails.insert(id)
        }
        refreshWindow(loadMore: false)
    }

    private func touch(_ id: RecordID) {
        accessOrder.removeAll { $0 == id }
        accessOrder.append(id)
    }

    private func cancelDetails() {
        for fetch in detailTasks.values { fetch.task.cancel() }
        detailTasks.removeAll()
    }

    private func playable(_ asset: AssetView) -> Bool {
        guard asset.status == .ready, let path = asset.streamURL, !path.hasSuffix("/download"),
              (try? MediaURLResolver.assetID(in: path)) == asset.id else { return false }
        return codecCanPlay(asset, overrides.contains(asset.id))
    }

    private func archiveCanPlay(_ work: WorkSummary) -> Bool {
        !work.isStub && (work.archiveStatus == .archived || work.archiveStatus == .partial)
    }

    private func slotAsset(_ index: Int) -> AssetView? {
        guard let detail = details[items[index].id], archiveCanPlay(detail.summary) else { return nil }
        if index == settledIndex, let liveSlideAsset,
           let live = detail.mediaAssets.first(where: { $0.id == liveSlideAsset.id }), playable(live) {
            return live
        }
        guard detail.summary.workType == .video else { return nil }
        return detail.mediaAssets.first { $0.role == .videoPrimary && playable($0) }
    }

    private func syncPlayers() {
        guard !stopped, !backgrounded, rawIndex == settledIndex else { return }
        let candidates = offsets(constrained ? [0] : [0, 1, -1]).compactMap { index -> (Int, AssetView, Binding)? in
            guard let asset = slotAsset(index), let path = asset.streamURL else { return nil }
            return (index, asset, Binding(workID: items[index].id, assetID: asset.id, path: path, epoch: authEpoch))
        }
        for slot in bindings.indices {
            if let binding = bindings[slot], !candidates.contains(where: { $0.2 == binding }) { reset(slot) }
        }
        for (index, asset, binding) in candidates {
            guard let slot = bindings.firstIndex(of: binding) ?? bindings.firstIndex(of: nil) else { continue }
            if bindings[slot] != binding {
                bindings[slot] = binding
                players[slot].bind(workID: binding.workID, asset: asset, authEpoch: authEpoch)
            }
            let position: PlayerSlotPosition = index == settledIndex ? .current : (index < settledIndex ? .previous : .next)
            let live = asset.role == .livePhotoVideo
            let muted = position != .current || audio.globalMuted || (live && !audio.liveAudible)
            // Mute BGM first whenever a live video is about to become audible.
            if live && !muted { bgm.configure(position: .current, muted: true, playing: wantsBGM && !isUserPaused) }
            players[slot].configure(position: position, muted: muted, playing: position == .current && !backgrounded && !isUserPaused)
        }
        syncBGM()
    }

    private func syncBGM() {
        let asset = details[currentWorkID].flatMap { detail -> AssetView? in
            guard archiveCanPlay(detail.summary),
                  detail.summary.workType == .imageAlbum || detail.summary.workType == .liveAlbum else { return nil }
            return LiveAlbumMatcher.build(from: detail.mediaAssets).bgm
        }
        guard let asset, let path = asset.streamURL else {
            if bgmBinding != nil { bgm.reset(); bgmBinding = nil }
            if audio.bgmIsPlaying { audio.setBGMPlaying(false) }
            return
        }
        let binding = Binding(workID: currentWorkID, assetID: asset.id, path: path, epoch: authEpoch)
        if bgmBinding != binding {
            bgmBinding = binding
            bgm.bind(workID: currentWorkID, asset: asset, authEpoch: authEpoch)
        }
        if audio.bgmIsPlaying != wantsBGM { audio.setBGMPlaying(wantsBGM) }
        if !audio.liveAudible, audio.liveIsPlaying, let slot = playerSlot(for: currentWorkID) {
            slot.configure(position: .current, muted: true, playing: !backgrounded && !isUserPaused)
        }
        bgm.configure(position: .current, muted: !audio.bgmAudible, playing: wantsBGM && !isUserPaused)
    }

    private func prefetchImages() {
        guard !backgrounded, !constrained, let images else { return }
        var wanted: [String: ImageSizeBucket] = [:]
        for index in offsets([0, 1, -1]) {
            let work = items[index]
            if let cover = work.coverOriginURL ?? work.coverThumbURL { wanted[cover] = .stage }
            if let detail = details[work.id], let slide = LiveAlbumMatcher.build(from: detail.mediaAssets).slides.first,
               let url = slide.image.streamURL { wanted[url] = .stage }
        }
        for path in Array(imageTasks.keys) where wanted[path] == nil {
            imageTasks.removeValue(forKey: path)?.cancel()
        }
        for (path, bucket) in wanted where imageTasks[path] == nil {
            imageTasks[path] = Task { _ = try? await images.image(path: path, bucket: bucket) }
        }
    }

    private func reset(_ slot: Int) {
        players[slot].reset()
        bindings[slot] = nil
    }

    private func pauseSlots() {
        for slot in players { slot.configure(position: .previous, muted: true, playing: false) }
        bgm.configure(position: .current, muted: true, playing: false)
    }

    private func resetPlayers() {
        for index in players.indices { reset(index) }
        bgm.reset()
        bgmBinding = nil
        liveSlideAsset = nil
        audio.reset()
    }
}
