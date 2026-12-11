import DyVaultCore
import SwiftUI

@MainActor @Observable
final class VaultWorkspace {
    let session: VaultSession
    let router: VaultRouter
    private(set) var accounts: [AccountView] = []
    private(set) var accountsLoaded = false
    private(set) var collections: [CollectionView] = []
    private(set) var stats: Stats?
    private(set) var settings: RuntimeSettings?
    private(set) var activeJobs: [JobView] = []
    private(set) var activeImports: [ImportBatchView] = []
    private(set) var runningDownloads: [DownloadView] = []
    private(set) var storageStatus: StorageStatusView?
    private(set) var storageAccess: StorageAccessState = .unknown
    private(set) var storageError: String?
    private var notifiedSwitchMigrationIDs: Set<RecordID> = []
    private var toastFetchTasks: [RecordID: Task<Void, Never>] = [:]
    private var storageMonitorID = UUID()
    private var storageRequest = 0
    private var reloadingStorage = false
    private var lastStorageStats: Stats?
    private var readStorageReceipt: String?
    private var hiddenBackups: Set<String> = []
    private var observedCleanups: Set<String> = []
    private var notifiedCleanups: Set<String> = []
    private var storageSwitchPending = false
    private var pendingSwitchEvents: Set<RecordID> = []
    var dismissedStorageOperations: Set<String> = []
    var showingStorageSettings = false
    private(set) var mutationPending = false
    var dismissedNonLoopback = false
    var dismissedDisk = false
    var expandedBanners = false

    init(session: VaultSession, router: VaultRouter) {
        self.session = session
        self.router = router
        self.readStorageReceipt = UserDefaults.standard.string(
            forKey: "dy_vault_storage_read_result_\(session.profile.id.uuidString)"
        )
    }

    var selectedAccount: AccountView? { account(session.selectedAccountID) }
    var authorized: Bool {
        session.authState == .authenticated && session.authView?.authenticated == true && !session.modeChanged
    }
    var scopedAccounts: [AccountView] {
        guard let id = session.selectedAccountID else { return accounts }
        return accounts.filter { $0.id == id }
    }

    var showAccountContext: Bool {
        accounts.count > 1 || accounts.contains(where: \.isArchived) || session.selectedAccountID != nil
    }

    var worstAccountStatus: AccountStatus? {
        scopedAccounts.filter { !$0.isArchived }.map(\.authStatus).max { $0.severity < $1.severity }
    }

    var accountWithWorstStatus: AccountView? {
        accounts.filter { !$0.isArchived }.max { $0.authStatus.severity < $1.authStatus.severity }
    }

    var scopedJobs: [JobView] {
        guard let id = session.selectedAccountID else { return activeJobs }
        return activeJobs.filter { $0.accountID == id }
    }

    var runningSyncAccounts: Int {
        Set(scopedJobs.filter { $0.scope.isListSync && $0.status == .running }.map(\.accountID)).count
    }

    var activeImportStatus: ImportStatus? {
        activeImports.first { [.uploading, .scanning, .queued, .running].contains($0.status) }?.status
            ?? activeImports.first { $0.status == .previewReady }?.status
    }

    var syncLabel: String {
        if runningSyncAccounts > 1 { return "\(runningSyncAccounts) 个账号同步中" }
        let downloading = max(liveDownloads.count, runningDownloads.count)
        if downloading > 0 { return "下载中 · \(downloading) 个任务" }
        if let running = scopedJobs.first(where: { $0.status == .running }) {
            return running.pagesFetched > 0 ? "同步中 · 第 \(running.pagesFetched) 页" : "同步中"
        }
        if !scopedJobs.isEmpty { return "同步任务已入队" }
        if let lastSync = stats?.lastSyncAt {
            return lastSync.formatted(.relative(presentation: .named))
        }
        return "尚未同步"
    }

    var overviewWarning: Bool {
        (worstAccountStatus?.severity ?? 0) >= 3 || (stats?.unacknowledgedEvents ?? 0) > 0
            || (stats?.pendingRetryDownloads ?? 0) > 0 || (stats?.byArchiveStatus["failed"] ?? 0) > 0
    }

    var liveDownloads: [DownloadProgressEvent] {
        guard !session.downloadProgress.isOffline else { return [] }
        let id = session.selectedAccountID
        return session.downloadProgress.runningDownloads.filter { id == nil || $0.accountID == id }
    }

    func account(_ id: RecordID?) -> AccountView? {
        guard let id else { return nil }
        return accounts.first { $0.id == id }
    }

    func replaceAccounts(_ values: [AccountView]) {
        accounts = values
        accountsLoaded = true
        if let current = session.selectedAccountID, account(current) == nil {
            session.selectedAccountID = nil
            router.notify("账号已不可用，已切换到全部账号", tone: .warn)
        }
    }

    func mergeAccount(_ value: AccountView) {
        if let index = accounts.firstIndex(where: { $0.id == value.id }) { accounts[index] = value }
        else { accounts.append(value) }
    }

    func removeAccount(_ id: RecordID) {
        accounts.removeAll { $0.id == id }
        if session.selectedAccountID == id { session.selectedAccountID = nil }
    }

    func chooseAccount(_ id: RecordID?) {
        guard session.selectedAccountID != id else { return }
        router.allowLeavingImport {
            self.session.selectedAccountID = id
            if id != nil { self.router.clearCreatorFilterForAccountChange() }
            if id != nil && self.router.libraryFilter.source == .localImport {
                self.router.openLibrary()
            }
        }
    }

    var storageOffline: Bool { (storageStatus?.health ?? lastStorageStats?.storageStatus) == .offline }
    var writePause: WritePausedReason? { .resolve(storage: storageStatus, stats: lastStorageStats) }
    var storageOperationActive: Bool {
        if let storageStatus { return storageStatus.activeMigration != nil }
        return lastStorageStats?.storageMigrationActive == true
    }
    var canRequestStorage: Bool {
        authorized && session.capabilities.canManageStorage && storageAccess != .forbidden
    }

    private var storageResultReadKey: String { "dy_vault_storage_read_result_\(session.profile.id.uuidString)" }

    var unreadStorageResult: StorageMigrationView? {
        guard canRequestStorage, let result = storageStatus?.latestMigration?.summary, !result.isOperationActive,
              !isStorageResultRead(result) else { return nil }
        return result
    }

    func isStorageResultRead(_ migration: StorageMigrationView) -> Bool {
        readStorageReceipt == StoragePresentation.receipt(migration)
    }

    func markStorageResultRead(_ migration: StorageMigrationView) {
        let receipt = StoragePresentation.receipt(migration)
        readStorageReceipt = receipt
        UserDefaults.standard.set(receipt, forKey: storageResultReadKey)
    }

    func isBackupHidden(_ migration: StorageMigrationView) -> Bool {
        let key = StoragePresentation.backupKey(serverID: session.profile.id, migration: migration)
        return hiddenBackups.contains(key) || UserDefaults.standard.bool(forKey: key)
    }

    func hideBackup(_ migration: StorageMigrationView) {
        let key = StoragePresentation.backupKey(serverID: session.profile.id, migration: migration)
        hiddenBackups.insert(key)
        UserDefaults.standard.set(true, forKey: key)
    }

    func handleStorageAccessError(_ error: any Error) {
        guard (error as? DyVaultError)?.isStorageForbidden == true, storageAccess != .forbidden else { return }
        storageAccess = .forbidden
        storageStatus = nil
        storageError = nil
        storageRequest += 1
        Task { await session.invalidations.invalidateNow([.storage]) }
    }

    func performStorageSwitch(reset: Bool = false, request: () async throws -> StorageSwitchResponse) async throws {
        guard canRequestStorage else { throw DyVaultError.clientValidation("当前连接无法管理存储。") }
        guard !storageSwitchPending else { throw DyVaultError.clientValidation("正在提交其他存储切换。") }
        storageSwitchPending = true
        defer {
            storageSwitchPending = false
            let events = pendingSwitchEvents
            pendingSwitchEvents.removeAll()
            for id in events { scheduleSwitchToast(id, epoch: session.authEpoch) }
        }
        let epoch = session.authEpoch
        let result = try await request()
        guard canRequestStorage, session.authEpoch == epoch else { throw DyVaultError.cancelled }
        if let migration = result.migration { markSwitchNotified(migration.id) }
        storageRequest += 1
        applyStorage(result.storage)
        router.notify(reset ? "已恢复默认媒体库路径"
                      : "媒体库已切换到 \(StoragePathFormatter.shortPath(result.storage.configuredPath))")
        await session.invalidations.invalidateSoon([.storage, .storageMigrations, .stats, .library, .imports])
    }

    func didChangeStorageMigration(_ migration: StorageMigrationDetailView) async {
        guard canRequestStorage else { return }
        session.migrationProgress.rememberCancellation(migration.summary)
        observeCleanup(migration.summary)
        await refreshStorage()
        await session.invalidations.invalidateSoon([.storage, .storageMigrations, .storageMigration(migration.id), .stats, .imports])
    }

    private func observeCleanup(_ migration: StorageMigrationView) {
        guard migration.cleanupStartedAtRaw != nil else { return }
        let key = StoragePresentation.dismissalKey(migration)
        if migration.cleanupStatus == .running {
            if !notifiedCleanups.contains(key) { observedCleanups.insert(key) }
        } else if observedCleanups.remove(key) != nil, migration.cleanupStatus == .succeeded,
                  notifiedCleanups.insert(key).inserted {
            router.notify("已清理旧目录，释放 \(VaultFormat.bytes(migration.cleanupBytesFreed))")
        }
    }

    private func applyStorage(_ value: StorageStatusView) {
        if let latest = value.latestMigration?.summary, readStorageReceipt == String(latest.id) {
            markStorageResultRead(latest)
        }
        let previous = storageStatus?.latestMigration?.summary
        storageStatus = value
        storageError = nil
        storageAccess = .allowed
        for detail in [value.activeMigration, value.latestMigration] {
            guard let migration = detail?.summary else { continue }
            session.migrationProgress.rememberCancellation(migration)
            if migration.cleanupStatus == .succeeded, previous?.id == migration.id,
               previous?.createdAt == migration.createdAt, previous?.cleanupStatus != .succeeded {
                observedCleanups.insert(StoragePresentation.dismissalKey(migration))
            }
            observeCleanup(migration)
        }
    }

    @discardableResult
    func markSwitchNotified(_ id: RecordID) -> Bool { notifiedSwitchMigrationIDs.insert(id).inserted }

    func monitorStorage() async {
        let monitorID = UUID()
        storageMonitorID = monitorID
        cancelSwitchToasts()
        guard authorized else {
            storageStatus = nil
            storageError = nil
            storageAccess = .unknown
            lastStorageStats = nil
            return
        }
        storageAccess = session.capabilities.canManageStorage ? .unknown : .forbidden
        guard canRequestStorage else { return }
        let epoch = session.authEpoch
        let invalidations = await session.invalidations.updates()
        let updates = await session.sse.updates()
        guard !Task.isCancelled, storageMonitorID == monitorID, canRequestStorage, session.authEpoch == epoch else { return }
        await withTaskGroup(of: Void.self) { group in
            group.addTask { await self.monitorStorageInvalidations(invalidations, epoch: epoch) }
            group.addTask { await self.monitorStorageSwitches(updates, epoch: epoch) }
            _ = await group.next()
            group.cancelAll()
        }
        if storageMonitorID == monitorID { cancelSwitchToasts() }
    }

    private func monitorStorageInvalidations(_ updates: AsyncStream<Set<InvalidationTopic>>, epoch: UInt64) async {
        await refreshStorage()
        guard canRequestStorage else { return }
        for await topics in updates {
            guard !Task.isCancelled, canRequestStorage, session.authEpoch == epoch else { return }
            if topics.contains(.resync) || topics.contains(.storage) {
                await refreshStorage()
                if !canRequestStorage { return }
            }
        }
    }

    private func cancelSwitchToasts() {
        for task in toastFetchTasks.values { task.cancel() }
        toastFetchTasks.removeAll()
        pendingSwitchEvents.removeAll()
    }

    private func monitorStorageSwitches(_ updates: AsyncStream<SSEUpdate>, epoch: UInt64) async {
        for await update in updates {
            guard !Task.isCancelled, canRequestStorage, session.authEpoch == epoch else { return }
            guard case .event(.storageMigrationUpdated(let migration)) = update else { continue }
            observeCleanup(migration)
            guard migration.isInitialSwitchCompletion else { continue }
            if storageSwitchPending { pendingSwitchEvents.insert(migration.id) }
            else { scheduleSwitchToast(migration.id, epoch: epoch) }
        }
    }

    private func scheduleSwitchToast(_ id: RecordID, epoch: UInt64) {
        guard canRequestStorage, markSwitchNotified(id) else { return }
        toastFetchTasks[id] = Task { [weak self, session] in
            defer { self?.toastFetchTasks[id] = nil }
            guard !Task.isCancelled, self?.canRequestStorage == true, session.authEpoch == epoch else { return }
            do {
                let detail = try await session.api.storageMigration(id)
                guard !Task.isCancelled, let self, self.canRequestStorage, session.authEpoch == epoch else { return }
                self.router.notify("媒体库已切换到 \(StoragePathFormatter.shortPath(detail.targetPath))")
            } catch {
                guard !Task.isCancelled, session.authEpoch == epoch else { return }
                self?.handleStorageAccessError(error)
            }
        }
    }

    func pollStorageIfActive() async {
        let epoch = session.authEpoch
        let account = session.selectedAccountID
        while !Task.isCancelled, authorized, storageOperationActive, session.isForeground, storageAccess != .forbidden {
            do { try await Task.sleep(for: .seconds(5)) }
            catch { return }
            guard epoch == session.authEpoch, account == session.selectedAccountID, authorized,
                  storageOperationActive, session.isForeground else { return }
            await refreshStorage()
        }
    }

    func refreshStorage() async { await fetchStorage(reload: false) }
    func reloadStorage() async { await fetchStorage(reload: true) }

    private func fetchStorage(reload: Bool) async {
        guard canRequestStorage, !reloadingStorage else { return }
        if reload { reloadingStorage = true }
        defer { if reload { reloadingStorage = false } }
        let epoch = session.authEpoch
        storageRequest += 1
        let request = storageRequest
        do {
            let value = try await (reload ? session.api.reloadStorage() : session.api.storageStatus())
            guard !Task.isCancelled, authorized, epoch == session.authEpoch, request == storageRequest else { return }
            applyStorage(value)
            if reload { await session.invalidations.invalidateSoon([.stats]) }
        } catch {
            guard !Task.isCancelled, authorized, epoch == session.authEpoch, request == storageRequest else { return }
            if (error as? DyVaultError)?.isStorageForbidden == true {
                handleStorageAccessError(error)
            } else {
                storageError = vaultErrorMessage(error)
            }
        }
    }

    func triggerCreatorsSync(_ accounts: [AccountView], mode: SyncJobMode) {
        submitSync(accounts) { .creators(accountID: $0, mode: mode) }
    }

    func triggerCreatorSync(_ creator: CreatorView, mode: SyncJobMode) {
        guard creator.kind == .online, creator.state == .active, creatorAccountIssue(creator.accountID) == nil,
              let account = account(creator.accountID), canSync(account),
              mode != .deep || !creator.isUpstreamUnavailable else { return }
        runMutation {
            let job = try await self.session.api.syncCreator(creator.id, mode: mode)
            self.mergeJobs([job])
            self.router.notify("同步任务 #\(job.id) 已入队")
        }
    }

    func monitor(accountID: RecordID?) async {
        if stats?.accountID != accountID {
            stats = nil
            collections = []
            runningDownloads = []
        }
        let invalidations = await session.invalidations.updates()
        await load([.resync], accountID: accountID)
        for await topics in invalidations {
            guard !Task.isCancelled else { return }
            await load(topics, accountID: accountID)
        }
    }

    private func load(_ topics: Set<InvalidationTopic>, accountID: RecordID?) async {
        let all = topics.contains(.resync)
        let api = session.api
        async let newStats: Stats? = all || !topics.isDisjoint(with: [.stats, .events]) ? try? api.stats(accountID: accountID) : nil
        async let newAccounts: [AccountView]? = all || topics.contains(.accounts) ? try? api.accounts() : nil
        async let newCollections: [CollectionView]? = all || topics.contains(.collections) ? try? api.collections(accountID: accountID) : nil
        async let newSettings: RuntimeSettings? = all ? try? api.settings() : nil
        async let newJobs: [JobView]? = all || topics.contains(.jobs) ? activeJobs(api: api) : nil
        async let newImports: [ImportBatchView]? = all || topics.contains(.imports) ? imports(api: api) : nil
        async let newDownloads: [DownloadView]? = all || topics.contains(.downloads)
            ? try? api.downloads(status: [.running], accountID: accountID, pageSize: 100).items : nil

        let (stats, accounts, collections, settings, jobs, imports, downloads) =
            await (newStats, newAccounts, newCollections, newSettings, newJobs, newImports, newDownloads)
        guard !Task.isCancelled, session.selectedAccountID == accountID,
              session.authState == .authenticated else { return }
        if let stats { self.stats = stats; lastStorageStats = stats }
        if let accounts { replaceAccounts(accounts) }
        if let collections { self.collections = collections }
        if let settings { self.settings = settings }
        if let jobs { activeJobs = jobs }
        if let imports { activeImports = imports }
        if let downloads { runningDownloads = downloads }
    }

    private func activeJobs(api: APIClient) async -> [JobView]? {
        async let queued = api.jobs(status: .queued, includeCreatorScopes: true, pageSize: 100)
        async let running = api.jobs(status: .running, includeCreatorScopes: true, pageSize: 100)
        return try? await running.items + queued.items
    }

    private func imports(api: APIClient) async -> [ImportBatchView] {
        let statuses: [ImportStatus] = [.uploading, .scanning, .queued, .running, .previewReady]
        return await withTaskGroup(of: ImportBatchView?.self) { group in
            for status in statuses {
                group.addTask { try? await api.importBatches(status: status, pageSize: 1).items.first }
            }
            var batches: [ImportBatchView] = []
            for await batch in group {
                if let batch { batches.append(batch) }
            }
            return batches
        }
    }

    func canSync(_ account: AccountView) -> Bool {
        writePause == nil && account.canSync && !activeJobs.contains { $0.accountID == account.id && $0.scope.isListSync }
    }

    func canRetry(_ account: AccountView) -> Bool {
        writePause == nil && account.canSync && !activeJobs.contains { $0.accountID == account.id && $0.scope == .retryDownloads }
    }

    func sync(_ accounts: [AccountView]) {
        submitSync(accounts) { .all(accountID: $0, mode: .incremental) }
    }

    func syncCollections(_ accounts: [AccountView], collectionID: RecordID?, mode: SyncJobMode) {
        submitSync(accounts) { accountID in
            if let collectionID { return .singleCollection(accountID: accountID, collectionID: collectionID, mode: mode) }
            return .collections(accountID: accountID, mode: mode)
        }
    }

    func submitSync(_ accounts: [AccountView], request: @escaping (RecordID) -> JobInput) {
        runMutation {
            var admitted: [JobView] = []
            var failure: (any Error)?
            for account in accounts where self.canSync(account) {
                do {
                    admitted.append(try await self.session.api.triggerJob(request(account.id)))
                } catch {
                    if Task.isCancelled || self.session.authState != .authenticated { throw error }
                    if failure == nil { failure = error }
                }
            }
            self.mergeJobs(admitted)
            if let failure, !admitted.isEmpty {
                self.router.notify("已提交 \(admitted.count.formatted()) 个同步任务。\(vaultErrorMessage(failure))", tone: .warn)
            } else if let failure {
                throw failure
            } else if admitted.count == 1, let job = admitted.first {
                self.router.notify("同步任务 #\(job.id) 已入队")
            } else if !admitted.isEmpty {
                self.router.notify("\(admitted.count.formatted()) 个同步任务已入队")
            }
        }
    }

    func retryFailed(_ account: AccountView) {
        guard canRetry(account) else { return }
        runMutation {
            let job = try await self.session.api.retryFailedDownloads(.init(accountID: account.id))
            self.mergeJobs([job])
            self.router.notify("失败下载的重试任务已入队")
        }
    }

    func retry(_ item: DashboardAttentionDownload, account: AccountView) {
        retryRemoteWork(item.workID, awemeID: item.awemeID, account: account)
    }

    func retryRemoteWork(_ id: RecordID, awemeID: String, account: AccountView) {
        guard account.canSync, awemeID.range(of: #"\A[0-9]{1,32}\z"#, options: .regularExpression) != nil else { return }
        runMutation {
            let job = try await self.session.api.retryWork(id, .init(accountID: account.id))
            self.mergeJobs([job])
            self.router.notify("作品重试任务 #\(job.id) 已入队")
        }
    }

    func retry(_ work: WorkSummary, accountID: RecordID?) {
        guard work.canRetryMedia else { return }
        if let accountID, let account = account(accountID), !canRetry(account) { return }
        runMutation {
            let job = try await self.session.api.retryWork(work.id, .init(accountID: accountID))
            self.mergeJobs([job])
            self.router.notify("作品重试任务 #\(job.id) 已入队")
            await self.session.invalidations.invalidateSoon([.work(work.id)])
        }
    }

    private func runMutation(_ action: @escaping () async throws -> Void) {
        guard !mutationPending, authorized else { return }
        guard writePause == nil else {
            if let writePause { router.notify(writePause.message, tone: .warn) }
            return
        }
        mutationPending = true
        Task {
            defer { mutationPending = false }
            guard authorized, writePause == nil else { return }
            do {
                try await action()
                await session.invalidations.invalidateSoon([.jobs, .downloads, .stats])
            } catch {
                if session.authState == .authenticated && (error as? DyVaultError) != .cancelled {
                    if case .api(409, "CONFLICT_JOB_RUNNING", _, _, _) = error as? DyVaultError {
                        router.notify(vaultErrorMessage(error), tone: .warn)
                    } else {
                        router.notify(vaultErrorMessage(error), tone: .danger)
                    }
                }
            }
        }
    }

    private func mergeJobs(_ submitted: [JobView]) {
        let ids = Set(submitted.map(\.id))
        activeJobs = submitted + activeJobs.filter { !ids.contains($0.id) }
    }
}

extension SSEConnectionState {
    var presentation: StatusPresentation {
        switch self {
        case .connected: .init("实时同步已连接", .ok, "wifi")
        case .connecting: .init("正在连接实时同步", .progress, "wifi")
        case .reconnecting: .init("连接重连中…", .warn, "wifi.exclamationmark")
        case .fallbackPolling: .init("轮询同步中", .warn, "arrow.clockwise")
        case .disconnected: .init("实时同步已断开", .neutral, "wifi.slash")
        }
    }

    var canReconnect: Bool { self == .disconnected || self == .reconnecting || self == .fallbackPolling }
}

extension WritePausedReason {
    var message: String {
        switch self {
        case .storageUnavailable(readOnly: false): "媒体库离线，写入已暂停"
        case .storageUnavailable(readOnly: true): "媒体库为只读，写入已暂停"
        case .migration: "媒体库正在迁移，写入已暂停"
        }
    }
}
