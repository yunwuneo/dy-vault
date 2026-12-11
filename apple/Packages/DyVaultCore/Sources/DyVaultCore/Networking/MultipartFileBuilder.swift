import Foundation

public struct ImportUploadFile: Sendable {
    public let url: URL
    public let relativePath: String
    public let lastModifiedMS: Int64?

    public init(url: URL, relativePath: String, lastModifiedMS: Int64? = nil) {
        self.url = url
        self.relativePath = relativePath
        self.lastModifiedMS = lastModifiedMS
    }
}

public struct MultipartBody: Sendable {
    public let url: URL
    public let contentType: String
    public let fileCount: Int
    let sourceBytes: Int64

    public func remove() {
        try? FileManager.default.removeItem(at: url)
    }
}

public struct MultipartFileBuilder: Sendable {
    private struct File: Sendable {
        let source: ImportUploadFile
        let path: String
        let bytes: Int64
    }

    public struct Limits: Sendable {
        public let chunkFiles: Int
        public let chunkBytes: Int64
        public let fileBytes: Int64
        public let batchBytes: Int64
        public let batchFiles: Int
        public let supportedExtensions: Set<String>?

        public init(chunkFiles: Int = 100, chunkBytes: Int64 = 256 * 1024 * 1024,
                    fileBytes: Int64 = .max, batchBytes: Int64 = .max, batchFiles: Int = .max,
                    supportedExtensions: Set<String>? = nil) {
            self.chunkFiles = min(chunkFiles, 100)
            self.chunkBytes = chunkBytes
            self.fileBytes = fileBytes
            self.batchBytes = batchBytes
            self.batchFiles = batchFiles
            self.supportedExtensions = supportedExtensions
        }

        public init(config: ImportConfigView) {
            let byteLimit = Int64.max / 1_048_576
            self.init(chunkFiles: Int(config.maxUploadChunkFiles),
                      fileBytes: min(max(0, config.maxUploadFileMB), byteLimit) * 1_048_576,
                      batchBytes: min(max(0, config.maxUploadBatchMB), byteLimit) * 1_048_576,
                      batchFiles: Int(config.maxUploadFiles),
                      supportedExtensions: Set(config.supportedExtensions.map { $0.lowercased() }))
        }
    }

    private let limits: Limits
    private let directory: URL

    public init(temporaryDirectory: URL, serverID: UUID, limits: Limits = .init()) {
        directory = Self.directory(for: serverID, in: temporaryDirectory)
        self.limits = limits
    }

    static func root(in temporaryDirectory: URL) -> URL {
        temporaryDirectory.appending(path: "dy-vault-uploads", directoryHint: .isDirectory)
    }

    static func directory(for serverID: UUID, in temporaryDirectory: URL) -> URL {
        root(in: temporaryDirectory).appending(path: serverID.uuidString.lowercased(), directoryHint: .isDirectory)
    }

    public static func normalizedPath(_ path: String) throws -> String {
        let value = String(path.drop(while: { $0 == "/" }))
        let parts = value.split(separator: "/", omittingEmptySubsequences: false)
        try validate(!value.isEmpty && value.unicodeScalars.count <= 1024 && parts.count <= 16
            && !value.contains("\\") && !value.unicodeScalars.contains { $0.properties.generalCategory == .control }
            && parts.allSatisfy { !$0.isEmpty && $0 != "." && $0 != ".." && $0.utf8.count <= 255
                && $0.range(of: #"\A[A-Za-z]:"#, options: .regularExpression) == nil },
            "Invalid upload relative path")
        return value
    }

    public func chunks(for files: [ImportUploadFile]) throws -> [[ImportUploadFile]] {
        try plan(files).map { chunk in
            chunk.map { .init(url: $0.source.url, relativePath: $0.path, lastModifiedMS: $0.source.lastModifiedMS) }
        }
    }

    public func build(_ files: [ImportUploadFile]) throws -> MultipartBody {
        let chunks = try plan(files)
        guard chunks.count == 1, let chunk = chunks.first else {
            throw DyVaultError.clientValidation("Multipart body must contain one valid upload chunk")
        }
        try ProtectedFiles.createDirectory(directory)
        let boundary = "DyVault-" + UUID().uuidString
        let url = directory.appending(path: UUID().uuidString + ".multipart")
        let manager = FileManager.default
        guard manager.createFile(atPath: url.path, contents: nil, attributes: [.posixPermissions: 0o600]) else {
            throw CocoaError(.fileWriteUnknown)
        }
        do {
            #if os(iOS)
            try manager.setAttributes([.protectionKey: FileProtectionType.completeUntilFirstUserAuthentication],
                                      ofItemAtPath: url.path)
            #endif
            let body = try FileHandle(forWritingTo: url)
            defer { try? body.close() }
            func write(_ value: String) throws { try body.write(contentsOf: Data(value.utf8)) }
            func field(_ name: String, _ value: String) throws {
                try validate(value.utf8.count <= 8192, "Multipart field exceeds 8 KiB")
                try write("--\(boundary)\r\nContent-Disposition: form-data; name=\"\(name)\"\r\n\r\n\(value)\r\n")
            }
            for file in chunk {
                try Task.checkCancellation()
                let filename = file.path.split(separator: "/").last?.replacingOccurrences(of: "\"", with: "%22") ?? file.path
                try write("--\(boundary)\r\nContent-Disposition: form-data; name=\"files\"; filename=\"\(filename)\"\r\n")
                try write("Content-Type: application/octet-stream\r\n\r\n")
                try withAccess(file.source.url) {
                    let input = try FileHandle(forReadingFrom: file.source.url)
                    defer { try? input.close() }
                    var remaining = file.bytes
                    while let block = try input.read(upToCount: 1_048_576), !block.isEmpty {
                        try Task.checkCancellation()
                        remaining -= Int64(block.count)
                        try validate(remaining >= 0, "Upload file changed size during preparation")
                        try body.write(contentsOf: block)
                    }
                    try validate(remaining == 0, "Upload file changed size during preparation")
                }
                try write("\r\n")
            }
            for file in chunk {
                var path = file.path
                if chunk.count == 1, path.trimmingCharacters(in: .whitespacesAndNewlines).hasPrefix("[") {
                    let encoder = JSONEncoder()
                    encoder.outputFormatting = [.withoutEscapingSlashes]
                    path = String(decoding: try encoder.encode([path]), as: UTF8.self)
                }
                try field("relative_paths", path)
            }
            if chunk.contains(where: { $0.source.lastModifiedMS != nil }) {
                for file in chunk {
                    try field("last_modified_ms", file.source.lastModifiedMS.map(String.init) ?? "")
                }
            }
            try write("--\(boundary)--\r\n")
            return .init(url: url, contentType: "multipart/form-data; boundary=\(boundary)", fileCount: chunk.count,
                         sourceBytes: chunk.reduce(0) { $0 + $1.bytes })
        } catch {
            try? manager.removeItem(at: url)
            throw error
        }
    }

    private func plan(_ files: [ImportUploadFile]) throws -> [[File]] {
        try validate(limits.chunkFiles > 0 && limits.chunkBytes > 0, "Invalid upload limits")
        let ignored: Set<String> = [".ds_store", "thumbs.db", "desktop.ini", "@eadir", "#recycle", ".git"]
        var paths: Set<String> = []
        var chunks: [[File]] = []
        var pending: [File] = []
        var pendingBytes: Int64 = 0
        var batchBytes: Int64 = 0
        for file in files {
            try Task.checkCancellation()
            let path = try Self.normalizedPath(file.relativePath)
            if path.lowercased().split(separator: "/").contains(where: { ignored.contains(String($0)) || $0.hasPrefix("._") }) {
                continue
            }
            if let supported = limits.supportedExtensions {
                let extensionName = "." + URL(fileURLWithPath: path).pathExtension.lowercased()
                if !supported.contains(extensionName) {
                    try validate(extensionName != ".heic" && extensionName != ".heif", "HEIC/HEIF uploads are unsupported")
                    continue
                }
            }
            try validate(paths.insert(path).inserted, "Duplicate upload relative path")
            try validate(paths.count <= limits.batchFiles && (file.lastModifiedMS.map { $0 >= 0 } ?? true),
                         "Invalid upload count or timestamp")
            let bytes = try withAccess(file.url) {
                let metadata = try file.url.resourceValues(forKeys: [.isRegularFileKey, .isSymbolicLinkKey, .fileSizeKey])
                guard file.url.isFileURL, metadata.isRegularFile == true, metadata.isSymbolicLink != true,
                      let size = metadata.fileSize else { throw DyVaultError.clientValidation("Upload requires a regular file") }
                return Int64(size)
            }
            try validate(bytes >= 0 && bytes <= limits.fileBytes && bytes <= limits.batchBytes - batchBytes,
                         "Upload exceeds server size limits")
            batchBytes += bytes
            if !pending.isEmpty, pending.count == limits.chunkFiles || bytes > limits.chunkBytes - pendingBytes {
                chunks.append(pending)
                pending = []
                pendingBytes = 0
            }
            pending.append(.init(source: file, path: path, bytes: bytes))
            pendingBytes += bytes
        }
        if !pending.isEmpty { chunks.append(pending) }
        return chunks
    }

    private func withAccess<T>(_ url: URL, _ action: () throws -> T) rethrows -> T {
        let accessed = url.startAccessingSecurityScopedResource()
        defer { if accessed { url.stopAccessingSecurityScopedResource() } }
        return try action()
    }
}

public extension APIClient {
    func uploadImportFiles(_ batchID: RecordID, files: [ImportUploadFile], temporaryDirectory: URL,
                           didSendBytes: (@Sendable (Int64) -> Void)? = nil,
                           didUploadChunk: @Sendable (ImportUploadFilesView) async -> Void = { _ in }) async throws -> [ImportUploadFilesView] {
        let config = try await importConfig()
        let builder = MultipartFileBuilder(temporaryDirectory: temporaryDirectory, serverID: profile.id, limits: .init(config: config))
        return try await uploadImportFiles(batchID, files: files, builder: builder, didSendBytes: didSendBytes,
                                           didUploadChunk: didUploadChunk)
    }

    func uploadImportFiles(_ batchID: RecordID, files: [ImportUploadFile], builder: MultipartFileBuilder,
                           didSendBytes: (@Sendable (Int64) -> Void)? = nil,
                           didUploadChunk: @Sendable (ImportUploadFilesView) async -> Void = { _ in }) async throws -> [ImportUploadFilesView] {
        let path = try recordPath("/imports/uploads", batchID, "/files")
        let epoch = await auth.authEpoch
        let chunks = try await fileIO { try builder.chunks(for: files) }
        try validate(!chunks.isEmpty, "No supported import files")
        var results: [ImportUploadFilesView] = []
        var confirmedBytes: Int64 = 0
        for chunk in chunks {
            let request = try await prepare(.post, path)
            guard request.epoch == epoch else { throw DyVaultError.cancelled }
            let body = try await fileIO { try builder.build(chunk) }
            defer { body.remove() }
            guard await auth.authEpoch == epoch else { throw DyVaultError.cancelled }
            var urlRequest = request.request
            urlRequest.setValue(body.contentType, forHTTPHeaderField: "Content-Type")
            let delegate: ImportUploadDelegate? = didSendBytes.map {
                ImportUploadDelegate(confirmedBytes: confirmedBytes, sourceBytes: body.sourceBytes, progress: $0)
            }
            let (data, urlResponse) = try await network {
                try await sessions.media.upload(for: urlRequest, fromFile: body.url, delegate: delegate)
            }
            _ = try await response(urlResponse, data: data, prepared: request, accepting: [200])
            let result = try decode(ImportUploadFilesView.self, data)
            confirmedBytes += body.sourceBytes
            didSendBytes?(confirmedBytes)
            results.append(result)
            await didUploadChunk(result)
        }
        return results
    }
}

private final class ImportUploadDelegate: NSObject, URLSessionTaskDelegate, Sendable {
    let confirmedBytes: Int64
    let sourceBytes: Int64
    let progress: @Sendable (Int64) -> Void

    init(confirmedBytes: Int64, sourceBytes: Int64, progress: @escaping @Sendable (Int64) -> Void) {
        self.confirmedBytes = confirmedBytes
        self.sourceBytes = sourceBytes
        self.progress = progress
    }

    func urlSession(_ session: URLSession, task: URLSessionTask, didSendBodyData bytesSent: Int64,
                    totalBytesSent: Int64, totalBytesExpectedToSend: Int64) {
        guard totalBytesExpectedToSend > 0, totalBytesSent >= 0 else { return }
        let fraction = min(1, Double(totalBytesSent) / Double(totalBytesExpectedToSend))
        let estimate = Int64(exactly: (Double(sourceBytes) * fraction).rounded(.down)) ?? sourceBytes
        progress(confirmedBytes + min(sourceBytes, estimate))
    }

    func urlSession(_ session: URLSession, task: URLSessionTask, willPerformHTTPRedirection response: HTTPURLResponse,
                    newRequest request: URLRequest, completionHandler: @escaping @Sendable (URLRequest?) -> Void) {
        completionHandler(nil)
    }
}

private func fileIO<T: Sendable>(_ action: @escaping @Sendable () throws -> T) async throws -> T {
    let task = Task.detached(priority: .utility, operation: action)
    return try await withTaskCancellationHandler {
        try await task.value
    } onCancel: {
        task.cancel()
    }
}
