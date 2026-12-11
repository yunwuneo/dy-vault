import Foundation

public enum AuthMethod: String, Codable, Sendable, CaseIterable {
    case local, sessionCookie, apiKey
}

public struct ServerProfile: Identifiable, Codable, Equatable, Sendable {
    public let id: UUID
    public var name: String
    public var baseURL: URL
    public var authMethod: AuthMethod
    public var allowInsecurePublicHTTP: Bool
    public var lastKnownServerVersion: String?
    public var lastKnownAuthMode: AuthMode?
    public var apiKeyPrefixHint: String?
    public var sessionExpiresAtHint: Date?
    public let createdAt: Date
    public var updatedAt: Date
    public var lastConnectedAt: Date?

    public init(id: UUID = UUID(), name: String, address: String, authMethod: AuthMethod = .local,
                allowInsecurePublicHTTP: Bool = false, now: Date = Date()) throws {
        self.id = id
        self.name = name
        baseURL = try ServerURLValidator.normalize(address, allowInsecurePublicHTTP: allowInsecurePublicHTTP).baseURL
        self.authMethod = authMethod
        self.allowInsecurePublicHTTP = allowInsecurePublicHTTP
        createdAt = now
        updatedAt = now
    }
}

public struct ServerRegistrySnapshot: Codable, Equatable, Sendable {
    public var schemaVersion = 1
    public var activeServerID: UUID?
    public var profiles: [ServerProfile]

    public init(activeServerID: UUID? = nil, profiles: [ServerProfile] = []) {
        self.activeServerID = activeServerID
        self.profiles = profiles
    }
}

public struct AppPaths: Sendable {
    public let applicationSupport: URL
    public let caches: URL
    public let temporary: URL

    public init(applicationSupport: URL, caches: URL, temporary: URL) {
        self.applicationSupport = applicationSupport
        self.caches = caches
        self.temporary = temporary
    }

    public static func live(bundleID: String) -> Self {
        let files = FileManager.default
        return .init(
            applicationSupport: files.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0]
                .appending(path: bundleID, directoryHint: .isDirectory),
            caches: files.urls(for: .cachesDirectory, in: .userDomainMask)[0],
            temporary: files.temporaryDirectory
        )
    }
}

public actor ServerProfileStore {
    private let directory: URL
    private var file: URL { directory.appending(path: "servers.json") }

    public init(paths: AppPaths) {
        directory = paths.applicationSupport
    }

    public func load() throws -> ServerRegistrySnapshot {
        let data: Data
        do {
            data = try Data(contentsOf: file)
        } catch CocoaError.fileReadNoSuchFile {
            return .init()
        }
        let snapshot = try APICoding.decoder().decode(ServerRegistrySnapshot.self, from: data)
        try validateSnapshot(snapshot)
        return snapshot
    }

    public func save(_ snapshot: ServerRegistrySnapshot) throws {
        try validateSnapshot(snapshot)
        try ProtectedFiles.createDirectory(directory)
        try ProtectedFiles.write(APICoding.encoder().encode(snapshot), to: file)
    }

    private func validateSnapshot(_ snapshot: ServerRegistrySnapshot) throws {
        let ids = Set(snapshot.profiles.map(\.id))
        try validate(snapshot.schemaVersion == 1 && ids.count == snapshot.profiles.count
                     && (snapshot.activeServerID.map(ids.contains) ?? true), "Invalid server registry")
        for profile in snapshot.profiles {
            if let hint = profile.apiKeyPrefixHint {
                try validate(hint.range(of: #"\Adyv_[A-Za-z0-9_-]{4}\z"#, options: .regularExpression) != nil,
                             "Invalid API key prefix hint")
            }
            let normalized = try ServerURLValidator.normalize(profile.baseURL.absoluteString,
                allowInsecurePublicHTTP: profile.allowInsecurePublicHTTP)
            try validate(normalized.baseURL == profile.baseURL, "Server URL must be normalized")
        }
    }
}

enum ProtectedFiles {
    static func createDirectory(_ url: URL) throws {
        let files = FileManager.default
        try files.createDirectory(at: url, withIntermediateDirectories: true,
                                  attributes: [.posixPermissions: 0o700])
        try files.setAttributes([.posixPermissions: 0o700], ofItemAtPath: url.path)
    }

    static func write(_ data: Data, to url: URL) throws {
        let temporary = url.deletingLastPathComponent().appending(path: UUID().uuidString + ".tmp")
        let files = FileManager.default
        guard files.createFile(atPath: temporary.path, contents: nil, attributes: [.posixPermissions: 0o600]) else {
            throw CocoaError(.fileWriteUnknown)
        }
        defer { try? files.removeItem(at: temporary) }
        #if os(iOS)
        try files.setAttributes([.protectionKey: FileProtectionType.completeUntilFirstUserAuthentication],
                                ofItemAtPath: temporary.path)
        #endif
        try data.write(to: temporary)
        if rename(temporary.path, url.path) != 0 {
            throw POSIXError(POSIXErrorCode(rawValue: errno) ?? .EIO)
        }
    }
}
