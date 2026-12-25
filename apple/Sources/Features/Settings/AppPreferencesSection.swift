import DyVaultCore
import SwiftUI

enum ImmersivePreferences {
    static let mutedKey = "dy_vault_feed_default_muted"
    static let advanceKey = "dy_vault_feed_default_advance"
    static let fillKey = "dy_vault_feed_smart_fill"
    static let playbackRateKey = "dy_vault_feed_playback_rate"
    static let rootFeedOrderKey = "dy_vault_feed_order"
}

struct AppPreferencesSection: View {
    let workspace: VaultWorkspace
    @AppStorage(ThemePreference.storageKey) private var theme = ThemePreference.defaultValue
    @AppStorage(ImmersivePreferences.mutedKey) private var muted = false
    @AppStorage(ImmersivePreferences.advanceKey) private var advance = false
    @AppStorage(ImmersivePreferences.fillKey) private var smartFill = false
    @AppStorage(ImmersivePreferences.rootFeedOrderKey) private var rootFeedOrder = RootFeedOrder.random.rawValue
    @State private var cacheSize: Int64?
    @State private var clearing = false
    @State private var confirmClear = false
    @State private var cacheIssue: String?

    private var session: VaultSession { workspace.session }
    private var version: String { Bundle.main.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String ?? "—" }

    var body: some View {
        Form {
            GlobalBannersView(workspace: workspace).listRow
            Section("外观") {
                Picker("主题", selection: $theme) {
                    ForEach(ThemePreference.allCases) { value in Text(value.title).tag(value) }
                }.pickerStyle(.segmented)
            }
            Section("播放与刷库") {
                Picker("首页排序", selection: $rootFeedOrder) {
                    Text("随机推荐").tag(RootFeedOrder.random.rawValue)
                    Text("最近发现").tag(RootFeedOrder.latest.rawValue)
                }
                Toggle("进入刷库时静音", isOn: $muted)
                Toggle("视频播完自动连播下一条", isOn: $advance)
                Picker("竖屏视频", selection: $smartFill) {
                    Text("完整适应").tag(false)
                    Text("智能满屏").tag(true)
                }
                if smartFill {
                    Text("宽高比在 0.48 至 0.65 之间的视频会填满刷库画面。")
                        .font(.caption).foregroundStyle(VaultColors.textSecondary)
                }
            }
            Section("本地图片缓存") {
                LabeledContent("当前服务器缓存", value: cacheSize.map(VaultFormat.bytes) ?? "—").monospacedDigit()
                Button("清理当前服务器图片缓存", systemImage: "trash", role: .destructive) { confirmClear = true }
                    .disabled(clearing)
                if let cacheIssue { VaultNotice(cacheIssue) }
            }
            Section("服务器") {
                LabeledContent("当前服务器", value: session.profile.name)
                LabeledContent("连接方式", value: session.profile.authMethod.title)
                Button("管理或切换服务器", systemImage: "server.rack") {
                    workspace.router.allowLeavingImport(serverChange: true) { workspace.router.sheet = .servers }
                }
            }
            Section("关于 dy-vault") {
                LabeledContent("应用版本") { Text(version).font(.body.monospaced()) }
                LabeledContent("服务器版本") {
                    Text(session.health?.version ?? "—").font(.body.monospaced())
                }
                Text("仅用于个人本地归档备份。请只归档本人有权访问的内容，遵守平台规则与版权要求。")
                    .font(.caption).foregroundStyle(VaultColors.textSecondary)
            }
        }
        .formStyle(.grouped)
        .task(id: session.sessionInstanceID) { cacheSize = await session.images.diskUsage() }
        .confirmationDialog("清理图片缓存？", isPresented: $confirmClear, titleVisibility: .visible) {
            Button("清理缓存", role: .destructive) { clearCache() }
            Button("取消", role: .cancel) {}
        } message: {
            Text("将清理此服务器的本机临时图片，服务器归档会保留。")
        }
    }

    private func clearCache() {
        guard !clearing else { return }
        clearing = true
        cacheIssue = nil
        Task {
            defer { clearing = false }
            do {
                try await session.images.clear()
                cacheSize = await session.images.diskUsage()
                workspace.router.notify("本机图片缓存已清理")
            } catch {
                cacheIssue = "无法清理当前服务器的图片缓存，请重试。"
            }
        }
    }
}
