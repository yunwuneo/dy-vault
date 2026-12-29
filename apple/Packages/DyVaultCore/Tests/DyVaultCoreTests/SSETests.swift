import Foundation
import Testing
@testable import DyVaultCore

@Test func bytewiseFramingAndBound() throws {
    for eol in ["\r\n", "\r", "\n"] {
        var parser = SSEParser()
        let text = "\u{FEFF}: ping\(eol)id: sample:9\(eol)event: event.created\(eol)data:  中文🧪\(eol)data: next\(eol)\(eol)"
        var signals: [SSESignal] = []
        for byte in text.utf8 { signals.append(contentsOf: try parser.feed([byte])) }
        #expect(signals == [.comment, .frame(.init(id: "sample:9", event: "event.created", data: " 中文🧪\nnext"))])
    }
    var parser = SSEParser(maxFrameBytes: 12)
    #expect(throws: SSEError.oversizedFrame) { try parser.feed("data: aaaabbbb".utf8) }
    var heartbeat = SSEParser(maxFrameBytes: 12)
    #expect(try heartbeat.feed(String(repeating: ": ping\r\n", count: 50).utf8).count == 50)
}

@Test func decodeAllSSEEventKinds() throws {
    let job = """
    {"id":3,"account_id":1,"account_label":"","scope":"like","mode":"incremental","trigger":"manual","status":"queued",
     "pages_fetched":0,"works_seen":0,"works_created":0,"works_updated":0,"works_disappeared":0,
     "assets_downloaded":0,"assets_failed":0,"created_at":"\(testTime)"}
    """
    let events: [(String, String)] = [
        ("download.progress", progressJSON), ("download.updated", terminalDownloadJSON),
        ("job.updated", job), ("import.updated", importBatchJSON(1, status: "succeeded")),
        ("import.progress", #"{"id":1,"batch_id":1,"status":"scanning","current_stage":"group","scanned_entries":2,"scanned_files":1}"#),
        ("import.progress", #"{"id":1,"batch_id":1,"status":"running","current_stage":"commit","items_processed":1,"items_imported":1,"items_merged":0,"items_skipped":0,"items_failed":0,"bytes_copied":123}"#),
        ("work.archived", #"{"id":20,"work_id":20,"aweme_id":"20","archive_status":"archived"}"#),
        ("work.archived", #"{"id":20,"work_id":20,"aweme_id":"20","archive_status":"archived","batch_id":2}"#),
        ("work.interaction_updated", #"{"id":20,"work_id":20,"aweme_id":"20","account_id":1,"liked":true,"bookmarked":false,"liked_sync_status":"synced","bookmarked_sync_status":"local_only","availability":"active","digg_count":10,"collect_count":2}"#),
        ("account.status_changed", #"{"id":1,"account_id":1,"auth_status":"verification_required"}"#),
        ("account.deleted", #"{"id":1,"account_id":1}"#),
        ("event.created", """
         {"id":1,"category":"availability","level":"warning","code":"X","message":"sample","created_at":"\(testTime)"}
         """),
        ("resync.required", "{}"),
    ]
    for (name, json) in events { #expect(try SSEEvent(frame: .init(event: name, data: json)) != nil) }
    #expect(try SSEEvent(frame: .init(event: "future.event", data: "{}")) == nil)
}

private func importBatchJSON(_ id: RecordID, status: String) -> String {
    """
    {"id":\(id),"mode":"upload","status":"\(status)","recursive":true,"uploaded_files":1,"uploaded_bytes":100,
     "scanned_entries":1,"scanned_files":1,"ignored_files":0,"preview_truncated":false,
     "items_total":1,"items_new":1,"items_merge":0,"items_duplicate":0,"items_conflict":0,
     "items_error":0,"items_selected":1,"items_processed":1,"items_imported":1,"items_merged":0,
     "items_skipped":0,"items_failed":0,"bytes_total":100,"bytes_copied":100,
     "warnings":[],"created_at":"\(testTime)","updated_at":"\(testTime)"}
    """
}

@Test @MainActor func sessionProgressDropsTerminalEventsAndRejectsLateSamples() async throws {
    let clock = TestClock()
    let paths = try testPaths()
    defer { try? FileManager.default.removeItem(at: paths.temporary) }
    let session = try VaultSession(profile: testProfile(), paths: paths, secrets: InMemorySecretStore(), clock: clock.provider)
    let downloads = session.downloadProgress
    let imports = session.importProgress
    let ids: [RecordID] = [1, 2, 3, 4]

    func receive(_ name: String, _ json: String) async throws {
        let event = try #require(try SSEEvent(frame: .init(event: name, data: json)))
        await session.consume(.event(event))
    }
    func samples(_ id: RecordID, bytes: Int) async throws {
        try await receive("download.progress", """
        {"id":\(id),"task_id":\(id),"work_id":2,"asset_id":3,"status":"running","bytes_downloaded":\(bytes)}
        """)
        if id == 4 {
            try await receive("import.progress", """
            {"id":4,"batch_id":4,"status":"scanning","scanned_entries":\(bytes),"scanned_files":1}
            """)
        } else {
            try await receive("import.progress", """
            {"id":\(id),"batch_id":\(id),"status":"running","items_processed":1,"items_imported":0,
             "items_merged":0,"items_skipped":0,"items_failed":0,"bytes_copied":\(bytes)}
            """)
        }
    }

    #expect(downloads.isOffline && imports.isOffline)
    await session.consume(.state(.connected))
    #expect(!downloads.isOffline && !imports.isOffline)
    for id in ids { try await samples(id, bytes: 10) }
    try await samples(1, bytes: 20)
    #expect(downloads.runningDownloads.isEmpty && imports.progress(for: 1) == nil)
    try #require(await eventual { clock.pendingCount == 1 })
    clock.advance(0.21)
    try #require(await eventual { downloads.runningDownloads.count == ids.count && imports.progress(for: 4) != nil })
    #expect(Set(downloads.runningDownloads.map(\.taskID)) == Set(ids))
    #expect(downloads.progress(for: 1)?.bytesDownloaded == 20)
    #expect(imports.progress(for: 1)?.phase == .running(processed: 1, imported: 0, merged: 0, skipped: 0, failed: 0, bytesCopied: 20))

    for (id, status) in zip(ids, ["succeeded", "failed", "canceled"]) {
        try await samples(id, bytes: 30)
        try await receive("download.updated", """
        {"id":\(id),"task_id":\(id),"work_id":2,"asset_id":3,"status":"\(status)","bytes_downloaded":30,
         "attempt_count":1,"max_attempts":3,"retry_state":"none","retry_scheduled":false}
        """)
        try await receive("import.updated", importBatchJSON(id, status: status))
        #expect(downloads.progress(for: id) == nil)
        #expect(imports.progress(for: id) == nil)
        try await samples(id, bytes: 40)
    }
    try await samples(4, bytes: 50)
    try #require(await eventual { clock.pendingCount == 2 })
    clock.advance(0.21)
    try #require(await eventual { imports.progress(for: 4)?.phase == .scanning(entries: 50, files: 1, ignored: nil) })
    #expect(downloads.runningDownloads.map(\.taskID) == [4])
    #expect(ids.dropLast().allSatisfy { imports.progress(for: $0) == nil })

    await session.consume(.offline)
    #expect(downloads.isOffline && imports.isOffline)
    #expect(downloads.runningDownloads.isEmpty && imports.progress(for: 4) == nil)
    await session.teardown()
    await session.consume(.state(.connected))
    #expect(downloads.isOffline && imports.isOffline)
}

@Test @MainActor func progressBatcherKeepsTerminalRemovalAfterAnyPendingBatch() async throws {
    let clock = TestClock()
    var applied: [ProgressUpdate] = []
    let batcher = ProgressBatcher(clock: clock.provider) { applied.append($0) }
    let progress: DownloadProgressEvent = try fixture(progressJSON)
    let terminal: DownloadUpdatedEvent = try fixture(terminalDownloadJSON)
    await batcher.add(progress)
    try #require(await eventual { clock.pendingCount == 1 })
    clock.advance(0.21)
    async let removal: Void = batcher.update(terminal)
    await removal
    try #require(await eventual { applied.last == .removeDownload(terminal.progress.taskID) })
    await batcher.add(progress)
    clock.advance(0.21)
    try await Task.sleep(for: .milliseconds(20))
    let removalIndex = try #require(applied.lastIndex(of: .removeDownload(terminal.progress.taskID)))
    #expect(!applied.suffix(from: applied.index(after: removalIndex)).contains {
        if case .batch(let downloads, _, _) = $0 { return downloads[terminal.progress.taskID] != nil }
        return false
    })
}

private actor ScriptedSSE: SSEConnecting {
    enum Step: Sendable {
        case status(Int)
        case events([SSEFrame], keepOpen: Bool = false)
    }

    var steps: [Step]
    var attempts: [String?] = []
    let clock: ClockProvider

    init(_ steps: [Step], clock: ClockProvider) {
        self.steps = steps
        self.clock = clock
    }

    func streamEvents(lastEventID: String?, opened: @escaping @Sendable () async -> Void,
                      activity: @escaping @Sendable () async -> Void,
                      signal: @escaping @Sendable (SSESignal) async -> Void) async throws {
        attempts.append(lastEventID)
        switch steps.isEmpty ? .status(401) : steps.removeFirst() {
        case .status(let code):
            throw DyVaultError.api(status: code, code: "E", message: "test", details: [:], retryAfter: nil)
        case .events(let frames, let keepOpen):
            await opened()
            await signal(.comment)
            for frame in frames { await signal(.frame(frame)) }
            if keepOpen { try await clock.sleep(.seconds(1000)) }
        }
    }
}

@MainActor private final class SSERecorder {
    var updates: [SSEUpdate] = []
    func record(_ stream: AsyncStream<SSEUpdate>) -> Task<Void, Never> {
        Task { for await update in stream { updates.append(update) } }
    }
}

@Test @MainActor func sseFallbackResumeResyncAndUnauthorized() async {
    let clock = TestClock()
    let archived = SSEFrame(id: "boot:1", event: "work.archived",
                            data: #"{"id":1,"work_id":1,"aweme_id":"1","archive_status":"archived"}"#)
    let resync = SSEFrame(id: "new:2", event: "resync.required", data: "{}")
    let connector = ScriptedSSE([.events([archived]), .status(503), .events([archived, resync]), .status(401)],
                                clock: clock.provider)
    let stream = SSEClient(connector: connector, clock: clock.provider, jitter: { $0.lowerBound })
    let recorder = SSERecorder()
    let listening = recorder.record(await stream.updates())
    defer { listening.cancel() }
    await stream.start(monitorNetwork: false)
    #expect(await eventual { await connector.attempts.count == 1 && clock.pendingCount >= 2 })
    clock.advance(1)
    #expect(await eventual { await stream.state == .fallbackPolling && clock.pendingCount >= 2 })
    clock.advance(15)
    #expect(await eventual { await connector.attempts.count == 3 && clock.pendingCount >= 2 })
    #expect(await stream.lastEventID == "new:2")
    clock.advance(1)
    #expect(await eventual { await connector.attempts.count == 4 })
    #expect(await eventual { await stream.state == .disconnected })
    #expect(await connector.attempts == [nil, "boot:1", "boot:1", "new:2"])
    #expect(recorder.updates.filter { if case .event(.workArchived) = $0 { true } else { false } }.count == 1)
    #expect(recorder.updates.contains(.event(.resyncRequired)))
    await stream.stop(clearReplay: true)
    #expect(await stream.lastEventID == nil)
    #expect(SSEClient.backoff(failures: 40, factor: 1.2) == 36)
}

@Test @MainActor func watchdogAndProgressTail() async throws {
    let clock = TestClock()
    let connector = ScriptedSSE([.events([], keepOpen: true), .status(401)], clock: clock.provider)
    let stream = SSEClient(connector: connector, clock: clock.provider, jitter: { _ in 1 })
    await stream.start(monitorNetwork: false)
    #expect(await eventual { await stream.state == .connected && clock.pendingCount == 2 })
    clock.advance(55)
    #expect(await eventual { clock.pendingCount >= 2 })
    clock.advance(1)
    #expect(await eventual { await connector.attempts.count == 2 })
    await stream.stop()

    var applied: [ProgressUpdate] = []
    let batcher = ProgressBatcher(clock: clock.provider) { applied.append($0) }
    let progress: DownloadProgressEvent = try fixture(progressJSON)
    let terminal: DownloadUpdatedEvent = try fixture(terminalDownloadJSON)
    await batcher.add(progress)
    await batcher.add(progress)
    #expect(await eventual { clock.pendingCount == 1 })
    clock.advance(0.21)
    #expect(await eventual { applied.count == 1 })
    #expect(applied == [.batch(downloads: [1: progress], imports: [:])])
    await batcher.add(progress)
    await batcher.update(terminal)
    await batcher.add(progress)
    #expect(applied.last == .removeDownload(1))
    await batcher.clear()
    clock.advance(1)
    #expect(applied.last == .clear)
}
