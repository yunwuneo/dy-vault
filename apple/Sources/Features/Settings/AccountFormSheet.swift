import DyVaultCore
import SwiftUI

struct AccountFormSheet: View {
    let workspace: VaultWorkspace
    let account: AccountView?
    let onSaved: (AccountView, Bool) -> Void
    let onDuplicate: (RecordID) -> Void

    @Environment(\.dismiss) private var dismiss
    @State private var draft: Draft
    @State private var original: Draft
    @State private var busy = false
    @State private var issue: String?
    @State private var duplicate: RecordID?

    private struct Draft: Equatable {
        var label: String
        var secUID: String
        var syncEnabled: Bool
        var scopes: Set<SyncScope>
        var poll: String
        var deep: String

        init(account: AccountView?, firstAccount: Bool) {
            label = account?.label ?? (firstAccount ? "主账号" : "")
            secUID = account?.secUID ?? ""
            syncEnabled = account?.syncEnabled ?? true
            scopes = Set(account?.syncScopes ?? SyncScope.defaultScopes)
            poll = String(account?.pollIntervalMinutes ?? 120)
            deep = String(account?.deepSyncIntervalDays ?? 7)
        }
    }

    init(workspace: VaultWorkspace, account: AccountView?, onSaved: @escaping (AccountView, Bool) -> Void,
         onDuplicate: @escaping (RecordID) -> Void) {
        self.workspace = workspace
        self.account = account
        self.onSaved = onSaved
        self.onDuplicate = onDuplicate
        let initial = Draft(account: account, firstAccount: workspace.accounts.isEmpty)
        _draft = State(initialValue: initial)
        _original = State(initialValue: initial)
    }

    private var name: String { draft.label.trimmingCharacters(in: .whitespacesAndNewlines) }
    private var secUID: String { draft.secUID.trimmingCharacters(in: .whitespacesAndNewlines) }
    private var valid: Bool {
        (1...128).contains(name.unicodeScalars.count) && secUID.unicodeScalars.count <= 2048 &&
        Int(draft.poll).map { (15...43_200).contains($0) } == true &&
        Int(draft.deep).map { (1...365).contains($0) } == true
    }

    var body: some View {
        NavigationStack {
            Form {
                Section("账号资料") {
                    TextField("账号标签", text: $draft.label)
                    DisclosureGroup("手动指定 sec_uid") {
                        TextField("sec_uid 或抖音个人主页链接", text: $draft.secUID).settingsSecretInput()
                    }
                }
                Section("定时同步策略") {
                    Toggle("启用定时同步", isOn: $draft.syncEnabled)
                    ForEach(SyncScope.allCases, id: \.self) { scope in
                        Toggle(scope.title, isOn: Binding(
                            get: { draft.scopes.contains(scope) },
                            set: { if $0 { draft.scopes.insert(scope) } else { draft.scopes.remove(scope) } }
                        ))
                    }
                    if draft.scopes.isEmpty {
                        Text("未选择维度时，定时同步没有可处理的列表。").foregroundStyle(VaultColors.warnText)
                    }
                    numericField("增量轮询（15–43200 分钟）", value: $draft.poll)
                    if let minutes = Int(draft.poll), (15..<30).contains(minutes) {
                        Text("建议间隔至少 60 分钟。").font(.caption).foregroundStyle(VaultColors.warnText)
                    }
                    numericField("深度对账（1–365 天）", value: $draft.deep)
                    Button("恢复推荐周期") { draft.poll = "120"; draft.deep = "7" }
                }
                if let issue {
                    VaultNotice(status: .init(issue, .warn, "exclamationmark.triangle")) {
                        if let duplicate { Button("打开已有账号") { onDuplicate(duplicate) } }
                    }
                }
                if account == nil {
                    Button("仅创建") { save(importCookie: false) }.disabled(!valid)
                    Button("创建并导入 Cookie") { save(importCookie: true) }.buttonStyle(.borderedProminent).disabled(!valid)
                } else {
                    if draft != original {
                        Text("存在未保存的更改").foregroundStyle(VaultColors.warnText)
                        Button("还原更改") { draft = original }
                    }
                    Button("保存同步策略") { save(importCookie: false) }
                        .buttonStyle(.borderedProminent).disabled(!valid || draft == original)
                }
            }
            .formStyle(.grouped)
            .disabled(busy)
            .navigationTitle(account == nil ? "新增账号" : "编辑账号")
            .toolbar {
                ToolbarItem(placement: .cancellationAction) { Button("取消") { dismiss() }.disabled(busy) }
            }
        }
        .interactiveDismissDisabled(busy)
        #if os(macOS)
        .frame(minWidth: 480, minHeight: 560)
        #endif
    }

    private func numericField(_ title: String, value: Binding<String>) -> some View {
        TextField(title, text: value)
            .monospacedDigit()
            #if os(iOS)
            .keyboardType(.numberPad)
            #endif
    }

    private func save(importCookie: Bool) {
        guard !busy, valid else { return }
        let changed = draft
        let name = name
        let secUID = secUID
        let scopes = SyncScope.allCases.filter(changed.scopes.contains)
        issue = nil
        duplicate = nil
        busy = true
        Task {
            defer { busy = false }
            do {
                let result: AccountView
                if let account {
                    var input = AccountPatch()
                    if name != original.label { input.label = name }
                    if secUID != original.secUID { input.secUID = secUID.isEmpty ? .null : .value(secUID) }
                    if changed.syncEnabled != original.syncEnabled { input.syncEnabled = changed.syncEnabled }
                    if changed.scopes != original.scopes { input.syncScopes = scopes }
                    if changed.poll != original.poll { input.pollIntervalMinutes = Int(changed.poll) }
                    if changed.deep != original.deep { input.deepSyncIntervalDays = Int(changed.deep) }
                    result = try await workspace.session.api.patchAccount(account.id, input)
                } else {
                    var input = AccountCreate()
                    input.label = name
                    if !secUID.isEmpty { input.secUID = .value(secUID) }
                    input.syncEnabled = changed.syncEnabled
                    input.syncScopes = scopes
                    input.pollIntervalMinutes = Int(changed.poll)
                    input.deepSyncIntervalDays = Int(changed.deep)
                    result = try await workspace.session.api.createAccount(input)
                }
                onSaved(result, importCookie)
                workspace.router.notify(account == nil ? "账号已创建" : "同步策略已保存")
                await workspace.session.invalidations.invalidateNow([.accounts, .stats])
            } catch {
                duplicate = duplicateAccountID(error)
                issue = vaultErrorMessage(error)
            }
        }
    }
}

private extension SyncScope {
    var title: String {
        switch self { case .like: "点赞"; case .bookmark: "默认收藏"; case .collections: "全部收藏夹"; case .creators: "全部博主" }
    }
}
