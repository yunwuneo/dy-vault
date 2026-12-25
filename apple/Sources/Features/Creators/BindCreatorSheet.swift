import DyVaultCore
import SwiftUI

struct BindCreatorSheet: View {
    let workspace: VaultWorkspace
    let creator: CreatorView
    var initialText: String?
    @Environment(\.dismiss) private var dismiss
    @State private var method = Method.bind
    @State private var text = ""
    @State private var preview: CreatorResolveView?
    @State private var resolvedInput: String?
    @State private var target: CreatorView?
    @State private var keepName = false
    @State private var confirmMerge = false
    @State private var sync = true
    @State private var busy = false
    @State private var completion: CreatorBindView?
    @State private var issue: String?
    @State private var duplicate = false

    private enum Method: String, CaseIterable {
        case bind = "绑定主页", merge = "合并到已有博主"
    }

    private var input: String { text.trimmingCharacters(in: .whitespacesAndNewlines) }
    private var existing: CreatorView? { method == .merge ? target : validPreview?.existingCreator }
    private var validPreview: CreatorResolveView? { resolvedInput == input ? preview : nil }
    private var ready: Bool { method == .merge ? target != nil : validPreview != nil && !duplicate }
    private var canSubmit: Bool {
        ready && (method == .merge || accountIssue == nil) && (existing == nil || confirmMerge) && !busy
    }
    private var accountIssue: String? { workspace.creatorAccountIssue(creator.accountID) }
    private var canSync: Bool {
        workspace.writePause == nil && accountIssue == nil && validPreview?.isBanned != true && validPreview?.isPrivate != true
    }

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: 14) {
                    VaultWorkflowSteps(titles: ["输入或选择", "确认预览", "完成"],
                                       current: completion != nil ? 2 : ready ? 1 : 0, finished: completion != nil, active: busy)
                    if let completion {
                        Label("已绑定 \(completion.creator.displayName)", systemImage: "checkmark.circle").font(.headline)
                        if completion.syncEnqueueError != nil { Text("同步暂未入队，可稍后手动同步。") }
                        Button("完成") { dismiss() }.buttonStyle(.borderedProminent)
                    } else {
                        workflow
                    }
                }.padding()
            }
            .navigationTitle("绑定或合并博主")
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("关闭") { dismiss() }.disabled(busy)
                }
            }
        }
        .interactiveDismissDisabled(busy)
        .onChange(of: busy, initial: true) { workspace.router.sheetDismissDisabled = busy }
        .onDisappear { workspace.router.sheetDismissDisabled = false }
        .onAppear { if text.isEmpty { text = initialText ?? "" } }
        .onChange(of: input) { confirmMerge = false; duplicate = false; issue = nil }
        .onChange(of: method) { confirmMerge = false; issue = nil }
        #if os(macOS)
        .frame(width: 560, height: 600)
        #endif
    }

    private var workflow: some View {
        VStack(alignment: .leading, spacing: 12) {
            Picker("处理方式", selection: $method) {
                ForEach(Method.allCases, id: \.self) { Text($0.rawValue).tag($0) }
            }.pickerStyle(.segmented).disabled(busy)
            if method == .bind {
                CreatorLinkInputField(text: $text).disabled(busy)
                Button(duplicate ? "重新解析以确认合并目标" : "解析主页", systemImage: "magnifyingglass", action: resolve)
                    .disabled(busy || accountIssue != nil || !(1...2048).contains(input.unicodeScalars.count))
                if let accountIssue { Text(accountIssue).font(.caption).foregroundStyle(VaultColors.warnText) }
                if let preview {
                    CreatorPreviewCardView(workspace: workspace, profile: preview.profile,
                                           existing: preview.existingCreator, stale: validPreview == nil || duplicate)
                }
            } else {
                NavigationLink(target?.displayName ?? "选择已有博主") {
                    CreatorPickerSheet(workspace: workspace, accountID: creator.accountID, excluding: creator.id) {
                        target = $0
                        confirmMerge = false
                    }
                }.disabled(busy)
            }
            if ready {
                CreatorMergePreviewView(session: workspace.session, source: creator, target: existing,
                                        resolved: method == .bind ? validPreview : nil)
                if existing != nil {
                    VaultNotice(status: .init("合并后原博主条目将移出列表，合并无法撤销", .warn, "exclamationmark.triangle")) {
                        Toggle("我已了解合并后果", isOn: $confirmMerge)
                    }
                } else {
                    Toggle("保留本地昵称", isOn: $keepName)
                }
                if method == .bind {
                    if let pause = workspace.writePause { Text(pause.message).font(.caption).foregroundStyle(VaultColors.warnText) }
                    Toggle("绑定后立即增量同步", isOn: Binding(get: { sync && canSync }, set: { sync = $0 })).disabled(!canSync)
                }
            }
            if let issue { Text(issue).foregroundStyle(VaultColors.dangerText) }
            if busy { ProgressView() }
            Button(existing == nil ? "确认绑定" : "确认合并", action: submit)
                .buttonStyle(.borderedProminent).disabled(!canSubmit)
        }
    }

    private func resolve() {
        let value = input
        guard !busy, accountIssue == nil, (1...2048).contains(value.unicodeScalars.count) else { return }
        busy = true
        issue = nil
        Task {
            defer { busy = false }
            do {
                preview = try await workspace.session.api.resolveCreator(.init(
                    accountID: creator.accountID, inputText: value, bindCreatorID: creator.id
                ))
                resolvedInput = value
                duplicate = false
                confirmMerge = false
            } catch { issue = vaultErrorMessage(error) }
        }
    }

    private func submit() {
        guard canSubmit else { return }
        busy = true
        issue = nil
        Task {
            defer { busy = false }
            do {
                if method == .merge, let target {
                    let result = try await workspace.session.api.mergeCreator(creator.id, .init(targetCreatorID: target.id))
                    finishMerge(result.creator.id, moved: result.movedWorks, deduplicated: result.deduplicatedWorks)
                } else if let validPreview {
                    let result = try await workspace.session.api.bindCreator(creator.id, .init(
                        inputText: validPreview.secUID, mergeIfExists: confirmMerge && existing != nil,
                        syncEnabled: !validPreview.isPrivate && !validPreview.isBanned,
                        keepLocalNickname: keepName, syncNow: sync && canSync
                    ))
                    if result.action == .merged {
                        finishMerge(result.creator.id, moved: result.movedWorks, deduplicated: result.deduplicatedWorks,
                                    syncFailed: result.syncEnqueueError != nil)
                    } else {
                        completion = result
                        await workspace.invalidateCreators([creator.id])
                    }
                }
            } catch {
                duplicate = (error as? DyVaultError)?.creatorDuplicateDetails != nil || creatorErrorCode(error) == "CONFLICT_CREATOR_DUPLICATE"
                if duplicate { confirmMerge = false }
                issue = vaultErrorMessage(error)
            }
        }
    }

    private func finishMerge(_ id: RecordID, moved: Int64, deduplicated: Int64, syncFailed: Bool = false) {
        workspace.router.afterClosingSheet {
            workspace.router.replaceWithCreator(from: creator.id, to: id)
            workspace.router.notify("已合并 \(moved.formatted()) 条作品，去重 \(deduplicated.formatted()) 条"
                                    + (syncFailed ? " · 同步暂未入队" : ""), tone: syncFailed ? .warn : .ok)
            Task { await workspace.invalidateCreators([creator.id, id]) }
        }
        dismiss()
    }
}
