import AVFoundation
import Foundation
import Testing
@testable import DyVaultCore

@Test func downloadedNamesRejectNonMediaExtensions() throws {
    let json = assetFixture(9)
        .replacingOccurrences(of: #""stream_url""#,
                              with: #""rel_path":"works/9/video.mp4","mime_type":"video/mp4","download_url":"/api/v1/media/9/download","stream_url""#)
    let asset: AssetView = try fixture(json)
    let fallback = "9_\(asset.role.rawValue).mp4"
    for extensionName in ["command", "webloc", "html", "mp3", "mp4"] {
        let response = try #require(HTTPURLResponse(url: URL(string: "https://example.test")!, statusCode: 200,
            httpVersion: "HTTP/1.1", headerFields: [
                "Content-Type": "video/mp4", "Content-Disposition": "attachment; filename=\"archive.\(extensionName)\"",
            ]))
        let expected = extensionName == "mp4" ? "archive.mp4" : fallback
        #expect(MediaDownloadService.filename(for: asset, awemeID: "9", response: response) == expected)
    }
}

@Test @MainActor func droppingPlayerSlotClearsItemFromRetainedPlayer() async throws {
    let api = try APIClient(profile: testProfile(), secrets: InMemorySecretStore(), protocolClasses: [MockURLProtocol.self])
    let asset: AssetView = try fixture(assetFixture(1))
    let builder = try MediaStreamRequestBuilder(api: api)
    var slot: AVPlayerSlot? = AVPlayerSlot(builder: builder)
    let player = try #require(slot?.player)
    slot?.bind(workID: 1, asset: asset, authEpoch: 0)
    try #require(await eventual { player.currentItem != nil })
    slot = nil
    try #require(await eventual { player.currentItem == nil })
    #expect(player.rate == 0)
}

@Test @MainActor func codecURLAndAlbumAudioStrategies() throws {
    let resolver = try MediaURLResolver(baseURL: URL(string: "https://archive.example/vault")!)
    #expect(try resolver.resolve("/api/v1/media/9223372036854775807").path == "/vault/api/v1/media/9223372036854775807")
    for path in ["https://elsewhere.example/api/v1/media/1", "//elsewhere.example/api/v1/media/1",
                 "/api/v1/media/1/../2", "/api/v1/media/1?token=x", "/api/v1/media/9223372036854775808",
                 "/api/v1/media/01", "/api/v1/media/1%2fdownload", "/api/v1/media/1\n"] {
        #expect(throws: DyVaultError.invalidMediaPath) { try resolver.resolve(path) }
    }
    for name in ["bytevc2", "VVC", " h266 ", "vvc1", "vvi1"] {
        #expect(CodecCompatibility.check(codec: name, supports: { _ in false }) == .unsupportedVVC)
        #expect(CodecCompatibility.check(codec: name, allowOverride: true, supports: { _ in false }).canPlay)
    }
    #expect(GuardedMediaResourceLoader.resolveContentType(for: "audio/m4a") == "public.mpeg-4-audio")
    #expect(GuardedMediaResourceLoader.resolveContentType(for: "audio/x-m4a") == "public.mpeg-4-audio")
    #expect(GuardedMediaResourceLoader.resolveContentType(for: "audio/mp4") == "public.mpeg-4-audio")
    #expect(GuardedMediaResourceLoader.resolveContentType(for: "audio/mp3") == "public.mp3")
    #expect(GuardedMediaResourceLoader.resolveContentType(for: "audio/mpeg") == "public.mp3")
    #expect(GuardedMediaResourceLoader.resolveContentType(for: "application/x-unknown-dyvault") == nil)
    #expect(ContentDispositionParser.filename("attachment; filename*=UTF-8''..%2F%EF%BC%88a%EF%BC%89.jpg", fallback: "a.jpg") == "（a）.jpg")
    #expect(ContentDispositionParser.filename("attachment; filename=\"../\"", fallback: "9_video_primary.mp4") == "9_video_primary.mp4")
    let assets: [AssetView] = try [
        assetFixture(7, role: .livePhotoVideo, order: 1), assetFixture(5, role: .livePhotoVideo, order: 1),
        assetFixture(8, role: .imageSlide, order: 2), assetFixture(3, role: .imageSlide, order: 1),
        assetFixture(9, role: .audioBgm, valid: false), assetFixture(10, role: .audioBgm),
    ].map { try fixture($0) }
    let album = LiveAlbumMatcher.build(from: assets)
    #expect(album.slides.map(\.id) == [3, 8])
    #expect(album.slides.first?.liveVideo?.id == 5)
    #expect(album.slides.last?.liveVideo == nil)
    #expect(album.bgm?.id == 10)
    let audio = AlbumAudioCoordinator()
    for bgm in [false, true] {
        for live in [false, true] {
            for muted in [false, true] {
                for prefer in [false, true] {
                    audio.setBGMPlaying(bgm)
                    if live { audio.activateLive() } else { audio.deactivateLive() }
                    audio.preferLiveAudio(prefer)
                    audio.setGlobalMuted(muted)
                    #expect(!(audio.bgmAudible && audio.liveAudible))
                    if muted { #expect(!audio.bgmAudible && !audio.liveAudible) }
                    audio.slideChanged()
                    #expect(!audio.liveAudible)
                }
            }
        }
    }
}

@Test func mediaRequestHeadersAndHeadFailureMapping() async throws {
    let profile = try testProfile(.apiKey)
    let mock = MockHTTP { request in
        let status: Int
        switch request.url?.lastPathComponent {
        case "1": status = 404
        case "2": status = 409
        case "3": status = 416
        case "4": status = 302
        default: status = 200
        }
        return .init(status: status)
    }
    MockURLProtocol.register(mock, for: profile.baseURL)
    defer { MockURLProtocol.unregister(profile.baseURL) }
    let api = try APIClient(profile: profile, secrets: InMemorySecretStore(), protocolClasses: [MockURLProtocol.self])
    try await api.auth.installAPIKey("dyv_fixture")
    let builder = try MediaStreamRequestBuilder(api: api)
    let request = try await builder.request(path: "/api/v1/media/1")
    #expect(request.headers == ["Authorization": "Bearer dyv_fixture"])
    let failures: [MediaPlaybackFailure] = [.missingFile, .assetNotReady, .restartFromBeginning, .redirect, .decodeFailed]
    for (index, expected) in failures.enumerated() {
        #expect(await builder.diagnoseFailure(assetID: Int64(index + 1), assetEpoch: request.authEpoch) == expected)
    }
    #expect(mock.requests.allSatisfy { $0.httpMethod == "HEAD" && $0.value(forHTTPHeaderField: "Cookie") == nil })
}

private let png = Data(base64Encoded: "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR4nGP4b9zxHwAGqQK6Cdm//AAAAABJRU5ErkJggg==")!

private let replacementPNG = Data(base64Encoded: "iVBORw0KGgoAAAANSUhEUgAAAAEAAAACCAYAAACZgbYnAAAADklEQVR4nGNg+A+EIAIAEfgD/eWkY78AAAAASUVORK5CYII=")!

@Test func imageCacheETagFreshnessAndServerIsolation() async throws {
    let clock = TestClock()
    let profile = try testProfile(.apiKey)
    let secondProfile = try testProfile(.local)
    let start = clock.provider.now()
    let mock = MockHTTP { request in
        if request.url?.lastPathComponent == "2" { return .init(status: 401) }
        if request.value(forHTTPHeaderField: "If-None-Match") == "\"v1\"" {
            if clock.provider.now().timeIntervalSince(start) > 5 {
                return .init(headers: ["Content-Type": "image/png", "Cache-Control": "max-age=10", "ETag": "\"v2\""],
                             body: replacementPNG)
            }
            return .init(status: 304, headers: ["Cache-Control": "private, max-age=2"])
        }
        return .init(headers: ["Content-Type": "image/png", "Cache-Control": "private, max-age=2", "ETag": "\"v1\""], body: png)
    }
    let secondMock = MockHTTP { _ in .init(headers: ["Content-Type": "image/png"], body: png) }
    MockURLProtocol.register(mock, for: profile.baseURL)
    MockURLProtocol.register(secondMock, for: secondProfile.baseURL)
    defer {
        MockURLProtocol.unregister(profile.baseURL)
        MockURLProtocol.unregister(secondProfile.baseURL)
    }
    let paths = try testPaths()
    defer { try? FileManager.default.removeItem(at: paths.temporary) }
    let api = try APIClient(profile: profile, secrets: InMemorySecretStore(), protocolClasses: [MockURLProtocol.self])
    try await api.auth.installAPIKey("dyv_fixture")
    let secondAPI = try APIClient(profile: secondProfile, secrets: InMemorySecretStore(), protocolClasses: [MockURLProtocol.self])
    let cache = AuthenticatedImageCache(api: api, paths: paths, clock: clock.provider)
    let secondCache = AuthenticatedImageCache(api: secondAPI, paths: paths, clock: clock.provider)
    let path = "/api/v1/media/1"
    #expect(try await cache.image(path: path, bucket: .thumb).pixelWidth == 1)
    _ = try await cache.image(path: path, bucket: .card)
    #expect(mock.requests.count == 1)
    clock.advance(3)
    #expect(try await cache.image(path: path, bucket: .thumb).pixelHeight == 1)
    #expect(mock.requests.count == 2)
    #expect(mock.requests.last?.value(forHTTPHeaderField: "If-None-Match") == "\"v1\"")
    clock.advance(3)
    #expect(try await cache.image(path: path, bucket: .thumb).pixelHeight == 2)
    #expect(mock.requests.count == 3)
    _ = try await secondCache.image(path: path, bucket: .thumb)
    #expect(secondMock.requests.count == 1)
    #expect(AuthenticatedImageCache.diskKey(serverID: profile.id, path: path) != AuthenticatedImageCache.diskKey(serverID: secondProfile.id, path: path))
    await #expect(throws: DyVaultError.self) { try await cache.image(path: "/api/v1/media/2", bucket: .thumb, reload: true) }
    await #expect(throws: ImageCacheError.authenticationRequired) { try await cache.image(path: path, bucket: .thumb) }
    try await cache.clear()
    #expect(!FileManager.default.fileExists(atPath: AuthenticatedImageCache.directory(for: profile.id, paths: paths).path))
    #expect(FileManager.default.fileExists(atPath: AuthenticatedImageCache.directory(for: secondProfile.id, paths: paths).path))
}

@Test @MainActor func imageCacheCoalescingCancellationAndDiskLRU() async throws {
    let clock = TestClock()
    let profile = try testProfile()
    let mock = MockHTTP { _ in .init(headers: ["Content-Type": "image/png", "Cache-Control": "max-age=60"],
                                     body: png, delay: .milliseconds(120)) }
    MockURLProtocol.register(mock, for: profile.baseURL)
    defer { MockURLProtocol.unregister(profile.baseURL) }
    let paths = try testPaths()
    defer { try? FileManager.default.removeItem(at: paths.temporary) }
    let api = try APIClient(profile: profile, secrets: InMemorySecretStore(), protocolClasses: [MockURLProtocol.self])
    let cache = AuthenticatedImageCache(api: api, paths: paths, clock: clock.provider, diskLimit: 2 * Int64(png.count))
    let first = Task { try await cache.image(path: "/api/v1/media/1", bucket: .thumb) }
    let second = Task { try await cache.image(path: "/api/v1/media/1", bucket: .stage) }
    #expect(await eventual { mock.requests.count == 1 })
    first.cancel()
    await #expect(throws: CancellationError.self) { try await first.value }
    #expect(try await second.value.pixelWidth == 1)
    #expect(mock.requests.count == 1)
    clock.advance(1)
    _ = try await cache.image(path: "/api/v1/media/2", bucket: .thumb)
    clock.advance(1)
    _ = try await cache.image(path: "/api/v1/media/3", bucket: .thumb)
    let disks = try FileManager.default.contentsOfDirectory(
        at: AuthenticatedImageCache.directory(for: profile.id, paths: paths), includingPropertiesForKeys: nil
    ).filter { $0.pathExtension == "bin" }
    #expect(disks.count == 1)
    #expect(disks.first?.deletingPathExtension().lastPathComponent == AuthenticatedImageCache.diskKey(serverID: profile.id, path: "/api/v1/media/3"))
}

@Test func externalAvatarValidatorAndRedirectsEnforceCleanHostsAndHeaders() async throws {
    let server = try CanonicalOrigin(url: #require(URL(string: "https://vault.byteimg.com/archive")))
    let validator = ExternalAvatarURLValidator(serverOrigin: server)
    for allowed in ["douyinpic.com", "a.bytedance.com", "a.byteimg.com", "pstatp.com", "images.snssdk.com"] {
        #expect(try validator.validate("https://\(allowed)/avatar?width=360").host() == allowed)
    }
    for value in [
        "", "http://byteimg.com/avatar", "https://byteimg.com:443/avatar", "https://byteimg.com:/avatar",
        "https://vault.byteimg.com/another-path", "https://user:password@byteimg.com/avatar",
        "https://@byteimg.com/avatar", "https://byteimg.com.example.test/avatar", "https://evilbyteimg.com/avatar",
        "https://127.0.0.1/avatar", "https://[::1]/avatar", "https://byteimg.com\\@127.0.0.1", "https://a..byteimg.com/",
        "https://byteimg.com/a b", "https://byteimg.com/a\n", "https://%62yteimg.com/avatar",
        "https://byteimg.com/" + String(repeating: "a", count: 2048),
    ] {
        #expect(throws: DyVaultError.self) { try validator.validate(value) }
    }

    let delegate = ExternalAvatarRedirectDelegate(validator: validator)
    let approved = try #require(URL(string: "https://images.snssdk.com/redirect"))
    let otherApproved = try #require(URL(string: "https://images.byteimg.com/redirect"))
    let outside = try #require(URL(string: "https://elsewhere.example/redirect"))
    let session = URLSession(configuration: .ephemeral)
    defer { session.invalidateAndCancel() }
    let task = session.dataTask(with: approved)
    defer { task.cancel() }
    let response = try #require(HTTPURLResponse(url: approved, statusCode: 302, httpVersion: "HTTP/1.1", headerFields: nil))
    var unsafeHeaders = URLRequest(url: approved)
    unsafeHeaders.httpMethod = "POST"
    unsafeHeaders.setValue("Bearer fixture", forHTTPHeaderField: "Authorization")
    unsafeHeaders.setValue("session=fixture", forHTTPHeaderField: "Cookie")
    unsafeHeaders.setValue("https://vault.byteimg.com/", forHTTPHeaderField: "Referer")
    let first: URLRequest? = await withCheckedContinuation { continuation in
        delegate.urlSession(session, task: task, willPerformHTTPRedirection: response, newRequest: unsafeHeaders) {
            continuation.resume(returning: $0)
        }
    }
    let clean = try #require(first)
    #expect(clean.allHTTPHeaderFields == ["Accept": "image/*"])
    #expect(!clean.httpShouldHandleCookies && clean.httpMethod == "GET")
    #expect(delegate.redirectRequest(taskID: task.taskIdentifier, url: outside) == nil)
    #expect(delegate.redirectRequest(taskID: task.taskIdentifier, url: URL(string: "https://vault.byteimg.com/raw")) == nil)
    #expect(delegate.redirectRequest(taskID: task.taskIdentifier, url: URL(string: "https://byteimg.com:443/avatar")) == nil)
    #expect(delegate.redirectRequest(taskID: task.taskIdentifier, url: URL(string: "https://127.0.0.1/avatar")) == nil)
    let second = try #require(delegate.redirectRequest(taskID: task.taskIdentifier, url: otherApproved))
    #expect(second.url == otherApproved && second.allHTTPHeaderFields == ["Accept": "image/*"])
    #expect(!second.httpShouldHandleCookies && second.httpMethod == "GET")
    #expect(delegate.redirectRequest(taskID: task.taskIdentifier, url: approved) == nil)
    delegate.urlSession(session, task: task, didCompleteWithError: nil)
    #expect(delegate.redirectRequest(taskID: task.taskIdentifier, url: approved) != nil)
}

@Test func authenticatedImageCacheRejectsExternalURLsBeforeSendingRequests() async throws {
    let profile = try testProfile(.apiKey)
    let external = try #require(URL(string: "https://\(UUID().uuidString.lowercased()).byteimg.com/api/v1/media/1"))
    let mock = MockHTTP { _ in .init(headers: ["Content-Type": "image/png"], body: png) }
    MockURLProtocol.register(mock, for: profile.baseURL)
    MockURLProtocol.register(mock, for: external)
    defer {
        MockURLProtocol.unregister(profile.baseURL)
        MockURLProtocol.unregister(external)
    }
    let paths = try testPaths()
    defer { try? FileManager.default.removeItem(at: paths.temporary) }
    let api = try APIClient(profile: profile, secrets: InMemorySecretStore(), protocolClasses: [MockURLProtocol.self])
    try await api.auth.installAPIKey("dyv_fixture")
    let cache = AuthenticatedImageCache(api: api, paths: paths)
    await #expect(throws: DyVaultError.invalidMediaPath) {
        try await cache.image(path: external.absoluteString, bucket: .thumb)
    }
    #expect(mock.requests.isEmpty)
}

@Test func externalPreviewCacheCoalescesAndDoesNotReplayCredentialsOrCookies() async throws {
    let origin = try CanonicalOrigin(url: testProfile().baseURL)
    let url = try #require(URL(string: "https://\(UUID().uuidString.lowercased()).douyinpic.com/avatar"))
    let mock = MockHTTP { request in
        if request.url?.lastPathComponent == "large" {
            return .init(headers: ["Content-Type": "image/png", "Content-Length": "9000000"])
        }
        return .init(headers: ["Content-Type": "image/png", "Set-Cookie": "sample=preview"],
                     body: png, delay: .milliseconds(15))
    }
    MockURLProtocol.register(mock, for: url)
    defer { MockURLProtocol.unregister(url) }
    let cache = ExternalPreviewImageCache(serverOrigin: origin, protocolClasses: [MockURLProtocol.self])
    async let first = cache.image(url.absoluteString)
    async let second = cache.image(url.absoluteString)
    let (one, two) = try await (first, second)
    #expect(one === two && one.pixelWidth == 1)
    #expect(try await cache.image(url.absoluteString) === one)
    #expect(mock.requests.count == 1)
    await cache.clearMemory()
    #expect(try await cache.image(url.absoluteString) !== one)
    await #expect(throws: ImageCacheError.tooLarge) { try await cache.image(url.deletingLastPathComponent().appending(path: "large").absoluteString) }
    #expect(mock.requests.count == 3)
    #expect(mock.requests.allSatisfy { request in
        !request.httpShouldHandleCookies && request.value(forHTTPHeaderField: "Accept") == "image/*"
            && request.value(forHTTPHeaderField: "Authorization") == nil && request.value(forHTTPHeaderField: "Cookie") == nil
            && request.value(forHTTPHeaderField: "Origin") == nil && request.value(forHTTPHeaderField: "X-DyVault-Capabilities") == nil
    })
    await cache.invalidate()
    await #expect(throws: DyVaultError.cancelled) { try await cache.image(url.absoluteString) }
}

@Test func externalPreviewCacheCancelsDownloadWhenLastWaiterCancels() async throws {
    let origin = try CanonicalOrigin(url: testProfile().baseURL)
    let url = try #require(URL(string: "https://\(UUID().uuidString.lowercased()).douyinpic.com/avatar"))
    let mock = MockHTTP(indexed: { _, index in
        .init(headers: ["Content-Type": "image/png"], body: png, delay: index == 1 ? .seconds(30) : nil)
    })
    MockURLProtocol.register(mock, for: url)
    defer { MockURLProtocol.unregister(url) }
    let cache = ExternalPreviewImageCache(serverOrigin: origin, protocolClasses: [MockURLProtocol.self])
    let first = Task { try await cache.image(url.absoluteString) }
    #expect(await eventual { mock.requests.count == 1 })
    first.cancel()
    let stopped = await eventual { mock.stoppedRequests.count == 1 }
    if !stopped { await cache.invalidate() }
    try #require(stopped)
    await #expect(throws: CancellationError.self) { try await first.value }
    #expect(try await cache.image(url.absoluteString).pixelWidth == 1)
    #expect(mock.requests.count == 2)
}
