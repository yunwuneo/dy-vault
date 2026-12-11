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
    private(set) var mutationPending = false
    var dismissedNonLoopback = false
    var dismissedDisk = false
    var expandedBanners = false

    init(session: VaultSession, router: VaultRouter) {
        self.session = session
        self.router = router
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
            if id != nil && self.router.libraryFilter.source == .localImport {
                self.router.openLibrary()
            }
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
        if let stats { self.stats = stats }
        if let accounts { replaceAccounts(accounts) }
        if let collections { self.collections = collections }
        if let settings { self.settings = settings }
        if let jobs { activeJobs = jobs }
        if let imports { activeImports = imports }
        if let downloads { runningDownloads = downloads }
    }

    private func activeJobs(api: APIClient) async -> [JobView]? {
        async let queued = api.jobs(status: .queued, pageSize: 100)
        async let running = api.jobs(status: .running, pageSize: 100)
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
        account.canSync && !activeJobs.contains { $0.accountID == account.id && $0.scope.isListSync }
    }

    func canRetry(_ account: AccountView) -> Bool {
        account.canSync && !activeJobs.contains { $0.accountID == account.id && $0.scope == .retryDownloads }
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
        guard !mutationPending, session.authState == .authenticated else { return }
        mutationPending = true
        Task {
            defer { mutationPending = false }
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
