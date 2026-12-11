import DyVaultCore
import SwiftUI

struct NotificationChannelSheet: View {
    let workspace: VaultWorkspace
    let channel: NotificationChannelView?
    let onSaved: (NotificationChannelView) -> Void

    @Environment(\.dismiss) private var dismiss
    @State private var kind: NotificationChannelType
    @State private var name: String
    @State private var enabled: Bool
    @State private var levels: Set<EventLevel>
    @State private var categories: Set<EventCategory>
    @State private var accountID: RecordID?
    @State private var cooldown: String
    @State private var values: [String: String] = [:]
    @State private var visible: Set<String> = []
    @State private var clears: Set<String> = []
    @State private var barkLevel: BarkLevel?
    @State private var clearThread = false
    @State private var silent: Bool?
    @State private var repair: Bool
    @State private var issue: String?
    @State private var busy = false
    @State private var saveTask: Task<Void, Never>?

    init(workspace: VaultWorkspace, channel: NotificationChannelView?, repair: Bool = false,
         onSaved: @escaping (NotificationChannelView) -> Void) {
        self.workspace = workspace
        self.channel = channel
        self.onSaved = onSaved
        _kind = State(initialValue: channel?.channelType ?? .webhook)
        _name = State(initialValue: channel?.name ?? "")
        _enabled = State(initialValue: channel?.enabled ?? true)
        _levels = State(initialValue: Set(channel?.levels ?? [.warning, .error]))
        _categories = State(initialValue: Set(channel?.categories ?? [.auth, .verification, .sync, .download]))
        _accountID = State(initialValue: channel?.accountID)
        _cooldown = State(initialValue: String(channel?.cooldownSeconds ?? 300))
        _repair = State(initialValue: repair)
    }

    private var writable: Bool { workspace.session.capabilities.canManageNotificationChannels }
    private var cleanedName: String { name.trimmingCharacters(in: .whitespacesAndNewlines) }
    private var valid: Bool {
        writable && (1...128).contains(cleanedName.unicodeScalars.count) && !levels.isEmpty && !categories.isEmpty &&
            Int(cooldown).map { (0...86_400).contains($0) } == true &&
            kind.requiredKeys.allSatisfy { !value($0).isEmpty || saved($0) } &&
            (value("message_thread_id").isEmpty || Int64(value("message_thread_id")).map { $0 > 0 } == true)
    }

    var body: some View {
        NavigationStack {
            Form {
                if repair {
                    VaultNotice("已保存的推送配置无法解密。请重新填写必填地址和密钥，再保存。", tone: .warn,
                                icon: "exclamationmark.shield")
                }
                Section("通道") {
                    TextField("名称", text: $name)
                    if channel == nil {
                        Picker("类型", selection: $kind) {
                            ForEach(NotificationChannelType.allCases, id: \.self) { Text($0.title).tag($0) }
                        }
                    } else { LabeledContent("类型", value: kind.title) }
                    Toggle("启用通道", isOn: $enabled)
                }
                Section("目标与认证") { configFields }
                Section("事件级别") {
                    ForEach(EventLevel.allCases, id: \.self) { level in
                        Toggle(level.presentation.title, isOn: selection($levels, level))
                    }
                }
                Section("事件类别") {
                    HStack {
                        Button("全部类别") { categories = Set(EventCategory.allCases) }.buttonStyle(.borderless)
                        Button("恢复推荐类别") { categories = [.auth, .verification, .sync, .download] }.buttonStyle(.borderless)
                    }
                    ForEach(EventCategory.allCases, id: \.self) { category in
                        Toggle(category.title, isOn: selection($categories, category))
                    }
                }
                Section("账号与冷却") {
                    Picker("监听范围", selection: $accountID) {
                        Text("全部账号与全局事件").tag(nil as RecordID?)
                        ForEach(workspace.accounts.filter { !$0.isArchived || $0.id == channel?.accountID }) { account in
                            Text(account.displayName).tag(Optional(account.id))
                        }
                    }
                    TextField("冷却时间（0–86400 秒）", text: $cooldown)
                        .monospacedDigit()
                        #if os(iOS)
                        .keyboardType(.numberPad)
                        #endif
                    HStack {
                        ForEach([0, 60, 300, 1800], id: \.self) { interval in
                            Button("\(interval)s") { cooldown = String(interval) }.buttonStyle(.borderless).monospacedDigit()
                        }
                    }
                }
                if let issue { VaultNotice(issue) }
                Text("请保存通道后在列表中测试推送。").font(.caption).foregroundStyle(VaultColors.textSecondary)
                Button("保存通道", systemImage: "checkmark") { save() }
                    .buttonStyle(.borderedProminent).disabled(!valid)
            }
            .formStyle(.grouped)
            .disabled(busy || !writable)
            .navigationTitle(channel == nil ? "添加告警通道" : "编辑告警通道")
            .toolbar { ToolbarItem(placement: .cancellationAction) { Button("取消") { dismiss() }.disabled(busy) } }
        }
        .onChange(of: kind) { _, _ in resetConfig() }
        .onChange(of: workspace.authorized) { _, authorized in
            guard !authorized else { return }
            saveTask?.cancel()
            saveTask = nil
            resetConfig()
            dismiss()
        }
        .onDisappear {
            saveTask?.cancel()
            resetConfig()
        }
        .interactiveDismissDisabled(busy)
        #if os(macOS)
        .frame(minWidth: 540, minHeight: 610)
        #endif
    }

    @ViewBuilder private var configFields: some View {
        switch kind {
        case .webhook:
            secretField("Webhook URL", key: "url")
            secretField("签名密钥", key: "signing_secret", clearable: true)
            secretField("Authorization 请求头", key: "authorization", clearable: true)
        case .bark:
            secretField("设备密钥", key: "device_key")
            optionalField("服务地址（默认 api.day.app）", key: "server_url")
            DisclosureGroup("高级选项") {
                optionalField("分组（默认 dy-vault）", key: "group")
                optionalField("提示音", key: "sound")
                optionalField("图标 HTTPS URL", key: "icon")
                Picker("通知优先级", selection: $barkLevel) {
                    Text(channel == nil || repair ? "默认" : "保持现有设置").tag(nil as BarkLevel?)
                    ForEach(BarkLevel.allCases, id: \.self) { Text($0.title).tag(Optional($0)) }
                }
            }
        case .telegram:
            secretField("Bot Token", key: "bot_token")
            secretField("聊天 ID", key: "chat_id")
            DisclosureGroup("高级选项") {
                optionalField("API 服务地址（默认 api.telegram.org）", key: "api_base_url")
                TextField(channel == nil ? "话题 ID（正整数）" : "话题 ID（留空保留）", text: field("message_thread_id"))
                    .monospacedDigit()
                    .disabled(clearThread)
                    #if os(iOS)
                    .keyboardType(.numberPad)
                    #endif
                if channel != nil && !repair {
                    Toggle("清除已有话题 ID", isOn: $clearThread)
                        .onChange(of: clearThread) { _, clear in if clear { values["message_thread_id"] = nil } }
                }
                Picker("静默推送", selection: $silent) {
                    Text(channel == nil || repair ? "默认" : "保持现有设置").tag(nil as Bool?)
                    Text("开启").tag(Optional(true))
                    Text("关闭").tag(Optional(false))
                }
            }
        case .feishu:
            secretField("Webhook URL", key: "webhook_url")
            secretField("签名密钥", key: "signing_secret", clearable: true)
        case .wecom:
            secretField("Webhook URL", key: "webhook_url")
        }
    }

    private func secretField(_ label: String, key: String, clearable: Bool = false) -> some View {
        VStack(alignment: .leading, spacing: 5) {
            HStack {
                Group {
                    if visible.contains(key) { TextField(label, text: field(key)) }
                    else { SecureField(label, text: field(key)) }
                }
                .settingsSecretInput()
                .disabled(clears.contains(key))
                Button(visible.contains(key) ? "隐藏\(label)" : "显示\(label)",
                       systemImage: visible.contains(key) ? "eye.slash" : "eye") {
                    if visible.contains(key) { visible.remove(key) }
                    else { visible.insert(key) }
                }
                .buttonStyle(.borderless).labelStyle(.vaultIcon)
                .disabled(clears.contains(key))
            }
            if saved(key) {
                Text("已保存 •••••••• · 留空保留").font(.caption).foregroundStyle(VaultColors.textSecondary)
                if clearable {
                    Toggle("清除已有\(label)", isOn: Binding(
                        get: { clears.contains(key) },
                        set: { clear in
                            if clear { values[key] = nil; clears.insert(key); visible.remove(key) }
                            else { clears.remove(key) }
                        }
                    ))
                }
            }
        }
    }

    private func optionalField(_ label: String, key: String) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            TextField(label, text: field(key)).settingsSecretInput()
            if saved(key) { Text("已保存 · 留空保留").font(.caption).foregroundStyle(VaultColors.textSecondary) }
        }
    }

    private func selection<Value: Hashable>(_ binding: Binding<Set<Value>>, _ value: Value) -> Binding<Bool> {
        Binding(get: { binding.wrappedValue.contains(value) }, set: { checked in
            if checked { binding.wrappedValue.insert(value) }
            else { binding.wrappedValue.remove(value) }
        })
    }

    private func field(_ key: String) -> Binding<String> {
        Binding(get: { values[key, default: ""] }, set: { values[key] = $0 })
    }

    private func value(_ key: String) -> String { values[key, default: ""] }

    private func optional(_ key: String) -> String? {
        value(key).isEmpty ? nil : value(key)
    }

    private func saved(_ key: String) -> Bool {
        !repair && channel?.configMeta["has_\(key)"] == .bool(true)
    }

    private func resetConfig() {
        values = [:]
        visible = []
        clears = []
        barkLevel = nil
        clearThread = false
        silent = nil
    }

    private func newConfig() -> NotificationConfig {
        switch kind {
        case .webhook: .webhook(url: value("url"), signingSecret: optional("signing_secret"), authorization: optional("authorization"))
        case .bark:
            .bark(deviceKey: value("device_key"), serverURL: optional("server_url"), group: optional("group"),
                  sound: optional("sound"), icon: optional("icon"), level: barkLevel)
        case .telegram:
            telegramConfig()
        case .feishu: .feishu(webhookURL: value("webhook_url"), signingSecret: optional("signing_secret"))
        case .wecom: .wecom(webhookURL: value("webhook_url"))
        }
    }

    private func telegramConfig() -> NotificationConfig {
        var config = TelegramConfig(botToken: value("bot_token"), chatID: value("chat_id"),
                                    messageThreadID: Int64(value("message_thread_id")))
        config.apiBaseURL = optional("api_base_url")
        config.disableNotification = silent
        return .telegram(config)
    }

    private func patchConfig() -> [String: JSONValue]? {
        var config = values.compactMapValues { $0.isEmpty ? nil : JSONValue.string($0) }
        config.removeValue(forKey: "message_thread_id")
        for key in clears { config["clear_\(key)"] = .bool(true) }
        if let barkLevel { config["level"] = .string(barkLevel.rawValue) }
        if let thread = Int64(value("message_thread_id")) { config["message_thread_id"] = .integer(thread) }
        if clearThread { config["message_thread_id"] = .null }
        if let silent { config["disable_notification"] = .bool(silent) }
        return config.isEmpty ? nil : config
    }

    private enum Request {
        case create(NotificationChannelCreate), patch(RecordID, NotificationChannelPatch)

        func encodedSize() throws -> Int {
            let encoder = APICoding.encoder()
            switch self {
            case .create(let input): return try encoder.encode(input).count
            case .patch(_, let input): return try encoder.encode(input).count
            }
        }

        func send(using api: APIClient) async throws -> NotificationChannelView {
            switch self {
            case .create(let input): try await api.createNotificationChannel(input)
            case .patch(let id, let input): try await api.patchNotificationChannel(id, input)
            }
        }
    }

    private func request() -> Request {
        let levels = EventLevel.allCases.filter(levels.contains)
        let categories = EventCategory.allCases.filter(categories.contains)
        if let channel {
            var input = NotificationChannelPatch(channelType: kind)
            if cleanedName != channel.name { input.name = cleanedName }
            if enabled != channel.enabled { input.enabled = enabled }
            if Set(levels) != Set(channel.levels) { input.levels = levels }
            if Set(categories) != Set(channel.categories) { input.categories = categories }
            if accountID != channel.accountID { input.accountID = accountID.map { .value($0) } ?? .null }
            if Int64(cooldown) != channel.cooldownSeconds { input.cooldownSeconds = Int(cooldown) }
            input.config = patchConfig()
            return .patch(channel.id, input)
        }
        var input = NotificationChannelCreate(name: cleanedName, config: newConfig())
        input.enabled = enabled
        input.levels = levels
        input.categories = categories
        input.accountID = accountID
        input.cooldownSeconds = Int(cooldown)
        return .create(input)
    }

    private func save() {
        guard !busy, valid else { return }
        let request = request()
        do {
            guard try request.encodedSize() <= 64 * 1024 else { issue = "请求体不能超过 64 KiB。"; return }
        } catch {
            issue = "通道配置格式无效，请核对地址、密钥与可选字段。"
            return
        }
        resetConfig()
        busy = true
        issue = nil
        saveTask = Task {
            defer { busy = false; saveTask = nil }
            do {
                let saved = try await request.send(using: workspace.session.api)
                guard !Task.isCancelled, workspace.authorized else { return }
                onSaved(saved)
                workspace.router.notify("推送通道已保存")
            } catch {
                guard !Task.isCancelled, workspace.authorized else { return }
                if case .api(let status, let code, _, _, _) = error as? DyVaultError {
                    if code == "CHANNEL_CONFIG_CORRUPT" { repair = true }
                    issue = status == 413 ? "请求体不能超过 64 KiB。" :
                        ErrorMessageCatalog.message(for: code, fallback: "服务端未能保存通道，请重新填写凭据并检查配置。")
                } else {
                    issue = "无法连接服务端，请重新填写凭据后再试。"
                }
            }
        }
    }
}

private extension BarkLevel {
    var title: String {
        switch self { case .active: "普通"; case .timeSensitive: "时效性"; case .passive: "被动"; case .critical: "重要" }
    }
}
