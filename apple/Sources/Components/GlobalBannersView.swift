import DyVaultCore
import SwiftUI

struct GlobalBannersView: View {
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    let workspace: VaultWorkspace

    private enum Banner: Identifiable {
        case unavailable(Bool), account(AccountView), nonLoopback
        case migration(StorageMigrationDetailView), result(StorageMigrationView, StorageResultIssue), disk(String)

        var id: String {
            switch self {
            case .unavailable: "storage-unavailable"
            case .account(let account): "account-\(account.id)"
            case .nonLoopback: "non-loopback"
            case .migration: "storage-migration"
            case .result: "storage-migration-result"
            case .disk: "disk"
            }
        }
    }

    private var banners: [Banner] {
        var values: [Banner] = []
        if case .storageUnavailable(let readOnly) = workspace.writePause { values.append(.unavailable(readOnly)) }
        let accounts = workspace.accounts.filter { !$0.isArchived && $0.authStatus.severity >= 3 }
            .sorted { $0.authStatus.severity > $1.authStatus.severity }
        values.append(contentsOf: accounts.map(Banner.account))
        if workspace.session.authView?.authMode == .local && workspace.session.authView?.nonLoopbackWarning == true
            && !workspace.dismissedNonLoopback {
            values.append(.nonLoopback)
        }
        let inStorageSettings = workspace.router.destination == .settings
            && (workspace.showingStorageSettings || workspace.router.settingsRoute?.section == .storage)
        if workspace.canRequestStorage, !inStorageSettings, let active = workspace.storageStatus?.activeMigration,
           !workspace.dismissedStorageOperations.contains(StoragePresentation.dismissalKey(active.summary)) {
            values.append(.migration(active))
        }
        if let latest = workspace.unreadStorageResult, let issue = storageResultIssue(migration: latest) {
            values.append(.result(latest, issue))
        }
        if let stats = workspace.stats, let settings = workspace.settings, !workspace.dismissedDisk {
            let threshold = Double(settings.minFreeDiskMB) * 1_048_576
            let unavailable: Bool
            if case .storageUnavailable = workspace.writePause { unavailable = true }
            else { unavailable = false }
            let skipLibrary = stats.storageStatus == .offline || unavailable
            if Double(stats.dataFreeBytes) < threshold || (!skipLibrary && Double(stats.libraryFreeBytes) < threshold) {
                let free = skipLibrary ? "—" : VaultFormat.bytes(stats.libraryFreeBytes)
                values.append(.disk("媒体库卷 \(free) · 数据卷 \(VaultFormat.bytes(stats.dataFreeBytes))"))
            }
        }
        return values
    }

    var body: some View {
        let values = banners
        if let first = values.first {
            VStack(spacing: VaultSpacing.xs) {
                ForEach(workspace.expandedBanners ? values : [first]) { banner in
                    row(banner, extra: banner.id == first.id ? values.count - 1 : 0)
                }
            }
            .frame(maxWidth: 1160)
            .padding(.horizontal, VaultSpacing.md)
            .padding(.vertical, VaultSpacing.xs)
            .frame(maxWidth: .infinity)
            .background(VaultColors.vaultCanvas)
        }
    }

    var listRow: some View {
        self.listRowInsets(.init()).listRowBackground(Color.clear).listRowSeparator(.hidden)
    }

    private func row(_ banner: Banner, extra: Int) -> some View {
        let status = presentation(banner)
        let percent = copyingPercent(banner)
        return VStack(spacing: 0) {
            ViewThatFits(in: .horizontal) {
                HStack(alignment: .center, spacing: VaultSpacing.lg) {
                    bannerLabel(banner, status: status)
                    Spacer(minLength: 0)
                    actions(banner, extra: extra)
                }
                VStack(alignment: .leading, spacing: VaultSpacing.xs) {
                    bannerLabel(banner, status: status)
                    actions(banner, extra: extra)
                }
            }
            .font(.caption)
            .padding(.horizontal, VaultSpacing.md)
            .padding(.vertical, VaultSpacing.xs)
            .frame(maxWidth: .infinity, alignment: .leading)
            if let percent {
                GeometryReader { geometry in
                    ZStack(alignment: .leading) {
                        Rectangle().fill(VaultColors.chartTrack)
                        Rectangle().fill(status.tone.dot).frame(width: geometry.size.width * Double(percent) / 100)
                    }
                }
                .frame(height: 2.5)
                .accessibilityHidden(true)
            }
        }
        .clipShape(.rect(cornerRadius: VaultRadius.xl))
        .vaultCard(fill: status.tone.fill)
    }

    private func bannerLabel(_ banner: Banner, status: StatusPresentation) -> some View {
        VStack(alignment: .leading, spacing: 3) {
            Label(status.title, systemImage: status.icon).fontWeight(.semibold).foregroundStyle(status.tone.text)
            if let message = message(banner) {
                Text(message).foregroundStyle(VaultColors.textSecondary).monospacedDigit()
            }
        }
    }

    private func copyingPercent(_ banner: Banner) -> Int? {
        guard case .migration(let detail) = banner, detail.summary.cleanupStatus != .running else { return nil }
        let live = workspace.session.migrationProgress.progress(for: detail.id)?.event
        guard (live?.currentStage ?? detail.summary.currentStage) == .copying else { return nil }
        return StorageProgressMath.migrationPercent(detail.summary, live: live)
    }

    private func presentation(_ banner: Banner) -> StatusPresentation {
        switch banner {
        case .unavailable(let readOnly):
            return StoragePresentation.health(readOnly ? .readOnly : .offline)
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
        case .migration(let detail):
            let status = StoragePresentation.operation(detail.summary, workspace: workspace)
            let title: String
            if status.tone == .warn { title = status.title }
            else if detail.summary.cleanupStatus == .running { title = "正在清理旧目录" }
            else if detail.summary.status == .switching { title = "正在切换媒体库路径" }
            else { title = "正在迁移媒体库" }
            return .init(title + (copyingPercent(banner).map { " · \($0)%" } ?? ""), status.tone, status.icon)
        case .result(_, let issue):
            return .init(issue == .cleanup ? "媒体库旧目录清理未完成" : "媒体库迁移未完成", .warn, "exclamationmark.triangle")
        case .disk:
            return .init("磁盘可用空间低于预留阈值", .warn, "internaldrive")
        }
    }

    private func message(_ banner: Banner) -> String? {
        switch banner {
        case .unavailable(let readOnly):
            let storage = workspace.storageStatus
            return StoragePresentation.error(storage?.healthCode, storage?.healthMessage
                ?? (readOnly ? "写入已暂停，请检查挂载及目录写入权限。" : "写入已暂停，请检查硬盘连接和挂载。"))
        case .account(let account):
            return account.authStatus == .verificationRequired ? "请在抖音官方页面完成验证后恢复同步。" : "自动同步已暂停。"
        case .nonLoopback: return "通过局域网或反向代理访问时，请启用管理员口令。"
        case .migration(let detail):
            let path = detail.summary.cleanupStatus == .running ? detail.sourcePath : detail.targetPath
            return StoragePathFormatter.shortPath(path)
        case .result(let migration, let issue):
            return issue == .cleanup
                ? StoragePresentation.error(nil, migration.cleanupErrorMessage ?? "部分旧文件可能仍保留，请查看详情。")
                : StoragePresentation.error(migration.errorCode, migration.errorMessage ?? "请查看迁移记录。")
        case .disk(let capacity): return capacity
        }
    }

    private func actions(_ banner: Banner, extra: Int) -> some View {
        VaultFlowLayout(spacing: 8) {
            switch banner {
            case .unavailable:
                Button("排查存储") { workspace.router.openSettings(.storage(.overview)) }
            case .account(let account):
                Button(account.authStatus == .sessionExpired ? "立即更新 Cookie" : "处理") {
                    workspace.router.openSettings(account.authStatus == .sessionExpired ? .credentials(account.id) : .account(account.id))
                }
            case .nonLoopback:
                dismissButton { workspace.dismissedNonLoopback = true }
            case .migration(let detail):
                Button("查看进度") { workspace.router.openSettings(.storage(.migration)) }
                dismissButton { workspace.dismissedStorageOperations.insert(StoragePresentation.dismissalKey(detail.summary)) }
            case .result(let migration, _):
                Button("查看详情") { workspace.router.openSettings(.storage(.migration)) }
                Button("知道了") { workspace.markStorageResultRead(migration) }
            case .disk:
                Button("存储设置") { workspace.router.openSettings(.storage(.overview)) }
                dismissButton { workspace.dismissedDisk = true }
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
