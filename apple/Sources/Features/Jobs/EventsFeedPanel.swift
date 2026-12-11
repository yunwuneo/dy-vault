import DyVaultCore
import SwiftUI

struct EventsFeedPanel: View {
    let workspace: VaultWorkspace
    var standaloneList = false
    var presentedAsSheet = false
    @State private var level: EventLevel?
    @State private var category: EventCategory?
    @State private var pages = ConsolePages<EventView>()
    @State private var marking = false
    @State private var mutationIssue: String?

    private struct Query: Equatable {
        let level: EventLevel?
        let category: EventCategory?
        let unread: Bool
        let accountID: RecordID?
    }
    private var router: VaultRouter { workspace.router }
    private var query: Query {
        .init(level: level, category: category, unread: router.unreadEventsOnly, accountID: workspace.session.selectedAccountID)
    }

    var body: some View {
        Group {
            if standaloneList || presentedAsSheet {
                List {
                    if standaloneList && !presentedAsSheet { GlobalBannersView(workspace: workspace).listRow }
                    Section { filters }
                    ForEach(pages.items) { event in
                        eventRow(event)
                            #if os(iOS)
                            .swipeActions(edge: .trailing, allowsFullSwipe: false) {
                                if event.acknowledgedAt == nil {
                                    Button("标为已读", systemImage: "checkmark") { acknowledge(event.id) }.tint(.blue)
                                }
                            }
                            #endif
                    }
                    footer
                }
                .refreshable { await load() }
            } else {
                ConsolePanel(title: "系统事件与告警") {
                    filters
                    Button("在弹窗中查看事件", systemImage: "rectangle.on.rectangle") {
                        router.sheet = .events
                    }
                    .font(.caption)
                    ForEach(pages.items) { event in
                        Divider()
                        eventRow(event)
                    }
                    footer
                }
            }
        }
        .task(id: query) {
            pages.reset()
            mutationIssue = nil
            let stream = await workspace.session.invalidations.updates()
            await load()
            for await topics in stream where !topics.isDisjoint(with: [.events, .resync]) { await load() }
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
        Button(markAllTitle, systemImage: "checkmark.circle") { acknowledge(nil) }
            .disabled(marking || pages.loading)
    }

    private var markAllTitle: String {
        if level != nil || category != nil { return "筛选结果全部已读" }
        return query.accountID == nil ? "全部已读" : "本账号全部已读"
    }

    @ViewBuilder private var footer: some View {
        if let mutationIssue { VaultNotice(mutationIssue) }
        ConsolePageFooter(pages: pages, empty: "当前筛选下没有事件", refresh: { await load() },
                          loadMore: { await load(more: true) })
    }

    private func eventRow(_ event: EventView) -> some View {
        let unread = event.acknowledgedAt == nil
        return HStack(alignment: .top, spacing: 8) {
            if unread {
                RoundedRectangle(cornerRadius: 2).fill(event.level.presentation.tone.dot).frame(width: 3)
                    .accessibilityHidden(true)
            }
            VStack(alignment: .leading, spacing: 6) {
                HStack(alignment: .top) {
                    StatusBadge(event.level.presentation)
                    Spacer()
                    Text(event.createdAt.formatted(.relative(presentation: .named))).vaultNumber(.caption)
                        .foregroundStyle(VaultColors.textSecondary)
                }
                Text(Redactor.redact(event.message)).font(.subheadline)
                ViewThatFits(in: .horizontal) {
                    HStack(spacing: 10) { links(event) }
                    VStack(alignment: .leading, spacing: 6) { links(event) }
                }.font(.caption)
                DisclosureGroup("调试详情") {
                    VStack(alignment: .leading, spacing: 6) {
                        Text(Redactor.redact(event.code)).fontWeight(.medium)
                        Text(Redactor.redact(event.message))
                        if let detail = event.detail, let json = formattedJSON(detail) {
                            Text(json)
                        }
                    }
                    .font(.caption.monospaced()).textSelection(.enabled)
                    .padding(.vertical, 5)
                }
                if unread {
                    Button("标为已读", systemImage: "checkmark") { acknowledge(event.id) }.disabled(marking)
                } else {
                    Text("已读").font(.caption).foregroundStyle(VaultColors.textSecondary)
                }
            }
            .padding(8)
        }
        .fixedSize(horizontal: false, vertical: true)
        .background(unread ? event.level.presentation.tone.fill.opacity(0.5) : Color.clear, in: .rect(cornerRadius: 6))
    }

    @ViewBuilder private func links(_ event: EventView) -> some View {
        Text(event.category.title).foregroundStyle(VaultColors.textSecondary)
        if let id = event.accountID {
            Button(workspace.account(id)?.displayName ?? event.accountNickname ?? event.accountLabel ?? "账号 #\(id)") {
                follow { router.openSettings(.account(id)) }
            }.buttonStyle(.plain).foregroundStyle(VaultColors.accentText)
        }
        if let id = event.jobID {
            Button("任务 #\(id)") { follow { router.openJobs(.history(id)) } }
                .buttonStyle(.plain).foregroundStyle(VaultColors.accentText).monospacedDigit()
        }
        if let id = event.workID {
            Button("查看作品") { follow { router.showWork(id) } }
                .buttonStyle(.plain).foregroundStyle(VaultColors.accentText)
        }
    }

    private func formattedJSON(_ detail: [String: JSONValue]) -> String? {
        let encoder = APICoding.encoder()
        encoder.outputFormatting = [.prettyPrinted, .sortedKeys, .withoutEscapingSlashes]
        guard let bytes = try? encoder.encode(Redactor.redact(detail)) else { return nil }
        return String(decoding: bytes, as: UTF8.self)
    }

    private func follow(_ action: @escaping () -> Void) {
        if presentedAsSheet { router.afterClosingSheet(action) }
        else { action() }
    }

    private func load(more: Bool = false) async {
        let query = query
        await pages.load(more: more) { page in
            try await workspace.session.api.events(level: query.level, category: query.category,
                                                    unacknowledgedOnly: query.unread, accountID: query.accountID, page: page)
        }
    }

    private func acknowledge(_ id: RecordID?) {
        guard !marking else { return }
        let query = query
        marking = true
        mutationIssue = nil
        Task {
            defer { marking = false }
            do {
                if let id {
                    _ = try await workspace.session.api.acknowledgeEvent(id)
                    router.notify("已标记已读")
                } else {
                    let changed = try await workspace.session.api.acknowledgeAll(
                        .init(accountID: query.accountID, level: query.level, category: query.category))
                    router.notify("已标记 \(changed.acknowledgedCount.formatted()) 条事件")
                }
                await workspace.session.invalidations.invalidateNow([.stats, .events])
            } catch {
                mutationIssue = vaultErrorMessage(error)
            }
        }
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
