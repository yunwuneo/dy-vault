import Foundation
import Testing
@testable import DyVaultCore

private actor GatedSecretStore: SecretStore {
    private var values: [String: Data] = [:]
    private var writeWaiter: CheckedContinuation<Void, Never>?
    private var writeStarted = false

    func read(_ kind: SecretKind, serverID: UUID) -> Data? { values[kind.account(serverID: serverID)] }

    func write(_ data: Data, kind: SecretKind, serverID: UUID) async {
        if case .apiKey = kind {
            writeStarted = true
            await withCheckedContinuation { writeWaiter = $0 }
        }
        values[kind.account(serverID: serverID)] = data
    }

    func delete(_ kind: SecretKind, serverID: UUID) { values.removeValue(forKey: kind.account(serverID: serverID)) }
    var isWriting: Bool { writeStarted }
    func resumeWrite() { writeWaiter?.resume(); writeWaiter = nil }
}

@Test func credentialsWaitForCredentialMutationAndUseNewEpoch() async throws {
    let profile = try testProfile(.apiKey)
    let secrets = GatedSecretStore()
    let auth = AuthCoordinator(serverID: profile.id, origin: try CanonicalOrigin(url: profile.baseURL),
                               method: .apiKey, secrets: secrets)
    let writing = Task { try await auth.installAPIKey("dyv_after_mutation") }
    #expect(await eventual { await secrets.isWriting })
    let credentials = Task { try await auth.credentials(for: profile.baseURL) }
    await Task.yield()
    await secrets.resumeWrite()
    try await writing.value
    let snapshot = try await credentials.value
    let epoch = await auth.authEpoch
    #expect(snapshot.epoch == epoch)
    #expect(snapshot.headers["Authorization"] == "Bearer dyv_after_mutation")
    await auth.close()
}

@Test func canonicalOriginAndReverseProxy() throws {
    #expect(try ServerURLValidator.normalize(" HTTPS://BÜCHER.example.:443/vault/ ").baseURL.absoluteString
            == "https://xn--bcher-kva.example/vault")
    #expect(try ServerURLValidator.normalize("http://[0:0:0:0:0:0:0:1]:80/vault").origin.headerValue == "http://[::1]")
    #expect(try ServerURLValidator.normalize("http://[::ffff:127.0.0.1]:8080").origin.headerValue == "http://[::ffff:7f00:1]:8080")
    #expect(try ServerURLValidator.normalize("http://100.64.0.1:8080").httpScope == .privateOrLocal)
    for malformed in ["http://[fe80::1%25en0]", "http://a@localhost", "http://localhost:", "http://localhost:0",
                      "http://localhost:65536", "http://localhost\\example", "http://localhost/vault%2fapi",
                      "http://localhost/vault/%2e%2e", "https://example.org?", "https://example.org#"] {
        #expect(throws: DyVaultError.self) { try ServerURLValidator.normalize(malformed) }
    }
    #expect(throws: DyVaultError.insecurePublicHTTPBlocked) {
        try ServerURLValidator.normalize("http://archive.example.org")
    }
    #expect(try ServerURLValidator.normalize("http://archive.example.org", allowInsecurePublicHTTP: true).httpScope == .publicNetwork)
}

@Test func threeAuthenticationModesAndOrigin() async throws {
    let local = try testProfile(.local)
    let session = try testProfile(.sessionCookie)
    let bearer = try testProfile(.apiKey)
    let secrets = InMemorySecretStore()
    let authViewJSON = #"{"auth_mode":"password","authenticated":true}"#
    let mock = MockHTTP { request in
        if request.url?.path.hasSuffix("/auth/login") == true {
            return .json(authViewJSON, headers: ["Set-Cookie": "dy_vault_session=example-value; Path=/vault; HttpOnly"])
        }
        if request.url?.path.hasSuffix("/auth/logout") == true { return .init(status: 204) }
        return .json(authViewJSON)
    }
    for profile in [local, session, bearer] { MockURLProtocol.register(mock, for: profile.baseURL) }
    defer { for profile in [local, session, bearer] { MockURLProtocol.unregister(profile.baseURL) } }
    let localAPI = try APIClient(profile: local, secrets: secrets, protocolClasses: [MockURLProtocol.self])
    let imports = try await localAPI.prepare(.post, "/imports/uploads")
    let regular = try await localAPI.prepare(.post, "/jobs/trigger")
    for fixture in [imports, regular] {
        #expect(fixture.request.value(forHTTPHeaderField: "Origin") == localAPI.origin.headerValue)
        #expect(fixture.request.value(forHTTPHeaderField: "Cookie") == nil)
        #expect(fixture.request.value(forHTTPHeaderField: "Authorization") == nil)
    }
    try await localAPI.logout()
    let sessionAPI = try APIClient(profile: session, secrets: secrets, protocolClasses: [MockURLProtocol.self])
    _ = try await sessionAPI.login(.init(password: "sample"))
    let restored = try APIClient(profile: session, secrets: secrets, protocolClasses: [MockURLProtocol.self])
    _ = try await restored.authMe()
    #expect(mock.requests.last?.value(forHTTPHeaderField: "Cookie") == "dy_vault_session=example-value")
    #expect(mock.requests.last?.value(forHTTPHeaderField: "Origin") == nil)
    #expect(mock.requests.first?.value(forHTTPHeaderField: "Origin") == localAPI.origin.headerValue)
    #expect(mock.requests.dropFirst().first?.value(forHTTPHeaderField: "Origin") == sessionAPI.origin.headerValue)
    let bearerAPI = try APIClient(profile: bearer, secrets: secrets, protocolClasses: [MockURLProtocol.self])
    await secrets.write(Data("stale".utf8), kind: .session, serverID: bearer.id)
    await #expect(throws: DyVaultError.invalidAPIKeyFormat) { try await bearerAPI.auth.installAPIKey("other") }
    try await bearerAPI.auth.installAPIKey("dyv_example")
    let request = try await bearerAPI.prepare(.post, "/imports/uploads")
    #expect(request.request.value(forHTTPHeaderField: "Authorization") == "Bearer dyv_example")
    #expect(request.request.value(forHTTPHeaderField: "Cookie") == nil)
    #expect(request.request.value(forHTTPHeaderField: "Origin") == nil)
    let caps = ServerCapabilities.resolve(authMode: .password, method: .apiKey, authenticated: true)
    #expect(!caps.canManageNotificationChannels && !caps.canManageApiKeys && caps.canViewApiKeys)
}

@Test func secureSessionCookieRejectedOnHTTP() async throws {
    let profile = try testProfile(.sessionCookie, scheme: "http")
    let secrets = InMemorySecretStore()
    let mock = MockHTTP { _ in
        .json(#"{"auth_mode":"password","authenticated":true}"#,
              headers: ["Set-Cookie": "dy_vault_session=fixture; Secure; HttpOnly; Path=/"])
    }
    MockURLProtocol.register(mock, for: profile.baseURL)
    defer { MockURLProtocol.unregister(profile.baseURL) }
    let client = try APIClient(profile: profile, secrets: secrets, protocolClasses: [MockURLProtocol.self])
    await #expect(throws: DyVaultError.secureCookieOverInsecureHTTP) {
        try await client.login(.init(password: "sample"))
    }
    #expect(await secrets.read(.session, serverID: profile.id) == nil)
}

@Test func loginRejectsSessionCookieOutsideServerSubpath() async throws {
    let profile = try testProfile(.sessionCookie)
    let secrets = InMemorySecretStore()
    let mock = MockHTTP { _ in
        .json(#"{"auth_mode":"password","authenticated":true}"#,
              headers: ["Set-Cookie": "dy_vault_session=fixture; Path=/other; HttpOnly"])
    }
    MockURLProtocol.register(mock, for: profile.baseURL)
    defer { MockURLProtocol.unregister(profile.baseURL) }
    let api = try APIClient(profile: profile, secrets: secrets, protocolClasses: [MockURLProtocol.self])
    await #expect(throws: DyVaultError.missingSessionCookie) {
        try await api.login(.init(password: "fixture"))
    }
    #expect(await secrets.read(.session, serverID: profile.id) == nil)
}

@Test @MainActor func cookiePortIsolationAndProfileCleanup() async throws {
    let old = try testProfile(.sessionCookie, port: 8080)
    let otherURL = try #require(URL(string: old.baseURL.absoluteString.replacingOccurrences(of: ":8080", with: ":8081")))
    let secure = try CanonicalOrigin(url: old.baseURL)
    let secrets = InMemorySecretStore()
    let jar = SessionCookieJar(serverID: old.id, origin: secure, secrets: secrets)
    _ = try await jar.capture("dy_vault_session=one; Path=/vault", from: old.baseURL, required: true)
    #expect(try await jar.cookieHeader(for: old.baseURL) == "dy_vault_session=one")
    #expect(try await jar.cookieHeader(for: otherURL) == nil)
    let other = SessionCookieJar(serverID: UUID(), origin: try CanonicalOrigin(url: otherURL), secrets: secrets)
    #expect(try await other.cookieHeader(for: otherURL) == nil)
    let paths = try testPaths()
    defer { try? FileManager.default.removeItem(at: paths.temporary) }
    let mock = MockHTTP { _ in .init(status: 204) }
    MockURLProtocol.register(mock, for: old.baseURL)
    defer { MockURLProtocol.unregister(old.baseURL) }
    let app = VaultAppState(paths: paths, secrets: secrets, protocolClasses: [MockURLProtocol.self])
    try await app.saveProfile(old)
    try await app.select(old.id)
    let firstInstance = app.session?.sessionInstanceID
    var edit = old
    edit.authMethod = .apiKey
    try await app.saveProfile(edit)
    #expect(mock.requests.last?.value(forHTTPHeaderField: "Cookie") == "dy_vault_session=one")
    #expect(await secrets.read(.session, serverID: old.id) == nil)
    #expect(app.session?.sessionInstanceID != firstInstance)
    let cache = AuthenticatedImageCache.directory(for: old.id, paths: paths)
    try FileManager.default.createDirectory(at: cache, withIntermediateDirectories: true)
    await secrets.write(Data("dyv_a".utf8), kind: .apiKey, serverID: old.id)
    edit.baseURL = otherURL
    try await app.saveProfile(edit)
    #expect(await secrets.read(.apiKey, serverID: old.id) == nil)
    #expect(!FileManager.default.fileExists(atPath: cache.path))
    await secrets.write(Data("dyv_b".utf8), kind: .apiKey, serverID: old.id)
    await secrets.write(Data("fixture".utf8), kind: .session, serverID: old.id)
    try await app.deleteServer(old.id)
    #expect(await secrets.read(.apiKey, serverID: old.id) == nil)
    #expect(await secrets.read(.session, serverID: old.id) == nil)
    #expect(try await ServerProfileStore(paths: paths).load().profiles.isEmpty)
}

@Test func redirectDeniedAndRateLimitPreserved() async throws {
    for location in ["/vault/redirect", "https://elsewhere.example/public", "https://elsewhere.example:8443/public"] {
        let profile = try testProfile(.apiKey)
        let mock = MockHTTP { _ in .init(status: 302, headers: ["Location": location]) }
        MockURLProtocol.register(mock, for: profile.baseURL)
        defer { MockURLProtocol.unregister(profile.baseURL) }
        let api = try APIClient(profile: profile, secrets: InMemorySecretStore(), protocolClasses: [MockURLProtocol.self])
        try await api.auth.installAPIKey("dyv_fixture")
        do {
            _ = try await api.stats()
            Issue.record("Unexpected follow of a redirect")
        } catch DyVaultError.unexpectedRedirect(let status, _) {
            #expect(status == 302)
        }
        #expect(mock.requests.count == 1)
    }
    let profile = try testProfile(.sessionCookie)
    let mock = MockHTTP { request in
        if request.url?.path.hasSuffix("/login") == true {
            return .json(#"{"error":{"code":"AUTH_RATE_LIMITED","message":"Slow down","details":{}}}"#,
                         status: 429, headers: ["Retry-After": "60"])
        }
        return .init(status: 401)
    }
    MockURLProtocol.register(mock, for: profile.baseURL)
    defer { MockURLProtocol.unregister(profile.baseURL) }
    let api = try APIClient(profile: profile, secrets: InMemorySecretStore(), protocolClasses: [MockURLProtocol.self])
    await #expect(throws: DyVaultError.api(status: 429, code: "AUTH_RATE_LIMITED", message: "Slow down", details: [:], retryAfter: 60)) {
        try await api.login(.init(password: "fixture"))
    }
    await #expect(throws: DyVaultError.self) { try await api.authMe() }
    #expect(await api.auth.authEpoch == 0)
    #expect(await api.auth.state == .unverified)
}

@Test func concurrentUnauthorizedOnlyExpiresOneEpoch() async throws {
    let profile = try testProfile(.apiKey)
    let mock = MockHTTP { _ in .init(status: 401, delay: .milliseconds(25)) }
    MockURLProtocol.register(mock, for: profile.baseURL)
    defer { MockURLProtocol.unregister(profile.baseURL) }
    let api = try APIClient(profile: profile, secrets: InMemorySecretStore(), protocolClasses: [MockURLProtocol.self])
    try await api.auth.installAPIKey("dyv_first")
    let initial = await api.auth.authEpoch
    await withTaskGroup(of: Void.self) { group in
        for _ in 0..<5 { group.addTask { _ = try? await api.stats() } }
    }
    #expect(await api.auth.authEpoch == initial + 1)
    #expect(await api.auth.state == .unauthenticated(.apiKeyRejected))
    try await api.auth.installAPIKey("dyv_second")
    await api.auth.handleUnauthorized(requestEpoch: initial, source: .media)
    #expect(await api.auth.state == .unverified)
    #expect(await api.auth.authEpoch == initial + 2)
}

@Test func redirectDelegateNeverReturnsForwardedRequest() throws {
    let session = URLSession(configuration: .ephemeral)
    defer { session.invalidateAndCancel() }
    let source = try #require(URL(string: "https://vault.example:8443/vault/api/v1/works"))
    let request = URLRequest(url: source)
    let task = session.dataTask(with: request)
    defer { task.cancel() }
    let redirect = RedirectGuardDelegate()
    for target in ["https://vault.example:8443/login", "https://vault.example:9443/login", "https://other.example/login"] {
        let response = try #require(HTTPURLResponse(url: source, statusCode: 302,
                                                    httpVersion: "HTTP/1.1", headerFields: ["Location": target]))
        var forwarded = URLRequest(url: try #require(URL(string: target)))
        forwarded.setValue("Bearer dyv_fixture", forHTTPHeaderField: "Authorization")
        forwarded.setValue("dy_vault_session=fixture", forHTTPHeaderField: "Cookie")
        redirect.urlSession(session, task: task, willPerformHTTPRedirection: response, newRequest: forwarded) {
            #expect($0 == nil)
        }
    }
}
