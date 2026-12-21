import DyVaultCore
import SwiftUI

enum DownloadQueueFilter: String, CaseIterable {
    case active = "活跃中", attention = "失败与过期", complete = "已完成", canceled = "已取消", all = "全部"

    var statuses: [DownloadStatus] {
        switch self {
        case .active: [.queued, .running]
        case .attention: [.failed, .urlExpired]
        case .complete: [.succeeded]
        case .canceled: [.canceled]
        case .all: []
        }
    }
}

struct DownloadQueuePanel: View {
    let workspace: VaultWorkspace
    @Binding var filter: DownloadQueueFilter
    @State private var pages = ConsolePages<DownloadView>()

    private struct Query: Equatable {
        let filter: DownloadQueueFilter
        let accountID: RecordID?
    }

    private var query: Query { .init(filter: filter, accountID: workspace.session.selectedAccountID) }
    private var retryAccounts: [AccountView] { workspace.scopedAccounts.filter { !$0.isArchived } }

    var body: some View {
        ConsolePanel(title: "下载队列") {
            HStack(spacing: 10) {
                Picker("下载状态", selection: $filter) {
                    ForEach(DownloadQueueFilter.allCases, id: \.self) { Text($0.rawValue).tag($0) }
                }
                .pickerStyle(.menu)
                Spacer(minLength: 0)
                if filter == .attention || filter == .all {
                    retryAll
                        .font(.caption.weight(.medium))
                }
                Button("刷新下载", systemImage: "arrow.clockwise") { Task { await load() } }
                    .labelStyle(.iconOnly).vaultHitTarget().disabled(pages.loading)
            }
            if let pause = workspace.writePause {
                Text(pause.message).font(.caption).foregroundStyle(VaultColors.warnText)
            }
            ForEach(pages.items) { item in
                Divider()
                DownloadQueueRow(workspace: workspace, item: item)
            }
            ConsolePageFooter(pages: pages, empty: "当前筛选下没有下载任务", refresh: { await load() },
                              loadMore: { await load(more: true) })
        }
        .task(id: query) {
            pages.reset()
            let updates = await workspace.session.invalidations.updates()
            await load()
            for await topics in updates where !topics.isDisjoint(with: [.downloads, .resync]) { await load() }
        }
    }

    private var picker: some View {
        Picker("下载状态", selection: $filter) {
            ForEach(DownloadQueueFilter.allCases, id: \.self) { Text($0.rawValue).tag($0) }
        }
    }

    @ViewBuilder private var retryAll: some View {
        if workspace.session.selectedAccountID == nil && workspace.accounts.count > 1 {
            Menu("重试全部失败", systemImage: "arrow.clockwise") {
                ForEach(retryAccounts) { account in
                    Button(account.displayName) { workspace.retryFailed(account) }.disabled(!workspace.canRetry(account))
                }
            }
            .disabled(workspace.mutationPending || !retryAccounts.contains(where: workspace.canRetry))
        } else {
            let account = retryAccounts.first
            Button(workspace.session.selectedAccountID == nil ? "重试全部失败" : "重试本账号失败",
                   systemImage: "arrow.clockwise") {
                if let account { workspace.retryFailed(account) }
            }
            .disabled(workspace.mutationPending || account.map(workspace.canRetry) != true)
        }
    }

    private func load(more: Bool = false) async {
        let query = query
        await pages.load(more: more) { page in
            try await workspace.session.api.downloads(status: query.filter.statuses, accountID: query.accountID, page: page)
        }
    }
}

private struct DownloadQueueRow: View {
    let workspace: VaultWorkspace
    let item: DownloadView
    @State private var sample: (bytes: Int64, time: ContinuousClock.Instant)?
    @State private var speed: Int64?
    @State private var speedUpdated: Date?
    private var store: DownloadProgressStore { workspace.session.downloadProgress }
    private var live: DownloadProgressEvent? { store.isOffline ? nil : store.progress(for: item.id) }
    private var downloaded: Int64 { live?.bytesDownloaded ?? item.bytesDownloaded }
    private var total: Int64? { live?.bytesTotal ?? item.bytesTotal }
    private var status: DownloadStatus { live?.status ?? item.status }
    private var attention: Bool { status == .failed || status == .urlExpired }

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack(alignment: .top) {
                VStack(alignment: .leading, spacing: 4) {
                    Button(item.workDesc.isEmpty ? "作品 \(item.awemeID)" : item.workDesc) { workspace.router.showWork(item.workID) }
                        .buttonStyle(.plain).foregroundStyle(VaultColors.accentText).lineLimit(2)
                    Text("\(item.assetRole?.title ?? "媒体") #\(String(format: "%03d", item.assetSortOrder))")
                        .vaultNumber(.caption)
                }
                Spacer()
                TimelineView(.periodic(from: .now, by: 1)) { timeline in
                    StatusBadge(presentation(at: timeline.date))
                }
            }
            HStack {
                if let account = workspace.account(item.accountID), workspace.session.selectedAccountID == nil {
                    Button(account.displayName) { workspace.chooseAccount(account.id) }
                        .buttonStyle(.plain).foregroundStyle(VaultColors.accentText)
                }
                Text("第 \(item.attemptCount)/\(item.maxAttempts) 次").monospacedDigit()
            }
            .font(.caption).foregroundStyle(VaultColors.textSecondary)
            if status == .running { progress }
            if status == .running || status == .queued, let jobID = item.jobID {
                Button("查看所属任务", systemImage: "list.bullet.rectangle") {
                    workspace.router.openJobs(.history(jobID))
                }.buttonStyle(.borderless)
            }
            if attention {
                if let error = item.lastError, !error.isEmpty {
                    DisclosureGroup("错误详情") {
                        if let code = item.errorCode { Text(Redactor.redact(code)).font(.caption.monospaced()) }
                        Text(Redactor.redact(error)).font(.caption).textSelection(.enabled)
                    }
                } else if let code = item.errorCode {
                    DisclosureGroup("错误详情") { Text(Redactor.redact(code)).font(.caption.monospaced()) }
                }
                if status == .urlExpired {
                    Text("媒体链接已过期，重试时会刷新作品详情。").font(.caption).foregroundStyle(VaultColors.warnText)
                }
                if !item.awemeID.hasPrefix("local_"), let account = workspace.account(item.accountID) {
                    Button("立即重试", systemImage: "arrow.clockwise") {
                        workspace.retryRemoteWork(item.workID, awemeID: item.awemeID, account: account)
                    }
                    .disabled(workspace.mutationPending || workspace.writePause != nil || !account.canSync)
                }
            }
        }
        .onChange(of: live?.bytesDownloaded, initial: true) { _, bytes in sampleSpeed(bytes) }
        .onChange(of: status) { _, value in if value != .running { sampleSpeed(nil) } }
    }

    private var progress: some View {
        VStack(alignment: .leading, spacing: 4) {
            if let total, total > 0 {
                ProgressView(value: VaultFormat.ratio(downloaded, total))
            } else {
                ProgressView()
            }
            HStack {
                Text(VaultFormat.bytes(downloaded))
                if let total, total > 0 {
                    Text("/ \(VaultFormat.bytes(total)) · \(VaultFormat.ratio(downloaded, total).formatted(.percent.precision(.fractionLength(0))))")
                }
                Spacer()
                TimelineView(.periodic(from: .now, by: 1)) { context in
                    if let speed, speedUpdated.map({ context.date.timeIntervalSince($0) < 4 }) == true {
                        Text("\(VaultFormat.bytes(speed))/s")
                    }
                }
            }.vaultNumber(.caption).foregroundStyle(VaultColors.textSecondary)
        }
        .accessibilityLabel("下载字节进度")
    }

    private func sampleSpeed(_ bytes: Int64?) {
        guard let bytes, status == .running else { sample = nil; speed = nil; speedUpdated = nil; return }
        let now = ContinuousClock.now
        if let sample, bytes >= sample.bytes {
            let interval = sample.time.duration(to: now).components
            let seconds = Double(interval.seconds) + Double(interval.attoseconds) / 1e18
            if seconds > 0 {
                let rate = Double(bytes - sample.bytes) / seconds
                speed = Int64(exactly: rate.rounded(.down))
                speedUpdated = .now
            }
        } else {
            speed = nil
        }
        sample = (bytes, now)
    }

    private func presentation(at now: Date) -> StatusPresentation {
        switch status {
        case .queued: .init("等待下载", .neutral, "clock")
        case .running: .init("下载中", .progress, "arrow.down.circle")
        case .succeeded: .init("已完成", .ok, "checkmark.circle")
        case .canceled: .init("已取消", .neutral, "slash.circle")
        case .failed, .urlExpired: retryPresentation(at: now)
        }
    }

    private func retryPresentation(at now: Date) -> StatusPresentation {
        switch item.retryState {
        case .scheduled:
            if let next = item.nextRetryAt {
                let remaining = max(0, Int(ceil(next.timeIntervalSince(now))))
                return .init("待重试 \(remaining / 60):\(String(format: "%02d", remaining % 60))", .warn, "clock.arrow.circlepath")
            }
            return .init("待重试", .warn, "clock.arrow.circlepath")
        case .pausedAccount: return .init("等待账号恢复", .warn, "pause.circle")
        case .exhausted: return .init("已耗尽重试", .danger, "xmark.circle")
        case .none, .nonRetryable:
            return status == .urlExpired ? .init("链接已过期", .warn, "link.badge.plus") : .init("失败", .danger, "xmark.circle")
        }
    }
}
