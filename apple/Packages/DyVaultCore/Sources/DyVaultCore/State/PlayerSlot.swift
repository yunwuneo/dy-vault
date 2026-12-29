@preconcurrency import AVFoundation
import Foundation
import Observation

public enum PlayerSlotPosition: Sendable, Equatable {
    case previous, current, next

    public var preferredBufferDuration: TimeInterval {
        switch self {
        case .previous: 1
        case .current: 0
        case .next: 4
        }
    }
}

@MainActor
public protocol PlayerSlotManaging: AnyObject {
    var onItemEnded: (@MainActor () -> Bool)? { get set }
    var onFailure: (@MainActor (RecordID, MediaPlaybackFailure) -> Void)? { get set }
    func bind(workID: RecordID, asset: AssetView, authEpoch: UInt64)
    func configure(position: PlayerSlotPosition, muted: Bool, playing: Bool)
    func restartFromBeginning()
    func reset()
}

@MainActor @Observable
public final class AVPlayerSlot: PlayerSlotManaging {
    public let player = AVPlayer()
    public private(set) var failure: MediaPlaybackFailure?
    public private(set) var playbackRate: Float = 1
    @ObservationIgnored public var advanceAtEnd: (@MainActor () -> Bool)?
    @ObservationIgnored public var onItemEnded: (@MainActor () -> Bool)?
    @ObservationIgnored public var onFailure: (@MainActor (RecordID, MediaPlaybackFailure) -> Void)?
    private let builder: MediaStreamRequestBuilder
    private let didFail: @MainActor (RecordID, MediaPlaybackFailure) -> Void
    private var loader: GuardedMediaResourceLoader?
    private var binding = UUID()
    private var diagnosing = false
    private var loadTask: Task<Void, Never>?
    private var statusObserver: NSKeyValueObservation?
    private var endObserver: (any NSObjectProtocol)?
    private var playing = false
    private var muted = true
    private var position: PlayerSlotPosition = .next

    public init(builder: MediaStreamRequestBuilder, didFail: @escaping @MainActor (RecordID, MediaPlaybackFailure) -> Void = { _, _ in }) {
        self.builder = builder
        self.didFail = didFail
        player.actionAtItemEnd = .pause
    }

    isolated deinit {
        releaseItem()
    }

    public func bind(workID: RecordID, asset: AssetView, authEpoch: UInt64) {
        reset()
        guard let path = asset.streamURL, (try? MediaURLResolver.assetID(in: path)) == asset.id else { return }
        let token = binding
        loadTask = Task { [weak self, builder] in
            do {
                let request = try await builder.request(path: path)
                guard request.authEpoch == authEpoch, !Task.isCancelled,
                      let urlAsset = try self?.install(request, workID: workID, token: token) else { return }
                let (playable, tracks) = try await urlAsset.load(.isPlayable, .tracks)
                guard self?.binding == token, !Task.isCancelled else { return }
                guard playable else {
                    await self?.diagnose(workID: workID, assetID: asset.id, epoch: authEpoch, token: token)
                    return
                }
                if asset.role != .audioBgm {
                    var decodable = false
                    for track in tracks where track.mediaType == .video {
                        let (isDecodable, size) = try await track.load(.isDecodable, .naturalSize)
                        if isDecodable && size != .zero { decodable = true; break }
                    }
                    if !decodable { await self?.diagnose(workID: workID, assetID: asset.id, epoch: authEpoch, token: token) }
                }
            } catch {
                guard !Task.isCancelled, (error as? DyVaultError) != .cancelled else { return }
                await self?.diagnose(workID: workID, assetID: asset.id, epoch: authEpoch, token: token)
            }
        }
    }

    public func configure(position: PlayerSlotPosition, muted: Bool, playing: Bool) {
        self.position = position
        self.muted = muted
        self.playing = playing
        applyPlayback()
    }

    public func restartFromBeginning() {
        let token = binding
        Task { @MainActor [weak self] in
            guard let self, self.binding == token else { return }
            await self.player.seek(to: .zero, toleranceBefore: .zero, toleranceAfter: .zero)
            if self.binding == token { self.applyPlayback() }
        }
    }

    public func setPlaybackRate(_ rate: Float) {
        playbackRate = rate
        player.defaultRate = rate
        if player.rate != 0 { player.rate = rate }
    }

    public func reset() {
        binding = UUID()
        releaseItem()
        advanceAtEnd = nil
        setPlaybackRate(1)
        playing = false
        failure = nil
        diagnosing = false
    }

    private func releaseItem() {
        loadTask?.cancel()
        loadTask = nil
        statusObserver?.invalidate()
        statusObserver = nil
        if let endObserver { NotificationCenter.default.removeObserver(endObserver) }
        endObserver = nil
        loader?.cancel()
        loader = nil
        player.pause()
        player.isMuted = true
        player.currentItem?.asset.cancelLoading()
        player.replaceCurrentItem(with: nil)
    }

    private func install(_ request: MediaStreamRequest, workID: RecordID, token: UUID) throws -> AVURLAsset? {
        guard binding == token else { return nil }
        let loader = GuardedMediaResourceLoader(api: builder.api, assetID: request.assetID, epoch: request.authEpoch)
        let asset = try loader.asset(url: request.url)
        self.loader = loader
        let item = AVPlayerItem(asset: asset)
        observe(item, workID: workID, assetID: request.assetID, epoch: request.authEpoch, token: token)
        player.replaceCurrentItem(with: item)
        applyPlayback()
        return asset
    }

    private func applyPlayback() {
        player.currentItem?.preferredForwardBufferDuration = position.preferredBufferDuration
        player.isMuted = muted
        if playing && failure == nil { player.play() } else { player.pause() }
    }

    private func diagnose(workID: RecordID, assetID: RecordID, epoch: UInt64, token: UUID) async {
        guard binding == token, failure == nil, !diagnosing else { return }
        diagnosing = true
        defer { if binding == token { diagnosing = false } }
        let result = await builder.diagnoseFailure(assetID: assetID, assetEpoch: epoch, loaderError: loader?.lastError)
        guard binding == token, failure == nil else { return }
        failure = result
        player.pause()
        didFail(workID, result)
        onFailure?(workID, result)
    }

    private func observe(_ item: AVPlayerItem, workID: RecordID, assetID: RecordID, epoch: UInt64, token: UUID) {
        statusObserver = item.observe(\.status, options: [.new]) { [weak self] _, change in
            let status = change.newValue
            Task { @MainActor in
                guard let self, self.binding == token else { return }
                if status == .failed {
                    await self.diagnose(workID: workID, assetID: assetID, epoch: epoch, token: token)
                } else if status == .readyToPlay, self.playing, self.failure == nil, self.player.timeControlStatus == .paused {
                    self.applyPlayback()
                }
            }
        }
        endObserver = NotificationCenter.default.addObserver(forName: .AVPlayerItemDidPlayToEndTime,
                                                              object: item, queue: .main) { [weak self] _ in
            Task { @MainActor in
                guard let self, self.binding == token, self.playing else { return }
                if self.onItemEnded?() == true || self.advanceAtEnd?() == true { return }
                await self.player.seek(to: .zero, toleranceBefore: .zero, toleranceAfter: .zero)
                if self.binding == token { self.applyPlayback() }
            }
        }
    }
}
