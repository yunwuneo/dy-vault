import DyVaultCore
import SwiftUI

@MainActor @Observable
final class DetailPlayback {
    let video: AVPlayerSlot
    let bgm: AVPlayerSlot
    let audio = AlbumAudioCoordinator()
    private(set) var playing = true
    private(set) var isSlideLocked = false
    private(set) var slideDwellProgress: Double = 0
    private(set) var attempted: Set<RecordID> = []
    @ObservationIgnored var onAdvanceSlide: (@MainActor (Int) -> Void)?

    private static let staticSlideDwell: Duration = .seconds(3)
    private static let staticSlideTickCount = 30

    private var work: WorkDetail?
    private var epoch: UInt64 = 0
    private var active = false
    private var slideIndex = 0
    private var wantsBGM = true
    private var live: AssetView?
    private var boundVideo: Binding?
    private var boundBGM: Binding?
    private var failedLiveIDs: Set<RecordID> = []
    private var failedBGMID: RecordID?
    private var dwellTask: Task<Void, Never>?
    private var dwellKey: (workID: RecordID, slideIndex: Int)?

    private struct Binding: Equatable {
        let id: RecordID
        let stream: String?
        let epoch: UInt64
    }

    init(session: VaultSession) throws {
        let builder = try MediaStreamRequestBuilder(api: session.api)
        video = AVPlayerSlot(builder: builder)
        bgm = AVPlayerSlot(builder: builder)
    }

    var isLiveAlbum: Bool {
        guard let work, !work.summary.metadataOnly else { return false }
        return work.summary.workType == .liveAlbum
            || work.mediaAssets.contains(where: { $0.role == .livePhotoVideo && $0.status == .ready })
    }

    var audible: Bool {
        guard active, !audio.globalMuted else { return false }
        let hasMusic = boundBGM != nil && bgm.failure == nil && audio.bgmAudible && playing
        let hasVideo = boundVideo != nil && video.failure == nil && playing && (live == nil || audio.liveAudible)
        return hasMusic || hasVideo
    }

    func update(work: WorkDetail?, epoch: UInt64, active: Bool) {
        let workChanged = self.work?.id != work?.id
        if workChanged {
            release()
            attempted = []
            failedLiveIDs = []
            failedBGMID = nil
            playing = true
            wantsBGM = true
            isSlideLocked = false
            slideIndex = 0
            slideDwellProgress = 0
        }
        if self.epoch != epoch {
            release()
            attempted = []
            failedLiveIDs = []
            failedBGMID = nil
        }
        self.epoch = epoch
        self.work = work
        self.active = active
        if !active { release(); return }
        if workChanged, let work, isLiveAlbumDetail(work), playing {
            activateCurrentSlide(resetProgress: true)
        } else if let live {
            let current = work?.mediaAssets.first { $0.id == live.id && $0.status == .ready && !failedLiveIDs.contains($0.id) }
            if current == nil { audio.deactivateLive() }
            self.live = current
        } else if let work, isLiveAlbumDetail(work), playing, !isSlideLocked {
            activateCurrentSlide(resetProgress: false)
        }
        sync()
    }

    func selectSlide(_ index: Int, manual: Bool) {
        cancelDwell()
        if manual { isSlideLocked = true }
        let changed = index != slideIndex
        slideIndex = max(0, index)
        if changed {
            slideDwellProgress = 0
            live = nil
            audio.slideChanged()
            if playing, isLiveAlbum {
                activateCurrentSlide(resetProgress: true)
            }
        } else if manual, playing, isLiveAlbum, live == nil {
            activateCurrentSlide(resetProgress: true)
        }
        sync()
    }

    func lockSlide() {
        isSlideLocked = true
        cancelDwell()
        live = nil
        audio.deactivateLive()
        slideDwellProgress = 1
        sync()
    }

    func resumeAutoSlide() {
        isSlideLocked = false
        playing = true
        if isLiveAlbum, live == nil {
            activateCurrentSlide(resetProgress: true)
        }
        sync()
    }

    func setPlaying(_ value: Bool) {
        playing = value
        if !value {
            cancelDwell()
        } else if isLiveAlbum {
            isSlideLocked = false
            if live == nil {
                activateCurrentSlide(resetProgress: true)
            }
        }
        sync()
    }

    func setMuted(_ value: Bool) { audio.setGlobalMuted(value); sync() }

    func setBGMPlaying(_ value: Bool) {
        wantsBGM = value
        audio.setBGMPlaying(value)
        sync()
    }

    func setLive(_ asset: AssetView?) {
        guard let asset else {
            isSlideLocked = true
            cancelDwell()
            live = nil
            audio.deactivateLive()
            slideDwellProgress = 1
            sync()
            return
        }
        playing = true
        cancelDwell()
        let alreadyBound = live?.id == asset.id
        live = asset
        audio.activateLive()
        slideDwellProgress = 0
        sync()
        if alreadyBound {
            video.restartFromBeginning()
        }
    }

    func tryPlayback(_ asset: AssetView) {
        attempted.insert(asset.id)
        failedLiveIDs.remove(asset.id)
        if boundVideo?.id == asset.id { video.reset(); boundVideo = nil }
        sync()
    }

    func release() {
        cancelDwell()
        video.onItemEnded = nil
        video.onFailure = nil
        video.reset()
        bgm.onFailure = nil
        bgm.reset()
        boundVideo = nil
        boundBGM = nil
        live = nil
        audio.reset()
    }

    private func isLiveAlbumDetail(_ detail: WorkDetail) -> Bool {
        !detail.summary.metadataOnly && (
            detail.summary.workType == .liveAlbum
                || detail.mediaAssets.contains(where: { $0.role == .livePhotoVideo && $0.status == .ready })
        )
    }

    private func activateCurrentSlide(resetProgress: Bool) {
        if resetProgress { slideDwellProgress = 0 }
        guard let work, isLiveAlbumDetail(work) else {
            live = nil
            audio.deactivateLive()
            return
        }
        let slides = LiveAlbumMatcher.build(from: work.mediaAssets).slides
        if slides.indices.contains(slideIndex), let candidate = slides[slideIndex].liveVideo,
           !failedLiveIDs.contains(candidate.id), let ready = playable(candidate) {
            live = ready
            audio.activateLive()
        } else {
            live = nil
            audio.deactivateLive()
        }
    }

    private func advanceAutoSlide() {
        guard active, playing, !isSlideLocked, let work, isLiveAlbumDetail(work) else { return }
        let slides = LiveAlbumMatcher.build(from: work.mediaAssets).slides
        guard slides.count > 1 else { return }
        cancelDwell()
        let next = (slideIndex + 1) % slides.count
        slideIndex = next
        slideDwellProgress = 0
        live = nil
        audio.slideChanged()
        activateCurrentSlide(resetProgress: true)
        onAdvanceSlide?(next)
        sync()
    }

    private func handleLiveEnded(assetID: RecordID) -> Bool {
        guard active, playing, live?.id == assetID else { return true }
        if isSlideLocked {
            live = nil
            audio.deactivateLive()
            slideDwellProgress = 1
            sync()
            return true
        }
        guard let work else { return true }
        let slides = LiveAlbumMatcher.build(from: work.mediaAssets).slides
        if slides.count <= 1 { return false }
        advanceAutoSlide()
        return true
    }

    private func sync() {
        guard active, let work else { return }
        let isAlbum = work.summary.workType == .imageAlbum || work.summary.workType == .liveAlbum
        let canPlayMedia = !work.summary.metadataOnly
        let music = canPlayMedia && isAlbum
            ? LiveAlbumMatcher.build(from: work.mediaAssets).bgm.flatMap { $0.id == failedBGMID ? nil : $0 }
            : nil

        // Update BGM coordination state BEFORE configuring video so live photo audio never bleeds over BGM.
        let bgmShouldPlay = music != nil && wantsBGM
        if audio.bgmIsPlaying != bgmShouldPlay {
            audio.setBGMPlaying(bgmShouldPlay)
        }

        let candidate = isAlbum ? live : work.mediaAssets.first { $0.role == .videoPrimary }
        let main = canPlayMedia ? candidate.flatMap(playable) : nil

        if let main {
            let binding = Binding(id: main.id, stream: main.streamURL, epoch: epoch)
            if binding != boundVideo {
                video.bind(workID: work.id, asset: main, authEpoch: epoch)
                boundVideo = binding
            }
            if main.role == .livePhotoVideo {
                let assetID = main.id
                video.onItemEnded = { [weak self] in
                    self?.handleLiveEnded(assetID: assetID) ?? true
                }
                video.onFailure = { [weak self] _, _ in
                    guard let self else { return }
                    self.failedLiveIDs.insert(assetID)
                    self.live = nil
                    self.audio.deactivateLive()
                    self.sync()
                }
            } else {
                video.onItemEnded = nil
                video.onFailure = nil
            }
        } else if boundVideo != nil {
            video.onItemEnded = nil
            video.onFailure = nil
            video.reset()
            boundVideo = nil
        }

        if let music {
            let binding = Binding(id: music.id, stream: music.streamURL, epoch: epoch)
            if binding != boundBGM {
                bgm.bind(workID: work.id, asset: music, authEpoch: epoch)
                boundBGM = binding
            }
            let bgmID = music.id
            bgm.onFailure = { [weak self] _, _ in
                guard let self else { return }
                self.failedBGMID = bgmID
                self.sync()
            }
        } else if boundBGM != nil {
            bgm.onFailure = nil
            bgm.reset()
            boundBGM = nil
        }

        let liveVideo = main?.role == .livePhotoVideo
        let videoMuted = audio.globalMuted || (liveVideo && music != nil && !audio.liveAudible)
        let musicMuted = !audio.bgmAudible
        if !videoMuted { bgm.configure(position: .current, muted: true, playing: bgmShouldPlay && playing) }
        video.configure(position: .current, muted: videoMuted, playing: main != nil && playing)
        bgm.configure(position: .current, muted: musicMuted, playing: bgmShouldPlay && playing)

        syncStaticDwell()
    }

    private func syncStaticDwell() {
        guard active, playing, !isSlideLocked, live == nil, let work, isLiveAlbumDetail(work) else {
            cancelDwell()
            return
        }
        let slides = LiveAlbumMatcher.build(from: work.mediaAssets).slides
        guard slides.count > 1 else {
            cancelDwell()
            return
        }
        let targetKey = (workID: work.id, slideIndex: slideIndex)
        if let existing = dwellKey, existing.workID == targetKey.workID, existing.slideIndex == targetKey.slideIndex,
           dwellTask != nil {
            return
        }
        cancelDwell()
        dwellKey = targetKey
        slideDwellProgress = 0
        let ticks = Self.staticSlideTickCount
        let step = Self.staticSlideDwell / ticks
        dwellTask = Task { [weak self] in
            for tick in 1...ticks {
                do { try await Task.sleep(for: step) } catch { return }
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

    private func playable(_ asset: AssetView) -> AssetView? {
        guard asset.status == .ready, let path = asset.streamURL, !path.hasSuffix("/download"),
              (try? MediaURLResolver.assetID(in: path)) == asset.id,
              CodecCompatibility.check(codec: asset.videoCodec, isH265: asset.isH265,
                                       allowOverride: attempted.contains(asset.id)).canPlay else { return nil }
        return asset
    }
}
