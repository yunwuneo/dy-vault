import AVFoundation
import Foundation
import Observation

public enum CodecCompatibility: Equatable, Sendable {
    case playable, playableOptimistic, unsupportedVVC, unsupportedCodec(String), decodeFailed

    public var canPlay: Bool { self == .playable || self == .playableOptimistic }

    public static func check(codec: String?, isH265: Bool = false, allowOverride: Bool = false,
                             supports: (String) -> Bool = { AVURLAsset.isPlayableExtendedMIMEType($0) }) -> Self {
        if allowOverride { return .playableOptimistic }
        let name = codec?.trimmingCharacters(in: .whitespacesAndNewlines).lowercased() ?? ""
        func playable(_ brands: [String]) -> Bool {
            brands.contains { supports("video/mp4; codecs=\"\($0)\"") }
        }
        if ["bytevc2", "vvc", "h266", "vvc1", "vvi1"].contains(name) {
            return playable(["vvc1.1.L93.CQA", "vvc1", "vvi1"]) ? .playable : .unsupportedVVC
        }
        if isH265 || ["hevc", "h265", "bytevc1", "hvc1", "hev1"].contains(name) {
            return playable(["hvc1.1.6.L93.B0", "hev1.1.6.L93.B0"]) ? .playable : .unsupportedCodec("HEVC")
        }
        switch name {
        case "h264", "avc", "avc1": return .playable
        case "av1", "av01": return playable(["av01.0.08M.08"]) ? .playable : .unsupportedCodec("AV1")
        case "vp9", "vp09": return playable(["vp09.00.10.08"]) ? .playable : .unsupportedCodec("VP9")
        default: return .playableOptimistic
        }
    }
}

public enum MediaPlaybackFailure: Sendable, Equatable {
    case authenticationRequired, redirect, assetNotReady, missingFile, restartFromBeginning, decodeFailed
    case requestFailed, storageOffline
}

public struct MediaStreamRequest: Sendable {
    public let url: URL
    public let assetID: RecordID
    public let headers: [String: String]
    public let authEpoch: UInt64

}

public struct MediaStreamRequestBuilder: Sendable {
    private let resolver: MediaURLResolver
    let api: APIClient

    public init(api: APIClient) throws {
        self.api = api
        resolver = try MediaURLResolver(baseURL: api.profile.baseURL)
    }

    public func request(path: String) async throws -> MediaStreamRequest {
        guard !path.hasSuffix("/download") else { throw DyVaultError.invalidMediaPath }
        let url = try resolver.resolve(path)
        let id = try MediaURLResolver.assetID(in: path)
        let snapshot = try await api.auth.credentials(for: url)
        return .init(url: url, assetID: id, headers: snapshot.headers, authEpoch: snapshot.epoch)
    }

    public func diagnoseFailure(assetID: RecordID, assetEpoch: UInt64, loaderError: DyVaultError? = nil) async -> MediaPlaybackFailure {
        if loaderError?.isStorageOffline == true || loaderError?.isStorageReadOnly == true { return .storageOffline }
        do {
            _ = try await api.headMedia(assetID, assetEpoch: assetEpoch)
            return .decodeFailed
        } catch DyVaultError.unexpectedRedirect {
            return .redirect
        } catch let error as DyVaultError {
            if error.isStorageOffline || error.isStorageReadOnly { return .storageOffline }
            guard case .api(let status, _, _, _, _) = error else { return .requestFailed }
            switch status {
            case 401: return .authenticationRequired
            case 404: return .missingFile
            case 409: return .assetNotReady
            case 416: return .restartFromBeginning
            default: return .requestFailed
            }
        } catch {
            return .requestFailed
        }
    }
}

public struct AlbumSlideItem: Identifiable, Equatable, Sendable {
    public let index: Int
    public let image: AssetView
    public let liveVideo: AssetView?
    public var id: RecordID { image.id }
}

public struct AlbumPresentation: Equatable, Sendable {
    public let slides: [AlbumSlideItem]
    public let bgm: AssetView?
}

public enum LiveAlbumMatcher {
    public static func build(from assets: [AssetView]) -> AlbumPresentation {
        let ordered = assets.sorted { ($0.sortOrder, $0.id) < ($1.sortOrder, $1.id) }
        var videos: [Int: AssetView] = [:]
        for video in ordered where video.role == .livePhotoVideo && videos[video.sortOrder] == nil {
            videos[video.sortOrder] = video
        }
        let slides = ordered.filter { $0.role == .imageSlide }.enumerated().map { index, image in
            AlbumSlideItem(index: index, image: image, liveVideo: videos[image.sortOrder])
        }
        let bgm = assets.first {
            guard $0.role == .audioBgm, $0.status == .ready, let url = $0.streamURL else { return false }
            return !url.hasSuffix("/download") && (try? MediaURLResolver.assetID(in: url)) == $0.id
        }
        return .init(slides: slides, bgm: bgm)
    }
}

@MainActor @Observable
public final class AlbumAudioCoordinator {
    public private(set) var bgmIsPlaying = false
    public private(set) var liveIsPlaying = false
    public private(set) var globalMuted = false
    public private(set) var liveAudioPreferred = false

    public init() {}

    public var bgmAudible: Bool { bgmIsPlaying && !globalMuted && !(liveIsPlaying && liveAudioPreferred) }
    public var liveAudible: Bool { liveIsPlaying && !globalMuted && (!bgmIsPlaying || liveAudioPreferred) }

    public func setBGMPlaying(_ value: Bool) {
        bgmIsPlaying = value
        liveAudioPreferred = false
    }

    public func activateLive() { liveIsPlaying = true }
    public func deactivateLive() {
        liveIsPlaying = false
        liveAudioPreferred = false
    }
    public func preferLiveAudio(_ value: Bool) { liveAudioPreferred = liveIsPlaying && value }
    public func setGlobalMuted(_ value: Bool) {
        globalMuted = value
        if value { liveAudioPreferred = false }
    }
    public func slideChanged() { deactivateLive() }
    public func reset() {
        deactivateLive()
        bgmIsPlaying = false
    }
}
