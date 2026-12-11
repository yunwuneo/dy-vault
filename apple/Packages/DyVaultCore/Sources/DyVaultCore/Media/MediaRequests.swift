import AVFoundation
import Foundation
import UniformTypeIdentifiers

public struct MediaURLResolver: Sendable {
    public let baseURL: URL
    public let origin: CanonicalOrigin

    public init(baseURL: URL) throws {
        let validated = try ServerURLValidator.normalize(baseURL.absoluteString, allowInsecurePublicHTTP: true)
        self.baseURL = validated.baseURL
        self.origin = validated.origin
    }

    public static func assetID(in path: String) throws -> RecordID {
        guard path.range(of: #"\A/api/v1/media/[1-9][0-9]{0,18}(?:/download)?\z"#, options: .regularExpression) != nil,
              let id = path.split(separator: "/").dropFirst(3).first.flatMap({ RecordID($0) }) else {
            throw DyVaultError.invalidMediaPath
        }
        return id
    }

    public func resolve(_ path: String) throws -> URL {
        _ = try Self.assetID(in: path)
        guard let url = URL(string: baseURL.absoluteString + path), try CanonicalOrigin(url: url) == origin else {
            throw DyVaultError.invalidMediaPath
        }
        return url
    }
}

public struct MediaRequestHeaders: Sendable {
    public var range: String?
    public var ifNoneMatch: String?
    public var ifRange: String?

    public init(range: String? = nil, ifNoneMatch: String? = nil, ifRange: String? = nil) {
        self.range = range
        self.ifNoneMatch = ifNoneMatch
        self.ifRange = ifRange
    }

    var values: [String: String] {
        ["Range": range, "If-None-Match": ifNoneMatch, "If-Range": ifRange].compactMapValues { $0 }
    }
}

public extension APIClient {
    func media(
        _ id: RecordID, headers: MediaRequestHeaders = .init(), assetEpoch: UInt64? = nil
    ) async throws -> (URLSession.AsyncBytes, HTTPURLResponse) {
        let prepared = try await prepare(.get, recordPath("/media", id), headers: headers.values, includeCapabilities: false)
        if let assetEpoch, prepared.epoch != assetEpoch { throw DyVaultError.cancelled }
        return try await network {
            let (bytes, urlResponse) = try await sessions.media.bytes(for: prepared.request)
            do {
                let accepted: Set<Int> = [200, 206, 304]
                var data = Data()
                if let http = urlResponse as? HTTPURLResponse,
                   !accepted.contains(http.statusCode), http.isJSONContentType {
                    for try await byte in bytes {
                        data.append(byte)
                        if data.count == 64 * 1024 { break }
                    }
                }
                let header = try await response(urlResponse, data: data, prepared: prepared,
                                                accepting: accepted, source: .media, unauthorizedEpoch: assetEpoch)
                return (bytes, header)
            } catch {
                bytes.task.cancel()
                throw error
            }
        }
    }

    func headMedia(
        _ id: RecordID, headers: MediaRequestHeaders = .init(), assetEpoch: UInt64? = nil
    ) async throws -> HTTPURLResponse {
        let prepared = try await prepare(.head, recordPath("/media", id), headers: headers.values, includeCapabilities: false)
        if let assetEpoch, prepared.epoch != assetEpoch { throw DyVaultError.cancelled }
        let (data, urlResponse) = try await network { try await sessions.media.data(for: prepared.request) }
        return try await response(urlResponse, data: data, prepared: prepared, accepting: [200, 206, 304],
                                  source: .media, unauthorizedEpoch: assetEpoch)
    }

    func downloadMedia(_ id: RecordID, headers: MediaRequestHeaders = .init(),
                       progress: @escaping @Sendable (DownloadFileProgress) -> Void = { _ in }) async throws -> MediaDownload {
        let prepared = try await prepare(.get, recordPath("/media", id, "/download"), headers: headers.values, includeCapabilities: false)
        let observer = MediaDownloadDelegate(progress: progress)
        let (url, urlResponse) = try await network {
            try await sessions.media.download(for: prepared.request, delegate: observer)
        }
        do {
            let data: Data
            if let http = urlResponse as? HTTPURLResponse, !(200...399).contains(http.statusCode),
               let handle = try? FileHandle(forReadingFrom: url) {
                defer { try? handle.close() }
                data = (try? handle.read(upToCount: 64 * 1024)) ?? Data()
            } else {
                data = Data()
            }
            let header = try await response(urlResponse, data: data, prepared: prepared,
                                            accepting: [200, 206, 304], source: .media)
            return MediaDownload(temporaryURL: url, response: header)
        } catch {
            try? FileManager.default.removeItem(at: url)
            throw error
        }
    }
}

public struct MediaDownload: Sendable {
    public let temporaryURL: URL
    public let response: HTTPURLResponse
}

public struct DownloadFileProgress: Sendable, Equatable {
    public let received: Int64
    public let total: Int64?
}

private final class MediaDownloadDelegate: NSObject, URLSessionDownloadDelegate, Sendable {
    let progress: @Sendable (DownloadFileProgress) -> Void

    init(progress: @escaping @Sendable (DownloadFileProgress) -> Void) {
        self.progress = progress
    }

    func urlSession(_ session: URLSession, downloadTask: URLSessionDownloadTask, didFinishDownloadingTo location: URL) {}

    func urlSession(_ session: URLSession, downloadTask: URLSessionDownloadTask, didWriteData bytesWritten: Int64,
                    totalBytesWritten: Int64, totalBytesExpectedToWrite: Int64) {
        progress(.init(received: totalBytesWritten, total: totalBytesExpectedToWrite >= 0 ? totalBytesExpectedToWrite : nil))
    }

    func urlSession(_ session: URLSession, task: URLSessionTask, willPerformHTTPRedirection response: HTTPURLResponse,
                    newRequest request: URLRequest, completionHandler: @escaping @Sendable (URLRequest?) -> Void) {
        completionHandler(nil)
    }
}

public enum ContentDispositionParser {
    public static func filename(_ header: String?, fallback: String) -> String {
        let header = header ?? ""
        if let encoded = parameter(#"(?i)(?:^|;)\s*filename\*\s*=\s*UTF-8'[^']*'([^;\r\n]+)"#, in: header),
           let text = encoded.trimmingCharacters(in: .whitespaces).removingPercentEncoding,
           let result = sanitize(text) { return result }
        let quoted = parameter(#"(?i)(?:^|;)\s*filename\s*=\s*"((?:\\.|[^"\\])*)""#, in: header)
        let plain = parameter(#"(?i)(?:^|;)\s*filename\s*=\s*([^;"\r\n]+)"#, in: header)
        return (quoted ?? plain).flatMap(sanitize) ?? sanitize(fallback) ?? "archive"
    }

    private static func parameter(_ pattern: String, in text: String) -> String? {
        guard let regex = try? NSRegularExpression(pattern: pattern),
              let match = regex.firstMatch(in: text, range: NSRange(text.startIndex..., in: text)),
              let value = Range(match.range(at: 1), in: text) else { return nil }
        return String(text[value])
    }

    private static func sanitize(_ name: String) -> String? {
        var text = name.replacingOccurrences(of: "/", with: "")
            .replacingOccurrences(of: "\\", with: "")
            .replacingOccurrences(of: "..", with: "")
        text.unicodeScalars.removeAll { $0.properties.generalCategory == .control }
        text = text.trimmingCharacters(in: .whitespacesAndNewlines.union(CharacterSet(charactersIn: ".")))
        while text.utf8.count > 200 { text.removeLast() }
        return text.isEmpty ? nil : text
    }
}

public enum MediaDownloadUpdate: Sendable {
    case progress(DownloadFileProgress)
    case finished(URL)
}

public struct MediaDownloadService: Sendable {
    private static let extensionsByMIME: [String: [String]] = [
        "video/mp4": ["mp4"],
        "video/quicktime": ["mov"],
        "audio/mp4": ["m4a"],
        "audio/x-m4a": ["m4a"],
        "audio/mpeg": ["mp3"],
        "image/jpeg": ["jpeg", "jpg", "jfif"],
        "image/png": ["png"],
        "image/webp": ["webp"],
    ]
    private static let archiveExtensions = Set(extensionsByMIME.values.flatMap { $0 })

    private let api: APIClient
    private let root: URL

    public init(api: APIClient, paths: AppPaths) {
        self.api = api
        root = Self.directory(for: api.profile.id, paths: paths)
    }

    public func download(_ asset: AssetView, awemeID: String,
                         progress: @escaping @Sendable (DownloadFileProgress) -> Void = { _ in }) async throws -> URL {
        guard let path = asset.downloadURL, try MediaURLResolver.assetID(in: path) == asset.id, path.hasSuffix("/download") else {
            throw DyVaultError.invalidMediaPath
        }
        let epoch = await api.auth.authEpoch
        let result = try await api.downloadMedia(asset.id, progress: progress)
        defer { try? FileManager.default.removeItem(at: result.temporaryURL) }
        try Task.checkCancellation()
        guard await api.auth.authEpoch == epoch else { throw CancellationError() }
        let name = Self.filename(for: asset, awemeID: awemeID, response: result.response)
        let directory = root.appending(path: UUID().uuidString, directoryHint: .isDirectory)
        try ProtectedFiles.createDirectory(directory)
        let output = directory.appending(path: name)
        do {
            try FileManager.default.moveItem(at: result.temporaryURL, to: output)
            try Task.checkCancellation()
            guard await api.auth.authEpoch == epoch else { throw CancellationError() }
            return output
        } catch {
            try? FileManager.default.removeItem(at: directory)
            throw error
        }
    }

    static func filename(for asset: AssetView, awemeID: String, response: HTTPURLResponse) -> String {
        let order = asset.sortOrder > 0 ? String(format: "_%03d", asset.sortOrder) : ""
        let pathExtension = asset.relPath.map { ($0 as NSString).pathExtension.lowercased() } ?? ""
        let localExtension = archiveExtensions.contains(pathExtension) ? pathExtension : nil
        let mimeType = response.mimeType?.lowercased()
        let responseType = mimeType.flatMap { UTType(mimeType: $0) }
        let responseExtensions = mimeType.flatMap { extensionsByMIME[$0] } ?? []
        let fallbackExtension = localExtension ?? responseExtensions.first
        let suffix = fallbackExtension.map { "." + $0 } ?? ""
        let fallback = ContentDispositionParser.filename(nil, fallback: "\(awemeID)_\(asset.role.rawValue)\(order)\(suffix)")
        let proposed = ContentDispositionParser.filename(response.value(forHTTPHeaderField: "Content-Disposition"), fallback: fallback)
        let proposedExtension = (proposed as NSString).pathExtension.lowercased()
        guard archiveExtensions.contains(proposedExtension) else { return fallback }
        if proposedExtension == localExtension || responseExtensions.contains(proposedExtension) { return proposed }
        guard let responseType, [.movie, .audio, .image].contains(where: { responseType.conforms(to: $0) }),
              UTType(filenameExtension: proposedExtension) == responseType else { return fallback }
        return proposed
    }

    public func transfer(_ asset: AssetView, awemeID: String) -> AsyncThrowingStream<MediaDownloadUpdate, any Error> {
        AsyncThrowingStream(bufferingPolicy: .bufferingNewest(1)) { continuation in
            let task = Task {
                do {
                    let result = try await download(asset, awemeID: awemeID) { progress in
                        continuation.yield(.progress(progress))
                    }
                    continuation.yield(.finished(result))
                    continuation.finish()
                } catch {
                    continuation.finish(throwing: error)
                }
            }
            continuation.onTermination = { _ in task.cancel() }
        }
    }

    static func directory(for serverID: UUID, paths: AppPaths) -> URL {
        paths.temporary.appending(path: "dy-vault-exports", directoryHint: .isDirectory)
            .appending(path: serverID.uuidString.lowercased(), directoryHint: .isDirectory)
    }

    public func clearExports() {
        try? FileManager.default.removeItem(at: root)
    }

    public func cleanOrphans(now: Date = Date()) {
        let files = FileManager.default
        guard let folders = try? files.contentsOfDirectory(at: root, includingPropertiesForKeys: [.creationDateKey]) else { return }
        for folder in folders where UUID(uuidString: folder.lastPathComponent) != nil {
            if let created = try? folder.resourceValues(forKeys: [.creationDateKey]).creationDate,
               now.timeIntervalSince(created) > 86_400 { try? files.removeItem(at: folder) }
        }
    }
}
