import CoreGraphics
import CryptoKit
import Foundation
import ImageIO

public enum ImageSizeBucket: String, CaseIterable, Sendable {
    case thumb, card, stage, original

    var maxPixel: Int? {
        switch self {
        case .thumb: 360
        case .card: 720
        case .stage: 2048
        case .original: nil
        }
    }
}

public final class DecodedImage: Sendable {
    public let cgImage: CGImage
    public let isAnimated: Bool
    public let isStale: Bool
    public var pixelWidth: Int { cgImage.width }
    public var pixelHeight: Int { cgImage.height }

    init(_ image: CGImage, isAnimated: Bool, isStale: Bool) {
        cgImage = image
        self.isAnimated = isAnimated
        self.isStale = isStale
    }
}

public enum ImageCacheError: Error, Sendable, Equatable {
    case tooLarge, invalidImage, unexpectedResponse, authenticationRequired
}

public actor AuthenticatedImageCache {
    private struct Meta: Codable, Sendable {
        var etag: String?
        var mimeType: String?
        var contentLength: Int64
        var cachedAt: Date
        var lastAccessedAt: Date
        var maxAge: TimeInterval
    }

    private struct Bytes: Sendable {
        let data: Data
        let meta: Meta
        let stale: Bool
    }

    private final class Sample: NSObject {
        let image: DecodedImage
        let expiresAt: Date

        init(image: DecodedImage, expiresAt: Date) {
            self.image = image
            self.expiresAt = expiresAt
        }
    }

    private struct Flight {
        let id: UUID
        let task: Task<Void, Never>
        var reload: Bool
        var waiters: [UUID: CheckedContinuation<Bytes, any Error>]
    }

    private let api: APIClient
    private let directory: URL
    private let clock: ClockProvider
    private let diskLimit: Int64
    private let byteLimit: Int
    private var revision: UInt64 = 0
    private var flights: [String: Flight] = [:]
    private let memory = NSCache<NSString, Sample>()

    public init(api: APIClient, paths: AppPaths, clock: ClockProvider = .init(),
                diskLimit: Int64? = nil, byteLimit: Int = 50 * 1024 * 1024) {
        self.api = api
        directory = Self.directory(for: api.profile.id, paths: paths)
        self.clock = clock
        self.byteLimit = max(1, byteLimit)
        #if os(iOS)
        self.diskLimit = max(0, diskLimit ?? 512 * 1024 * 1024)
        memory.totalCostLimit = 120 * 1024 * 1024
        #else
        self.diskLimit = max(0, diskLimit ?? 1024 * 1024 * 1024)
        memory.totalCostLimit = 256 * 1024 * 1024
        #endif
    }

    public static func directory(for serverID: UUID, paths: AppPaths) -> URL {
        paths.caches.appending(path: "dy-vault-images", directoryHint: .isDirectory)
            .appending(path: serverID.uuidString.lowercased(), directoryHint: .isDirectory)
    }

    public static func diskKey(serverID: UUID, path: String) -> String {
        let data = Data("\(serverID.uuidString.lowercased())|\(path)".utf8)
        return SHA256.hash(data: data).map { String(format: "%02x", $0) }.joined()
    }

    public func image(path: String, bucket: ImageSizeBucket, reload: Bool = false) async throws -> DecodedImage {
        guard !path.hasSuffix("/download") else { throw DyVaultError.invalidMediaPath }
        let id = try MediaURLResolver.assetID(in: path)
        let epoch = await api.auth.authEpoch
        try await requireAuthentication()
        try Task.checkCancellation()
        let current = revision
        let key = Self.diskKey(serverID: api.profile.id, path: path)
        let memoryKey = "\(key)|\(bucket.rawValue)" as NSString
        if !reload, let sample = memory.object(forKey: memoryKey), sample.expiresAt > clock.now() {
            return sample.image
        }
        let bytes = try await readBytes(key: key, assetID: id, reload: reload)
        try Task.checkCancellation()
        let image = try await Task.detached(priority: .userInitiated) {
            try Self.decode(bytes.data, bucket: bucket, stale: bytes.stale)
        }.value
        try Task.checkCancellation()
        try await requireAuthentication()
        let latestEpoch = await api.auth.authEpoch
        guard current == revision && latestEpoch == epoch else { throw CancellationError() }
        if !bytes.stale {
            let sample = Sample(image: image, expiresAt: bytes.meta.cachedAt.addingTimeInterval(bytes.meta.maxAge))
            memory.setObject(sample, forKey: memoryKey, cost: image.pixelWidth * image.pixelHeight * 4)
        }
        return image
    }

    public func clearMemory() { memory.removeAllObjects() }

    func resetMemory() {
        revision &+= 1
        memory.removeAllObjects()
        let pending = flights.values
        flights.removeAll()
        for flight in pending {
            flight.task.cancel()
            for waiter in flight.waiters.values { waiter.resume(throwing: CancellationError()) }
        }
    }

    public func diskUsage() -> Int64 {
        let keys: Set<URLResourceKey> = [.isRegularFileKey, .fileAllocatedSizeKey, .fileSizeKey]
        let entries = (try? FileManager.default.contentsOfDirectory(at: directory,
                        includingPropertiesForKeys: Array(keys))) ?? []
        return entries.reduce(0) { total, file in
            guard let values = try? file.resourceValues(forKeys: keys), values.isRegularFile == true else { return total }
            return total + Int64(values.fileAllocatedSize ?? values.fileSize ?? 0)
        }
    }

    public func clear() throws {
        resetMemory()
        do { try FileManager.default.removeItem(at: directory) }
        catch CocoaError.fileNoSuchFile {}
        catch CocoaError.fileReadNoSuchFile {}
    }

    private func requireAuthentication() async throws {
        if case .unauthenticated = await api.auth.state { throw ImageCacheError.authenticationRequired }
    }

    private func readBytes(key: String, assetID: RecordID, reload: Bool) async throws -> Bytes {
        let waiterID = UUID()
        return try await withTaskCancellationHandler {
            try await withCheckedThrowingContinuation { waiter in
                if Task.isCancelled {
                    waiter.resume(throwing: CancellationError())
                    return
                }
                if flights[key] != nil {
                    flights[key]?.waiters[waiterID] = waiter
                    if reload { flights[key]?.reload = true }
                    return
                }
                let flightID = UUID()
                let task = Task { [weak self] in
                    guard let self else { return }
                    let result: Result<Bytes, any Error>
                    do { result = .success(try await self.fetch(key: key, assetID: assetID, flightID: flightID)) }
                    catch { result = .failure(error) }
                    await self.finish(key: key, flightID: flightID, result: result)
                }
                flights[key] = .init(id: flightID, task: task, reload: reload, waiters: [waiterID: waiter])
            }
        } onCancel: {
            Task { await self.cancel(key: key, waiterID: waiterID) }
        }
    }

    private func finish(key: String, flightID: UUID, result: Result<Bytes, any Error>) {
        guard let flight = flights[key], flight.id == flightID else { return }
        flights.removeValue(forKey: key)
        for waiter in flight.waiters.values { waiter.resume(with: result) }
    }

    private func cancel(key: String, waiterID: UUID) {
        guard var flight = flights[key], let waiter = flight.waiters.removeValue(forKey: waiterID) else { return }
        if flight.waiters.isEmpty {
            flights.removeValue(forKey: key)
            flight.task.cancel()
        } else {
            flights[key] = flight
        }
        waiter.resume(throwing: CancellationError())
    }

    private func fetch(key: String, assetID: RecordID, flightID: UUID) async throws -> Bytes {
        guard let flight = flights[key], flight.id == flightID else { throw CancellationError() }
        let old = try? diskBytes(key)
        if !flight.reload, let old, clock.now().timeIntervalSince(old.meta.cachedAt) < old.meta.maxAge {
            var meta = old.meta
            meta.lastAccessedAt = clock.now()
            try? ProtectedFiles.write(APICoding.encoder().encode(meta), to: metaURL(key))
            return Bytes(data: old.data, meta: meta, stale: false)
        }
        do {
            let (bytes, response) = try await api.media(assetID, headers: .init(ifNoneMatch: old?.meta.etag))
            let now = clock.now()
            defer { bytes.task.cancel() }
            guard flights[key]?.id == flightID else { throw CancellationError() }
            if response.statusCode == 304, let old {
                var meta = old.meta
                meta.cachedAt = now
                meta.lastAccessedAt = now
                meta.maxAge = Self.maxAge(response) ?? meta.maxAge
                try? ProtectedFiles.write(APICoding.encoder().encode(meta), to: metaURL(key))
                return .init(data: old.data, meta: meta, stale: false)
            }
            guard response.statusCode == 200 else { throw ImageCacheError.unexpectedResponse }
            guard response.expectedContentLength <= byteLimit else { throw ImageCacheError.tooLarge }
            let data = try await Self.readImageBytes(bytes, limit: byteLimit)
            guard flights[key]?.id == flightID else { throw CancellationError() }
            let meta = Meta(etag: response.value(forHTTPHeaderField: "ETag"), mimeType: response.mimeType,
                            contentLength: Int64(data.count), cachedAt: now, lastAccessedAt: now,
                            maxAge: Self.maxAge(response) ?? 0)
            for bucket in ImageSizeBucket.allCases { memory.removeObject(forKey: "\(key)|\(bucket.rawValue)" as NSString) }
            if diskLimit > 0 {
                do {
                    try ProtectedFiles.createDirectory(directory)
                    var directoryURL = directory
                    var protection = URLResourceValues()
                    protection.isExcludedFromBackup = true
                    try? directoryURL.setResourceValues(protection)
                    try? FileManager.default.removeItem(at: metaURL(key))
                    try ProtectedFiles.write(data, to: dataURL(key))
                    try ProtectedFiles.write(APICoding.encoder().encode(meta), to: metaURL(key))
                    trimDisk()
                } catch {
                    try? FileManager.default.removeItem(at: dataURL(key))
                }
            }
            return .init(data: data, meta: meta, stale: false)
        } catch {
            guard let old, Self.isTransient(error), await api.auth.state == .authenticated,
                  flights[key]?.id == flightID else { throw error }
            return .init(data: old.data, meta: old.meta, stale: true)
        }
    }

    private func diskBytes(_ key: String) throws -> Bytes {
        let meta = try APICoding.decoder().decode(Meta.self, from: Data(contentsOf: metaURL(key)))
        guard meta.contentLength > 0, meta.contentLength <= byteLimit else { throw ImageCacheError.tooLarge }
        let url = dataURL(key)
        guard try url.resourceValues(forKeys: [.fileSizeKey]).fileSize == Int(meta.contentLength) else {
            throw ImageCacheError.invalidImage
        }
        return .init(data: try Data(contentsOf: url), meta: meta, stale: false)
    }

    private func dataURL(_ key: String) -> URL { directory.appending(path: key + ".bin") }
    private func metaURL(_ key: String) -> URL { directory.appending(path: key + ".meta") }

    private func trimDisk() {
        let files = FileManager.default
        guard let entries = try? files.contentsOfDirectory(at: directory, includingPropertiesForKeys: [.fileSizeKey]) else { return }
        var metadata: [(key: String, meta: Meta)] = []
        var size: Int64 = 0
        for file in entries where file.pathExtension == "meta" {
            let key = file.deletingPathExtension().lastPathComponent
            if let data = try? Data(contentsOf: file), let meta = try? APICoding.decoder().decode(Meta.self, from: data) {
                metadata.append((key, meta))
                size += meta.contentLength
            }
        }
        guard Double(size) > Double(diskLimit) * 1.1 else { return }
        for (key, meta) in metadata.sorted(by: { $0.meta.lastAccessedAt < $1.meta.lastAccessedAt }) {
            guard Double(size) > Double(diskLimit) * 0.8 else { break }
            try? files.removeItem(at: metaURL(key))
            try? files.removeItem(at: dataURL(key))
            size -= meta.contentLength
        }
    }

    @concurrent
    private static func readImageBytes(_ bytes: URLSession.AsyncBytes, limit: Int) async throws -> Data {
        var data = Data()
        for try await byte in bytes {
            guard data.count < limit else { throw ImageCacheError.tooLarge }
            data.append(byte)
        }
        try Task.checkCancellation()
        _ = try imageSource(data)
        return data
    }

    private static func maxAge(_ response: HTTPURLResponse) -> TimeInterval? {
        guard let header = response.value(forHTTPHeaderField: "Cache-Control") else { return nil }
        let directives = header.lowercased().split(separator: ",").map { $0.trimmingCharacters(in: .whitespaces) }
        if directives.contains("no-cache") || directives.contains("no-store") { return 0 }
        return directives.first { $0.hasPrefix("max-age=") }.flatMap { TimeInterval($0.dropFirst(8)) }
            .map { $0.isFinite ? max(0, $0) : 0 }
    }

    private static func isTransient(_ error: any Error) -> Bool {
        let code: URLError.Code
        if case DyVaultError.transport(let value, _) = error { code = value }
        else if let urlError = error as? URLError { code = urlError.code }
        else { return false }
        return [.notConnectedToInternet, .timedOut, .networkConnectionLost, .cannotConnectToHost].contains(code)
    }

    private static func imageSource(_ bytes: Data) throws -> (CGImageSource, Int, Int) {
        let options = [kCGImageSourceShouldCache: false] as CFDictionary
        guard let source = CGImageSourceCreateWithData(bytes as CFData, options),
              let properties = CGImageSourceCopyPropertiesAtIndex(source, 0, options) as? [CFString: Any],
              let width = properties[kCGImagePropertyPixelWidth] as? Int,
              let height = properties[kCGImagePropertyPixelHeight] as? Int, width > 0, height > 0,
              width <= 100_000_000 / height else { throw ImageCacheError.invalidImage }
        return (source, width, height)
    }

    private static func decode(_ bytes: Data, bucket: ImageSizeBucket, stale: Bool) throws -> DecodedImage {
        let (source, width, height) = try imageSource(bytes)
        let options: [CFString: Any] = [
            kCGImageSourceCreateThumbnailFromImageAlways: true,
            kCGImageSourceCreateThumbnailWithTransform: true,
            kCGImageSourceShouldCacheImmediately: true,
            kCGImageSourceThumbnailMaxPixelSize: min(bucket.maxPixel ?? max(width, height), max(width, height)),
        ]
        guard let image = CGImageSourceCreateThumbnailAtIndex(source, 0, options as CFDictionary) else {
            throw ImageCacheError.invalidImage
        }
        return .init(image, isAnimated: CGImageSourceGetCount(source) > 1, isStale: stale)
    }
}
