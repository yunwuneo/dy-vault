import DyVaultCore
import SwiftUI

struct AddCreatorSheet: View {
    let workspace: VaultWorkspace
    @State private var tab = Tab.following
    @State private var accountID: RecordID?
    @State private var checked: Set<String> = []
    @State private var busy = false
    @State private var confirmDiscard = false
    @State private var afterDiscard: (() -> Void)?

    private enum Tab: String, CaseIterable {
        case following = "从关注导入", link = "粘贴主页链接"
    }

    private var accounts: [AccountView] { workspace.accounts.filter { !$0.isArchived } }
    private var account: AccountView? { accounts.first { $0.id == accountID } }

    var body: some View {
        NavigationStack {
            Group {
                if let account, tab == .following {
                    FollowingCreatorsTabView(workspace: workspace, account: account, checked: $checked, busy: $busy,
                                             openLinkTab: { chooseTab(.link) }, linkLocal: openBind,
                                             handleAccount: { openAccount(account.id) }) { header }
                        .id(account.id)
                } else {
                    ScrollView {
                        VStack(alignment: .leading, spacing: 12) {
                            header
                            if let account {
                                LinkCreatorTabView(workspace: workspace, account: account, busy: $busy, linkLocal: openBind)
                                    .id(account.id)
                            } else {
                                Text("请先添加可用的抖音账号。").foregroundStyle(.secondary)
                            }
                        }
                        .padding()
                    }
                }
            }
            .navigationTitle("添加博主")
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("关闭") { discardIfNeeded { workspace.router.sheet = nil } }.disabled(busy)
                }
            }
        }
        .interactiveDismissDisabled(busy || !checked.isEmpty)
        .onChange(of: busy || !checked.isEmpty, initial: true) {
            workspace.router.sheetDismissDisabled = busy || !checked.isEmpty
        }
        .onDisappear { workspace.router.sheetDismissDisabled = false }
        .onChange(of: accounts.map(\.id), initial: true) {
            if account == nil {
                checked.removeAll()
                accountID = accounts.first { $0.id == workspace.session.selectedAccountID }?.id ?? accounts.first?.id
            }
        }
        .alert("放弃已勾选的博主？", isPresented: $confirmDiscard) {
            Button("继续选择", role: .cancel) { afterDiscard = nil }
            Button("放弃勾选", role: .destructive) {
                let action = afterDiscard
                afterDiscard = nil
                checked.removeAll()
                action?()
            }
        }
        #if os(macOS)
        .frame(width: 560, height: 650)
        #endif
    }

    @ViewBuilder private var header: some View {
        Picker("归属账号", selection: Binding(get: { accountID }, set: chooseAccount)) {
            if accountID == nil { Text("请选择账号").tag(RecordID?.none) }
            ForEach(accounts) { Text($0.displayName).tag(Optional($0.id)) }
        }.disabled(busy)
        Picker("添加方式", selection: Binding(get: { tab }, set: chooseTab)) {
            ForEach(Tab.allCases, id: \.self) { Text($0.rawValue).tag($0) }
        }.pickerStyle(.segmented).disabled(busy)
        if let pause = workspace.writePause {
            Text(pause.message).foregroundStyle(VaultColors.warnText).font(.caption)
        }
    }

    private func chooseAccount(_ id: RecordID?) {
        guard id != accountID else { return }
        discardIfNeeded { accountID = id }
    }

    private func chooseTab(_ value: Tab) {
        guard value != tab else { return }
        discardIfNeeded { tab = value }
    }

    private func openBind(_ id: RecordID, _ text: String) {
        discardIfNeeded {
            workspace.router.afterClosingSheet { workspace.router.openCreator(id, openBind: true, initialBindText: text) }
        }
    }

    private func openAccount(_ id: RecordID) {
        discardIfNeeded {
            workspace.router.afterClosingSheet { workspace.router.openSettings(.account(id)) }
        }
    }

    private func discardIfNeeded(_ action: @escaping () -> Void) {
        guard !busy else { return }
        if checked.isEmpty { action() }
        else { afterDiscard = action; confirmDiscard = true }
    }
}
