import Foundation
import Network

public enum SSEConnectionState: Equatable, Sendable {
    case disconnected, connecting, connected, reconnecting, fallbackPolling
}

public enum SSEUpdate: Equatable, Sendable {
    case state(SSEConnectionState)
    case event(SSEEvent)
    case offline
    case resync
}

public protocol SSEConnecting: Sendable {
    func streamEvents(
        lastEventID: String?, opened: @escaping @Sendable () async -> Void,
        activity: @escaping @Sendable () async -> Void,
        signal: @escaping @Sendable (SSESignal) async -> Void
    ) async throws
}

extension APIClient: SSEConnecting {
    public func streamEvents(
        lastEventID: String?, opened: @escaping @Sendable () async -> Void,
        activity: @escaping @Sendable () async -> Void,
        signal: @escaping @Sendable (SSESignal) async -> Void
    ) async throws {
        var headers = ["Accept": "text/event-stream", "Cache-Control": "no-cache"]
        if let id = lastEventID, id.utf8.count <= 512, id.utf8.allSatisfy({ (32...126).contains($0) }) {
            headers["Last-Event-ID"] = id
        }
        let prepared = try await prepare(.get, "/events/stream", headers: headers, includeCapabilities: false)
        try await network {
            let (bytes, urlResponse) = try await sessions.sse.bytes(for: prepared.request)
            defer { bytes.task.cancel() }
            var errorBody = Data()
            if let http = urlResponse as? HTTPURLResponse, http.statusCode != 200 {
                for try await byte in bytes {
                    errorBody.append(byte)
                    if errorBody.count == 64 * 1024 { break }
                }
            }
            let http = try await response(urlResponse, data: errorBody, prepared: prepared, accepting: [200], source: .sse)
            guard http.mimeType == "text/event-stream" else { throw SSEError.invalidContentType }
            await opened()
            var parser = SSEParser()
            var buffer: [UInt8] = []
            buffer.reserveCapacity(8192)
            let clock = ContinuousClock()
            var lastActivity = clock.now - .seconds(1)
            for try await byte in bytes {
                buffer.append(byte)
                if clock.now - lastActivity >= .seconds(1) {
                    lastActivity = clock.now
                    await activity()
                }
                if byte == 10 || byte == 13 || buffer.count == 8192 {
                    for item in try parser.feed(buffer) { await signal(item) }
                    buffer.removeAll(keepingCapacity: true)
                }
            }
        }
    }
}

public actor SSEClient {
    public private(set) var state: SSEConnectionState = .disconnected
    public private(set) var lastEventID: String?
    private let connector: any SSEConnecting
    private let clock: ClockProvider
    private let jitter: @Sendable (ClosedRange<Double>) -> Double
    private var runTask: Task<Void, Never>?
    private var bannerTask: Task<Void, Never>?
    private var pollTask: Task<Void, Never>?
    private var monitor: NWPathMonitor?
    private var pathSignature: String?
    private var hasNetworkObservation = false
    private var generation: UInt64 = 0
    private var lastActivity = Date.distantPast
    private var failures = 0
    private var seenIDs: Set<String> = []
    private var orderedIDs: [String] = []
    private var observers: [UUID: AsyncStream<SSEUpdate>.Continuation] = [:]

    public init(connector: any SSEConnecting, clock: ClockProvider = .init(),
                jitter: @escaping @Sendable (ClosedRange<Double>) -> Double = { Double.random(in: $0) }) {
        self.connector = connector
        self.clock = clock
        self.jitter = jitter
    }

    public func updates() -> AsyncStream<SSEUpdate> {
        let observerID = UUID()
        let pair = AsyncStream<SSEUpdate>.makeStream()
        observers[observerID] = pair.continuation
        pair.continuation.yield(.state(state))
        pair.continuation.onTermination = { [weak self] _ in Task { await self?.remove(observerID) } }
        return pair.stream
    }

    public func start(monitorNetwork: Bool = true) {
        guard runTask == nil else { return }
        generation &+= 1
        let current = generation
        if monitorNetwork {
            let monitor = NWPathMonitor()
            self.monitor = monitor
            monitor.pathUpdateHandler = { [weak self] path in
                let signature = path.status == .satisfied
                    ? path.availableInterfaces.map(\.name).sorted().joined(separator: ",") : nil
                Task { await self?.networkChanged(signature, generation: current) }
            }
            monitor.start(queue: DispatchQueue(label: "dy-vault.sse.network"))
        }
        runTask = Task { [weak self] in await self?.run(current) }
    }

    public func stop(clearReplay: Bool = false) async {
        generation &+= 1
        let stopGeneration = generation
        let running = runTask
        running?.cancel()
        bannerTask?.cancel()
        pollTask?.cancel()
        bannerTask = nil
        pollTask = nil
        monitor?.cancel()
        monitor = nil
        pathSignature = nil
        hasNetworkObservation = false
        if clearReplay {
            lastEventID = nil
            seenIDs.removeAll()
            orderedIDs.removeAll()
        }
        failures = 0
        emit(.offline)
        change(.disconnected)
        await running?.value
        if generation == stopGeneration { runTask = nil }
    }

    public func reconnect() async {
        let nextGeneration = generation &+ 1
        await stop()
        if generation == nextGeneration { start() }
    }

    public static func backoff(failures: Int, factor: Double) -> Double {
        min(30, pow(2, Double(min(5, max(0, failures))))) * min(1.2, max(0.8, factor))
    }

    private func run(_ current: UInt64) async {
        change(.connecting)
        while generation == current && !Task.isCancelled {
            let delay: Double
            do {
                try await attempt(current)
                throw SSEError.ended
            } catch {
                guard generation == current && !Task.isCancelled else { return }
                emit(.offline)
                if case DyVaultError.api(status: 401, code: _, message: _, details: _, retryAfter: _) = error {
                    monitor?.cancel()
                    monitor = nil
                    cancelOutageTasks()
                    change(.disconnected)
                    runTask = nil
                    return
                }
                if case DyVaultError.api(status: 503, code: _, message: _, details: _, retryAfter: _) = error {
                    change(.fallbackPolling)
                    delay = jitter(15...30)
                } else {
                    delay = Self.backoff(failures: failures, factor: jitter(0.8...1.2))
                    failures = min(failures + 1, 5)
                    scheduleBanner(current)
                }
                schedulePolling(current)
            }
            do { try await clock.sleep(.seconds(delay)) } catch { return }
            guard generation == current else { return }
            if state == .fallbackPolling { change(.connecting) }
        }
    }

    private func attempt(_ current: UInt64) async throws {
        let cursor = lastEventID
        touch(current)
        try await withThrowingTaskGroup(of: Void.self) { group in
            group.addTask {
                try await self.connector.streamEvents(lastEventID: cursor, opened: {
                    await self.opened(current)
                }, activity: {
                    await self.touch(current)
                }, signal: { signal in
                    await self.receive(signal, current)
                })
            }
            group.addTask { try await self.watchdog(current) }
            defer { group.cancelAll() }
            _ = try await group.next()
        }
    }

    private func watchdog(_ current: UInt64) async throws {
        while generation == current {
            let remaining = 55 - clock.now().timeIntervalSince(lastActivity)
            guard remaining > 0 else { throw SSEError.watchdog }
            try await clock.sleep(.seconds(remaining))
            try Task.checkCancellation()
        }
    }

    private func touch(_ current: UInt64) {
        if generation == current { lastActivity = clock.now() }
    }

    private func opened(_ current: UInt64) {
        guard generation == current else { return }
        touch(current)
        failures = 0
        cancelOutageTasks()
        change(.connected)
        emit(.resync)
    }

    private func receive(_ signal: SSESignal, _ current: UInt64) {
        guard generation == current else { return }
        touch(current)
        guard case .frame(let frame) = signal, let event = try? SSEEvent(frame: frame) else { return }
        if let id = frame.id {
            if id.isEmpty {
                lastEventID = nil
            } else {
                guard seenIDs.insert(id).inserted else { return }
                lastEventID = id
                orderedIDs.append(id)
                if orderedIDs.count > 512 { seenIDs.remove(orderedIDs.removeFirst()) }
            }
        }
        emit(.event(event))
    }

    private func scheduleBanner(_ current: UInt64) {
        guard bannerTask == nil, state != .reconnecting else { return }
        let clock = clock
        bannerTask = Task { [weak self] in
            do { try await clock.sleep(.seconds(5)) } catch { return }
            await self?.showBanner(current)
        }
    }

    private func showBanner(_ current: UInt64) {
        guard generation == current else { return }
        if state != .fallbackPolling { change(.reconnecting) }
        bannerTask = nil
    }

    private func schedulePolling(_ current: UInt64) {
        guard pollTask == nil else { return }
        let clock = clock
        pollTask = Task { [weak self] in
            while !Task.isCancelled {
                do { try await clock.sleep(.seconds(15)) } catch { return }
                await self?.poll(current)
            }
        }
    }

    private func poll(_ current: UInt64) {
        if generation == current && state != .connected { emit(.resync) }
    }

    private func cancelOutageTasks() {
        pollTask?.cancel()
        bannerTask?.cancel()
        pollTask = nil
        bannerTask = nil
    }

    private func networkChanged(_ signature: String?, generation: UInt64) async {
        guard self.generation == generation else { return }
        let changed = signature != pathSignature
        let observed = hasNetworkObservation
        pathSignature = signature
        hasNetworkObservation = true
        guard changed, signature != nil, runTask != nil,
              observed || state == .reconnecting || state == .fallbackPolling else { return }
        await reconnect()
    }

    private func change(_ state: SSEConnectionState) {
        guard self.state != state else { return }
        self.state = state
        emit(.state(state))
    }

    private func emit(_ update: SSEUpdate) {
        for observer in observers.values { observer.yield(update) }
    }

    private func remove(_ id: UUID) { observers.removeValue(forKey: id) }
}
