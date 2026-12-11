import Foundation

/// Keeps a picker URL accessible, or owns the temporary copy created for a photo export.
public final class ImportFileAccess: Sendable {
    private static let photoPrefix = "dy-vault-photo-"
    public let url: URL
    private let temporaryDirectory: URL?
    private let scoped: Bool

    public init(url: URL, temporaryDirectory: URL? = nil) {
        self.url = url
        self.temporaryDirectory = temporaryDirectory
        scoped = temporaryDirectory == nil && url.startAccessingSecurityScopedResource()
    }

    deinit {
        if scoped { url.stopAccessingSecurityScopedResource() }
        if let temporaryDirectory { try? FileManager.default.removeItem(at: temporaryDirectory) }
    }

    public static func makePhotoDirectory(for serverID: UUID? = nil, in temporary: URL) throws -> URL {
        let directory = if let serverID {
            photoRoot(for: serverID, in: temporary).appending(path: UUID().uuidString, directoryHint: .isDirectory)
        } else {
            temporary.appending(path: photoPrefix + UUID().uuidString, directoryHint: .isDirectory)
        }
        try ProtectedFiles.createDirectory(directory)
        return directory
    }

    public func movePhoto(to serverID: UUID, in temporary: URL) throws -> ImportFileAccess {
        guard let temporaryDirectory else { return self }
        let root = Self.photoRoot(for: serverID, in: temporary)
        try ProtectedFiles.createDirectory(root)
        let target = root.appending(path: UUID().uuidString, directoryHint: .isDirectory)
        try FileManager.default.moveItem(at: temporaryDirectory, to: target)
        return .init(url: target.appending(path: url.lastPathComponent), temporaryDirectory: target)
    }

    static func clearTemporaryFiles(for serverID: UUID, in temporary: URL) {
        try? FileManager.default.removeItem(at: MultipartFileBuilder.directory(for: serverID, in: temporary))
        try? FileManager.default.removeItem(at: photoRoot(for: serverID, in: temporary))
    }

    static func cleanOrphans(in temporary: URL) {
        let files = FileManager.default
        try? files.removeItem(at: MultipartFileBuilder.root(in: temporary))
        let entries = (try? files.contentsOfDirectory(at: temporary, includingPropertiesForKeys: nil)) ?? []
        for entry in entries where entry.lastPathComponent.hasPrefix(photoPrefix) {
            try? files.removeItem(at: entry)
        }
    }

    private static func photoRoot(for serverID: UUID, in temporary: URL) -> URL {
        temporary.appending(path: photoPrefix + serverID.uuidString.lowercased(), directoryHint: .isDirectory)
    }
}
