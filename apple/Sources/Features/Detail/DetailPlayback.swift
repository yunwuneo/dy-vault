import DyVaultCore
import SwiftUI

@MainActor @Observable
final class DetailPlayback {
    let video: AVPlayerSlot
    let bgm: AVPlayerSlot
    let audio = AlbumAudioCoordinator()
    private(set) var playing = true
    private(set) var attempted: Set<RecordID> = []
    private var work: WorkDetail?
    private var epoch: UInt64 = 0
    private var active = false
    private var live: AssetView?
    private var boundVideo: Binding?
    private var boundBGM: Binding?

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

    var audible: Bool {
        guard active, !audio.globalMuted else { return false }
        let hasMusic = boundBGM != nil && bgm.failure == nil && audio.bgmAudible
        let hasVideo = boundVideo != nil && video.failure == nil && (live == nil ? playing : audio.liveAudible)
        return hasMusic || hasVideo
    }

    func update(work: WorkDetail?, epoch: UInt64, active: Bool) {
        if self.work?.id != work?.id {
            release()
            attempted = []
            playing = true
            audio.setBGMPlaying(false)
        }
        if self.epoch != epoch {
            release()
            attempted = []
        }
        self.epoch = epoch
        self.work = work
        self.active = active
        if !active { release(); return }
        if let live {
            let current = work?.mediaAssets.first { $0.id == live.id && $0.status == .ready }
            if current == nil { audio.deactivateLive() }
            self.live = current
        }
        sync()
    }

    func setPlaying(_ value: Bool) { playing = value; sync() }
    func setMuted(_ value: Bool) { audio.setGlobalMuted(value); sync() }
    func setBGMPlaying(_ value: Bool) { audio.setBGMPlaying(value); sync() }

    func setLive(_ asset: AssetView?) {
        live = asset
        if asset == nil { audio.deactivateLive() } else { audio.activateLive() }
        sync()
    }

    func tryPlayback(_ asset: AssetView) {
        attempted.insert(asset.id)
        if boundVideo?.id == asset.id { video.reset(); boundVideo = nil }
        sync()
    }

    func release() {
        video.reset()
        bgm.reset()
        boundVideo = nil
        boundBGM = nil
        live = nil
        audio.deactivateLive()
    }

    private func sync() {
        guard active, let work else { return }
        let isAlbum = work.summary.workType == .imageAlbum || work.summary.workType == .liveAlbum
        let canPlayMedia = !work.summary.metadataOnly
        let candidate = isAlbum ? live : work.mediaAssets.first { $0.role == .videoPrimary }
        let main = canPlayMedia ? candidate.flatMap(playable) : nil
        let music = canPlayMedia && isAlbum ? LiveAlbumMatcher.build(from: work.mediaAssets).bgm : nil

        if let main {
            let binding = Binding(id: main.id, stream: main.streamURL, epoch: epoch)
            if binding != boundVideo {
                video.bind(workID: work.id, asset: main, authEpoch: epoch)
                boundVideo = binding
            }
        } else if boundVideo != nil {
            video.reset()
            boundVideo = nil
        }

        if let music {
            let binding = Binding(id: music.id, stream: music.streamURL, epoch: epoch)
            if binding != boundBGM {
                bgm.bind(workID: work.id, asset: music, authEpoch: epoch)
                boundBGM = binding
            }
        } else if boundBGM != nil {
            bgm.reset()
            boundBGM = nil
        }

        let liveVideo = main?.role == .livePhotoVideo
        let videoMuted = audio.globalMuted || (liveVideo && music != nil && !audio.liveAudible)
        let musicMuted = !audio.bgmAudible
        if !videoMuted { bgm.configure(position: .current, muted: true, playing: music != nil && audio.bgmIsPlaying) }
        video.configure(position: .current, muted: videoMuted, playing: main != nil && (liveVideo || playing))
        bgm.configure(position: .current, muted: musicMuted, playing: music != nil && audio.bgmIsPlaying)
    }

    private func playable(_ asset: AssetView) -> AssetView? {
        guard asset.status == .ready, let path = asset.streamURL, !path.hasSuffix("/download"),
              (try? MediaURLResolver.assetID(in: path)) == asset.id,
              CodecCompatibility.check(codec: asset.videoCodec, isH265: asset.isH265,
                                       allowOverride: attempted.contains(asset.id)).canPlay else { return nil }
        return asset
    }
}
