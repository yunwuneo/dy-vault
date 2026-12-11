#if os(macOS)
import AppKit
import SwiftUI

struct VaultCommandContext {
    let workspace: VaultWorkspace
    let logout: () -> Void
    var router: VaultRouter { workspace.router }
}

private struct VaultCommandContextKey: FocusedValueKey {
    typealias Value = VaultCommandContext
}

extension FocusedValues {
    var vaultCommands: VaultCommandContext? {
        get { self[VaultCommandContextKey.self] }
        set { self[VaultCommandContextKey.self] = newValue }
    }
}

struct VaultCommands: Commands {
    @FocusedValue(\.vaultCommands) private var context
    @Environment(\.openWindow) private var openWindow
    @AppStorage(ThemePreference.storageKey) private var theme = ThemePreference.system

    var body: some Commands {
        CommandGroup(after: .appSettings) {
            Button("账号与设置") { context?.router.openSettings(.section(.preferences)) }
                .keyboardShortcut(",").disabled(context == nil)
            Button("管理服务器…") {
                context?.router.allowLeavingImport(serverChange: true) { context?.router.sheet = .servers }
            }
            .keyboardShortcut("s", modifiers: [.command, .shift])
            .disabled(context == nil)
            if let context, context.workspace.session.profile.authMethod != .local {
                Button(context.workspace.session.profile.authMethod == .apiKey ? "断开连接" : "退出登录", action: context.logout)
            }
        }
        CommandGroup(replacing: .newItem) {
            Button("单链归档…") { context?.router.sheet = .ingest }
                .keyboardShortcut("n")
                .disabled(context == nil || context?.router.sheet == .workDetail || context?.router.sheet == .immersive)
            Button("本地离线导入…") { context?.router.navigate(.imports) }
                .keyboardShortcut("i")
                .disabled(context == nil || context?.router.sheet == .workDetail || context?.router.sheet == .immersive)
            Button("刷新当前视图") { context?.router.refreshRequest += 1 }
                .keyboardShortcut("r").disabled(context == nil)
            Divider()
            Button("新建窗口") { openWindow(id: "vault") }
                .keyboardShortcut("n", modifiers: [.command, .shift])
        }
        CommandGroup(replacing: .saveItem) {
            if let context {
                Button("关闭") {
                    context.router.allowLeavingImport {
                        if context.router.sheet == nil {
                            NSApp.keyWindow?.performClose(nil)
                        } else {
                            context.router.closeCurrentContent()
                        }
                    }
                }
                .keyboardShortcut("w")
                .disabled(context.router.sheetDismissDisabled || context.router.sheet == .servers)
            } else {
                Button("关闭") { NSApp.keyWindow?.performClose(nil) }
                    .keyboardShortcut("w")
            }
        }
        CommandGroup(after: .pasteboard) {
            Button("搜索作品…") { context?.router.focusSearch() }
                .keyboardShortcut("k").disabled(context == nil || context?.router.sheet != nil)
        }
        CommandMenu("显示") {
            ForEach(Array(VaultDestination.primary.enumerated()), id: \.element) { index, destination in
                Button(destination.title) { context?.router.navigate(destination) }
                    .keyboardShortcut(KeyEquivalent(Character(String(index + 1))))
                    .disabled(context == nil || context?.router.sheet == .workDetail || context?.router.sheet == .immersive)
            }
            Divider()
            Button("沉浸式刷库") { context?.router.feedRequest += 1 }
                .keyboardShortcut("p", modifiers: [.command, .shift])
                .disabled(context.map {
                    guard $0.router.sheet == nil else { return true }
                    switch $0.router.destination {
                    case .library, .unavailable, .collection: return false
                    default: return true
                    }
                } ?? true)
            Button("显示或隐藏侧边栏") {
                if let router = context?.router {
                    router.sidebarVisibility = router.sidebarVisibility == .detailOnly ? .all : .detailOnly
                }
            }
            .keyboardShortcut("s", modifiers: [.control, .command])
            .disabled(context == nil)
            Picker("外观", selection: $theme) {
                ForEach(ThemePreference.allCases) { value in Text(value.title).tag(value) }
            }
        }
        CommandMenu("同步") {
            Button("立即增量同步") {
                if let workspace = context?.workspace { workspace.sync(workspace.scopedAccounts.filter(workspace.canSync)) }
            }
            .keyboardShortcut("r", modifiers: [.command, .shift])
            .disabled(context?.workspace.scopedAccounts.contains(where: { context?.workspace.canSync($0) == true }) != true)
            if let workspace = context?.workspace {
                Menu("重试失败下载") {
                    ForEach(workspace.scopedAccounts.filter { !$0.isArchived }) { account in
                        Button(account.displayName) { workspace.retryFailed(account) }
                            .disabled(!workspace.canRetry(account))
                    }
                }
                .disabled(!workspace.scopedAccounts.contains(where: workspace.canRetry))
            }
            Button("重新连接实时事件流") {
                if let session = context?.workspace.session { Task { await session.sse.reconnect() } }
            }.disabled(context == nil)
        }
        CommandGroup(replacing: .help) {
            Button("服务器连接信息") {
                context?.router.allowLeavingImport(serverChange: true) { context?.router.sheet = .servers }
            }.disabled(context == nil)
        }
    }
}
#endif
