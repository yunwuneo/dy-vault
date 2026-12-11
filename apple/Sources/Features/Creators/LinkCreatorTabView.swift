import DyVaultCore
import SwiftUI

struct LinkCreatorTabView: View {
    let workspace: VaultWorkspace
    let account: AccountView
    @Binding var busy: Bool
    let linkLocal: (RecordID, String) -> Void
    @State private var text = ""
    @State private var resolvedText: String?
    @State private var preview: CreatorResolveView?
    @State private var issue: String?
    @State private var workLink = false
    @State private var sync = true

    private var input: String { text.trimmingCharacters(in: .whitespacesAndNewlines) }
    private var stale: Bool { preview != nil && resolvedText != input }
    private var accountIssue: String? { workspace.creatorAccountIssue(account.id) }
    private var canSync: Bool {
        workspace.writePause == nil && accountIssue == nil && preview?.isPrivate != true && preview?.isBanned != true
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            CreatorLinkInputField(text: $text)
            Button("解析预览", systemImage: "magnifyingglass", action: resolve)
                .buttonStyle(.bordered).disabled(busy || accountIssue != nil || !(1...2048).contains(input.unicodeScalars.count))
            if let notice = issue ?? accountIssue { Text(notice).foregroundStyle(VaultColors.warnText) }
            if workLink {
                Button("这是一条作品链接 · 改用单链归档", systemImage: "arrow.turn.down.right") {
                    let value = input
                    workspace.router.afterClosingSheet { workspace.router.openIngest(prefill: value) }
                }
            }
            if let preview {
                CreatorPreviewCardView(workspace: workspace, profile: preview.profile, existing: preview.existingCreator,
                                       localMatch: preview.localMatchCreator, stale: stale)
                if let local = preview.localMatchCreator, !stale {
                    Button("绑定到\(local.displayName)", systemImage: "link") { linkLocal(local.id, input) }.disabled(busy)
                }
                if let existing = preview.existingCreator, existing.state == .active {
                    Button("查看已订阅博主", systemImage: "arrow.right") {
                        workspace.router.afterClosingSheet { workspace.router.openCreator(existing.id) }
                    }.disabled(stale || busy)
                } else {
                    Toggle("添加后立即增量同步", isOn: Binding(get: { sync && canSync }, set: { sync = $0 }))
                        .disabled(busy || stale || !canSync)
                    Button("添加博主", systemImage: "plus", action: add)
                        .buttonStyle(.borderedProminent).disabled(busy || stale || accountIssue != nil)
                }
            }
        }
        .onChange(of: input) { issue = nil; workLink = false }
    }

    private func resolve() {
        guard !busy, accountIssue == nil, (1...2048).contains(input.unicodeScalars.count) else { return }
        let value = input
        busy = true
        issue = nil
        workLink = false
        Task {
            defer { busy = false }
            do {
                preview = try await workspace.session.api.resolveCreator(.init(accountID: account.id, inputText: value))
                resolvedText = value
            } catch {
                guard input == value else { return }
                issue = vaultErrorMessage(error)
                workLink = creatorErrorCode(error) == "WORK_LINK_NOT_PROFILE"
                    || value.range(of: #"/(video|note)/[0-9]+"#, options: .regularExpression) != nil
            }
        }
    }

    private func add() {
        guard !busy, !stale, let preview, accountIssue == nil else { return }
        busy = true
        Task {
            defer { busy = false }
            do {
                let response = try await workspace.session.api.createCreator(.online(
                    accountID: account.id, inputText: preview.secUID,
                    syncEnabled: !preview.isPrivate && !preview.isBanned, syncNow: sync && canSync
                ))
                await workspace.invalidateCreators([response.creator.id])
                workspace.router.notify(response.syncEnqueueError == nil ? "已保存博主订阅" : "订阅已保存，同步暂未入队",
                                        tone: response.syncEnqueueError == nil ? .ok : .warn)
                workspace.router.afterClosingSheet { workspace.router.openCreator(response.creator.id) }
            } catch { issue = vaultErrorMessage(error) }
        }
    }
}
