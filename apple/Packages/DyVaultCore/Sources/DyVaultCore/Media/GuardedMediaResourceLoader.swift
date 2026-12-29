@preconcurrency import AVFoundation
import Foundation
import UniformTypeIdentifiers

/// AVFoundation loads from a private scheme so all credentialed range requests use the same redirect guard as the API.
@MainActor
final class GuardedMediaResourceLoader: NSObject, @preconcurrency AVAssetResourceLoaderDelegate {
    private(set) var lastError: DyVaultError?
    private let api: APIClient
    private let assetID: RecordID
    private let epoch: UInt64
    private var loads: [ObjectIdentifier: Task<Void, Never>] = [:]

    init(api: APIClient, assetID: RecordID, epoch: UInt64) {
        self.api = api
        self.assetID = assetID
        self.epoch = epoch
    }

    func asset(url: URL) throws -> AVURLAsset {
        guard var components = URLComponents(url: url, resolvingAgainstBaseURL: false) else {
            throw DyVaultError.invalidMediaPath
        }
        components.scheme = "dyvault-media"
        guard let privateURL = components.url else { throw DyVaultError.invalidMediaPath }
        let asset = AVURLAsset(url: privateURL, options: [AVURLAssetPreferPreciseDurationAndTimingKey: false])
        asset.resourceLoader.setDelegate(self, queue: .main)
        return asset
    }

    func resourceLoader(_ resourceLoader: AVAssetResourceLoader,
                        shouldWaitForLoadingOfRequestedResource request: AVAssetResourceLoadingRequest) -> Bool {
        let id = ObjectIdentifier(request)
        loads[id] = Task { [weak self] in
            guard let self else { return }
            defer { loads.removeValue(forKey: id) }
            do {
                guard await api.auth.authEpoch == epoch else { throw CancellationError() }
                try await load(request)
                if !Task.isCancelled { request.finishLoading() }
            } catch {
                if !Task.isCancelled {
                    lastError = error as? DyVaultError
                    request.finishLoading(with: error)
                }
            }
        }
        return true
    }

    func resourceLoader(_ resourceLoader: AVAssetResourceLoader, didCancel request: AVAssetResourceLoadingRequest) {
        loads.removeValue(forKey: ObjectIdentifier(request))?.cancel()
    }

    func cancel() {
        for load in loads.values { load.cancel() }
        loads.removeAll()
    }

    private func load(_ request: AVAssetResourceLoadingRequest) async throws {
        guard let data = request.dataRequest, data.requestedLength > 0 || data.requestsAllDataToEndOfResource else {
            let response = try await api.headMedia(assetID, assetEpoch: epoch)
            fillInformation(request, response: response)
            return
        }
        let offset = max(data.currentOffset, data.requestedOffset)
        let length = Int64(data.requestedLength)
        let (end, overflow) = data.requestedOffset.addingReportingOverflow(length)
        guard offset >= 0, data.requestsAllDataToEndOfResource || (!overflow && end > offset) else { return }
        let range = data.requestsAllDataToEndOfResource ? "bytes=\(offset)-" : "bytes=\(offset)-\(end - 1)"
        let (bytes, response) = try await api.media(assetID, headers: .init(range: range), assetEpoch: epoch)
        defer { bytes.task.cancel() }
        guard response.statusCode == 206 || (offset == 0 && response.statusCode == 200) else {
            throw DyVaultError.clientValidation("Media server returned an invalid range response")
        }
        if response.statusCode == 206,
           response.value(forHTTPHeaderField: "Content-Range")?.hasPrefix("bytes \(offset)-") != true {
            throw DyVaultError.clientValidation("Media server returned a different range")
        }
        try Task.checkCancellation()
        fillInformation(request, response: response)
        let count = data.requestsAllDataToEndOfResource ? Int64.max : end - offset
        try await Self.transfer(bytes, limit: count) { data.respond(with: $0) }
    }

    @concurrent
    private nonisolated static func transfer(
        _ bytes: URLSession.AsyncBytes, limit: Int64, deliver: @MainActor @Sendable (Data) -> Void
    ) async throws {
        var buffer = Data()
        buffer.reserveCapacity(64 * 1024)
        var remaining = limit
        for try await byte in bytes {
            buffer.append(byte)
            remaining -= 1
            if buffer.count == 64 * 1024 || remaining == 0 {
                try Task.checkCancellation()
                await deliver(buffer)
                buffer.removeAll(keepingCapacity: true)
            }
            if remaining == 0 { break }
        }
        try Task.checkCancellation()
        if !buffer.isEmpty { await deliver(buffer) }
    }

    private func fillInformation(_ request: AVAssetResourceLoadingRequest, response: HTTPURLResponse) {
        if response.statusCode == 200 || response.statusCode == 206 { lastError = nil }
        guard let info = request.contentInformationRequest else { return }
        if let mime = response.mimeType?.lowercased() {
            info.contentType = Self.resolveContentType(for: mime)
        }
        if let range = response.value(forHTTPHeaderField: "Content-Range"),
           let total = range.split(separator: "/").last.flatMap({ Int64($0) }) {
            info.contentLength = total
        } else if response.expectedContentLength >= 0 {
            info.contentLength = response.expectedContentLength
        }
        info.isByteRangeAccessSupported = response.value(forHTTPHeaderField: "Accept-Ranges") == "bytes"
    }

    static func resolveContentType(for mime: String) -> String? {
        let normalized = mime.split(separator: ";", maxSplits: 1).first
            .map { $0.trimmingCharacters(in: .whitespacesAndNewlines).lowercased() } ?? ""
        switch normalized {
        case "audio/m4a", "audio/x-m4a", "audio/mp4":
            return UTType.mpeg4Audio.identifier
        case "audio/mp3", "audio/mpeg":
            return UTType.mp3.identifier
        case "video/mp4":
            return UTType.mpeg4Movie.identifier
        case "video/quicktime":
            return UTType.quickTimeMovie.identifier
        default:
            guard !normalized.isEmpty, let type = UTType(mimeType: normalized), !type.isDynamic else {
                return nil
            }
            return type.identifier
        }
    }
}
