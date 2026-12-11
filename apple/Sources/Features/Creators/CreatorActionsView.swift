import DyVaultCore
import SwiftUI

struct CreatorActionsView: View {
    let workspace: VaultWorkspace
    let creator: CreatorView
    var detail = false
    @Environment(\.openURL) private var openURL
    @State private var editing = false
    @State private var removing = false
    @State private var pending = false

    private var mutable: Bool { creator.accountArchivedAt == nil && creator.state != .merged }

    var body: some View {
        inlineActions
            .font(detail ? .callout : .caption)
            .disabled(pending)
            .sheet(isPresented: $editing) { EditCreatorSheet(workspace: workspace, creator: creator) }
            .confirmationDialog(creator.kind == .local ? "归档本地博主？" : "移出订阅？",
                                isPresented: $removing, titleVisibility: .visible) {
                Button(creator.kind == .local ? "归档" : "移出订阅", role: .destructive) { change(remove: true) }
            } message: {
                Text("所有已归档作品与媒体都会保留。")
            }
    }

    private var inlineActions: some View {
        VaultFlowLayout {
            if creator.kind == .online && creator.state == .active && mutable {
                CreatorSyncMenu(workspace: workspace, creator: creator)
            }
            if creator.kind == .local && creator.state == .active && mutable {
                bindButton.buttonStyle(.bordered)
            }
            if mutable { importButton.buttonStyle(.bordered) }
            if mutable || (detail && secUID != nil) {
                Menu("更多操作", systemImage: "ellipsis.circle") {
                    menuActions
                }.labelStyle(.iconOnly)
            }
        }
    }

    private var bindButton: some View {
        Button("绑定主页", systemImage: "link") { workspace.router.openCreator(creator.id, openBind: true) }
    }

    private var importButton: some View {
        Button("导入作品", systemImage: "square.and.arrow.down", action: openImport)
            .disabled(workspace.writePause != nil)
    }

    @ViewBuilder private var menuActions: some View {
        if detail && creator.kind == .online && creator.state == .active && mutable {
            Button("在任务台中同步", systemImage: "arrow.trianglehead.2.clockwise") {
                workspace.router.openJobs(.triggerCreator(accountID: creator.accountID, creatorID: creator.id))
            }
        }
        if detail, let secUID {
            Button("复制 sec_uid", systemImage: "document.on.document") {
                copyWorkText(secUID)
                workspace.router.notify("已复制 sec_uid")
            }
            if let url = trustedProfileURL(secUID) {
                Button("在抖音打开主页", systemImage: "arrow.up.right.square") { openURL(url) }
            }
        }
        if mutable {
            Button("编辑资料", systemImage: "pencil") { editing = true }
            if creator.state == .unsubscribed {
                Button(creator.kind == .local ? "恢复博主" : "重新订阅", systemImage: "arrow.uturn.backward") {
                    change(sync: creator.kind == .online && !creator.isUpstreamUnavailable, reactivate: true)
                }
            } else {
                if creator.kind == .online {
                    Button(creator.syncEnabled ? "暂停同步" : "恢复同步",
                           systemImage: creator.syncEnabled ? "pause.circle" : "play.circle") {
                        change(sync: !creator.syncEnabled)
                    }
                }
                Button(creator.kind == .local ? "归档本地博主" : "移出订阅", systemImage: "archivebox", role: .destructive) {
                    removing = true
                }
            }
        }
    }

    private var secUID: String? { creator.secUID.flatMap { $0.isEmpty ? nil : $0 } }

    private func trustedProfileURL(_ secUID: String) -> URL? {
        guard secUID.range(of: #"\A[A-Za-z0-9_-]{1,256}\z"#, options: .regularExpression) != nil,
              !["self", "detail", "profile"].contains(secUID.lowercased()) else { return nil }
        return URL(string: "https://www.douyin.com/user/\(secUID)")
    }

    private func openImport() {
        workspace.router.openImport(preset: .init(accountID: creator.accountID, creatorID: creator.id, creatorName: creator.displayName))
    }

    private func change(sync: Bool? = nil, reactivate: Bool = false, remove: Bool = false) {
        guard !pending, mutable else { return }
        pending = true
        Task {
            defer { pending = false }
            do {
                if remove { _ = try await workspace.session.api.unsubscribeCreator(creator.id) }
                else { _ = try await workspace.session.api.patchCreator(creator.id, .init(syncEnabled: sync, reactivate: reactivate)) }
                await workspace.invalidateCreators([creator.id])
                workspace.router.notify(remove ? "博主已移出，已归档作品与媒体已保留" : "已更新博主")
            } catch { workspace.router.notify(vaultErrorMessage(error), tone: .danger) }
        }
    }
}

struct CreatorSyncMenu: View {
    let workspace: VaultWorkspace
    var creator: CreatorView?
    @State private var confirmingDeep = false

    private var accounts: [AccountView] {
        if let creator { return workspace.account(creator.accountID).map { [$0] } ?? [] }
        return workspace.scopedAccounts
    }

    private var targets: [AccountView] {
        accounts.filter { workspace.creatorAccountIssue($0.id) == nil && workspace.canSync($0) }
    }

    private var disabledReason: String? {
        if let pause = workspace.writePause { return pause.message }
        if let creator {
            if creator.kind != .online || creator.state != .active { return "该博主当前无法同步" }
            if let issue = workspace.creatorAccountIssue(creator.accountID) { return issue }
        }
        return targets.isEmpty ? "没有可同步账号，或已有同步任务运行" : nil
    }

    var body: some View {
        Menu {
            Button(creator?.isUpstreamUnavailable == true ? "重新检测主页" : "增量同步") {
                submit(.incremental, targets: targets)
            }
            if creator?.isUpstreamUnavailable != true {
                Button("深度全量…") { confirmingDeep = true }
            }
            if creator == nil && targets.count > 1 {
                Divider()
                ForEach(targets) { account in
                    Button("增量同步 · \(account.displayName)") { submit(.incremental, targets: [account]) }
                }
            }
        } label: {
            let label = Label(creator == nil ? "同步全部博主" : "同步", systemImage: "arrow.trianglehead.2.clockwise")
            if creator == nil {
                label.padding(.horizontal, 10).vaultHitTarget()
            } else {
                label
            }
        }
        .disabled(workspace.mutationPending || disabledReason != nil)
        .help(disabledReason ?? "同步博主作品")
        .accessibilityHint(disabledReason ?? "")
        .alert("深度全量同步？", isPresented: $confirmingDeep) {
            Button("取消", role: .cancel) {}
            Button("开始深度全量") { submit(.deep, targets: targets) }
        } message: { Text("会逐页检查全部可访问作品，可能需要较长时间。") }
    }

    private func submit(_ mode: SyncJobMode, targets: [AccountView]) {
        guard disabledReason == nil else { return }
        if let creator { workspace.triggerCreatorSync(creator, mode: mode) }
        else { workspace.triggerCreatorsSync(targets, mode: mode) }
    }
}

struct EditCreatorSheet: View {
    let workspace: VaultWorkspace
    let creator: CreatorView
    @Environment(\.dismiss) private var dismiss
    @State private var name = ""
    @State private var note = ""
    @State private var busy = false
    @State private var issue: String?

    private var trimmedName: String { name.trimmingCharacters(in: .whitespacesAndNewlines) }
    private var valid: Bool {
        (creator.kind != .local || (1...256).contains(trimmedName.unicodeScalars.count))
            && note.unicodeScalars.count <= 1024
    }

    var body: some View {
        NavigationStack {
            Form {
                if creator.kind == .local { TextField("昵称（必填）", text: $name) }
                TextField("备注", text: $note, axis: .vertical).lineLimit(3...6)
                if let issue { Text(issue).foregroundStyle(VaultColors.dangerText) }
            }
            .formStyle(.grouped)
            .navigationTitle("编辑博主")
            .toolbar {
                ToolbarItem(placement: .cancellationAction) { Button("取消") { dismiss() }.disabled(busy) }
                ToolbarItem(placement: .confirmationAction) { Button("保存", action: save).disabled(busy || !valid) }
            }
        }
        .onAppear { name = creator.nickname; note = creator.note ?? "" }
        .interactiveDismissDisabled(busy)
        #if os(macOS)
        .frame(width: 460, height: 320)
        #endif
    }

    private func save() {
        guard valid, !busy else { return }
        busy = true
        Task {
            defer { busy = false }
            do {
                _ = try await workspace.session.api.patchCreator(creator.id, .init(
                    nickname: creator.kind == .local ? trimmedName : nil, note: note.isEmpty ? .null : .value(note)
                ))
                await workspace.invalidateCreators([creator.id])
                workspace.router.notify("已保存博主资料")
                dismiss()
            } catch { issue = vaultErrorMessage(error) }
        }
    }
}
