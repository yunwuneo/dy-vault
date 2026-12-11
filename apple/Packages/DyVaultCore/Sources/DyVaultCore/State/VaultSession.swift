import Foundation
import Observation

@MainActor @Observable
public final class VaultSession {
    public let sessionInstanceID = UUID()
    public internal(set) var profile: ServerProfile
    public let api: APIClient
    public let sse: SSEClient
    public let invalidations: InvalidationBus
    public let images: AuthenticatedImageCache
    public let mediaDownloads: MediaDownloadService
    public let downloadProgress: DownloadProgressStore
    public let importProgress: ImportProgressStore
    public let temporary: URL
    public private(set) var health: Health?
    public private(set) var authView: AuthView?
    public private(set) var authState: AuthState = .unverified
    public private(set) var connectionState: SSEConnectionState = .disconnected
    public private(set) var authEpoch: UInt64 = 0
    public var selectedAccountID: RecordID?
    public var modeChanged: Bool {
        guard let mode = health?.authMode else { return false }
        return (mode == .local) != (profile.authMethod == .local)
    }
    public var capabilities: ServerCapabilities {
        .resolve(authMode: authView?.authMode ?? health?.authMode ?? .password, method: profile.authMethod,
                 authenticated: authView?.authenticated == true && authState == .authenticated && !modeChanged)
    }

    private let progress: ProgressBatcher
    private let clock: ClockProvider
    private var eventTask: Task<Void, Never>?
    private var authTask: Task<Void, Never>?
    private var backgroundTask: Task<Void, Never>?
    private var authCleanup: Task<Void, any Error>?
    private var closed = false
    private var foreground = true
    @ObservationIgnored private weak var feed: ImmersiveFeedEngine?

    public init(profile: ServerProfile, paths: AppPaths, secrets: any SecretStore, clock: ClockProvider = .init(),
                protocolClasses: [AnyClass]? = nil) throws {
        self.profile = profile
        self.clock = clock
        temporary = paths.temporary
        api = try APIClient(profile: profile, secrets: secrets, protocolClasses: protocolClasses)
        sse = SSEClient(connector: api, clock: clock)
        invalidations = InvalidationBus(clock: clock)
        images = AuthenticatedImageCache(api: api, paths: paths, clock: clock)
        let downloads = MediaDownloadService(api: api, paths: paths)
        mediaDownloads = downloads
        Task.detached(priority: .utility) { downloads.cleanOrphans() }
        let downloadStore = DownloadProgressStore()
        let importStore = ImportProgressStore()
        downloadProgress = downloadStore
        importProgress = importStore
        progress = ProgressBatcher(clock: clock) { update in
            switch update {
            case .batch(let downloads, let imports):
                downloadStore.merge(downloads)
                importStore.merge(imports)
            case .removeDownload(let id): downloadStore.remove(id)
            case .removeImport(let id): importStore.remove(id)
            case .clear:
                downloadStore.clear()
                importStore.clear()
            }
        }
    }

    @discardableResult
    public func probe() async throws -> AuthView? {
        await attach()
        let healthEpoch = await api.auth.authEpoch
        let health = try await api.health()
        guard await api.auth.authEpoch == healthEpoch, !closed else { throw CancellationError() }
        self.health = health
        let clearSession = profile.authMethod == .sessionCookie
        if modeChanged {
            await api.auth.markUnauthenticated(.modeChanged, clearSession: clearSession, requestEpoch: healthEpoch)
            await updateAuth(api.auth.snapshot())
            return nil
        }
        let (view, requestEpoch) = try await api.readAuthView()
        guard await api.auth.authEpoch == requestEpoch, !closed else { throw CancellationError() }
        if !view.authenticated {
            let reason: AuthState.Reason = profile.authMethod == .apiKey ? .apiKeyRejected : .sessionExpired
            await api.auth.markUnauthenticated(reason, clearSession: clearSession, requestEpoch: requestEpoch)
        } else {
            authView = view
            await api.auth.observe(view, requestEpoch: requestEpoch)
        }
        await updateAuth(api.auth.snapshot())
        return view
    }

    public func login(password: String) async throws -> AuthView {
        try validate(profile.authMethod == .sessionCookie && !closed, "Password login requires a session profile")
        await attach()
        let view = try await api.login(.init(password: password))
        guard !closed else { throw CancellationError() }
        if modeChanged && view.authMode == .password { health = nil }
        authView = view
        await updateAuth(api.auth.snapshot())
        return view
    }

    public func installAPIKey(_ key: String) async throws -> AuthView? {
        try validate(!closed, "Server session is closed")
        try await api.auth.installAPIKey(key)
        return try await probe()
    }

    public func logout() async throws {
        var failure: (any Error)?
        do { try await api.logout() } catch { failure = error }
        let update = await api.auth.snapshot()
        await updateAuth(update)
        if case .unauthenticated = update.state {
            do { try await authCleanup?.value } catch { if failure == nil { failure = error } }
        } else if profile.authMethod != .sessionCookie {
            authView = nil
            feed?.teardown()
            feed = nil
            mediaDownloads.clearExports()
            ImportFileAccess.clearTemporaryFiles(for: profile.id, in: temporary)
            await sse.stop(clearReplay: true)
            do { try await images.clear() } catch { if failure == nil { failure = error } }
        }
        if let failure { throw failure }
    }

    public func makeFeed(seed: FeedSeed, initiallyMuted: Bool = false) async throws -> ImmersiveFeedEngine {
        let builder = try MediaStreamRequestBuilder(api: api)
        let epoch = await api.auth.authEpoch
        guard !closed else { throw CancellationError() }
        feed?.teardown()
        let engine = try ImmersiveFeedEngine(seed: seed, source: api, authEpoch: epoch, clock: clock,
                                             images: images, makeSlot: { AVPlayerSlot(builder: builder) },
                                             makeBGM: { AVPlayerSlot(builder: builder) })
        feed = engine
        engine.setGlobalMuted(initiallyMuted)
        if !foreground { engine.setBackgrounded(true) }
        engine.start()
        return engine
    }

    public func setForeground(_ value: Bool, grace: Duration = .seconds(5)) async {
        guard !closed else { return }
        foreground = value
        backgroundTask?.cancel()
        backgroundTask = nil
        feed?.setBackgrounded(!value)
        if value {
            try? await authCleanup?.value
            if foreground && !closed && authState == .authenticated { await sse.start() }
        } else {
            let clock = clock
            backgroundTask = Task { [weak self] in
                do { try await clock.sleep(grace) } catch { return }
                guard let self, !self.closed, !self.foreground, !Task.isCancelled else { return }
                await self.sse.stop()
                if self.foreground && self.authState == .authenticated && !self.closed { await self.sse.start() }
            }
        }
    }

    public func teardown() async {
        guard !closed else { return }
        closed = true
        eventTask?.cancel()
        authTask?.cancel()
        backgroundTask?.cancel()
        eventTask = nil
        authTask = nil
        backgroundTask = nil
        selectedAccountID = nil
        downloadProgress.setOffline(true)
        importProgress.setOffline(true)
        feed?.teardown()
        feed = nil
        api.invalidate()
        await api.auth.close()
        try? await authCleanup?.value
        ImportFileAccess.clearTemporaryFiles(for: profile.id, in: temporary)
        await sse.stop(clearReplay: true)
        await images.resetMemory()
        await progress.clear()
        await invalidations.clear()
    }

    private func attach() async {
        if eventTask == nil {
            eventTask = Task { [weak self, sse] in
                let updates = await sse.updates()
                for await update in updates {
                    guard !Task.isCancelled, let self, !self.closed else { break }
                    await self.consume(update)
                }
            }
        }
        if authTask == nil {
            authTask = Task { [weak self, api] in
                let updates = await api.auth.updates()
                for await update in updates {
                    guard !Task.isCancelled, let self, !self.closed else { break }
                    await self.updateAuth(update)
                }
            }
        }
    }

    private func updateAuth(_ update: AuthUpdate) async {
        guard await api.auth.snapshot() == update, !closed else { return }
        let changed = update.epoch != authEpoch
        if !changed && update.state == authState {
            try? await authCleanup?.value
            return
        }
        authEpoch = update.epoch
        authState = update.state
        switch update.state {
        case .authenticated:
            try? await authCleanup?.value
            guard await api.auth.snapshot() == update, !closed else { return }
            if changed {
                await sse.stop(clearReplay: true)
                guard await api.auth.snapshot() == update, !closed else { return }
                feed?.updateAuthEpoch(update.epoch)
            }
            if foreground && !closed { await sse.start() }
        case .unauthenticated:
            authView = nil
            feed?.teardown()
            feed = nil
            mediaDownloads.clearExports()
            ImportFileAccess.clearTemporaryFiles(for: profile.id, in: temporary)
            let previous = authCleanup
            let cleanup = Task { [images, sse] in
                try? await previous?.value
                await sse.stop(clearReplay: true)
                try await images.clear()
            }
            authCleanup = cleanup
            try? await cleanup.value
        case .unverified:
            if changed { await sse.stop(clearReplay: true) }
        }
    }

    func consume(_ update: SSEUpdate) async {
        guard !closed else { return }
        switch update {
        case .state(let state):
            connectionState = state
            if state == .connected {
                downloadProgress.setOffline(false)
                importProgress.setOffline(false)
            }
        case .offline:
            downloadProgress.setOffline(true)
            importProgress.setOffline(true)
            await progress.clear()
        case .resync:
            feed?.invalidate()
            await invalidations.invalidateSoon([.resync])
        case .event(let event):
            await consumeEvent(event)
        }
    }

    private func consumeEvent(_ event: SSEEvent) async {
        switch event {
        case .downloadProgress(let event):
            await progress.add(event)
        case .downloadUpdated(let event):
            await progress.update(event)
            feed?.invalidate(workID: event.progress.workID)
            await invalidations.invalidateSoon([.downloads, .stats, .work(event.progress.workID)])
        case .jobUpdated(let job):
            let active = job.status == .queued || job.status == .running
            await invalidations.invalidateSoon(active ? [.jobs, .job(job.id)] :
                [.jobs, .job(job.id), .stats, .accounts, .collections, .library, .downloads])
        case .importUpdated(let batch):
            await progress.update(batch)
            var topics: Set<InvalidationTopic> = [.imports, .importBatch(batch.id)]
            if [.succeeded, .partialSucceeded, .canceled].contains(batch.status),
               batch.itemsImported > 0 || batch.itemsMerged > 0 { topics.formUnion([.library, .stats]) }
            await invalidations.invalidateSoon(topics)
        case .importProgress(let event):
            await progress.add(event)
        case .workArchived(let work):
            feed?.invalidate(workID: work.workID)
            await invalidations.invalidateSoon([.stats, .collections, .work(work.workID)])
        case .accountStatusChanged:
            await invalidations.invalidateNow([.accounts])
            await invalidations.invalidateSoon([.downloads])
        case .accountDeleted(let account):
            if selectedAccountID == account.accountID { selectedAccountID = nil }
            await invalidations.invalidateNow([.accounts, .stats, .collections, .library, .jobs, .downloads, .events, .notifications])
        case .eventCreated(let event):
            var topics: Set<InvalidationTopic> = [.events]
            if event.level != .info { topics.insert(.stats) }
            if event.category == .availability {
                topics.insert(.library)
                if let id = event.workID {
                    topics.insert(.work(id))
                    feed?.invalidate(workID: id)
                }
            }
            await invalidations.invalidateSoon(topics)
        case .resyncRequired:
            await progress.clear()
            feed?.invalidate()
            await invalidations.invalidateSoon([.resync])
        }
    }
}
