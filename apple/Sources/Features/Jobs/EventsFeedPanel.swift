import DyVaultCore
import SwiftUI

struct EventIssueGroup: Identifiable, Equatable {
    let id: String
    let representative: EventView
    let events: [EventView]
    let totalOccurrences: Int
    let latestAt: Date
    let earliestAt: Date
    let accountDisplayName: String?

    var isUnread: Bool { representative.acknowledgedAt == nil }
    var level: EventLevel {
        events.contains(where: { $0.level == .error }) ? .error : representative.level
    }
    var category: EventCategory { representative.category }
    var code: String { representative.code }
    var accountID: RecordID? { representative.accountID }
    var workID: RecordID? { representative.workID }
    var latestJobID: RecordID? { representative.jobID }

    var displayTitle: String {
        let base = ErrorMessageCatalog.message(for: code, fallback: representative.message)
        if let accountDisplayName, !accountDisplayName.isEmpty {
            return "\(accountDisplayName) · \(base)"
        }
        return base
    }

    var headlineMessage: String {
        ErrorMessageCatalog.message(for: code, fallback: representative.message)
    }

    var guidanceText: String? {
        switch code {
        case "UPSTREAM_ERROR", "UPSTREAM_RATE_LIMITED", "ARGUS_REJECTED", "GATEWAY_REJECTED",
             "EMPTY_RESPONSE", "RATE_LIMITED", "INCOMPLETE_POST_PAGE":
            if let mins = cooldownMinutes {
                return "已触发临时限流或风控，账号已自动退避约 \(mins) 分钟。若频繁出现，建议增大轮询间隔或设置静默时段。"
            }
            return "通常为抖音临时风控或网络波动，系统会自动退避冷却；同类报错已自动折叠，无需逐条处理。"
        case "ACCOUNT_SESSION_EXPIRED":
            return "当前账号 Cookie 已失效，更新 Cookie 后将自动恢复定时同步。"
        case "ACCOUNT_VERIFICATION_REQUIRED", "ARGUS_VERIFICATION_REQUIRED":
            return "请在抖音官方页面完成人工安全验证，再回到账号管理恢复同步。"
        case "DISK_SPACE_LOW", "STORAGE_OFFLINE", "STORAGE_READ_ONLY", "STORAGE_VOLUME_DETACHED":
            return "请检查存储卷挂载状态、写入权限与可用空间。"
        case "DOWNLOAD_REFRESH_FAILED", "DOWNLOAD_URL_EXPIRED", "DOWNLOAD_HTTP_4XX", "DOWNLOAD_NO_CANDIDATE_URL":
            return "媒体直链已过期或刷新失败，可在下载队列中重新触发下载。"
        case "INTERNAL_ERROR":
            return "同步执行过程中发生未预期异常；连续重复记录已折叠，可点击“详情”查看关联任务与原始信息。"
        default:
            return nil
        }
    }

    var cooldownMinutes: Int? {
        if let minutes = representative.detail?["cooldown_minutes"]?.intValue, minutes > 0 {
            return minutes
        }
        return nil
    }

    var upstreamCode: String? {
        if case .string(let s) = representative.detail?["upstream_code"], !s.isEmpty { return s }
        return nil
    }

    @MainActor
    static func group(_ events: [EventView], workspace: VaultWorkspace) -> [EventIssueGroup] {
        struct Key: Hashable {
            let accountID: RecordID?
            let category: EventCategory
            let code: String
            let workID: RecordID?
            let unread: Bool
        }
        var order: [Key] = []
        var buckets: [Key: [EventView]] = [:]
        for event in events {
            let key = Key(
                accountID: event.accountID,
                category: event.category,
                code: event.code,
                workID: event.workID,
                unread: event.acknowledgedAt == nil
            )
            if buckets[key] == nil { order.append(key) }
            buckets[key, default: []].append(event)
        }
        return order.compactMap { key in
            guard let items = buckets[key], !items.isEmpty else { return nil }
            let sorted = items.sorted {
                let lhs = $0.lastSeenAt ?? $0.createdAt
                let rhs = $1.lastSeenAt ?? $1.createdAt
                if lhs != rhs { return lhs > rhs }
                return $0.id > $1.id
            }
            let rep = sorted[0]
            let totalOccurrences = sorted.reduce(0) { $0 + max(1, $1.occurrenceCount) }
            let latestAt = sorted.compactMap { $0.lastSeenAt ?? $0.createdAt }.max() ?? rep.createdAt
            let earliestAt = sorted.compactMap { $0.firstSeenAt ?? $0.createdAt }.min() ?? rep.createdAt
            let accountName: String? = rep.accountID.map { id in
                workspace.account(id)?.displayName ?? rep.accountNickname ?? rep.accountLabel ?? "账号 #\(id)"
            }
            let id = "\(key.unread ? "u" : "r")-\(key.accountID.map(String.init) ?? "g")-\(key.category.rawValue)-\(key.code)-\(key.workID.map(String.init) ?? "n")"
            return EventIssueGroup(
                id: id,
                representative: rep,
                events: sorted,
                totalOccurrences: totalOccurrences,
                latestAt: latestAt,
                earliestAt: earliestAt,
                accountDisplayName: accountName
            )
        }
    }
}

struct EventsFeedPanel: View {
    @Environment(\.horizontalSizeClass) private var sizeClass
    let workspace: VaultWorkspace
    var standaloneList = false
    var presentedAsSheet = false
    @State private var level: EventLevel?
    @State private var category: EventCategory?
    @State private var pages = ConsolePages<EventView>()
    @State private var marking = false
    @State private var mutationIssue: String?
    @State private var inspectedGroup: EventIssueGroup?

    private struct Query: Equatable {
        let level: EventLevel?
        let category: EventCategory?
        let unread: Bool
        let accountID: RecordID?
    }

    private var router: VaultRouter { workspace.router }
    private var compact: Bool {
        #if os(iOS)
        sizeClass == .compact
        #else
        false
        #endif
    }
    private var query: Query {
        .init(level: level, category: category, unread: router.unreadEventsOnly, accountID: workspace.session.selectedAccountID)
    }
    private var groups: [EventIssueGroup] {
        EventIssueGroup.group(pages.items, workspace: workspace)
    }

    var body: some View {
        Group {
            if standaloneList || presentedAsSheet {
                standaloneView
            } else {
                desktopPanel
            }
        }
        .sheet(item: $inspectedGroup) { group in
            EventIssueDetailSheet(group: group, workspace: workspace, onNavigate: { action in
                inspectedGroup = nil
                follow(action)
            })
            #if os(iOS)
            .presentationDetents([.medium, .large])
            .presentationDragIndicator(.visible)
            #endif
        }
        .task(id: query) {
            pages.reset()
            mutationIssue = nil
            let stream = await workspace.session.invalidations.updates()
            await load()
            for await topics in stream where !topics.isDisjoint(with: [.events, .resync]) { await load() }
        }
    }

    private var standaloneView: some View {
        @Bindable var router = workspace.router
        return VStack(spacing: 0) {
            Picker("查看范围", selection: $router.unreadEventsOnly) {
                Text("待处理").tag(true)
                Text("全部记录").tag(false)
            }
            .pickerStyle(.segmented)
            .padding(.horizontal, 16)
            .padding(.vertical, 8)

            List {
                if let mutationIssue {
                    Section { VaultNotice(mutationIssue) }
                }

                if pages.loading && pages.items.isEmpty {
                    Section {
                        HStack {
                            Spacer()
                            ProgressView("正在载入事件…")
                            Spacer()
                        }
                        .padding(.vertical, 24)
                    }
                } else if let issue = pages.issue, pages.items.isEmpty {
                    Section {
                        VaultNotice(status: .init(issue, .warn, "exclamationmark.triangle")) {
                            Button("重试") { Task { await load() } }
                        }
                    }
                } else if groups.isEmpty {
                    Section {
                        VaultEmptyState(
                            title: router.unreadEventsOnly ? "暂无待处理告警" : "暂无系统事件",
                            icon: "checkmark.seal",
                            description: router.unreadEventsOnly
                                ? "所有同步与系统状态正常，同类瞬时异常已自动折叠处理。"
                                : "当前筛选条件下没有事件记录。",
                            tone: .ok
                        )
                        .listRowBackground(Color.clear)
                    }
                } else {
                    if query.unread && pages.total > Int64(groups.count) {
                        Section {
                            HStack(spacing: 8) {
                                Image(systemName: "rectangle.compress.vertical")
                                    .foregroundStyle(VaultColors.accentText)
                                Text("已将 \(pages.total.formatted()) 条原始日志合并为 \(groups.count) 类待处理问题")
                                    .vaultNumber(.caption)
                                    .foregroundStyle(.secondary)
                            }
                        }
                    }

                    ForEach(groups) { group in
                        Section {
                            groupedIssueCard(group)
                                #if os(iOS)
                                .swipeActions(edge: .trailing, allowsFullSwipe: true) {
                                    if group.isUnread {
                                        Button("标为已读", systemImage: "checkmark") {
                                            acknowledgeGroup(group)
                                        }
                                        .tint(VaultColors.accent)
                                    }
                                }
                                #endif
                        }
                    }

                    if Int64(pages.items.count) < pages.total {
                        Section {
                            Button {
                                Task { await load(more: true) }
                            } label: {
                                HStack {
                                    Spacer()
                                    if pages.loading {
                                        ProgressView().controlSize(.small)
                                    } else {
                                        Text("加载更多记录（已载入 \(pages.items.count)/\(pages.total)）")
                                            .vaultNumber(.subheadline)
                                    }
                                    Spacer()
                                }
                            }
                            .disabled(pages.loading)
                        }
                    }
                }
            }
            #if os(iOS)
            .listStyle(.insetGrouped)
            .scrollContentBackground(.hidden)
            #else
            .listStyle(.inset)
            #endif
            .background(VaultColors.vaultCanvas.ignoresSafeArea())
            .refreshable { await load() }
        }
        .background(VaultColors.vaultCanvas.ignoresSafeArea())
        #if os(iOS)
        .toolbar {
            ToolbarItemGroup(placement: .primaryAction) {
                Menu {
                    Picker("级别", selection: $level) {
                        Text("全部级别").tag(nil as EventLevel?)
                        ForEach(EventLevel.allCases, id: \.self) { Text($0.presentation.title).tag(Optional($0)) }
                    }
                    Picker("分类", selection: $category) {
                        Text("全部分类").tag(nil as EventCategory?)
                        ForEach(EventCategory.allCases, id: \.self) { Text($0.title).tag(Optional($0)) }
                    }
                    if level != nil || category != nil {
                        Divider()
                        Button("重置筛选") { level = nil; category = nil }
                    }
                } label: {
                    Image(systemName: (level != nil || category != nil)
                          ? "line.3.horizontal.decrease.circle.fill"
                          : "line.3.horizontal.decrease")
                }
                .accessibilityLabel("筛选事件")

                if groups.contains(where: \.isUnread) || (workspace.stats?.unacknowledgedEvents ?? 0) > 0 {
                    Button("全部已读") { acknowledgeAll() }
                        .disabled(marking || pages.loading)
                }
            }
        }
        #endif
    }

    private var desktopPanel: some View {
        ConsolePanel(title: "系统事件与告警") {
            filters
            Button("在弹窗中查看事件", systemImage: "rectangle.on.rectangle") {
                router.sheet = .events
            }
            .font(.caption)
            ForEach(groups) { group in
                Divider()
                groupedIssueCard(group)
            }
            if let mutationIssue { VaultNotice(mutationIssue) }
            ConsolePageFooter(pages: pages, empty: "当前筛选下没有事件", refresh: { await load() },
                              loadMore: { await load(more: true) })
        }
    }

    private var filters: some View {
        ViewThatFits(in: .horizontal) {
            HStack { filterControls }
            VStack(alignment: .leading, spacing: 8) { filterControls }
        }
    }

    @ViewBuilder private var filterControls: some View {
        @Bindable var router = workspace.router
        Picker("级别", selection: $level) {
            Text("全部级别").tag(nil as EventLevel?)
            ForEach(EventLevel.allCases, id: \.self) { Text($0.presentation.title).tag(Optional($0)) }
        }
        .pickerStyle(.menu)
        Picker("分类", selection: $category) {
            Text("全部分类").tag(nil as EventCategory?)
            ForEach(EventCategory.allCases, id: \.self) { Text($0.title).tag(Optional($0)) }
        }
        .pickerStyle(.menu)
        Toggle("仅看未读", isOn: $router.unreadEventsOnly)
        Button(markAllTitle, systemImage: "checkmark.circle") { acknowledgeAll() }
            .disabled(marking || pages.loading)
    }

    private var markAllTitle: String {
        if level != nil || category != nil { return "筛选结果全部已读" }
        return query.accountID == nil ? "全部已读" : "本账号全部已读"
    }

    private func groupedIssueCard(_ group: EventIssueGroup) -> some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack(alignment: .center, spacing: 8) {
                StatusBadge(group.level.presentation)
                if group.totalOccurrences > 1 {
                    Text("累计 \(group.totalOccurrences) 次")
                        .vaultNumber(.caption2.weight(.semibold))
                        .foregroundStyle(VaultColors.textSecondary)
                        .padding(.horizontal, 7)
                        .padding(.vertical, 3)
                        .background(VaultColors.surfaceSubtle, in: .capsule)
                }
                Spacer(minLength: 4)
                Text(group.latestAt.formatted(.relative(presentation: .named)))
                    .vaultNumber(.caption)
                    .foregroundStyle(VaultColors.textSecondary)
            }

            Text(group.headlineMessage)
                .font(.subheadline.weight(.semibold))
                .foregroundStyle(VaultColors.textPrimary)
                .fixedSize(horizontal: false, vertical: true)

            if let guidance = group.guidanceText {
                Text(guidance)
                    .font(.caption)
                    .foregroundStyle(VaultColors.textSecondary)
                    .fixedSize(horizontal: false, vertical: true)
            }

            HStack(spacing: 8) {
                Text(group.category.title)
                    .font(.caption)
                    .foregroundStyle(VaultColors.textSecondary)
                if let name = group.accountDisplayName {
                    Text("· \(name)")
                        .font(.caption.weight(.medium))
                        .foregroundStyle(VaultColors.textSecondary)
                }
                if let jobID = group.latestJobID {
                    Text("· 最近任务 #\(jobID)")
                        .vaultNumber(.caption)
                        .foregroundStyle(VaultColors.textTertiary)
                }
            }

            HStack(spacing: 10) {
                if let primaryAction = primaryResolutionAction(for: group) {
                    Button(action: primaryAction.action) {
                        HStack(spacing: 4) {
                            Image(systemName: primaryAction.icon)
                            Text(primaryAction.title)
                        }
                        .font(.caption.weight(.semibold))
                    }
                    .buttonStyle(.borderedProminent)
                    .controlSize(.small)
                }

                if group.isUnread {
                    Button(group.totalOccurrences > 1 ? "忽略同类" : "标为已读") {
                        acknowledgeGroup(group)
                    }
                    .buttonStyle(.bordered)
                    .controlSize(.small)
                    .disabled(marking)
                }

                Spacer(minLength: 0)

                Button("详情") {
                    inspectedGroup = group
                }
                .buttonStyle(.borderless)
                .font(.caption.weight(.medium))
                .foregroundStyle(VaultColors.accentText)
            }
            .padding(.top, 2)
        }
        .padding(.vertical, 4)
    }

    private struct PrimaryAction {
        let title: String
        let icon: String
        let action: () -> Void
    }

    private func primaryResolutionAction(for group: EventIssueGroup) -> PrimaryAction? {
        if group.code == "ACCOUNT_SESSION_EXPIRED", let accountID = group.accountID {
            return .init(title: "更新 Cookie", icon: "key.fill") {
                follow { router.openSettings(.credentials(accountID)) }
            }
        }
        if ["ACCOUNT_VERIFICATION_REQUIRED", "ARGUS_VERIFICATION_REQUIRED"].contains(group.code),
           let accountID = group.accountID {
            return .init(title: "处理账号", icon: "person.crop.circle.badge.exclamationmark") {
                follow { router.openSettings(.account(accountID)) }
            }
        }
        if ["DISK_SPACE_LOW", "STORAGE_OFFLINE", "STORAGE_READ_ONLY", "STORAGE_VOLUME_DETACHED"].contains(group.code) {
            return .init(title: "排查存储", icon: "externaldrive") {
                follow { router.openSettings(.storage(.overview)) }
            }
        }
        if let workID = group.workID {
            return .init(title: "查看作品", icon: "play.square") {
                follow { router.showWork(workID) }
            }
        }
        return nil
    }

    private func follow(_ action: @escaping () -> Void) {
        if presentedAsSheet { router.afterClosingSheet(action) }
        else { action() }
    }

    private func load(more: Bool = false) async {
        let query = query
        await pages.load(more: more) { page in
            try await workspace.session.api.events(
                level: query.level,
                category: query.category,
                unacknowledgedOnly: query.unread,
                accountID: query.accountID,
                page: page,
                pageSize: 100
            )
        }
    }

    private func acknowledgeGroup(_ group: EventIssueGroup) {
        guard !marking else { return }
        marking = true
        mutationIssue = nil
        let unreadEvents = group.events.filter { $0.acknowledgedAt == nil }
        let singleCategoryUnfiltered = pages.total > Int64(pages.items.count)
            && groups.filter { $0.isUnread && $0.accountID == group.accountID && $0.category == group.category }.count == 1
        Task {
            defer { marking = false }
            do {
                if singleCategoryUnfiltered {
                    let result = try await workspace.session.api.acknowledgeAll(
                        .init(accountID: group.accountID, level: nil, category: group.category)
                    )
                    router.notify("已清理 \(result.acknowledgedCount.formatted()) 条同类事件")
                } else {
                    for event in unreadEvents {
                        _ = try await workspace.session.api.acknowledgeEvent(event.id)
                    }
                    router.notify(unreadEvents.count > 1 ? "已清理 \(unreadEvents.count) 条同类事件" : "已标记已读")
                }
                await workspace.session.invalidations.invalidateNow([.stats, .events])
            } catch {
                mutationIssue = vaultErrorMessage(error)
            }
        }
    }

    private func acknowledgeAll() {
        guard !marking else { return }
        let query = query
        marking = true
        mutationIssue = nil
        Task {
            defer { marking = false }
            do {
                let changed = try await workspace.session.api.acknowledgeAll(
                    .init(accountID: query.accountID, level: query.level, category: query.category)
                )
                router.notify("已清理 \(changed.acknowledgedCount.formatted()) 条事件")
                await workspace.session.invalidations.invalidateNow([.stats, .events])
            } catch {
                mutationIssue = vaultErrorMessage(error)
            }
        }
    }
}

private struct EventIssueDetailSheet: View {
    @Environment(\.dismiss) private var dismiss
    let group: EventIssueGroup
    let workspace: VaultWorkspace
    let onNavigate: (@escaping () -> Void) -> Void

    var body: some View {
        NavigationStack {
            Form {
                Section("问题摘要") {
                    LabeledContent("状态") { StatusBadge(group.level.presentation) }
                    LabeledContent("分类", value: group.category.title)
                    if let account = group.accountDisplayName {
                        LabeledContent("账号", value: account)
                    }
                    LabeledContent("发生次数", value: "\(group.totalOccurrences) 次").monospacedDigit()
                    LabeledContent("最近发生", value: group.latestAt.formatted(date: .abbreviated, time: .shortened))
                    if group.totalOccurrences > 1 {
                        LabeledContent("首次发生", value: group.earliestAt.formatted(date: .abbreviated, time: .shortened))
                    }
                    Text(group.headlineMessage)
                        .font(.subheadline)
                    if let guidance = group.guidanceText {
                        Text(guidance)
                            .font(.caption)
                            .foregroundStyle(.secondary)
                    }
                }

                if group.accountID != nil || group.latestJobID != nil || group.workID != nil {
                    Section("快捷跳转") {
                        if let accountID = group.accountID {
                            Button("前往账号设置", systemImage: "person.crop.circle") {
                                onNavigate { workspace.router.openSettings(.account(accountID)) }
                            }
                        }
                        if let jobID = group.latestJobID {
                            Button("查看最近关联任务 #\(jobID)", systemImage: "list.bullet.rectangle") {
                                onNavigate { workspace.router.openJobs(.history(jobID)) }
                            }
                        }
                        if let workID = group.workID {
                            Button("查看关联作品", systemImage: "play.square") {
                                onNavigate { workspace.router.showWork(workID) }
                            }
                        }
                    }
                }

                Section("技术诊断") {
                    LabeledContent("错误代码") {
                        Text(Redactor.redact(group.code))
                            .font(.caption.monospaced())
                            .textSelection(.enabled)
                    }
                    if let upstream = group.upstreamCode {
                        LabeledContent("上游细分码") {
                            Text(Redactor.redact(upstream))
                                .font(.caption.monospaced())
                                .textSelection(.enabled)
                        }
                    }
                    LabeledContent("原始信息") {
                        Text(Redactor.redact(group.representative.message))
                            .font(.caption.monospaced())
                            .multilineTextAlignment(.trailing)
                            .textSelection(.enabled)
                    }
                    if let detail = group.representative.detail, let json = formattedJSON(detail) {
                        Text(json)
                            .font(.caption2.monospaced())
                            .textSelection(.enabled)
                    }
                }
            }
            .formStyle(.grouped)
            .navigationTitle("事件详情")
            #if os(iOS)
            .navigationBarTitleDisplayMode(.inline)
            #endif
            .toolbar {
                ToolbarItem(placement: .confirmationAction) {
                    Button("完成") { dismiss() }
                }
            }
        }
        #if os(macOS)
        .frame(minWidth: 460, minHeight: 500)
        #endif
    }

    private func formattedJSON(_ detail: [String: JSONValue]) -> String? {
        let encoder = APICoding.encoder()
        encoder.outputFormatting = [.prettyPrinted, .sortedKeys, .withoutEscapingSlashes]
        guard let bytes = try? encoder.encode(Redactor.redact(detail)) else { return nil }
        return String(decoding: bytes, as: UTF8.self)
    }
}

extension EventCategory {
    var title: String {
        switch self {
        case .auth: "登录态"
        case .verification: "安全验证"
        case .sync: "同步"
        case .download: "下载"
        case .availability: "失效变更"
        case .system: "系统"
        case .import: "本地导入"
        }
    }
}
