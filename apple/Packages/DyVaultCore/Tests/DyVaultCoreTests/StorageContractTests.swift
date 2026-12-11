import Foundation
import Testing
@testable import DyVaultCore

@Test func storageWireRoundTripsAndPreservesAttemptTimestamps() throws {
    let raw = "2026-12-10T14:00:00.123456+00:00"
    let detail: StorageMigrationDetailView = try fixture(migrationJSON(
        status: "succeeded", stage: nil, cleanup: "pending", details: true, startedAt: raw,
        switchedAt: raw, updatedAt: raw
    ))
    let migration = detail.summary
    #expect(migration.startedAtRaw == raw && migration.switchedAtRaw == raw && migration.updatedAtRaw == raw)
    #expect(migration.isInitialSwitchCompletion && !migration.isMigrating && !migration.isOperationActive)
    #expect(detail.sourcePath == "/library" && detail.targetPath == "/mnt/snapshot")
    #expect(detail.failures.first?.rel == "video.mp4" && detail.manifestRelName == "migration.json")
    #expect(try roundTrip(StorageMigrationDetailView.self, detail) == detail)
    let fields = try encodedObject(detail)
    #expect(fields["summary"] == nil && fields["bytes_copied"] == .integer(200) && fields["started_at"] == .string(raw))

    let cleanup: StorageMigrationView = try fixture(migrationJSON(
        status: "succeeded", cleanup: "running", switchedAt: raw, updatedAt: raw, cleanupStartedAt: raw
    ))
    #expect(cleanup.cleanupStartedAtRaw == raw && cleanup.isOperationActive && !cleanup.isInitialSwitchCompletion)
    #expect(try fixture(#""future""#, as: StorageCleanupStatus.self) == .unknown("future"))
    #expect(try fixture(#""future""#, as: StorageMigrationStage.self) == .unknown("future"))
    #expect(try fixture(#""future""#, as: StorageHealth.self) == .unknown("future"))

    let status: StorageStatusView = try fixture(storageStatusJSON(active: migrationJSON(details: true)))
    #expect(status.isExternalStorage && status.activeMigration?.summary.isMigrating == true)
    #expect(status.blockers.stagedUploadBatches == [5] && status.libraryDisk.freeBytes == 1000)
    #expect(try roundTrip(StorageStatusView.self, status) == status)
    let probe: StorageProbeView = try fixture("""
    {"valid":false,"checked_at":"\(testTime)","error_code":"STORAGE_PATH_NOT_ALLOWED","service_uid":1000,"service_gid":1000}
    """)
    #expect(!probe.valid && !probe.exists && probe.warnings.isEmpty && probe.sampleMatchedWorks == 0)
    let creatable: StorageProbeView = try fixture("""
    {"valid":true,"checked_at":"\(testTime)","path":"/mnt/example","creatable":true,"service_uid":1000,"service_gid":1000}
    """)
    #expect(creatable.isUsable(for: .migrate) && !creatable.isUsable(for: .switchOnly))
    let probeInput = try encodedObject(StorageProbeInput(path: "/mnt/drive"))
    let switchInput = try encodedObject(StorageSwitchInput(targetPath: "/mnt/drive", confirmMismatch: true))
    let migrationInput = try encodedObject(StorageMigrationInput(targetPath: "/mnt/drive", sourcePolicy: .deleteSource,
                                                               conflictPolicy: .skip, confirmNonEmpty: true))
    #expect(probeInput == ["path": .string("/mnt/drive")])
    #expect(switchInput["target_path"] == .string("/mnt/drive") && switchInput["confirm_mismatch"] == .bool(true))
    #expect(migrationInput["source_policy"] == .string("delete_source") && migrationInput["conflict_policy"] == .string("skip")
            && migrationInput["verify_readback"] == .bool(true) && migrationInput["confirm_non_empty"] == .bool(true))
    #expect(try encodedObject(StorageResetInput()) == [:])
    #expect(try encodedObject(StorageCleanupInput(confirmSourcePath: "/library// ")) ==
            ["confirm_source_path": .string("/library// ")])
}

@Test func storagePathsValidateContainerSyntaxAndOverlap() {
    let current = "/mnt/archive"
    let cases: [(String, StoragePathIssue?)] = [
        ("", .empty), (" \n", .empty), ("mnt/abc", .notAbsolute), ("C:\\vault", .notAbsolute),
        ("/mnt/../other", .invalidCharacters), ("/mnt/./other", .invalidCharacters),
        ("/mnt/abc\\def", .invalidCharacters), ("/mnt/a\u{0085}b", .invalidCharacters),
        ("/" + String(repeating: "a/", count: 512), .pathTooLong),
        ("/mnt/" + String(repeating: "文", count: 86), .componentTooLong), ("/C:/path", .windowsDrive),
        ("/", .systemPath), ("/sys/drive", .systemPath), ("/run/docker", .systemPath),
        ("/run/media/u", .systemPath), ("/run/media/u/disk", nil), ("/run/media/u/disk/vault", nil),
        ("/mnt//archive/", .sameAsCurrent), ("/data/another", .insideData),
        ("/mnt", .overlapsProtectedPath), ("/mnt/archive/old", .overlapsProtectedPath),
        ("/mnt/archive-old", nil), ("/data2", nil), ("/media/archive", nil),
    ]
    for (path, expected) in cases {
        #expect(StoragePathValidator.issue(for: path, currentPath: current) == expected, "\(path)")
    }
    #expect(StoragePathValidator.issue(for: "/import/vault", currentPath: current, importPath: "/import") == .overlapsProtectedPath)
    #expect(StoragePathValidator.issue(for: "/elsewhere", currentPath: current, allowedRoots: ["/media"]) == .outsideAllowedRoots)
    #expect(StoragePathFormatter.shortPath("/media/disks/my-drive/folder/snapshot", maxLength: 25) == "/media/…/folder/snapshot")
    #expect(StoragePathFormatter.shortPath("/目录/示例", maxLength: 0) == "")
    #expect(StoragePathFormatter.shortPath("/目录/示例", maxLength: 1) == "…")
    #expect(StoragePathFormatter.shortPath("/超长目录名称/卷", maxLength: 5).unicodeScalars.count == 5)
}

@Test func storagePausePrefersHealthAndExcludesCleanup() throws {
    let legacy: Stats = try fixture(statsJSON())
    #expect(legacy.totalCreators == 0 && legacy.storageStatus == .online && !legacy.storageMigrationActive)
    #expect(WritePausedReason.resolve(storage: nil, stats: legacy) == nil)
    let stats: Stats = try fixture(statsJSON(extra: #","total_creators":3,"storage_migration_active":true"#))
    #expect(stats.totalCreators == 3 && WritePausedReason.resolve(storage: nil, stats: stats) == .migration)
    let offline: StorageStatusView = try fixture(storageStatusJSON(health: "offline", active: migrationJSON(details: true)))
    #expect(WritePausedReason.resolve(storage: offline, stats: stats) == .storageUnavailable(readOnly: false))
    let offlineStats: Stats = try fixture(statsJSON(extra: #","storage_status":"offline""#))
    #expect(WritePausedReason.resolve(storage: nil, stats: offlineStats) == .storageUnavailable(readOnly: false))
    let readOnly: Stats = try fixture(statsJSON(extra: #","storage_status":"read_only","storage_migration_active":true"#))
    #expect(WritePausedReason.resolve(storage: nil, stats: readOnly) == .storageUnavailable(readOnly: true))
    let cleaning: StorageStatusView = try fixture(storageStatusJSON(active: migrationJSON(
        status: "succeeded", cleanup: "running", details: true
    )))
    #expect(WritePausedReason.resolve(storage: cleaning, stats: readOnly) == nil)
    let migrating: StorageStatusView = try fixture(storageStatusJSON(active: migrationJSON(details: true)))
    #expect(WritePausedReason.resolve(storage: migrating, stats: nil) == .migration)
    let dashboard: DashboardStorage = try fixture("""
    {"total_size_bytes":0,"by_work_type":{}}
    """)
    #expect(dashboard.storageStatus == .online && !dashboard.storageMigrationActive)
    let summary: DashboardSummary = try fixture("""
    {"total_works":0,"archived_works":0,"pending_or_failed_works":0,"metadata_only_works":0,"unavailable_works":0,
     "unavailable_retained_works":0,"total_collections":0,"unacknowledged_events":0}
    """)
    #expect(summary.totalCreators == 0)
}

@Test func storageProgressMathUsesMonotoneSnapshotsAndFiniteETA() throws {
    let migration: StorageMigrationView = try fixture(migrationJSON())
    let older: StorageProgressEvent = try fixture(progressJSONForStorage(bytes: 100))
    let newer: StorageProgressEvent = try fixture(progressJSONForStorage(bytes: 250, skipped: 50))
    let unrelated: StorageProgressEvent = try fixture(progressJSONForStorage(id: 99, bytes: 900))
    #expect(StorageProgressMath.migrationPercent(migration, live: older) == 20)
    #expect(StorageProgressMath.migrationPercent(migration, live: newer) == 30)
    #expect(StorageProgressMath.migrationPercent(migration, live: unrelated) == 20)
    let switching: StorageMigrationView = try fixture(migrationJSON(status: "switching"))
    let success: StorageMigrationView = try fixture(migrationJSON(status: "succeeded"))
    #expect(StorageProgressMath.migrationPercent(switching, live: newer) == nil)
    #expect(StorageProgressMath.migrationPercent(success) == 100)
    #expect(StorageProgressMath.etaSeconds(bytesRemaining: 21, bytesPerSec: 10) == 3)
    #expect(StorageProgressMath.etaSeconds(bytesRemaining: 0, bytesPerSec: nil) == 0)
    for rate in [0, -1, Double.infinity, .nan, Double.leastNonzeroMagnitude] {
        #expect(StorageProgressMath.etaSeconds(bytesRemaining: .max, bytesPerSec: rate) == nil)
    }
}

@Test func storageAndCreatorEventsDecodeTheirActualWireShapes() throws {
    let updated = try SSEEvent(frame: .init(id: "boot:1", event: "creator.updated",
                                           data: #"{"id":8,"creator_id":8,"account_id":2,"state":"future"}"#))
    let merged = try SSEEvent(frame: .init(id: "boot:2", event: "creator.merged",
                                           data: #"{"id":8,"creator_id":8,"account_id":2,"merged_from_creator_id":7,"merged_into_creator_id":8}"#))
    let progress = try SSEEvent(frame: .init(id: "boot:3", event: "storage.migration.progress", data: progressJSONForStorage()))
    let migration = try SSEEvent(frame: .init(id: "boot:4", event: "storage.migration.updated", data: migrationJSON()))
    let location = try SSEEvent(frame: .init(id: "boot:5", event: "storage.location.updated", data: """
    {"source":"database","health":"read_only","code":"STORAGE_READ_ONLY","vault_id":"example","checked_at":"\(testTime)"}
    """))
    guard case .creatorUpdated(let creator) = updated, case .creatorMerged(let merge) = merged,
          case .storageMigrationProgress(let sample) = progress, case .storageMigrationUpdated(let snapshot) = migration,
          case .storageLocationUpdated(let storage) = location else {
        Issue.record("Unexpected server events")
        return
    }
    #expect(creator.state == .unknown("future") && merge.mergedFromCreatorID == 7 && merge.mergedIntoCreatorID == 8)
    #expect(sample.bytesCopied == 100 && snapshot.bytesCopied == 200 && storage.health == .readOnly)
}

@Test @MainActor func migrationBatcherPreservesCancellationAndDropsLateCopyingSamples() async throws {
    let clock = TestClock()
    var updates: [ProgressUpdate] = []
    let batcher = ProgressBatcher(clock: clock.provider) { updates.append($0) }
    let first: StorageProgressEvent = try fixture(progressJSONForStorage(bytes: 100, cancel: true))
    let second: StorageProgressEvent = try fixture(progressJSONForStorage(bytes: 200))
    await batcher.add(first)
    await batcher.add(second)
    try #require(await eventual { clock.pendingCount == 1 })
    clock.advance(0.21)
    try #require(await eventual { updates.count == 1 })
    #expect(updates.first == .batch(downloads: [:], imports: [:], migrations: [3: second.preservingCancellation(from: first)]))
    await batcher.add(second)
    try #require(await eventual { clock.pendingCount == 1 })
    await batcher.update(try fixture(migrationJSON(status: "switching"), as: StorageMigrationView.self))
    await batcher.add(first)
    clock.advance(0.21)
    try #require(await eventual { clock.pendingCount == 0 })
    #expect(updates.count == 2 && updates.last == .removeMigration(3))

    await batcher.update(try fixture(migrationJSON(status: "succeeded", cleanup: "running"), as: StorageMigrationView.self))
    await batcher.add(first)
    #expect(updates.count == 3 && updates.last == .removeMigration(3))
    await batcher.clear()
    await batcher.add(first)
    try #require(await eventual { clock.pendingCount == 1 })
    clock.advance(0.21)
    try #require(await eventual { updates.last == .batch(downloads: [:], imports: [:], migrations: [3: first]) })
}

@Test @MainActor func migrationProgressInterpolatesWarmsUpAndExpires() async throws {
    let clock = TestClock()
    let store = MigrationProgressStore(clock: clock.provider)
    func sample(_ bytes: Int64) throws { store.update(try fixture(progressJSONForStorage(bytes: bytes))) }
    try sample(0)
    #expect(store.progress(for: 3)?.bytesPerSec == nil)
    clock.advance(8)
    try sample(80)
    #expect(store.progress(for: 3)?.bytesPerSec == nil)
    clock.advance(4)
    try sample(200)
    #expect(store.progress(for: 3)?.bytesPerSec == 200.0 / 12.0)
    clock.advance(8)
    try sample(280)
    // At 20 s, the sliding window starts at 5 s. Interpolation gives 50 baseline bytes.
    #expect(store.progress(for: 3)?.bytesPerSec == 230.0 / 15.0)
    #expect(store.progress(for: 3)?.etaSeconds == 47)
    try #require(await eventual { clock.pendingCount == 1 })
    clock.advance(15)
    try #require(await eventual { store.progress(for: 3)?.bytesPerSec == nil })
    #expect(store.progress(for: 3)?.etaSeconds == nil)

    try sample(500)
    clock.advance(10)
    try sample(600)
    #expect(store.progress(for: 3)?.bytesPerSec == 10)
    clock.advance(1)
    try sample(10)
    #expect(store.progress(for: 3)?.bytesPerSec == nil)
    store.remove(3)
    #expect(store.progress(for: 3) == nil)
    try #require(await eventual { clock.pendingCount == 0 })
}

@Test @MainActor func cancellationLivesThroughOfflineButIsScopedToAnAttempt() throws {
    let store = MigrationProgressStore()
    let running: StorageMigrationView = try fixture(migrationJSON())
    let accepted: StorageMigrationView = try fixture(migrationJSON(cancel: true))
    store.setCancellationPending(running, pending: true)
    #expect(store.isCancellationRequested(running))
    store.setCancellationPending(running, pending: false)
    #expect(!store.isCancellationRequested(running))
    store.rememberCancellation(accepted)
    store.clearLiveProgress()
    #expect(store.isCancellationRequested(running))

    let cleanup: StorageMigrationView = try fixture(migrationJSON(status: "succeeded", cleanup: "running", cleanupStartedAt: testTime))
    let cleanupRetry: StorageMigrationView = try fixture(migrationJSON(status: "succeeded", cleanup: "running",
                                                                    cleanupStartedAt: "2026-12-10T14:00:00.123457Z"))
    store.pruneCancellation(cleanup)
    #expect(!store.isCancellationRequested(cleanup))
    store.setCancellationPending(cleanup, pending: true)
    #expect(store.isCancellationRequested(cleanup) && !store.isCancellationRequested(cleanupRetry))
    store.pruneCancellation(cleanupRetry)
    #expect(!store.isCancellationRequested(cleanup))
    store.setCancellationPending(cleanupRetry, pending: true)
    store.setCancellationPending(cleanup, pending: false)
    #expect(store.isCancellationRequested(cleanupRetry))
    store.resetAll()
    #expect(!store.isCancellationRequested(cleanupRetry))
}

@Test @MainActor func vaultSessionRoutesCreatorAndStorageUpdatesAndClearsSessionProgress() async throws {
    let profile = try testProfile()
    let paths = try testPaths()
    defer { try? FileManager.default.removeItem(at: paths.temporary) }
    let clock = TestClock()
    let mock = MockHTTP { _ in .init(status: 204) }
    MockURLProtocol.register(mock, for: profile.baseURL)
    defer { MockURLProtocol.unregister(profile.baseURL) }
    let session = try VaultSession(profile: profile, paths: paths, secrets: InMemorySecretStore(),
                                   clock: clock.provider, protocolClasses: [MockURLProtocol.self])
    let stream = await session.invalidations.updates()
    var topics: Set<InvalidationTopic> = []
    let listener = Task { @MainActor in
        for await update in stream { topics.formUnion(update) }
    }
    defer { listener.cancel() }

    let creator: CreatorUpdatedEvent = try fixture(#"{"id":7,"creator_id":7,"account_id":2,"state":"active"}"#)
    let merge: CreatorMergedEvent = try fixture(#"{"id":6,"creator_id":6,"account_id":2,"merged_from_creator_id":6,"merged_into_creator_id":7}"#)
    let storage: StorageLocationEvent = try fixture("""
    {"source":"database","health":"online","checked_at":"\(testTime)"}
    """)
    let migration: StorageMigrationView = try fixture(migrationJSON(cancel: true))
    let progress: StorageProgressEvent = try fixture(progressJSONForStorage(cancel: true))
    await session.consume(.state(.connected))
    await session.consume(.event(.creatorUpdated(creator)))
    await session.consume(.event(.creatorMerged(merge)))
    await session.consume(.event(.storageLocationUpdated(storage)))
    await session.consume(.event(.storageMigrationUpdated(migration)))
    await session.consume(.event(.storageMigrationProgress(progress)))
    try #require(await eventual { clock.pendingCount == 2 })
    clock.advance(0.31)
    try #require(await eventual { session.migrationProgress.progress(for: 3) != nil && topics.contains(.storageMigration(3)) })
    #expect([.creators, .creator(6), .creator(7), .storage, .storageMigrations, .library, .stats].allSatisfy(topics.contains))
    #expect(!session.migrationProgress.isOffline)
    let uncanceled: StorageMigrationView = try fixture(migrationJSON())
    #expect(session.migrationProgress.isCancellationRequested(uncanceled))
    await session.consume(.offline)
    #expect(session.migrationProgress.isOffline && session.migrationProgress.progress(for: 3) == nil)
    #expect(session.migrationProgress.isCancellationRequested(uncanceled))
    try await session.logout()
    #expect(!session.migrationProgress.isCancellationRequested(uncanceled))
    await session.teardown()
    await #expect(throws: DyVaultError.cancelled) {
        try await session.externalPreviews.image("https://example.douyinpic.com/avatar")
    }
}

@Test @MainActor func droppingMigrationProgressStoreCancelsExpiryTask() async throws {
    let clock = TestClock()
    var store: MigrationProgressStore? = .init(clock: clock.provider)
    store?.update(try fixture(progressJSONForStorage()))
    try #require(await eventual { clock.pendingCount == 1 })
    store = nil
    try #require(await eventual { clock.pendingCount == 0 })
}
