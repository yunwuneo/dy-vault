import DyVaultCore
import SwiftUI

struct VaultAccountBadge: View {
    let account: AccountView
    var iconOnly = false

    @ViewBuilder var body: some View {
        let palette = VaultColors.account(account.id)
        HStack(spacing: 6) {
            Text(String(account.displayName.prefix(1)))
                .font(.caption2.weight(.semibold))
                .frame(width: 22, height: 22)
                .foregroundStyle(account.isArchived ? VaultColors.neutralText : palette.text)
                .background(account.isArchived ? VaultColors.neutralBg : palette.fill, in: .rect(cornerRadius: VaultRadius.xs))
                .overlay {
                    if account.isArchived {
                        RoundedRectangle(cornerRadius: VaultRadius.xs)
                            .strokeBorder(VaultColors.neutralBorder, style: .init(lineWidth: 1, dash: [3, 2]))
                    }
                }
                .accessibilityHidden(true)
            if !iconOnly {
                Text(account.displayName).lineLimit(1)
            }
        }
        .accessibilityLabel(account.isArchived ? "\(account.displayName)，已归档" : account.displayName)
    }
}

struct AccountSwitcherView: View {
    @AppStorage("dy_vault_show_archived_accounts") private var showArchived = false
    @State private var search = ""
    let workspace: VaultWorkspace
    let close: () -> Void

    private var active: [AccountView] {
        visibleAccounts.filter { !$0.isArchived }
    }

    private var archived: [AccountView] {
        visibleAccounts.filter(\.isArchived)
    }

    private var visibleAccounts: [AccountView] {
        let term = search.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !term.isEmpty else { return workspace.accounts }
        return workspace.accounts.filter {
            $0.label.localizedCaseInsensitiveContains(term) || $0.nickname?.localizedCaseInsensitiveContains(term) == true
        }
    }

    var body: some View {
        VStack(alignment: .leading, spacing: VaultSpacing.sm) {
            Text("账号视角").font(.headline).accessibilityAddTraits(.isHeader)
            if workspace.accounts.count >= 6 {
                TextField("搜索账号", text: $search)
                    .textFieldStyle(.roundedBorder)
            }
            ScrollView {
                VStack(alignment: .leading, spacing: 3) {
                    accountRow(nil)
                    ForEach(active) { account in accountRow(account) }
                    if !archived.isEmpty {
                        Toggle("显示已归档（\(archived.count)）", isOn: $showArchived)
                            .font(.caption)
                            .padding(.vertical, VaultSpacing.xs)
                        if showArchived || !search.isEmpty || workspace.selectedAccount?.isArchived == true || active.isEmpty {
                            ForEach(archived) { account in accountRow(account) }
                        }
                    }
                }
            }
            Divider()
            Button("管理全部账号", systemImage: "person.crop.circle") {
                close()
                workspace.router.openSettings(.section(.accounts))
            }
            ViewThatFits(in: .horizontal) {
                HStack { footer }
                VStack(alignment: .leading, spacing: 6) { footer }
            }.font(.caption)
        }
        .padding()
        .frame(idealWidth: 272, maxHeight: 500)
        .background(VaultColors.surfaceElevated)
    }

    @ViewBuilder private var footer: some View {
        Button("新增账号", systemImage: "plus") {
            close()
            workspace.router.openSettings(.newAccount)
        }
        Button("服务器", systemImage: "server.rack") {
            close()
            workspace.router.allowLeavingImport(serverChange: true) { workspace.router.sheet = .servers }
        }
    }

    private func accountRow(_ account: AccountView?) -> some View {
        HStack(spacing: 3) {
            accountSelection(account)
            if let account, !account.isArchived, account.authStatus.severity >= 3 {
                Button {
                    close()
                    workspace.router.openSettings(account.authStatus == .sessionExpired
                                                  ? .credentials(account.id) : .account(account.id))
                } label: {
                    Text("处理").font(.caption.weight(.medium)).vaultHitTarget()
                }
                .buttonStyle(.plain)
                .foregroundStyle(VaultColors.warnText)
                .accessibilityLabel("处理「\(account.displayName)」账号")
            }
        }
    }

    private func accountSelection(_ account: AccountView?) -> some View {
        Button {
            close()
            workspace.chooseAccount(account?.id)
        } label: {
            HStack(spacing: VaultSpacing.sm) {
                if let account {
                    VaultAccountBadge(account: account)
                    Spacer(minLength: 2)
                    StatusBadge(account.isArchived ? .init("已归档", .neutral, "archivebox") : account.authStatus.presentation)
                } else {
                    Label("全部账号", systemImage: "person.2")
                    Spacer()
                }
                if workspace.session.selectedAccountID == account?.id {
                    Image(systemName: "checkmark").foregroundStyle(VaultColors.accentText)
                        .accessibilityLabel("已选择")
                }
            }
            .padding(.horizontal, 6)
            .vaultHitTarget()
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .font(.subheadline)
    }
}

struct AccountScopeStrip: View {
    let account: AccountView
    let switchAccount: () -> Void
    let clear: () -> Void

    var body: some View {
        HStack(spacing: VaultSpacing.sm) {
            Text("视角").foregroundStyle(VaultColors.textSecondary)
            VaultAccountBadge(account: account)
            Spacer(minLength: 0)
            Button("切换", action: switchAccount)
            Button(action: clear) {
                Label("全部", systemImage: "xmark").vaultHitTarget()
            }
        }
        .buttonStyle(.plain)
        .font(.caption.weight(.medium))
        .foregroundStyle(VaultColors.accentText)
        .padding(.horizontal, VaultSpacing.md)
        .padding(.vertical, 2)
        .background(VaultColors.accentSoft)
        .background(VaultColors.vaultCanvas)
    }
}
