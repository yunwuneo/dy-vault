#if os(iOS)
import Charts
import DyVaultCore
import SwiftUI

enum PhoneHubRoute: Hashable {
    case jobs
    case events
    case unavailable
    case imports
    case analytics
    case settings(SettingsSection)
}

struct VaultHubView: View {
    let workspace: VaultWorkspace
    let serverName: String
    let openServers: () -> Void
    let accountIndicator: StatusPresentation?
    let storageIndicator: StatusPresentation?
    let onSelectRoute: (PhoneHubRoute) -> Void

    @State private var dashboard: DashboardResponse?
    @State private var loading = false
    @State private var issue: String?
    @State private var groupedEventCount: Int = 0
    @State private var topEventSummary: String?
    @State private var acknowledgingEvents = false

    private var router: VaultRouter { workspace.router }

    var body: some View {
        List {
            if hasCriticalBanners {
                Section {
                    GlobalBannersView(workspace: workspace).listRow
                }
                .listRowBackground(VaultColors.surface)
            }

            Section {
                summaryHero
                    .listRowInsets(EdgeInsets(top: 14, leading: 16, bottom: 14, trailing: 16))
            }
            .listRowBackground(VaultColors.surface)

            if let eventSummary = activeEventsBannerText {
                Section {
                    activeEventsCard(eventSummary)
                } header: {
                    Text("需关注")
                }
                .listRowBackground(VaultColors.surface)
            }

            Section("档案工作台") {
                hubNavRow(.jobs, title: "同步与下载", icon: "arrow.trianglehead.2.clockwise", tint: VaultColors.textSecondary) {
                    jobsTrailing
                }
                hubNavRow(.events, title: "系统事件", icon: "bell", tint: hasUnreadEvents ? VaultColors.warnDot : VaultColors.textSecondary) {
                    eventsTrailing
                }
                hubNavRow(.unavailable, title: "已失效留存", icon: "shield.checkered", tint: VaultColors.preservedDot) {
                    if let count = workspace.stats?.unavailableWorks, count > 0 {
                        Text(count.formatted()).vaultNumber(.subheadline).foregroundStyle(.secondary)
                    }
                }
                hubNavRow(.imports, title: "本地导入", icon: "square.and.arrow.down", tint: VaultColors.textSecondary) {
                    if let status = workspace.activeImportStatus {
                        Text(status == .previewReady ? "待预检" : "导入中")
                            .font(.caption.weight(.medium))
                            .foregroundStyle(status == .previewReady ? VaultColors.warnText : VaultColors.progressText)
                    }
                }
                hubNavRow(.analytics, title: "归档统计与存储", icon: "chart.bar.xaxis", tint: VaultColors.textSecondary) {
                    if let bytes = workspace.stats?.totalSizeBytes, bytes > 0 {
                        Text(VaultFormat.bytes(bytes)).vaultNumber(.subheadline).foregroundStyle(.secondary)
                    }
                }
            }
            .listRowBackground(VaultColors.surface)

            Section("账号与设置") {
                ForEach(SettingsSection.allCases, id: \.self) { section in
                    hubNavRow(.settings(section), title: section.rawValue, icon: section.icon, tint: VaultColors.textSecondary) {
                        settingsTrailing(section)
                    }
                }
                Button(action: openServers) {
                    HStack(spacing: 12) {
                        Image(systemName: "server.rack")
                            .font(.body.weight(.medium))
                            .foregroundStyle(VaultColors.textSecondary)
                            .frame(width: 24, alignment: .center)
                        Text("切换或管理服务器")
                            .foregroundStyle(VaultColors.textPrimary)
                        Spacer(minLength: 0)
                        Text(serverName)
                            .font(.caption)
                            .foregroundStyle(.secondary)
                            .lineLimit(1)
                        Image(systemName: "chevron.right")
                            .font(.caption2.weight(.semibold))
                            .foregroundStyle(VaultColors.textTertiary)
                    }
                    .contentShape(.rect)
                }
                .buttonStyle(.plain)
            }
            .listRowBackground(VaultColors.surface)
        }
        .listStyle(.insetGrouped)
        .scrollContentBackground(.hidden)
        .background(VaultColors.vaultCanvas.ignoresSafeArea())
        .navigationTitle("工作台与设置")
        .navigationBarTitleDisplayMode(.inline)
        .toolbar {
            if workspace.showAccountContext {
                ToolbarItem(placement: .topBarLeading) {
                    Button {
                        workspace.router.sheet = .accounts
                    } label: {
                        HStack(spacing: 4) {
                            Image(systemName: workspace.selectedAccount == nil ? "person.2" : "person.crop.circle.fill")
                            Text(workspace.selectedAccount?.displayName ?? "全部账号")
                                .font(.subheadline)
                                .lineLimit(1)
                        }
                    }
                    .accessibilityLabel("切换账号视角")
                }
            }
            ToolbarItem(placement: .primaryAction) {
                Button {
                    router.openIngest()
                } label: {
                    Image(systemName: "plus")
                }
                .accessibilityLabel("单链归档")
            }
        }
        .refreshable {
            await loadAll()
        }
        .task(id: workspace.session.selectedAccountID) {
            await loadAll()
        }
        .task {
            let updates = await workspace.session.invalidations.updates()
            for await topics in updates {
                guard !Task.isCancelled else { return }
                if !topics.isDisjoint(with: [.stats, .jobs, .downloads, .events, .resync, .accounts, .storage]) {
                    await loadAll()
                }
            }
        }
    }

    private var hasCriticalBanners: Bool {
        if case .storageUnavailable = workspace.writePause { return true }
        if workspace.accounts.contains(where: { !$0.isArchived && $0.authStatus.severity >= 3 }) { return true }
        if workspace.session.authView?.authMode == .local && workspace.session.authView?.nonLoopbackWarning == true
            && !workspace.dismissedNonLoopback { return true }
        if workspace.storageOperationActive { return true }
        if let latest = workspace.unreadStorageResult, storageResultIssue(migration: latest) != nil { return true }
        return false
    }

    private var hasUnreadEvents: Bool {
        (workspace.stats?.unacknowledgedEvents ?? 0) > 0 || groupedEventCount > 0
    }

    private var activeEventsBannerText: String? {
        guard hasUnreadEvents else { return nil }
        if let topEventSummary { return topEventSummary }
        let raw = workspace.stats?.unacknowledgedEvents ?? 0
        return raw > 0 ? "有未处理的系统告警，点击查看详情" : nil
    }

    @ViewBuilder private var summaryHero: some View {
        let stats = workspace.stats
        let total = dashboard?.summary.totalWorks ?? stats?.totalWorks ?? 0
        let archived = dashboard?.summary.archivedWorks ?? stats?.archivedWorks ?? 0
        let metaOnly = dashboard?.summary.metadataOnlyWorks ?? (stats?.byArchiveStatus["metadata_only"] ?? 0)
        let eligible = max(0, total - metaOnly)
        let percent = VaultFormat.ratio(archived, eligible)
        let activeDownloads = (dashboard?.downloads.running ?? 0) + (dashboard?.downloads.queued ?? 0)
        let attentionCount = dashboard?.downloads.attentionTotal ?? 0
        let manualAttention = dashboard?.downloads.manualAttention ?? 0

        VStack(alignment: .leading, spacing: 14) {
            if workspace.accountsLoaded && workspace.accounts.isEmpty && total == 0 {
                VStack(alignment: .leading, spacing: 8) {
                    Text("开始建立个人抖音档案库").font(.headline)
                    Text("添加抖音账号定时同步点赞与收藏，或直接导入本地视频。")
                        .font(.subheadline).foregroundStyle(.secondary)
                    HStack(spacing: 10) {
                        Button("添加账号") { router.openSettings(.newAccount) }
                            .buttonStyle(.borderedProminent)
                        Button("本地导入") { router.navigate(.imports) }
                            .buttonStyle(.bordered)
                    }
                    .controlSize(.regular)
                    .padding(.top, 2)
                }
            } else {
                HStack(spacing: 16) {
                    ZStack {
                        Circle()
                            .stroke(VaultColors.chartTrack, lineWidth: 7)
                        Circle()
                            .trim(from: 0, to: percent)
                            .stroke(VaultColors.okDot, style: StrokeStyle(lineWidth: 7, lineCap: .round))
                            .rotationEffect(.degrees(-90))
                        Text(eligible > 0 ? percent.formatted(.percent.precision(.fractionLength(0))) : "—")
                            .vaultNumber(.subheadline.weight(.semibold))
                    }
                    .frame(width: 62, height: 62)
                    .accessibilityElement(children: .ignore)
                    .accessibilityLabel("归档完成率")
                    .accessibilityValue(eligible > 0 ? percent.formatted(.percent.precision(.fractionLength(0))) : "暂无")

                    VStack(alignment: .leading, spacing: 4) {
                        Text("\(archived.formatted()) 件已归档")
                            .vaultNumber(.title3.weight(.bold))
                        HStack(spacing: 6) {
                            if let bytes = stats?.totalSizeBytes {
                                Text(VaultFormat.bytes(bytes))
                            }
                            if let creators = stats?.totalCreators, creators > 0 {
                                Text("· \(creators.formatted()) 位博主")
                            }
                            if let collections = stats?.totalCollections, collections > 0 {
                                Text("· \(collections.formatted()) 收藏夹")
                            }
                        }
                        .vaultNumber(.caption)
                        .foregroundStyle(.secondary)
                        .lineLimit(1)

                        if activeDownloads > 0 || attentionCount > 0 {
                            HStack(spacing: 10) {
                                if activeDownloads > 0 {
                                    HStack(spacing: 4) {
                                        Image(systemName: "arrow.down.circle.fill")
                                        Text("\(activeDownloads.formatted()) 进行中")
                                    }
                                    .vaultNumber(.caption2.weight(.semibold))
                                    .foregroundStyle(VaultColors.progressText)
                                }
                                if attentionCount > 0 {
                                    HStack(spacing: 4) {
                                        Image(systemName: "exclamationmark.circle.fill")
                                        Text("\(attentionCount.formatted()) 需重试")
                                    }
                                    .vaultNumber(.caption2.weight(.semibold))
                                    .foregroundStyle(VaultColors.dangerText)
                                }
                            }
                            .padding(.top, 2)
                        }
                    }
                    Spacer(minLength: 0)
                }

                VaultLiveProgress(workspace: workspace, reportedDownloads: dashboard?.downloads.running ?? 0)

                HStack(spacing: 10) {
                    if !workspace.accounts.isEmpty {
                        QuickSyncButton(workspace: workspace)
                    }
                    if manualAttention > 0 {
                        retryFailedButton(count: manualAttention)
                    } else {
                        Button {
                            router.openIngest()
                        } label: {
                            HStack(spacing: 5) {
                                Image(systemName: "plus")
                                Text("单链归档")
                            }
                            .font(.subheadline.weight(.medium))
                            .frame(maxWidth: .infinity)
                        }
                        .buttonStyle(.bordered)
                        .controlSize(.regular)
                    }
                }
            }
        }
    }

    private func activeEventsCard(_ summary: String) -> some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack(alignment: .top, spacing: 10) {
                Image(systemName: "exclamationmark.triangle.fill")
                    .foregroundStyle(VaultColors.warnDot)
                    .font(.body)
                VStack(alignment: .leading, spacing: 3) {
                    Text(groupedEventCount > 1 ? "\(groupedEventCount.formatted()) 类同步/系统提醒" : "同步/系统提醒")
                        .font(.subheadline.weight(.semibold).monospacedDigit())
                    Text(summary)
                        .font(.caption)
                        .foregroundStyle(.secondary)
                        .lineLimit(2)
                }
                Spacer(minLength: 0)
            }
            HStack(spacing: 10) {
                Button {
                    router.openEvents()
                } label: {
                    Text("查看与处理")
                        .font(.subheadline.weight(.medium))
                }
                .buttonStyle(.bordered)
                .controlSize(.small)

                Button {
                    acknowledgeAllUnread()
                } label: {
                    Text(acknowledgingEvents ? "清理中…" : "全部忽略")
                        .font(.subheadline)
                }
                .buttonStyle(.borderless)
                .foregroundStyle(.secondary)
                .disabled(acknowledgingEvents)
                Spacer(minLength: 0)
            }
        }
        .padding(.vertical, 4)
    }

    @ViewBuilder private func retryFailedButton(count: Int64) -> some View {
        let accounts = workspace.scopedAccounts.filter { !$0.isArchived }
        let title = "重试失败 (\(count.formatted()))"
        if accounts.count > 1 {
            Menu {
                ForEach(accounts) { account in
                    Button(account.displayName) { workspace.retryFailed(account) }
                        .disabled(!workspace.canRetry(account))
                }
            } label: {
                HStack(spacing: 5) {
                    Image(systemName: "arrow.counterclockwise")
                    Text(title).monospacedDigit()
                }
                .font(.subheadline.weight(.medium))
                .frame(maxWidth: .infinity)
            }
            .buttonStyle(.bordered)
            .tint(VaultColors.dangerText)
            .disabled(workspace.mutationPending || workspace.writePause != nil)
        } else {
            Button {
                if let account = accounts.first { workspace.retryFailed(account) }
            } label: {
                HStack(spacing: 5) {
                    Image(systemName: "arrow.counterclockwise")
                    Text(title).monospacedDigit()
                }
                .font(.subheadline.weight(.medium))
                .frame(maxWidth: .infinity)
            }
            .buttonStyle(.bordered)
            .tint(VaultColors.dangerText)
            .disabled(workspace.mutationPending || workspace.writePause != nil || accounts.first.map(workspace.canRetry) != true)
        }
    }

    private func hubNavRow<Trailing: View>(
        _ route: PhoneHubRoute,
        title: String,
        icon: String,
        tint: Color,
        @ViewBuilder trailing: () -> Trailing
    ) -> some View {
        Button {
            onSelectRoute(route)
        } label: {
            HStack(spacing: 12) {
                Image(systemName: icon)
                    .font(.body.weight(.medium))
                    .foregroundStyle(tint)
                    .frame(width: 24, alignment: .center)
                Text(title)
                    .foregroundStyle(VaultColors.textPrimary)
                Spacer(minLength: 0)
                trailing()
                Image(systemName: "chevron.right")
                    .font(.caption2.weight(.semibold))
                    .foregroundStyle(VaultColors.textTertiary)
            }
            .contentShape(.rect)
        }
        .buttonStyle(.plain)
    }

    @ViewBuilder private var jobsTrailing: some View {
        if !workspace.scopedJobs.isEmpty || !workspace.runningDownloads.isEmpty {
            HStack(spacing: 5) {
                StatusIndicator(status: JobStatus.running.presentation)
                Text("进行中").font(.caption.weight(.medium)).foregroundStyle(VaultColors.progressText)
            }
        } else if let attention = dashboard?.downloads.attentionTotal, attention > 0 {
            Text("\(attention.formatted()) 失败")
                .vaultNumber(.caption.weight(.medium))
                .foregroundStyle(VaultColors.dangerText)
        }
    }

    @ViewBuilder private var eventsTrailing: some View {
        if groupedEventCount > 0 {
            Text("\(groupedEventCount.formatted()) 类未读")
                .vaultNumber(.caption.weight(.semibold))
                .foregroundStyle(VaultColors.warnText)
                .padding(.horizontal, 8)
                .padding(.vertical, 3)
                .background(VaultColors.warnBg, in: .capsule)
        } else if (workspace.stats?.unacknowledgedEvents ?? 0) > 0 {
            Circle()
                .fill(VaultColors.warnDot)
                .frame(width: 8, height: 8)
        }
    }

    @ViewBuilder private func settingsTrailing(_ section: SettingsSection) -> some View {
        switch section {
        case .accounts:
            if let accountIndicator {
                StatusIndicator(status: accountIndicator)
            }
        case .storage:
            if let storageIndicator {
                StatusIndicator(status: storageIndicator)
            }
        case .preferences:
            Text(serverName)
                .font(.caption)
                .foregroundStyle(.secondary)
                .lineLimit(1)
        default:
            EmptyView()
        }
    }

    private func loadAll() async {
        loading = true
        defer { loading = false }
        let accountID = workspace.session.selectedAccountID
        async let dashFetch: DashboardResponse? = try? workspace.session.api.dashboard(
            accountID: accountID, days: 14, includeCreatorScopes: true
        )
        async let eventsFetch: Page<EventView>? = try? workspace.session.api.events(
            unacknowledgedOnly: true, accountID: accountID, page: 1, pageSize: 100
        )
        let (dash, eventsPage) = await (dashFetch, eventsFetch)
        guard !Task.isCancelled else { return }
        if let dash { dashboard = dash }
        if let eventsPage {
            let groups = EventIssueGroup.group(eventsPage.items, workspace: workspace)
            groupedEventCount = groups.count
            if let first = groups.first {
                let countText = first.totalOccurrences > 1 ? "（累计 \(first.totalOccurrences) 次）" : ""
                topEventSummary = "\(first.displayTitle)\(countText)"
            } else {
                topEventSummary = nil
            }
        }
    }

    private func acknowledgeAllUnread() {
        guard !acknowledgingEvents else { return }
        acknowledgingEvents = true
        let accountID = workspace.session.selectedAccountID
        Task {
            defer { acknowledgingEvents = false }
            do {
                let result = try await workspace.session.api.acknowledgeAll(.init(accountID: accountID))
                groupedEventCount = 0
                topEventSummary = nil
                router.notify("已忽略 \(result.acknowledgedCount.formatted()) 条提醒")
                await workspace.session.invalidations.invalidateNow([.stats, .events])
            } catch {
                router.notify(vaultErrorMessage(error), tone: .danger)
            }
        }
    }
}

private struct QuickSyncButton: View {
    let workspace: VaultWorkspace
    private var targets: [AccountView] { workspace.scopedAccounts.filter { !$0.isArchived } }

    var body: some View {
        if targets.count > 1 {
            Menu {
                let ready = targets.filter(workspace.canSync)
                Button("同步全部可用账号（\(ready.count.formatted())）") { workspace.sync(ready) }
                    .disabled(ready.isEmpty)
                Divider()
                ForEach(targets) { account in
                    Button(account.displayName) { workspace.sync([account]) }
                        .disabled(!workspace.canSync(account))
                }
            } label: {
                HStack(spacing: 5) {
                    Image(systemName: "arrow.trianglehead.2.clockwise")
                    Text("立即同步")
                }
                .font(.subheadline.weight(.semibold))
                .foregroundStyle(VaultColors.ctaForeground)
                .frame(maxWidth: .infinity)
                .frame(height: 38)
                .background(VaultColors.ctaFill, in: .rect(cornerRadius: 10, style: .continuous))
            }
            .buttonStyle(.plain)
            .disabled(workspace.mutationPending || workspace.writePause != nil)
        } else {
            Button {
                if let account = targets.first { workspace.sync([account]) }
            } label: {
                HStack(spacing: 5) {
                    Image(systemName: "arrow.trianglehead.2.clockwise")
                    Text("立即同步")
                }
                .font(.subheadline.weight(.semibold))
                .foregroundStyle(VaultColors.ctaForeground)
                .frame(maxWidth: .infinity)
                .frame(height: 38)
                .background(VaultColors.ctaFill, in: .rect(cornerRadius: 10, style: .continuous))
            }
            .buttonStyle(.plain)
            .disabled(workspace.mutationPending || !(targets.first.map(workspace.canSync) ?? false))
        }
    }
}

struct ArchiveAnalyticsView: View {
    let workspace: VaultWorkspace
    @AppStorage("dy_vault_dashboard_days") private var days = 14
    @State private var response: DashboardResponse?
    @State private var error: String?
    @State private var loading = true

    private var accountID: RecordID? { workspace.session.selectedAccountID }

    var body: some View {
        ScrollView {
            LazyVStack(spacing: VaultSpacing.lg) {
                if let error {
                    VaultNotice(status: .init(error, .danger, "exclamationmark.circle")) {
                        Button("重试") { Task { await load() } }
                    }
                }
                if let data = response {
                    DashboardTrendCard(trend: data.trend, days: $days, loading: loading)
                    DashboardStorageCard(storage: data.storage, codecs: data.distributions.byCodec, workspace: workspace)
                    DashboardDistributionCard(distributions: data.distributions, workspace: workspace)
                    DashboardActivityCard(jobs: data.recentJobs, workspace: workspace)
                } else if loading {
                    DashboardSkeletonCard()
                    DashboardSkeletonCard()
                }
            }
            .padding(VaultSpacing.lg)
        }
        .background(VaultColors.vaultCanvas.ignoresSafeArea())
        .navigationTitle("归档统计与存储")
        .navigationBarTitleDisplayMode(.inline)
        .refreshable { await load() }
        .task(id: "\(accountID.map(String.init) ?? "all")-\(days)") {
            await load()
        }
    }

    private func load() async {
        loading = true
        defer { loading = false }
        do {
            let result = try await workspace.session.api.dashboard(
                accountID: accountID, days: days == 30 ? 30 : 14, includeCreatorScopes: true
            )
            guard !Task.isCancelled else { return }
            response = result
            error = nil
        } catch {
            if !Task.isCancelled { self.error = vaultErrorMessage(error) }
        }
    }
}
#endif
