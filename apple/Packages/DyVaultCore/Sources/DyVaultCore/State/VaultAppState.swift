import Foundation
import Observation

@MainActor @Observable
public final class VaultAppState {
    public private(set) var registry = ServerRegistrySnapshot()
    public private(set) var session: VaultSession?
    public private(set) var isUpdating = false

    private let paths: AppPaths
    private let store: ServerProfileStore
    private let secrets: any SecretStore
    private let protocolClasses: [AnyClass]?
    private var cleanedTemporaryFiles = false

    public convenience init(bundleID: String = Bundle.main.bundleIdentifier ?? "com.dyvault.app") {
        self.init(paths: .live(bundleID: bundleID), secrets: KeychainSecretStore(bundleID: bundleID))
    }

    public init(paths: AppPaths, secrets: any SecretStore, protocolClasses: [AnyClass]? = nil) {
        self.paths = paths
        self.secrets = secrets
        self.protocolClasses = protocolClasses
        self.store = ServerProfileStore(paths: paths)
    }

    public func restore() async throws {
        try beginUpdate()
        defer { isUpdating = false }
        if !cleanedTemporaryFiles {
            ImportFileAccess.cleanOrphans(in: paths.temporary)
            cleanedTemporaryFiles = true
        }
        let saved = try await store.load()
        let selected = try makeSession(saved.profiles.first { $0.id == saved.activeServerID })
        await session?.teardown()
        registry = saved
        session = selected
    }

    public func select(_ id: UUID?) async throws {
        try beginUpdate()
        defer { isUpdating = false }
        if id == registry.activeServerID && session?.profile.id == id { return }
        let profile = registry.profiles.first { $0.id == id }
        try validate(id == nil || profile != nil, "Unknown server profile")
        var updated = registry
        updated.activeServerID = id
        let selected = try makeSession(profile)
        if session != nil, let selected, selected.profile.authMethod != .local {
            let request = try await selected.api.prepare(.get, "/auth/me").request
            let header = selected.profile.authMethod == .apiKey ? "Authorization" : "Cookie"
            guard request.value(forHTTPHeaderField: header) != nil else { throw DyVaultError.missingSavedCredential }
        }
        try await store.save(updated)
        await session?.teardown()
        registry = updated
        session = selected
    }

    /// Commit credentials from a successful, isolated connection attempt and rebuild the live session.
    public func activateVerifiedProfile(_ input: ServerProfile, from verifiedSecrets: InMemorySecretStore) async throws {
        try beginUpdate()
        defer { isUpdating = false }
        var profile = input
        profile.updatedAt = Date()
        profile.lastConnectedAt = profile.updatedAt
        let kind: SecretKind? = switch profile.authMethod {
        case .local: nil
        case .sessionCookie: .session
        case .apiKey: .apiKey
        }
        let credential = if let kind { await verifiedSecrets.read(kind, serverID: profile.id) } else { nil as Data? }
        guard kind == nil || credential != nil else { throw DyVaultError.missingSavedCredential }
        let selected = try makeSession(profile)
        var updated = registry
        let previous = updated.profiles.first { $0.id == profile.id }
        if let index = updated.profiles.firstIndex(where: { $0.id == profile.id }) {
            updated.profiles[index] = profile
        } else {
            updated.profiles.append(profile)
        }
        updated.activeServerID = profile.id

        let replacingActive = session?.profile.id == profile.id
        let previousAccountID = session?.selectedAccountID
        if replacingActive && previous?.baseURL == profile.baseURL { selected?.selectedAccountID = previousAccountID }
        let previousCookie = try await secrets.read(.session, serverID: profile.id)
        let previousKey = try await secrets.read(.apiKey, serverID: profile.id)
        if replacingActive { await session?.teardown() }
        do {
            if let previous, previous.baseURL != profile.baseURL { try removeCaches(serverID: profile.id) }
            if kind == .session, let credential { try await secrets.write(credential, kind: .session, serverID: profile.id) }
            else { try await secrets.delete(.session, serverID: profile.id) }
            if kind == .apiKey, let credential { try await secrets.write(credential, kind: .apiKey, serverID: profile.id) }
            else { try await secrets.delete(.apiKey, serverID: profile.id) }
            try await store.save(updated)
        } catch {
            for (kind, data) in [(SecretKind.session, previousCookie), (.apiKey, previousKey)] {
                if let data { try? await secrets.write(data, kind: kind, serverID: profile.id) }
                else { try? await secrets.delete(kind, serverID: profile.id) }
            }
            if replacingActive {
                session = try? makeSession(previous)
                session?.selectedAccountID = previousAccountID
            }
            throw error
        }
        if !replacingActive { await session?.teardown() }
        registry = updated
        session = selected
        if let previous, let previousCookie, previous.authMethod == .sessionCookie,
           previousCookie != credential {
            let retiredSecrets = InMemorySecretStore()
            let protocolClasses = protocolClasses
            Task {
                await retiredSecrets.write(previousCookie, kind: .session, serverID: previous.id)
                if let old = try? APIClient(profile: previous, secrets: retiredSecrets, protocolClasses: protocolClasses) {
                    defer { old.invalidate() }
                    try? await old.logout()
                }
            }
        }
    }

    public func saveProfile(_ input: ServerProfile) async throws {
        try beginUpdate()
        defer { isUpdating = false }
        var profile = input
        let normalized = try ServerURLValidator.normalize(profile.baseURL.absoluteString,
            allowInsecurePublicHTTP: profile.allowInsecurePublicHTTP)
        profile.baseURL = normalized.baseURL
        profile.updatedAt = Date()
        var updated = registry
        let existing = updated.profiles.first { $0.id == profile.id }
        if let existing {
            let addressChanged = existing.baseURL != profile.baseURL
            let methodChanged = existing.authMethod != profile.authMethod
            if addressChanged || methodChanged {
                if session?.profile.id == profile.id {
                    await session?.teardown()
                    session = nil
                }
                await revokeIfPossible(existing)
                try await secrets.delete(.session, serverID: profile.id)
                profile.sessionExpiresAtHint = nil
                if addressChanged || profile.authMethod != .apiKey {
                    try await secrets.delete(.apiKey, serverID: profile.id)
                    profile.apiKeyPrefixHint = nil
                }
                if addressChanged { try removeCaches(serverID: profile.id) }
                if addressChanged {
                    profile.lastKnownAuthMode = nil
                    profile.lastKnownServerVersion = nil
                    profile.lastConnectedAt = nil
                }
            }
        }
        if let index = updated.profiles.firstIndex(where: { $0.id == profile.id }) {
            updated.profiles[index] = profile
        } else {
            updated.profiles.append(profile)
        }
        let replace = updated.activeServerID == profile.id && session == nil
        let selected = replace ? try makeSession(profile) : nil
        try await store.save(updated)
        registry = updated
        if replace { session = selected }
        else if session?.profile.id == profile.id { session?.profile = profile }
    }

    public func deleteServer(_ id: UUID) async throws {
        try beginUpdate()
        defer { isUpdating = false }
        guard registry.profiles.contains(where: { $0.id == id }) else { return }
        defer { ImportFileAccess.clearTemporaryFiles(for: id, in: paths.temporary) }
        if session?.profile.id == id {
            await session?.teardown()
            session = nil
        }
        try await secrets.delete(.session, serverID: id)
        try await secrets.delete(.apiKey, serverID: id)
        try removeCaches(serverID: id)
        var updated = registry
        updated.profiles.removeAll { $0.id == id }
        if updated.activeServerID == id { updated.activeServerID = nil }
        try await store.save(updated)
        registry = updated
    }

    private func makeSession(_ profile: ServerProfile?) throws -> VaultSession? {
        try profile.map { try VaultSession(profile: $0, paths: paths, secrets: secrets, protocolClasses: protocolClasses) }
    }

    private func beginUpdate() throws {
        try validate(!isUpdating, "A server registry update is already running")
        isUpdating = true
    }

    private func revokeIfPossible(_ profile: ServerProfile) async {
        guard profile.authMethod == .sessionCookie else { return }
        // A separate client keeps the previous profile's origin and cookie bound during best-effort revocation.
        if let old = try? APIClient(profile: profile, secrets: secrets, protocolClasses: protocolClasses) {
            defer { old.invalidate() }
            try? await old.logout()
        }
    }

    private func removeCaches(serverID: UUID) throws {
        let imageDirectory = AuthenticatedImageCache.directory(for: serverID, paths: paths)
        let exportDirectory = MediaDownloadService.directory(for: serverID, paths: paths)
        for directory in [imageDirectory, exportDirectory] {
            do { try FileManager.default.removeItem(at: directory) }
            catch CocoaError.fileNoSuchFile {}
            catch CocoaError.fileReadNoSuchFile {}
        }
    }
}
