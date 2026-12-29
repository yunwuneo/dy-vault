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
    public private(set) var isSlideLocked = false
    public private(set) var slideDwellProgress: Double = 0
    public let audio = AlbumAudioCoordinator()
    @ObservationIgnored public var onAlbumCycleEnd: (@MainActor () -> Bool)?

    private static let staticSlideDwell: Duration = .seconds(3)
    private static let staticSlideTickCount = 30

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
    private var dwellTask: Task<Void, Never>?
    private var dwellKey: (workID: RecordID, slideIndex: Int)?
    private var imageTasks: [String: Task<Void, Never>] = [:]
    private var overrides: Set<RecordID> = []
    private var failedLiveAssetIDs: Set<RecordID> = []
    private var failedBGMAssetID: RecordID?
    private var liveSlideAsset: AssetView?
    private var autoInitializedWorkID: RecordID?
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

    public var isCurrentLiveAlbum: Bool {
        guard let detail = details[currentWorkID], archiveCanPlay(detail.summary) else { return false }
        return isLiveAlbumDetail(detail)
    }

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
        cancelDwell()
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
        if value {
            cancelDwell()
        } else if isCurrentLiveAlbum {
            isSlideLocked = false
            if liveSlideAsset == nil {
                activateCurrentSlide(resetProgress: true)
            }
        }
        syncPlayers()
    }

    public func setGlobalMuted(_ value: Bool) {
        audio.setGlobalMuted(value)
        syncPlayers()
    }

    public func selectSlide(_ index: Int) {
        let clamped: Int
        if let detail = details[currentWorkID] {
            let count = LiveAlbumMatcher.build(from: detail.mediaAssets).slides.count
            clamped = count > 0 ? min(max(0, index), count - 1) : max(0, index)
        } else {
            clamped = max(0, index)
        }
        isSlideLocked = true
        cancelDwell()
        if clamped != slideIndex {
            slideIndex = clamped
            slideDwellProgress = 0
            liveSlideAsset = nil
            audio.slideChanged()
            if !isUserPaused, isCurrentLiveAlbum {
                activateCurrentSlide(resetProgress: true)
            }
        } else if !isUserPaused, isCurrentLiveAlbum, liveSlideAsset == nil {
            activateCurrentSlide(resetProgress: true)
        }
        syncPlayers()
    }

    public func lockSlide() {
        isSlideLocked = true
        cancelDwell()
        liveSlideAsset = nil
        audio.deactivateLive()
        slideDwellProgress = 1
        syncPlayers()
    }

    public func resumeAutoSlide() {
        isSlideLocked = false
        isUserPaused = false
        if isCurrentLiveAlbum, liveSlideAsset == nil {
            activateCurrentSlide(resetProgress: true)
        }
        syncPlayers()
    }

    public func setLiveActive(_ active: Bool) {
        if !active {
            isSlideLocked = true
            cancelDwell()
            liveSlideAsset = nil
            audio.deactivateLive()
            slideDwellProgress = 1
            syncPlayers()
            return
        }
        isUserPaused = false
        cancelDwell()
        if let detail = details[currentWorkID], isLiveAlbumDetail(detail), archiveCanPlay(detail.summary),
           let video = playableLiveVideo(in: detail, at: slideIndex) {
            let alreadyBound = liveSlideAsset?.id == video.id
            liveSlideAsset = video
            audio.activateLive()
            slideDwellProgress = 0
            syncPlayers()
            if alreadyBound {
                playerSlot(for: currentWorkID)?.restartFromBeginning()
            }
            return
        }
        liveSlideAsset = nil
        audio.deactivateLive()
        syncPlayers()
    }

    public func preferLiveAudio(_ preferred: Bool) {
        audio.preferLiveAudio(preferred)
        syncPlayers()
    }

    public func allowCodecOverride(_ assetID: RecordID) {
        overrides.insert(assetID)
        failedLiveAssetIDs.remove(assetID)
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
        failedLiveAssetIDs.removeAll()
        failedBGMAssetID = nil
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
            cancelDwell()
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
        cancelDwell()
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
            cancelDwell()
            audio.reset()
            liveSlideAsset = nil
            slideIndex = 0
            isSlideLocked = false
            slideDwellProgress = 0
            isUserPaused = false
            bgmBinding = nil
            bgm.reset()
            wantsBGM = true
            failedLiveAssetIDs.removeAll()
            failedBGMAssetID = nil
            autoInitializedWorkID = nil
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

    private func isLiveAlbumDetail(_ detail: WorkDetail) -> Bool {
        detail.summary.workType == .liveAlbum
            || detail.mediaAssets.contains(where: { $0.role == .livePhotoVideo && $0.status == .ready })
    }

    private func playableLiveVideo(in detail: WorkDetail, at index: Int) -> AssetView? {
        let slides = LiveAlbumMatcher.build(from: detail.mediaAssets).slides
        guard slides.indices.contains(index), let video = slides[index].liveVideo,
              !failedLiveAssetIDs.contains(video.id), playable(video) else { return nil }
        return video
    }

    private func activateCurrentSlide(resetProgress: Bool) {
        if resetProgress { slideDwellProgress = 0 }
        guard let detail = details[currentWorkID], archiveCanPlay(detail.summary), isLiveAlbumDetail(detail) else {
            liveSlideAsset = nil
            audio.deactivateLive()
            return
        }
        if let video = playableLiveVideo(in: detail, at: slideIndex) {
            liveSlideAsset = video
            audio.activateLive()
        } else {
            liveSlideAsset = nil
            audio.deactivateLive()
        }
    }

    private func ensureLiveAutoInitialized() {
        guard rawIndex == settledIndex, !isUserPaused, !backgrounded, !stopped,
              autoInitializedWorkID != currentWorkID,
              let detail = details[currentWorkID], archiveCanPlay(detail.summary),
              isLiveAlbumDetail(detail) else { return }
        autoInitializedWorkID = currentWorkID
        if !isSlideLocked {
            activateCurrentSlide(resetProgress: true)
        }
    }

    private func advanceAutoSlide() {
        guard !stopped, !backgrounded, !isUserPaused, !isSlideLocked, rawIndex == settledIndex,
              let detail = details[currentWorkID], archiveCanPlay(detail.summary),
              isLiveAlbumDetail(detail) else { return }
        let slides = LiveAlbumMatcher.build(from: detail.mediaAssets).slides
        guard slides.count > 1 else { return }
        cancelDwell()
        if slideIndex + 1 < slides.count {
            slideIndex += 1
        } else if onAlbumCycleEnd?() == true {
            return
        } else {
            slideIndex = 0
        }
        audio.slideChanged()
        activateCurrentSlide(resetProgress: true)
        syncPlayers()
    }

    private func handleLiveItemEnded(workID: RecordID, assetID: RecordID) -> Bool {
        guard !stopped, !backgrounded, !isUserPaused, rawIndex == settledIndex,
              workID == currentWorkID, liveSlideAsset?.id == assetID else { return true }
        if isSlideLocked {
            // Manually stopped on this slide: finish once and stay cleanly on this slide.
            liveSlideAsset = nil
            audio.deactivateLive()
            slideDwellProgress = 1
            syncPlayers()
            return true
        }
        guard let detail = details[currentWorkID] else { return true }
        let slides = LiveAlbumMatcher.build(from: detail.mediaAssets).slides
        if slides.count <= 1 {
            if onAlbumCycleEnd?() == true { return true }
            return false // Loop single live photo seamlessly.
        }
        advanceAutoSlide()
        return true
    }

    private func handleLiveFailure(workID: RecordID, assetID: RecordID) {
        guard !stopped, workID == currentWorkID, liveSlideAsset?.id == assetID else { return }
        failedLiveAssetIDs.insert(assetID)
        liveSlideAsset = nil
        audio.deactivateLive()
        syncPlayers()
    }

    private func handleBGMFailure(workID: RecordID, assetID: RecordID) {
        guard !stopped, workID == currentWorkID, bgmBinding?.assetID == assetID else { return }
        failedBGMAssetID = assetID
        syncPlayers()
    }

    private func resolvedBGMAsset() -> AssetView? {
        details[currentWorkID].flatMap { detail -> AssetView? in
            guard archiveCanPlay(detail.summary),
                  detail.summary.workType == .imageAlbum || detail.summary.workType == .liveAlbum else { return nil }
            guard let asset = LiveAlbumMatcher.build(from: detail.mediaAssets).bgm,
                  asset.id != failedBGMAssetID else { return nil }
            return asset
        }
    }

    private func slotAsset(_ index: Int) -> AssetView? {
        guard let detail = details[items[index].id], archiveCanPlay(detail.summary) else { return nil }
        if index == settledIndex, let liveSlideAsset,
           let live = detail.mediaAssets.first(where: { $0.id == liveSlideAsset.id }),
           !failedLiveAssetIDs.contains(live.id), playable(live) {
            return live
        }
        guard detail.summary.workType == .video else { return nil }
        return detail.mediaAssets.first { $0.role == .videoPrimary && playable($0) }
    }

    private func syncPlayers() {
        guard !stopped, !backgrounded, rawIndex == settledIndex else { return }
        ensureLiveAutoInitialized()

        // 1. Update BGM audio coordination state BEFORE configuring live video slots so live audio never bleeds over BGM.
        let bgmAsset = resolvedBGMAsset()
        let bgmShouldPlay = bgmAsset != nil && wantsBGM
        if audio.bgmIsPlaying != bgmShouldPlay {
            audio.setBGMPlaying(bgmShouldPlay)
        }

        // 2. Bind and configure video / live photo slots.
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
            if live {
                let workID = binding.workID
                let assetID = asset.id
                players[slot].onItemEnded = { [weak self] in
                    self?.handleLiveItemEnded(workID: workID, assetID: assetID) ?? true
                }
                players[slot].onFailure = { [weak self] failedWorkID, _ in
                    self?.handleLiveFailure(workID: failedWorkID, assetID: assetID)
                }
            } else {
                players[slot].onItemEnded = nil
                players[slot].onFailure = nil
            }
            let muted = position != .current || audio.globalMuted || (live && !audio.liveAudible)
            // Mute BGM first whenever a live video is about to become audible.
            if live && !muted { bgm.configure(position: .current, muted: true, playing: bgmShouldPlay && !isUserPaused) }
            players[slot].configure(position: position, muted: muted, playing: position == .current && !backgrounded && !isUserPaused)
        }

        // 3. Bind and configure continuous BGM slot.
        syncBGM(asset: bgmAsset)

        // 4. Maintain static slide dwell timer when auto-playing mixed live albums.
        syncStaticDwell()
    }

    private func syncBGM(asset: AssetView?) {
        guard let asset, let path = asset.streamURL else {
            if bgmBinding != nil {
                bgm.onFailure = nil
                bgm.reset()
                bgmBinding = nil
            }
            return
        }
        let binding = Binding(workID: currentWorkID, assetID: asset.id, path: path, epoch: authEpoch)
        if bgmBinding != binding {
            bgmBinding = binding
            bgm.bind(workID: currentWorkID, asset: asset, authEpoch: authEpoch)
        }
        let assetID = asset.id
        bgm.onFailure = { [weak self] failedWorkID, _ in
            self?.handleBGMFailure(workID: failedWorkID, assetID: assetID)
        }
        if !audio.liveAudible, audio.liveIsPlaying, let slot = playerSlot(for: currentWorkID) {
            slot.configure(position: .current, muted: true, playing: !backgrounded && !isUserPaused)
        }
        bgm.configure(position: .current, muted: !audio.bgmAudible, playing: wantsBGM && !isUserPaused)
    }

    private func syncStaticDwell() {
        guard !stopped, !backgrounded, !isUserPaused, !isSlideLocked, rawIndex == settledIndex,
              liveSlideAsset == nil,
              let detail = details[currentWorkID], archiveCanPlay(detail.summary),
              isLiveAlbumDetail(detail) else {
            cancelDwell()
            return
        }
        let slides = LiveAlbumMatcher.build(from: detail.mediaAssets).slides
        guard slides.count > 1 else {
            cancelDwell()
            return
        }
        let targetKey = (workID: currentWorkID, slideIndex: slideIndex)
        if let existing = dwellKey, existing.workID == targetKey.workID, existing.slideIndex == targetKey.slideIndex,
           dwellTask != nil {
            return
        }
        cancelDwell()
        dwellKey = targetKey
        slideDwellProgress = 0
        let clock = clock
        let ticks = Self.staticSlideTickCount
        let step = Self.staticSlideDwell / ticks
        dwellTask = Task { [weak self] in
            for tick in 1...ticks {
                do { try await clock.sleep(step) } catch { return }
                guard !Task.isCancelled, let self,
                      self.dwellKey?.workID == targetKey.workID,
                      self.dwellKey?.slideIndex == targetKey.slideIndex else { return }
                self.slideDwellProgress = Double(tick) / Double(ticks)
            }
            guard !Task.isCancelled, let self,
                  self.dwellKey?.workID == targetKey.workID,
                  self.dwellKey?.slideIndex == targetKey.slideIndex else { return }
            self.advanceAutoSlide()
        }
    }

    private func cancelDwell() {
        dwellTask?.cancel()
        dwellTask = nil
        dwellKey = nil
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
        players[slot].onItemEnded = nil
        players[slot].onFailure = nil
        players[slot].reset()
        bindings[slot] = nil
    }

    private func pauseSlots() {
        for slot in players { slot.configure(position: .previous, muted: true, playing: false) }
        bgm.configure(position: .current, muted: true, playing: false)
    }

    private func resetPlayers() {
        cancelDwell()
        for index in players.indices { reset(index) }
        bgm.onFailure = nil
        bgm.reset()
        bgmBinding = nil
        liveSlideAsset = nil
        autoInitializedWorkID = nil
        audio.reset()
    }
}
