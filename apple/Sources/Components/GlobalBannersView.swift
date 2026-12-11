import DyVaultCore
import SwiftUI

struct GlobalBannersView: View {
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    let workspace: VaultWorkspace

    private enum Banner: Identifiable {
        case account(AccountView), nonLoopback, disk(String)

        var id: String {
            switch self {
            case .account(let account): "account-\(account.id)"
            case .nonLoopback: "non-loopback"
            case .disk: "disk"
            }
        }

        var presentation: StatusPresentation {
            switch self {
            case .account(let account):
                let status = account.authStatus.presentation
                let title = switch account.authStatus {
                case .sessionExpired: "\(account.displayName)登录已过期"
                case .verificationRequired: "\(account.displayName)需要人工验证"
                default: "\(account.displayName)状态异常"
                }
                return .init(title, status.tone, status.icon)
            case .nonLoopback:
                return .init("免登录模式检测到非本机访问", .warn, "shield.slash")
            case .disk:
                return .init("磁盘可用空间低于预留阈值", .warn, "internaldrive")
            }
        }

        var message: String {
            switch self {
            case .account(let account):
                account.authStatus == .verificationRequired ? "请在抖音官方页面完成验证后恢复同步。" : "自动同步已暂停。"
            case .nonLoopback:
                "通过局域网或反向代理访问时，请启用管理员口令。"
            case .disk(let capacity):
                capacity
            }
        }
    }

    private var banners: [Banner] {
        let accounts = workspace.accounts.filter { !$0.isArchived && $0.authStatus.severity >= 3 }
            .sorted { $0.authStatus.severity > $1.authStatus.severity }
        var values = accounts.map(Banner.account)
        if workspace.session.authView?.authMode == .local && workspace.session.authView?.nonLoopbackWarning == true
            && !workspace.dismissedNonLoopback {
            values.append(.nonLoopback)
        }
        if let stats = workspace.stats, let settings = workspace.settings, !workspace.dismissedDisk,
           Double(min(stats.libraryFreeBytes, stats.dataFreeBytes)) < Double(settings.minFreeDiskMB) * 1_048_576 {
            values.append(.disk("媒体库卷 \(VaultFormat.bytes(stats.libraryFreeBytes)) · 数据卷 \(VaultFormat.bytes(stats.dataFreeBytes))"))
        }
        return values
    }

    var body: some View {
        let values = banners
        if !values.isEmpty {
            VStack(spacing: VaultSpacing.xs) {
                ForEach(workspace.expandedBanners ? values : Array(values.prefix(1))) { banner in
                    row(banner, extra: banner.id == values.first?.id ? values.count - 1 : 0)
                }
            }
            .frame(maxWidth: 1160)
            .padding(.horizontal, VaultSpacing.md)
            .padding(.vertical, VaultSpacing.xs)
            .frame(maxWidth: .infinity)
            .background(VaultColors.vaultCanvas)
        }
    }

    private func row(_ banner: Banner, extra: Int) -> some View {
        let status = banner.presentation
        return ViewThatFits(in: .horizontal) {
            HStack(alignment: .center, spacing: VaultSpacing.lg) {
                bannerLabel(banner)
                Spacer(minLength: 0)
                actions(banner, extra: extra)
            }
            VStack(alignment: .leading, spacing: VaultSpacing.xs) {
                bannerLabel(banner)
                actions(banner, extra: extra)
            }
        }
        .font(.caption)
        .padding(.horizontal, VaultSpacing.md)
        .padding(.vertical, VaultSpacing.xs)
        .background(status.tone.fill, in: .rect(cornerRadius: VaultRadius.xl))
        .overlay(RoundedRectangle(cornerRadius: VaultRadius.xl)
            .strokeBorder(status.tone.border, lineWidth: 1).allowsHitTesting(false))
    }

    private func bannerLabel(_ banner: Banner) -> some View {
        VStack(alignment: .leading, spacing: 3) {
            Label(banner.presentation.title, systemImage: banner.presentation.icon)
                .fontWeight(.semibold).foregroundStyle(banner.presentation.tone.text)
            Text(banner.message).foregroundStyle(VaultColors.textSecondary).monospacedDigit()
        }
    }

    private func actions(_ banner: Banner, extra: Int) -> some View {
        HStack(spacing: 8) {
            switch banner {
            case .account(let account):
                Button(account.authStatus == .sessionExpired ? "立即更新 Cookie" : "处理") {
                    workspace.router.openSettings(account.authStatus == .sessionExpired ? .credentials(account.id) : .account(account.id))
                }
            case .disk:
                Button("存储设置") { workspace.router.openSettings(.storage) }
                dismissButton { workspace.dismissedDisk = true }
            case .nonLoopback:
                dismissButton { workspace.dismissedNonLoopback = true }
            }
            if extra > 0 {
                Button(workspace.expandedBanners ? "收起提示" : "另有 \(extra) 条",
                       systemImage: workspace.expandedBanners ? "chevron.up" : "chevron.down") {
                    withAnimation(reduceMotion ? nil : .spring(response: 0.32, dampingFraction: 0.85)) {
                        workspace.expandedBanners.toggle()
                    }
                }
            }
        }
        .buttonStyle(.borderless)
    }

    private func dismissButton(_ action: @escaping () -> Void) -> some View {
        Button(action: action) { Image(systemName: "xmark").vaultHitTarget() }
            .accessibilityLabel("收起此提示")
    }
}
