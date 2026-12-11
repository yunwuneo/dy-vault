import Observation

@MainActor @Observable
public final class DownloadProgressStore {
    public private(set) var isOffline = true
    private var values: [RecordID: DownloadProgressEvent] = [:]

    public init() {}
    public func progress(for id: RecordID) -> DownloadProgressEvent? { values[id] }
    public var runningDownloads: [DownloadProgressEvent] { values.values.filter { $0.status == .running } }
    func setOffline(_ offline: Bool) { isOffline = offline }
    func merge(_ progress: [RecordID: DownloadProgressEvent]) { values.merge(progress) { _, new in new } }
    func remove(_ id: RecordID) { values.removeValue(forKey: id) }
    func clear() { values.removeAll() }
}

@MainActor @Observable
public final class ImportProgressStore {
    public private(set) var isOffline = true
    private var values: [RecordID: ImportProgressEvent] = [:]

    public init() {}
    public func progress(for id: RecordID) -> ImportProgressEvent? { values[id] }
    func setOffline(_ offline: Bool) { isOffline = offline }
    func merge(_ progress: [RecordID: ImportProgressEvent]) { values.merge(progress) { _, new in new } }
    func remove(_ id: RecordID) { values.removeValue(forKey: id) }
    func clear() { values.removeAll() }
}

public struct StorageMigrationProgress: Equatable, Sendable {
    public let event: StorageProgressEvent
    public let sampleAt: Duration
    public fileprivate(set) var bytesPerSec: Double?

    public var etaSeconds: Int64? {
        let remainingAfterCopy = max(0, event.bytesTotal) - max(0, event.bytesCopied)
        let remaining = remainingAfterCopy - min(max(0, remainingAfterCopy), max(0, event.bytesSkipped))
        return StorageProgressMath.etaSeconds(bytesRemaining: remaining, bytesPerSec: bytesPerSec)
    }
}

@MainActor @Observable
public final class MigrationProgressStore {
    private struct Sample {
        let at: Duration
        let bytes: Double
    }

    private struct Attempt: Equatable, Sendable {
        enum Phase: Equatable, Sendable { case migration(String), cleanup(String?) }
        let phase: Phase

        init?(_ migration: StorageMigrationView) {
            if migration.cleanupStatus == .running {
                phase = .cleanup(migration.cleanupStartedAtRaw)
            } else if migration.status == .running {
                phase = .migration(migration.startedAtRaw)
            } else {
                return nil
            }
        }
    }

    public private(set) var isOffline = true
    private var values: [RecordID: StorageMigrationProgress] = [:]
    private var pending: [RecordID: Attempt] = [:]
    private var accepted: [RecordID: Attempt] = [:]

    @ObservationIgnored private var samples: [RecordID: [Sample]] = [:]
    @ObservationIgnored private var expiryTasks: [RecordID: Task<Void, Never>] = [:]
    private let clock: ClockProvider
    private static let window: Duration = .seconds(15)
    private static let warmup: Duration = .seconds(10)

    public init(clock: ClockProvider = .init()) { self.clock = clock }

    isolated deinit {
        for task in expiryTasks.values { task.cancel() }
    }

    public func progress(for id: RecordID) -> StorageMigrationProgress? { values[id] }

    public func update(_ event: StorageProgressEvent) {
        let id = event.id
        let now = clock.monotonic()
        let bytes = Double(event.bytesCopied) + Double(event.bytesSkipped)
        var history = samples.removeValue(forKey: id) ?? []
        if let last = history.last {
            if last.bytes > bytes || now < last.at || now - last.at >= Self.window {
                history.removeAll(keepingCapacity: true)
            } else if now == last.at {
                history.removeLast()
            }
        }
        let cutoff = now - Self.window
        let lastBeforeCutoff = history.lastIndex { $0.at <= cutoff }
        if let lastBeforeCutoff, lastBeforeCutoff > 0 { history.removeFirst(lastBeforeCutoff) }
        let sample = Sample(at: now, bytes: bytes)
        history.append(sample)
        samples[id] = history

        let first = history[0]
        let baselineTime = max(first.at, cutoff)
        let elapsed = now - baselineTime
        var rate: Double?
        if elapsed >= Self.warmup {
            var baselineBytes = first.bytes
            if baselineTime > first.at, history.count > 1 {
                let next = history[1]
                let fraction = Self.seconds(baselineTime - first.at) / Self.seconds(next.at - first.at)
                baselineBytes += (next.bytes - first.bytes) * fraction
            }
            rate = max(0, (bytes - baselineBytes) / Self.seconds(elapsed))
        }
        let event = event.preservingCancellation(from: values[id]?.event)
        values[id] = .init(event: event, sampleAt: now, bytesPerSec: rate)
        expiryTasks[id]?.cancel()
        expiryTasks[id] = Task { [weak self, clock] in
            do { try await clock.sleep(Self.window) } catch { return }
            guard !Task.isCancelled, let self else { return }
            expiryTasks.removeValue(forKey: id)
            if values[id]?.bytesPerSec != nil { values[id]?.bytesPerSec = nil }
        }
    }

    public func setCancellationPending(_ migration: StorageMigrationView, pending isPending: Bool) {
        guard let attempt = Attempt(migration) else { return }
        if isPending {
            pending[migration.id] = attempt
        } else if pending[migration.id] == attempt {
            pending.removeValue(forKey: migration.id)
        }
    }

    public func rememberCancellation(_ migration: StorageMigrationView) {
        guard migration.cancelRequested, let attempt = Attempt(migration) else { return }
        accepted[migration.id] = attempt
    }

    public func isCancellationRequested(_ migration: StorageMigrationView) -> Bool {
        guard let attempt = Attempt(migration) else { return false }
        return migration.cancelRequested || pending[migration.id] == attempt || accepted[migration.id] == attempt
            || (migration.status == .running && values[migration.id]?.event.cancelRequested == true)
    }

    public func remove(_ id: RecordID) {
        expiryTasks.removeValue(forKey: id)?.cancel()
        samples.removeValue(forKey: id)
        values.removeValue(forKey: id)
    }

    public func clearLiveProgress() {
        for task in expiryTasks.values { task.cancel() }
        expiryTasks.removeAll()
        samples.removeAll()
        values.removeAll()
    }

    public func pruneCancellation(_ migration: StorageMigrationView) {
        let attempt = Attempt(migration)
        if pending[migration.id] != attempt { pending.removeValue(forKey: migration.id) }
        if accepted[migration.id] != attempt { accepted.removeValue(forKey: migration.id) }
    }

    public func resetAll() {
        clearLiveProgress()
        pending.removeAll()
        accepted.removeAll()
    }

    func setOffline(_ offline: Bool) { isOffline = offline }

    func merge(_ events: [RecordID: StorageProgressEvent]) {
        for event in events.values { update(event) }
    }

    private static func seconds(_ duration: Duration) -> Double {
        let (seconds, attoseconds) = duration.components
        return Double(seconds) + Double(attoseconds) / 1e18
    }
}
