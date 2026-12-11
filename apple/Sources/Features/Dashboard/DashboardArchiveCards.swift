import Charts
import DyVaultCore
import SwiftUI

struct DashboardHeroCard: View {
    @Environment(\.dynamicTypeSize) private var dynamicType
    @State private var contentWidth: CGFloat = 0
    let data: DashboardResponse
    let workspace: VaultWorkspace

    private var router: VaultRouter { workspace.router }

    var body: some View {
        DashboardCard("归档总览") {
            if workspace.accountsLoaded && workspace.accounts.isEmpty && data.summary.totalWorks == 0 {
                VaultEmptyState(title: "档案库还是空的", icon: "archivebox",
                                description: "添加抖音账号来同步点赞和收藏，或从本地文件开始归档。") {
                    Button("添加账号") { router.openSettings(.newAccount) }.buttonStyle(.borderedProminent)
                    Button("本地导入") { router.navigate(.imports) }.buttonStyle(.bordered)
                }
            } else {
                Group {
                    if contentWidth >= 360 && !dynamicType.isAccessibilitySize {
                        HStack(spacing: VaultSpacing.lg) { ring; metrics }
                    } else {
                        VStack(spacing: VaultSpacing.lg) { ring; metrics }
                    }
                }
                .onGeometryChange(for: CGFloat.self) { $0.size.width } action: { contentWidth = $0 }
                VaultLiveProgress(workspace: workspace, reportedDownloads: data.downloads.running)
            }
            if let pause = workspace.writePause {
                Label(pause.message, systemImage: "externaldrive.badge.exclamationmark")
                    .font(.caption).foregroundStyle(VaultColors.warnText)
            }
            ViewThatFits(in: .horizontal) {
                HStack(spacing: VaultSpacing.sm) { actions }
                VStack(alignment: .leading, spacing: VaultSpacing.xs) { actions }
            }
            .buttonStyle(.bordered)
            .controlSize(.small)
        }
    }

    private var ring: some View {
        let summary = data.summary
        let eligible = max(0, summary.totalWorks - summary.metadataOnlyWorks)
        let percent = VaultFormat.ratio(summary.archivedWorks, eligible)
        let segments = [
            (StatusPresentation("已归档", .ok, "checkmark.circle"), count(.archived)),
            (StatusPresentation("下载 / 排队", .progress, "arrow.down.circle"), count(.downloading) + count(.pending)),
            (ArchiveStatus.partial.presentation, count(.partial)),
            (ArchiveStatus.failed.presentation, count(.failed)),
        ].filter { $0.1 > 0 }
        return ZStack {
            Circle().strokeBorder(VaultColors.chartTrack, lineWidth: 13)
            Chart(segments, id: \.0.title) { segment in
                SectorMark(angle: .value("作品", segment.1), innerRadius: .ratio(0.78),
                           angularInset: segments.count > 1 ? 2 : 0)
                    .cornerRadius(3)
                    .foregroundStyle(segment.0.symbolColor)
                    .accessibilityLabel(segment.0.title)
                    .accessibilityValue(segment.1.formatted())
            }
            VStack(spacing: 2) {
                Text(eligible > 0 ? percent.formatted(.percent.precision(.fractionLength(0))) : "—")
                    .vaultNumber(.title2.weight(.semibold))
                Text("完成率").font(.caption).foregroundStyle(VaultColors.textSecondary)
            }
            .accessibilityElement(children: .combine)
        }
        .frame(width: 120, height: 120)
    }

    private var metrics: some View {
        LazyVGrid(columns: Array(repeating: GridItem(.flexible(), spacing: VaultSpacing.sm),
                                 count: dynamicType.isAccessibilitySize ? 1 : 2), spacing: VaultSpacing.sm) {
            DashboardTile(status: ArchiveStatus.archived.presentation, count: data.summary.archivedWorks, large: true) {
                router.openLibrary(archive: .archived)
            }
            DashboardTile(status: .init("下载 / 排队", .progress, "arrow.down.circle"),
                          count: data.downloads.running + data.downloads.queued, large: true) {
                router.openJobs(.activeDownloads)
            }
            DashboardTile(status: .init("失败 / 需关注", .danger, "exclamationmark.circle"),
                          count: data.downloads.attentionTotal, large: true) {
                router.openJobs(.attentionDownloads)
            }
            DashboardTile(status: .init("失效已留存", .preserved, "shield.checkered"),
                          count: data.summary.unavailableRetainedWorks, large: true) {
                router.openLibrary(availability: .unavailable)
            }
        }
    }

    @ViewBuilder private var actions: some View {
        if !workspace.accounts.isEmpty { QuickSyncControl(workspace: workspace) }
        if data.downloads.manualAttention > 0 {
            retryControl
                .tint(VaultColors.dangerText)
                .disabled(workspace.mutationPending || workspace.writePause != nil)
        }
        Button("单链归档", systemImage: "plus") { router.openIngest() }
    }

    @ViewBuilder private var retryControl: some View {
        let accounts = workspace.scopedAccounts.filter { !$0.isArchived }
        let title = "重试失败（\(data.downloads.manualAttention.formatted())）"
        if accounts.count > 1 {
            Menu(title, systemImage: "arrow.counterclockwise") {
                ForEach(accounts) { account in
                    Button(account.displayName) { workspace.retryFailed(account) }
                        .disabled(!workspace.canRetry(account))
                }
            }
        } else {
            Button(title, systemImage: "arrow.counterclockwise") {
                if let account = accounts.first { workspace.retryFailed(account) }
            }
            .disabled(!(accounts.first.map(workspace.canRetry) ?? false))
            .help("需要可用的抖音账号")
        }
    }

    private func count(_ status: ArchiveStatus) -> Int64 { data.distributions.byArchiveStatus[status.rawValue, default: 0] }
}

struct DashboardArchiveStatusCard: View {
    @Environment(\.dynamicTypeSize) private var dynamicType
    let data: DashboardResponse
    let workspace: VaultWorkspace
    private let statuses: [ArchiveStatus] = [.archived, .downloading, .pending, .partial, .metadataOnly, .failed]

    var body: some View {
        DashboardCard("归档状态") {
            LazyVGrid(columns: Array(repeating: GridItem(.flexible(), spacing: VaultSpacing.sm),
                                     count: dynamicType.isAccessibilitySize ? 1 : 2), spacing: VaultSpacing.sm) {
                ForEach(statuses, id: \.self) { status in
                    DashboardTile(status: status.presentation, count: data.distributions.byArchiveStatus[status.rawValue, default: 0]) {
                        workspace.router.openLibrary(archive: status)
                    }
                }
            }
            Divider()
            HStack {
                Text("需要关注").font(.subheadline.weight(.semibold))
                Spacer()
                if data.downloads.attentionTotal > 0 {
                    Button("查看全部（\(data.downloads.attentionTotal.formatted())）", systemImage: "chevron.right") {
                        workspace.router.openJobs(.attentionDownloads)
                    }.font(.caption).buttonStyle(.plain).foregroundStyle(VaultColors.accentText)
                }
            }
            if data.downloads.attentionItems.isEmpty {
                if data.downloads.scheduledRetry > 0 {
                    Text("\(data.downloads.scheduledRetry.formatted()) 个下载等待自动重试。")
                        .font(.subheadline).foregroundStyle(VaultColors.textSecondary)
                } else if data.downloads.attentionTotal == 0 {
                    Label("当前无失败或过期下载", systemImage: "checkmark.circle")
                        .font(.subheadline).foregroundStyle(VaultColors.okText)
                }
            } else {
                ForEach(data.downloads.attentionItems.prefix(3)) { item in attentionRow(item) }
            }
        }
    }

    private func attentionRow(_ item: DashboardAttentionDownload) -> some View {
        let account = workspace.account(item.accountID)
            ?? (item.accountID == nil ? workspace.scopedAccounts.first(where: \.canSync) : nil)
        return HStack(spacing: VaultSpacing.sm) {
            VStack(alignment: .leading, spacing: 3) {
                Text(item.workDesc.isEmpty ? "作品 \(item.awemeID)" : item.workDesc)
                    .font(.subheadline.weight(.medium)).lineLimit(1)
                Text("\(item.assetRole.title) · \(attentionStatus(item))")
                    .font(.caption).foregroundStyle(VaultColors.textSecondary)
            }
            Spacer(minLength: 0)
            if let account, !account.isArchived, account.authStatus != .active {
                Button(account.authStatus == .sessionExpired ? "更新 Cookie" : "处理") {
                    workspace.router.openSettings(account.authStatus == .sessionExpired ? .credentials(account.id) : .account(account.id))
                }
            } else {
                Button("重试") {
                    if let account { workspace.retry(item, account: account) }
                }
                .disabled(workspace.mutationPending || workspace.writePause != nil || account?.canSync != true || item.awemeID.hasPrefix("local_"))
                .help(workspace.writePause?.message ?? (account?.canSync == true ? "重试此次归档" : "需要未归档且登录正常的账号"))
            }
        }
        .font(.caption).buttonStyle(.bordered).controlSize(.small)
    }

    private func attentionStatus(_ item: DashboardAttentionDownload) -> String {
        if item.retryState == .pausedAccount { return "账号暂停" }
        if item.retryState == .exhausted { return "已耗尽" }
        return item.status == .urlExpired ? "过期" : "失败"
    }
}

private struct DashboardTile: View {
    @State private var hovering = false
    let status: StatusPresentation
    let count: Int64
    var large = false
    let action: () -> Void

    var body: some View {
        Button(action: action) {
            Group {
                if large {
                    VStack(alignment: .leading, spacing: 4) { number; label }
                } else {
                    ViewThatFits(in: .horizontal) {
                        HStack(spacing: 5) { label; Spacer(minLength: 0); number }
                        VStack(alignment: .leading, spacing: 4) { label; number }
                    }
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(.horizontal, VaultSpacing.sm)
            .padding(.vertical, 6)
            .frame(minHeight: VaultSpacing.hitTarget)
            .background(hovering ? status.tone.fill : VaultColors.surfaceSubtle,
                        in: .rect(cornerRadius: VaultRadius.inset(VaultRadius.xl, by: VaultSpacing.sm)))
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .onHover { hovering = $0 }
        .accessibilityLabel(status.title)
        .accessibilityValue(count.formatted())
    }

    private var label: some View {
        HStack(spacing: 4) {
            StatusIndicator(status: status)
            Text(status.title).font(.caption).foregroundStyle(VaultColors.textSecondary)
        }
    }

    private var number: some View {
        Text(count.formatted()).vaultNumber(large ? .title2.weight(.semibold) : .subheadline.weight(.semibold))
            .foregroundStyle(status.tone.text)
    }
}

struct VaultLiveProgress: View {
    @State private var samples: [RecordID: Sample] = [:]
    @State private var rate: Int64 = 0
    let workspace: VaultWorkspace
    var reportedDownloads: Int64 = 0
    var compact = false

    private struct Sample: Equatable {
        let bytes: Int64
        let instant: ContinuousClock.Instant
    }

    private struct Transfer: Equatable {
        let id: RecordID
        let downloaded: Int64
        let total: Int64?
    }

    private var transfers: [Transfer] {
        var values = Dictionary(uniqueKeysWithValues: workspace.runningDownloads.map {
            ($0.id, Transfer(id: $0.id, downloaded: $0.bytesDownloaded, total: $0.bytesTotal))
        })
        for download in workspace.liveDownloads {
            values[download.id] = .init(id: download.id, downloaded: download.bytesDownloaded, total: download.bytesTotal)
        }
        return values.values.sorted { $0.id < $1.id }
    }

    var body: some View {
        let transfers = transfers
        let count = max(reportedDownloads, Int64(transfers.count))
        let job = workspace.scopedJobs.first { $0.status == .running && $0.scope.isListSync }
        let downloaded = transfers.reduce(Int64(0)) { $0 + $1.downloaded }
        let total = transfers.reduce(Int64(0)) { $0 + ($1.total ?? 0) }
        let hasTotal = !transfers.isEmpty && count == transfers.count && transfers.allSatisfy { ($0.total ?? 0) > 0 }
        if count > 0 || job != nil || (compact && !workspace.scopedJobs.isEmpty) {
            VStack(alignment: .leading, spacing: compact ? 2 : 7) {
                HStack(spacing: VaultSpacing.sm) {
                    StatusIndicator(status: JobStatus.running.presentation, pulse: true)
                    Text(count > 0 ? "下载中 · \(count.formatted()) 个任务" : workspace.syncLabel)
                        .lineLimit(compact ? 1 : nil)
                    Spacer(minLength: 0)
                    if rate > 0 && !workspace.session.downloadProgress.isOffline {
                        Text("\(VaultFormat.bytes(rate))/s")
                    }
                }.vaultNumber(.caption.weight(.medium))
                if !compact && !transfers.isEmpty {
                    Text(hasTotal ? "\(VaultFormat.bytes(downloaded)) / \(VaultFormat.bytes(total))" : VaultFormat.bytes(downloaded))
                        .vaultNumber(.caption2)
                        .foregroundStyle(VaultColors.textSecondary)
                }
                if hasTotal {
                    ProgressView(value: VaultFormat.ratio(downloaded, total)).accessibilityLabel("活跃下载进度")
                } else if !compact {
                    ProgressView().accessibilityLabel(count > 0 ? "活跃下载" : "正在同步")
                }
            }
            .padding(compact ? 0 : VaultSpacing.md)
            .background(compact ? Color.clear : VaultColors.surfaceSubtle,
                        in: .rect(cornerRadius: VaultRadius.md))
            .task(id: transfers) {
                sample(transfers)
                guard rate > 0 else { return }
                do { try await Task.sleep(for: .seconds(5)) } catch { return }
                rate = 0
            }
        }
    }

    private func sample(_ transfers: [Transfer]) {
        let now = ContinuousClock.now
        let live = Set(workspace.liveDownloads.map(\.id))
        var next: [RecordID: Sample] = [:]
        var bytesPerSecond: Double = 0
        for transfer in transfers where live.contains(transfer.id) {
            if let prior = samples[transfer.id] {
                let elapsed = (now - prior.instant).components
                let seconds = Double(elapsed.seconds) + Double(elapsed.attoseconds) / 1e18
                if seconds >= 0.12 && seconds <= 5 {
                    bytesPerSecond += Double(max(0, transfer.downloaded - prior.bytes)) / seconds
                }
            }
            next[transfer.id] = .init(bytes: transfer.downloaded, instant: now)
        }
        samples = next
        rate = Int64(min(Double(Int64.max).nextDown, bytesPerSecond))
    }
}
