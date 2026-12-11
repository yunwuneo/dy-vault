import Foundation

public enum ProgressUpdate: Sendable, Equatable {
    case batch(downloads: [RecordID: DownloadProgressEvent], imports: [RecordID: ImportProgressEvent],
               migrations: [RecordID: StorageProgressEvent] = [:])
    case removeDownload(RecordID)
    case removeImport(RecordID)
    case removeMigration(RecordID)
    case clear
}

public actor ProgressBatcher {
    private let clock: ClockProvider
    private let apply: @MainActor @Sendable (ProgressUpdate) -> Void
    private var downloads: [RecordID: DownloadProgressEvent] = [:]
    private var imports: [RecordID: ImportProgressEvent] = [:]
    private var migrations: [RecordID: StorageProgressEvent] = [:]
    private var blockedMigrations: Set<RecordID> = []
    private var terminalDownloads: Set<RecordID> = []
    private var terminalImports: Set<RecordID> = []
    private var timer: Task<Void, Never>?
    private var delivery: Task<Void, Never>?
    private var revision: UInt64 = 0

    public init(clock: ClockProvider = .init(), apply: @escaping @MainActor @Sendable (ProgressUpdate) -> Void) {
        self.clock = clock
        self.apply = apply
    }

    public func add(_ event: DownloadProgressEvent) {
        guard !terminalDownloads.contains(event.taskID) else { return }
        downloads[event.taskID] = event
        schedule()
    }

    public func add(_ event: ImportProgressEvent) {
        guard !terminalImports.contains(event.batchID) else { return }
        imports[event.batchID] = event
        schedule()
    }

    public func update(_ event: DownloadUpdatedEvent) async {
        let id = event.progress.taskID
        downloads.removeValue(forKey: id)
        if event.progress.status == .queued || event.progress.status == .running {
            terminalDownloads.remove(id)
        } else {
            terminalDownloads.insert(id)
        }
        await enqueue(.removeDownload(id)).value
    }

    public func update(_ event: ImportBatchView) async {
        switch event.status {
        case .scanning, .queued, .running:
            terminalImports.remove(event.id)
        default:
            terminalImports.insert(event.id)
            imports.removeValue(forKey: event.id)
            await enqueue(.removeImport(event.id)).value
        }
    }

    public func add(_ event: StorageProgressEvent) {
        guard !blockedMigrations.contains(event.id) else { return }
        migrations[event.id] = event.preservingCancellation(from: migrations[event.id])
        schedule()
    }

    public func update(_ event: StorageMigrationView) async {
        guard event.status != .running else { return }
        blockedMigrations.insert(event.id)
        migrations.removeValue(forKey: event.id)
        await enqueue(.removeMigration(event.id)).value
    }

    public func clear() async {
        timer?.cancel()
        timer = nil
        revision &+= 1
        downloads.removeAll()
        imports.removeAll()
        migrations.removeAll()
        blockedMigrations.removeAll()
        terminalDownloads.removeAll()
        terminalImports.removeAll()
        await enqueue(.clear).value
    }

    private func schedule() {
        guard timer == nil else { return }
        let clock = clock
        let current = revision
        timer = Task { [weak self] in
            do { try await clock.sleep(.milliseconds(200)) } catch { return }
            await self?.flush(current)
        }
    }

    private func flush(_ current: UInt64) async {
        guard current == revision else { return }
        timer = nil
        guard !downloads.isEmpty || !imports.isEmpty || !migrations.isEmpty else { return }
        let update = ProgressUpdate.batch(downloads: downloads, imports: imports, migrations: migrations)
        downloads.removeAll()
        imports.removeAll()
        migrations.removeAll()
        await enqueue(update).value
    }

    private func enqueue(_ update: ProgressUpdate) -> Task<Void, Never> {
        let previous = delivery
        let next = Task { @MainActor [apply] in
            await previous?.value
            apply(update)
        }
        delivery = next
        return next
    }
}
