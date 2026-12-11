import Foundation

public enum InvalidationTopic: Hashable, Sendable {
    case resync, stats, accounts, collections, library, jobs, downloads, events, notifications, imports
    case creators, storage, storageMigrations
    case work(RecordID), job(RecordID), importBatch(RecordID), creator(RecordID), storageMigration(RecordID)
}

public actor InvalidationBus {
    private let clock: ClockProvider
    private var pending: Set<InvalidationTopic> = []
    private var scheduled: Task<Void, Never>?
    private var listeners: [UUID: AsyncStream<Set<InvalidationTopic>>.Continuation] = [:]

    public init(clock: ClockProvider = .init()) { self.clock = clock }

    public func updates() -> AsyncStream<Set<InvalidationTopic>> {
        let id = UUID()
        let pair = AsyncStream<Set<InvalidationTopic>>.makeStream()
        listeners[id] = pair.continuation
        pair.continuation.onTermination = { [weak self] _ in Task { await self?.remove(id) } }
        return pair.stream
    }

    public func invalidateSoon(_ topics: Set<InvalidationTopic>) {
        pending.formUnion(topics)
        guard scheduled == nil else { return }
        let clock = clock
        scheduled = Task { [weak self] in
            do { try await clock.sleep(.milliseconds(300)) } catch { return }
            guard !Task.isCancelled else { return }
            await self?.flush()
        }
    }

    public func invalidateNow(_ topics: Set<InvalidationTopic>) {
        pending.subtract(topics)
        for listener in listeners.values { listener.yield(topics) }
    }

    public func clear() {
        scheduled?.cancel()
        scheduled = nil
        pending.removeAll()
    }

    private func flush() {
        scheduled = nil
        if !pending.isEmpty { invalidateNow(pending) }
    }

    private func remove(_ id: UUID) { listeners.removeValue(forKey: id) }
}
