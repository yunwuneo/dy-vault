import DyVaultCore
import SwiftUI
import UniformTypeIdentifiers
#if os(iOS)
import UIKit
#elseif os(macOS)
import AppKit
#endif

struct OneTimeApiKeySheet: View {
    let workspace: VaultWorkspace
    @Environment(\.dismiss) private var dismiss
    @Environment(\.scenePhase) private var scenePhase
    @State private var name = ""
    @State private var key = ""
    @State private var saved = false
    @State private var copied = false
    @State private var busy = false
    @State private var issue: String?
    @State private var issueTask: Task<Void, Never>?

    private var label: String { name.trimmingCharacters(in: .whitespacesAndNewlines) }

    var body: some View {
        NavigationStack {
            Form {
                if key.isEmpty {
                    TextField("密钥名称", text: $name)
                    if let issue { VaultNotice(issue) }
                    Button("签发 API Key", systemImage: "key") { issueKey() }
                        .buttonStyle(.borderedProminent)
                        .disabled(busy || !workspace.session.capabilities.canManageApiKeys || !(1...128).contains(label.unicodeScalars.count))
                } else {
                    VaultNotice("此明文密钥仅展示一次", tone: .warn, icon: "lock",
                                message: "请复制密钥并妥善保存。")
                    Text(scenePhase == .active ? key : "••••••••")
                        .font(.body.monospaced()).privacySensitive()
                        .accessibilityLabel("一次性 API Key")
                    Button(copied ? "已复制，可再次复制" : "复制密钥", systemImage: "doc.on.doc") { copy() }
                    if let issue { VaultNotice(issue) }
                    Toggle("我已妥善保存该密钥", isOn: $saved)
                    Button("完成并关闭") { key = ""; dismiss() }
                        .buttonStyle(.borderedProminent).disabled(!saved)
                }
            }
            .formStyle(.grouped)
            .navigationTitle(key.isEmpty ? "创建 API Key" : "保存 API Key")
            .toolbar {
                if key.isEmpty {
                    ToolbarItem(placement: .cancellationAction) { Button("取消") { dismiss() }.disabled(busy) }
                }
            }
        }
        .interactiveDismissDisabled(busy || !key.isEmpty)
        .onChange(of: workspace.authorized) { _, authorized in
            guard !authorized else { return }
            issueTask?.cancel()
            issueTask = nil
            key = ""
            dismiss()
        }
        .onDisappear {
            issueTask?.cancel()
            issueTask = nil
            key = ""
        }
        #if os(macOS)
        .frame(minWidth: 490, minHeight: 340)
        #endif
    }

    private func issueKey() {
        guard !busy, key.isEmpty, workspace.session.capabilities.canManageApiKeys else { return }
        let request = ApiKeyInput(name: label)
        busy = true
        issue = nil
        issueTask?.cancel()
        issueTask = Task {
            defer {
                busy = false
                issueTask = nil
            }
            let epoch = workspace.session.authEpoch
            do {
                let issued = try await workspace.session.api.issueAPIKey(request)
                let auth = await workspace.session.api.auth.snapshot()
                guard !Task.isCancelled, auth.epoch == epoch, auth.state == .authenticated, workspace.authorized else { return }
                key = issued.key
            } catch {
                guard !Task.isCancelled, workspace.authorized else { return }
                issue = vaultErrorMessage(error)
            }
        }
    }

    private func copy() {
        guard !key.isEmpty, scenePhase == .active else { return }
        #if os(iOS)
        UIPasteboard.general.setItems([[UTType.utf8PlainText.identifier: key]],
                                     options: [.localOnly: true, .expirationDate: Date().addingTimeInterval(60)])
        copied = true
        #elseif os(macOS)
        let item = NSPasteboardItem()
        item.setString(key, forType: .string)
        item.setData(Data(), forType: .init("org.nspasteboard.TransientType"))
        item.setData(Data(), forType: .init("org.nspasteboard.ConcealedType"))
        let board = NSPasteboard.general
        board.prepareForNewContents(with: .currentHostOnly)
        copied = board.writeObjects([item])
        if copied {
            let changeCount = board.changeCount
            Task {
                do { try await Task.sleep(for: .seconds(60)) } catch { return }
                if board.changeCount == changeCount { board.clearContents() }
            }
        }
        issue = copied ? nil : "无法写入剪贴板，请重试。"
        #endif
    }
}
