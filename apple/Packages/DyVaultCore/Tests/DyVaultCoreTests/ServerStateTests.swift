import Foundation
import Testing
@testable import DyVaultCore

@Test @MainActor func serverRegistrySavesEditsAndRestoresActiveProfile() async throws {
    let paths = try testPaths()
    defer { try? FileManager.default.removeItem(at: paths.temporary) }
    let secrets = InMemorySecretStore()
    let app = VaultAppState(paths: paths, secrets: secrets)
    let first = try testProfile()
    var second = try testProfile(.apiKey)
    try await app.restore()
    #expect(app.registry.profiles.isEmpty)
    try await app.saveProfile(first)
    try await app.saveProfile(second)
    #expect(app.registry.profiles.map(\.id) == [first.id, second.id])
    #expect(app.session == nil)

    try await app.select(first.id)
    let original = try #require(app.session)
    original.selectedAccountID = 42
    second.name = "Renamed inactive server"
    try await app.saveProfile(second)
    var renamed = first
    renamed.name = "Renamed active server"
    try await app.saveProfile(renamed)
    #expect(app.session === original)
    #expect(original.profile.name == renamed.name)
    #expect(original.selectedAccountID == 42)
    await #expect(throws: DyVaultError.self) { try await app.select(UUID()) }

    let restored = VaultAppState(paths: paths, secrets: secrets)
    try await restored.restore()
    #expect(restored.registry.activeServerID == first.id)
    #expect(restored.registry.profiles.map(\.name) == [renamed.name, second.name])
    #expect(restored.session?.profile.name == renamed.name)
    #expect(restored.session?.selectedAccountID == nil)

    try await app.deleteServer(second.id)
    #expect(app.registry.profiles.map(\.id) == [first.id])
    #expect(app.session === original)
    try await restored.select(nil)
    try await app.select(nil)
}

@Test @MainActor func verifiedSwitchAndDeleteIsolateCredentialsCachesAndAccountScope() async throws {
    let paths = try testPaths()
    defer { try? FileManager.default.removeItem(at: paths.temporary) }
    let secrets = InMemorySecretStore()
    let app = VaultAppState(paths: paths, secrets: secrets, protocolClasses: [MockURLProtocol.self])
    let first = try testProfile(.apiKey)
    let second = try testProfile(.apiKey)
    let staged = InMemorySecretStore()
    let firstKey = Data("dyv_fixture_first".utf8)
    let secondKey = Data("dyv_fixture_second".utf8)
    await staged.write(firstKey, kind: .apiKey, serverID: first.id)
    try await app.activateVerifiedProfile(first, from: staged)
    let original = try #require(app.session)
    original.selectedAccountID = 42
    let saved = app.registry

    try await app.saveProfile(second)
    let registryWithUnverifiedServer = app.registry
    await #expect(throws: DyVaultError.missingSavedCredential) { try await app.select(second.id) }
    #expect(app.registry == registryWithUnverifiedServer && app.session === original)
    try await app.deleteServer(second.id)
    await #expect(throws: DyVaultError.missingSavedCredential) { try await app.activateVerifiedProfile(second, from: staged) }
    #expect(app.registry == saved)
    #expect(app.session === original)
    #expect(original.selectedAccountID == 42)
    #expect(try await original.api.auth.credentials(for: first.baseURL).headers == ["Authorization": "Bearer dyv_fixture_first"])
    #expect(await secrets.read(.apiKey, serverID: second.id) == nil)

    await staged.write(secondKey, kind: .apiKey, serverID: second.id)
    try await app.activateVerifiedProfile(second, from: staged)
    let active = try #require(app.session)
    #expect(active !== original)
    #expect(app.registry.activeServerID == second.id)
    #expect(active.profile.lastConnectedAt != nil)
    #expect(active.selectedAccountID == nil)
    await #expect(throws: DyVaultError.cancelled) { try await original.api.auth.credentials(for: first.baseURL) }
    #expect(try await active.api.auth.credentials(for: second.baseURL).headers == ["Authorization": "Bearer dyv_fixture_second"])
    #expect(try await active.api.auth.credentials(for: first.baseURL).headers.isEmpty)

    let firstCache = AuthenticatedImageCache.directory(for: first.id, paths: paths)
    let secondCache = AuthenticatedImageCache.directory(for: second.id, paths: paths)
    let secondExports = MediaDownloadService.directory(for: second.id, paths: paths)
    for directory in [firstCache, secondCache, secondExports] {
        try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
        try Data([1]).write(to: directory.appending(path: "fixture"))
    }
    let formerCookie = Data("test cookie entry".utf8)
    await secrets.write(formerCookie, kind: .session, serverID: second.id)
    active.selectedAccountID = 99
    try await app.deleteServer(second.id)
    #expect(app.registry.activeServerID == nil)
    #expect(app.session == nil)
    #expect(active.selectedAccountID == nil)
    #expect(await secrets.read(.apiKey, serverID: second.id) == nil)
    #expect(await secrets.read(.session, serverID: second.id) == nil)
    #expect(await secrets.read(.apiKey, serverID: first.id) == firstKey)
    #expect(!FileManager.default.fileExists(atPath: secondCache.path))
    #expect(!FileManager.default.fileExists(atPath: secondExports.path))
    #expect(FileManager.default.fileExists(atPath: firstCache.path))
    try await app.restore()
    #expect(app.registry.profiles.map(\.id) == [first.id])
    #expect(app.session == nil)
    try await app.select(first.id)
    #expect(app.session?.selectedAccountID == nil)
    try await app.select(nil)
}

@Test @MainActor func failedVerifiedProfileWriteRestoresPreviousCredentialAndAccount() async throws {
    let paths = try testPaths()
    defer { try? FileManager.default.removeItem(at: paths.temporary) }
    let secrets = InMemorySecretStore()
    let app = VaultAppState(paths: paths, secrets: secrets)
    let staged = InMemorySecretStore()
    let profile = try testProfile(.apiKey)
    let oldKey = Data("dyv_fixture_original".utf8)
    await staged.write(oldKey, kind: .apiKey, serverID: profile.id)
    try await app.activateVerifiedProfile(profile, from: staged)
    let original = try #require(app.session)
    original.selectedAccountID = 8
    let saved = app.registry

    var invalid = profile
    invalid.apiKeyPrefixHint = "invalid"
    await staged.write(Data("dyv_fixture_replacement".utf8), kind: .apiKey, serverID: profile.id)
    await #expect(throws: DyVaultError.self) { try await app.activateVerifiedProfile(invalid, from: staged) }
    #expect(app.registry == saved)
    #expect(await secrets.read(.apiKey, serverID: profile.id) == oldKey)
    let restored = try #require(app.session)
    #expect(restored.selectedAccountID == 8)
    #expect(try await restored.api.auth.credentials(for: profile.baseURL).headers == ["Authorization": "Bearer dyv_fixture_original"])
    try await app.select(nil)
}

@Test @MainActor func profileSubpathChangeClearsCookiesAndPerServerCaches() async throws {
    let paths = try testPaths()
    defer { try? FileManager.default.removeItem(at: paths.temporary) }
    let profile = try testProfile(.sessionCookie)
    let secrets = InMemorySecretStore()
    let app = VaultAppState(paths: paths, secrets: secrets, protocolClasses: [MockURLProtocol.self])
    let mock = MockHTTP { request in
        if request.url?.path.hasSuffix("/auth/login") == true {
            return .json(#"{"auth_mode":"password","authenticated":true}"#,
                         headers: ["Set-Cookie": "dy_vault_session=fixture; Path=/vault; HttpOnly"])
        }
        if request.url?.path.hasSuffix("/auth/logout") == true { return .init(status: 204) }
        return .json(#"{"auth_mode":"password","authenticated":true}"#)
    }
    MockURLProtocol.register(mock, for: profile.baseURL)
    defer { MockURLProtocol.unregister(profile.baseURL) }
    try await app.restore()
    try await app.saveProfile(profile)
    try await app.select(profile.id)
    let session = try #require(app.session)
    _ = try await session.login(password: "fixture")

    let imageDirectory = AuthenticatedImageCache.directory(for: profile.id, paths: paths)
    let exportDirectory = MediaDownloadService.directory(for: profile.id, paths: paths)
    for directory in [imageDirectory, exportDirectory] {
        try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
        try Data([1]).write(to: directory.appending(path: "fixture"))
    }
    var changed = profile
    changed.baseURL = try ServerURLValidator.normalize("https://\(profile.baseURL.host()!)/vault-b").baseURL
    try await app.saveProfile(changed)

    #expect(app.session?.profile.baseURL == changed.baseURL)
    #expect(await secrets.read(.session, serverID: profile.id) == nil)
    #expect(!FileManager.default.fileExists(atPath: imageDirectory.path))
    #expect(!FileManager.default.fileExists(atPath: exportDirectory.path))
}

@Test @MainActor func sameAddressReloginRevokesOnlyRetiredSession() async throws {
    let paths = try testPaths()
    defer { try? FileManager.default.removeItem(at: paths.temporary) }
    let profile = try testProfile(.sessionCookie)
    let origin = try CanonicalOrigin(url: profile.baseURL)
    let secrets = InMemorySecretStore()
    let staged = InMemorySecretStore()
    let app = VaultAppState(paths: paths, secrets: secrets, protocolClasses: [MockURLProtocol.self])
    let mock = MockHTTP { _ in .init(status: 204) }
    MockURLProtocol.register(mock, for: profile.baseURL)
    defer { MockURLProtocol.unregister(profile.baseURL) }

    let oldJar = SessionCookieJar(serverID: profile.id, origin: origin, secrets: staged)
    _ = try await oldJar.capture("dy_vault_session=retired; Path=/vault", from: profile.baseURL, required: true)
    try await app.activateVerifiedProfile(profile, from: staged)
    let newJar = SessionCookieJar(serverID: profile.id, origin: origin, secrets: staged)
    _ = try await newJar.capture("dy_vault_session=current; Path=/vault", from: profile.baseURL, required: true)
    try await app.activateVerifiedProfile(profile, from: staged)

    #expect(await eventual { mock.requests.contains { $0.url?.path == "/vault/api/v1/auth/logout" } })
    #expect(mock.requests.map { $0.value(forHTTPHeaderField: "Cookie") } == ["dy_vault_session=retired"])
    let session = try #require(app.session)
    let snapshot = try await session.api.auth.credentials(for: profile.baseURL)
    #expect(snapshot.headers["Cookie"] == "dy_vault_session=current")
    await session.teardown()
}

@Test @MainActor func startupAndServerRemovalSweepTemporaryImports() async throws {
    let paths = try testPaths()
    defer { try? FileManager.default.removeItem(at: paths.temporary) }
    let app = VaultAppState(paths: paths, secrets: InMemorySecretStore())
    let profile = try testProfile()
    let other = try testProfile()
    let upload = MultipartFileBuilder.directory(for: profile.id, in: paths.temporary)
    let otherUpload = MultipartFileBuilder.directory(for: other.id, in: paths.temporary)
    let orphanPhoto = try ImportFileAccess.makePhotoDirectory(in: paths.temporary)
    try FileManager.default.createDirectory(at: upload, withIntermediateDirectories: true)
    try await app.restore()
    #expect(!FileManager.default.fileExists(atPath: upload.path))
    #expect(!FileManager.default.fileExists(atPath: orphanPhoto.path))

    try await app.saveProfile(profile)
    try await app.saveProfile(other)
    let recentPhoto = try ImportFileAccess.makePhotoDirectory(for: profile.id, in: paths.temporary)
    for directory in [upload, otherUpload] {
        try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
    }
    try await app.deleteServer(profile.id)
    #expect(!FileManager.default.fileExists(atPath: upload.path))
    #expect(!FileManager.default.fileExists(atPath: recentPhoto.path))
    #expect(FileManager.default.fileExists(atPath: otherUpload.path))
}

@Test @MainActor func probeSynchronizesUnauthenticatedAndModeChangedStatesAndClearsPrivateFiles() async throws {
    let paths = try testPaths()
    defer { try? FileManager.default.removeItem(at: paths.temporary) }
    let profile = try testProfile(.sessionCookie)
    let secrets = InMemorySecretStore()
    let mock = MockHTTP { request in
        if request.url?.path.hasSuffix("/auth/login") == true {
            return .json(#"{"auth_mode":"password","authenticated":true}"#,
                         headers: ["Set-Cookie": "dy_vault_session=fixture; Path=/vault; HttpOnly"])
        }
        if request.url?.path.hasSuffix("/system/health") == true {
            return .json(#"{"status":"ok","version":"0.1.0","auth_mode":"password"}"#)
        }
        return .json(#"{"auth_mode":"password","authenticated":false}"#)
    }
    MockURLProtocol.register(mock, for: profile.baseURL)
    defer { MockURLProtocol.unregister(profile.baseURL) }
    let session = try VaultSession(profile: profile, paths: paths, secrets: secrets,
                                   protocolClasses: [MockURLProtocol.self])
    _ = try await session.login(password: "fixture")
    let imageDirectory = AuthenticatedImageCache.directory(for: profile.id, paths: paths)
    let exportDirectory = MediaDownloadService.directory(for: profile.id, paths: paths)
    for directory in [imageDirectory, exportDirectory] {
        try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
        try Data([1]).write(to: directory.appending(path: "fixture"))
    }
    let view = try await session.probe()
    #expect(view?.authenticated == false)
    #expect(session.authState == .unauthenticated(.sessionExpired))
    #expect(!session.capabilities.canManageApiKeys)
    #expect(await secrets.read(.session, serverID: profile.id) == nil)
    #expect(!FileManager.default.fileExists(atPath: imageDirectory.path))
    #expect(!FileManager.default.fileExists(atPath: exportDirectory.path))
    await session.teardown()

    let modeProfile = try testProfile(.sessionCookie)
    let modeOrigin = try CanonicalOrigin(url: modeProfile.baseURL)
    let jar = SessionCookieJar(serverID: modeProfile.id, origin: modeOrigin, secrets: secrets)
    _ = try await jar.capture("dy_vault_session=oldmode; Path=/vault", from: modeProfile.baseURL, required: true)
    let modeImageDirectory = AuthenticatedImageCache.directory(for: modeProfile.id, paths: paths)
    let modeExportDirectory = MediaDownloadService.directory(for: modeProfile.id, paths: paths)
    for directory in [modeImageDirectory, modeExportDirectory] {
        try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
    }
    let modeMock = MockHTTP { _ in
        .json(#"{"status":"ok","version":"0.1.0","auth_mode":"local"}"#)
    }
    MockURLProtocol.register(modeMock, for: modeProfile.baseURL)
    defer { MockURLProtocol.unregister(modeProfile.baseURL) }
    let modeSession = try VaultSession(profile: modeProfile, paths: paths, secrets: secrets,
                                       protocolClasses: [MockURLProtocol.self])
    #expect(try await modeSession.probe() == nil)
    #expect(modeSession.authState == .unauthenticated(.modeChanged))
    #expect(modeSession.authView == nil)
    #expect(await modeSession.api.auth.state == modeSession.authState)
    #expect(await secrets.read(.session, serverID: modeProfile.id) == nil)
    #expect(!FileManager.default.fileExists(atPath: modeImageDirectory.path))
    #expect(!FileManager.default.fileExists(atPath: modeExportDirectory.path))
    #expect(modeMock.requests.map { $0.url?.path } == ["/vault/api/v1/system/health"])
    await modeSession.teardown()
}

@Test @MainActor func loginAfterModeChangedClearsStaleHealthAndRestoresCapabilities() async throws {
    let paths = try testPaths()
    defer { try? FileManager.default.removeItem(at: paths.temporary) }
    let profile = try testProfile(.sessionCookie)
    let secrets = InMemorySecretStore()
    let mock = MockHTTP { request in
        if request.url?.path.hasSuffix("/system/health") == true {
            return .json(#"{"status":"ok","version":"0.1.0","auth_mode":"local"}"#)
        }
        return .json(#"{"auth_mode":"password","authenticated":true}"#,
                     headers: ["Set-Cookie": "dy_vault_session=recovered; Path=/vault; HttpOnly"])
    }
    MockURLProtocol.register(mock, for: profile.baseURL)
    defer { MockURLProtocol.unregister(profile.baseURL) }
    let session = try VaultSession(profile: profile, paths: paths, secrets: secrets,
                                   protocolClasses: [MockURLProtocol.self])
    #expect(try await session.probe() == nil)
    #expect(session.modeChanged)
    #expect(session.authState == .unauthenticated(.modeChanged))
    _ = try await session.login(password: "fixture")
    #expect(!session.modeChanged)
    #expect(session.authState == .authenticated)
    #expect(session.capabilities.canManageApiKeys)
    await session.teardown()
}
