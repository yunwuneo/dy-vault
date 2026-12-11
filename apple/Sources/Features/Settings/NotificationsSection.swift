import DyVaultCore
import SwiftUI

struct NotificationsSection: View {
    let workspace: VaultWorkspace
    @State private var channels: [NotificationChannelView]?
    @State private var loading = false
    @State private var dataRevision = 0
    @State private var issue: String?
    @State private var pending: Set<RecordID> = []
    @State private var editor: Editor?
    @State private var deletion: NotificationChannelView?
    @State private var testAfter: [RecordID: Date] = [:]

    private struct Editor: Identifiable {
        let id = UUID()
        var channel: NotificationChannelView?
        var repair = false
    }

    private var writable: Bool { workspace.session.capabilities.canManageNotificationChannels }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: VaultSpacing.lg) {
                GlobalBannersView(workspace: workspace)
                HStack {
                    VStack(alignment: .leading, spacing: 4) {
                        Text("告警推送").font(.title2.bold()).accessibilityAddTraits(.isHeader)
                        if let channels {
                            Text("已启用 \(channels.filter(\.enabled).count)/\(channels.count)")
                                .vaultNumber(.caption).foregroundStyle(VaultColors.textSecondary)
                        }
                    }
                    Spacer()
                    Button("添加通道", systemImage: "plus") { editor = .init() }
                        .buttonStyle(.borderedProminent).disabled(!writable)
                }
                if !writable {
                    VaultNotice(status: .init("当前使用 API Key 连接，告警推送通道为只读。", .warn, "lock")) {
                        Button("切换密码登录", systemImage: "key", action: workspace.router.openPasswordLogin)
                    }
                }
                if let issue {
                    VaultNotice(status: .init(issue, .warn, "exclamationmark.triangle")) {
                        Button("刷新通道") { Task { await refresh() } }.disabled(loading)
                    }
                }
                if let channels {
                    if channels.isEmpty {
                        VaultEmptyState(title: "尚无告警推送通道", icon: "bell.slash",
                                        description: "配置通道后，服务器可以向外部服务发送符合条件的事件。")
                    }
                    ForEach(channels) { channel in channelCard(channel) }
                } else if loading || issue == nil { ProgressView("正在载入通道…") }
            }
            .padding()
            .frame(maxWidth: 960)
            .frame(maxWidth: .infinity)
        }
        .task {
            let updates = await workspace.session.invalidations.updates()
            await load()
            for await topics in updates where !topics.isDisjoint(with: [.notifications, .resync]) { await load() }
        }
        .refreshable { await refresh() }
        .onChange(of: workspace.authorized) { _, authorized in
            guard !authorized else { return }
            editor = nil
            deletion = nil
        }
        .sheet(item: $editor) { request in
            NotificationChannelSheet(workspace: workspace, channel: request.channel, repair: request.repair) { saved in
                replace(saved)
                editor = nil
            }
        }
        .confirmationDialog("删除推送通道？", isPresented: Binding(
            get: { deletion != nil }, set: { if !$0 { deletion = nil } }
        ), titleVisibility: .visible, presenting: deletion) { channel in
            Button("删除", role: .destructive) {
                run(channel) {
                    try await workspace.session.api.deleteNotificationChannel(channel.id)
                    dataRevision += 1
                    channels?.removeAll { $0.id == channel.id }
                    workspace.router.notify("推送通道已删除")
                }
            }
            Button("取消", role: .cancel) {}
        } message: { channel in
            Text("删除后，「\(channel.name)」将停止接收新事件。")
        }
    }

    private func channelCard(_ channel: NotificationChannelView) -> some View {
        ConsolePanel(title: channel.name) {
            HStack {
                Label(channel.channelType.title, systemImage: channel.channelType.icon)
                    .font(.subheadline).foregroundStyle(VaultColors.textSecondary)
                Spacer()
                Toggle("启用通道", isOn: Binding(get: { channel.enabled }, set: { value in
                    run(channel) {
                        var input = NotificationChannelPatch(channelType: channel.channelType)
                        input.enabled = value
                        replace(try await workspace.session.api.patchNotificationChannel(channel.id, input))
                    }
                }))
                .labelsHidden().toggleStyle(.switch)
                .disabled(!writable || pending.contains(channel.id))
            }
            Text(channel.levels.map { $0.presentation.title }.joined(separator: "、"))
            Text(channel.categories.map(\.title).joined(separator: "、"))
            let account = channel.accountID.flatMap { workspace.account($0)?.displayName ?? "账号 #\($0)" }
            Text("\(account ?? "全部账号与全局事件") · 冷却 \(channel.cooldownSeconds.formatted()) 秒")
                .vaultNumber(.caption).foregroundStyle(VaultColors.textSecondary)
            if !channel.channelType.requiredKeys.allSatisfy({ channel.configMeta["has_\($0)"] == .bool(true) }) {
                Text("目标配置不完整").font(.caption).foregroundStyle(VaultColors.warnText)
            }
            if let status = channel.lastStatus {
                HStack {
                    StatusBadge(status == .succeeded ? .init("推送成功", .ok, "checkmark.circle") :
                                    .init("推送失败", .danger, "exclamationmark.circle"))
                    if let last = channel.lastAttemptAt {
                        Text(last.formatted(.relative(presentation: .named))).vaultNumber(.caption)
                    }
                }
            }
            if let error = channel.lastError {
                DisclosureGroup("最近推送错误 · 连续失败 \(channel.consecutiveFailures) 次") {
                    if let code = channel.lastErrorCode { Text(Redactor.redact(code)).font(.caption.monospaced()) }
                    Text(Redactor.redact(error)).font(.caption)
                }
            }
            ViewThatFits(in: .horizontal) {
                HStack { actions(channel) }
                VStack(alignment: .leading) { actions(channel) }
            }
            .disabled(!writable || pending.contains(channel.id))
        }
    }

    @ViewBuilder private func actions(_ channel: NotificationChannelView) -> some View {
        TimelineView(.periodic(from: .now, by: 1)) { context in
            let allowed = (testAfter[channel.id] ?? .distantPast) <= context.date
            Button(allowed ? "测试推送" : "测试推送（冷却中）", systemImage: "bell") { test(channel) }
                .disabled(!allowed)
        }
        Button("编辑", systemImage: "pencil") { editor = .init(channel: channel) }
        Button("删除", systemImage: "trash", role: .destructive) { deletion = channel }
    }

    private func refresh() async {
        issue = nil
        await load()
    }

    private func load() async {
        guard !loading else { return }
        loading = true
        let revision = dataRevision
        defer { loading = false }
        do {
            let values = try await workspace.session.api.notificationChannels()
            if !Task.isCancelled && revision == dataRevision { channels = values }
        } catch {
            if !Task.isCancelled { issue = vaultErrorMessage(error) }
        }
    }

    private func replace(_ saved: NotificationChannelView) {
        dataRevision += 1
        var values = channels ?? []
        values.removeAll { $0.id == saved.id }
        values.append(saved)
        channels = values.sorted { $0.id < $1.id }
    }

    private func test(_ channel: NotificationChannelView) {
        guard (testAfter[channel.id] ?? .distantPast) <= .now else { return }
        run(channel) {
            testAfter[channel.id] = Date().addingTimeInterval(5)
            let result = try await workspace.session.api.testNotificationChannel(channel.id)
            if result.ok {
                workspace.router.notify("测试推送已发送")
            } else {
                issue = ErrorMessageCatalog.message(for: result.errorCode ?? "", fallback: "测试推送失败，请检查配置。")
            }
            await load()
        }
    }

    private func run(_ channel: NotificationChannelView, operation: @escaping () async throws -> Void) {
        guard writable, pending.insert(channel.id).inserted else { return }
        issue = nil
        Task {
            defer { pending.remove(channel.id) }
            do { try await operation() }
            catch {
                if case .api(_, "CHANNEL_CONFIG_CORRUPT", _, _, _) = error as? DyVaultError {
                    editor = .init(channel: channel, repair: true)
                } else {
                    issue = vaultErrorMessage(error)
                }
            }
        }
    }
}

extension NotificationChannelType {
    var title: String {
        switch self { case .webhook: "Webhook"; case .bark: "Bark"; case .telegram: "Telegram"; case .feishu: "飞书"; case .wecom: "企业微信" }
    }

    var icon: String {
        switch self {
        case .webhook: "network"
        case .bark: "bell.badge"
        case .telegram: "paperplane"
        case .feishu: "bubble.left.and.text.bubble.right"
        case .wecom: "ellipsis.bubble"
        }
    }

    var requiredKeys: [String] {
        switch self {
        case .webhook: ["url"]
        case .bark: ["device_key"]
        case .telegram: ["bot_token", "chat_id"]
        case .feishu, .wecom: ["webhook_url"]
        }
    }
}
