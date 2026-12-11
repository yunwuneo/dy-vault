import DyVaultCore
import SwiftUI

enum StorageResultIssue {
    case migration, cleanup
}

func storageResultIssue(migration: StorageMigrationView?) -> StorageResultIssue? {
    guard let migration, !migration.isOperationActive else { return nil }
    if [.failed, .canceled, .interrupted].contains(migration.status) { return .migration }
    if [.partial, .failed, .interrupted].contains(migration.cleanupStatus) { return .cleanup }
    return nil
}

enum StoragePresentation {
    static func receipt(_ migration: StorageMigrationView) -> String {
        "\(migration.id):\(migration.createdAt.timeIntervalSince1970):\(migration.updatedAtRaw):\(migration.status.rawValue):\(migration.cleanupStatus.rawValue)"
    }

    static func backupKey(serverID: UUID, migration: StorageMigrationView) -> String {
        "dy_vault_storage_backup_\(serverID.uuidString)_\(migration.id)_\(migration.createdAt.timeIntervalSince1970)"
    }

    static func dismissalKey(_ migration: StorageMigrationView) -> String {
        "\(migration.id):\(migration.createdAt.timeIntervalSince1970):\(migration.cleanupStartedAtRaw ?? "")"
    }

    static func health(_ health: StorageHealth) -> StatusPresentation {
        switch health {
        case .online: .init("可读写", .ok, "checkmark.circle")
        case .readOnly: .init("媒体库为只读", .warn, "lock")
        case .offline: .init("媒体库不可访问", .danger, "externaldrive.badge.xmark")
        case .unknown: .init("存储状态未知", .neutral, "questionmark.circle")
        }
    }

    @MainActor
    static func operation(_ migration: StorageMigrationView, workspace: VaultWorkspace) -> StatusPresentation {
        let store = workspace.session.migrationProgress
        if store.isCancellationRequested(migration) { return .init("正在停止", .warn, "stop.circle") }
        if migration.cleanupStatus == .running { return .init("清理旧目录中", .progress, "trash") }
        if migration.status == .switching || store.progress(for: migration.id)?.event.currentStage == .switching {
            return .init("正在切换路径", .progress, "arrow.left.arrow.right")
        }
        let live = store.progress(for: migration.id)?.event
        let percent = StorageProgressMath.migrationPercent(migration, live: live)
        return .init(percent.map { "迁移中 \($0)%" } ?? "迁移中", .progress, "arrow.left.arrow.right")
    }

    @MainActor
    static func status(_ storage: StorageStatusView, workspace: VaultWorkspace) -> StatusPresentation {
        if let migration = storage.activeMigration?.summary { return operation(migration, workspace: workspace) }
        if storage.health != .online { return health(storage.health) }
        if let result = workspace.unreadStorageResult, let issue = storageResultIssue(migration: result) {
            return .init(issue == .cleanup ? "旧目录清理未完成" : "迁移未完成",
                         .warn, "exclamationmark.triangle")
        }
        if storage.isExternalStorage { return .init("外部存储 · 正常", .ok, "externaldrive") }
        return .init("默认路径", .neutral, "internaldrive")
    }

    static func stage(_ stage: StorageMigrationStage?) -> String {
        switch stage {
        case .preparing, nil: "预检"
        case .scanning: "盘点文件"
        case .copying: "复制与校验"
        case .switching: "切换路径"
        case .cleaning: "清理旧文件"
        case .unknown(let value): Redactor.redact(value)
        }
    }

    static func duration(_ seconds: TimeInterval) -> String {
        let elapsed = max(0, Int(seconds))
        return String(format: "%02d:%02d", elapsed / 60, elapsed % 60)
    }

    static func bytes(_ value: Int64?) -> String { value.map(VaultFormat.bytes) ?? "—" }

    static func error(_ code: String?, _ fallback: String) -> String {
        code.map { ErrorMessageCatalog.storageMessage(for: $0, fallback: fallback) } ?? Redactor.redact(fallback)
    }

    static func pathIssue(_ issue: StoragePathIssue) -> String {
        switch issue {
        case .empty: "请输入目标路径。"
        case .notAbsolute: "请输入以 / 开头的容器内绝对路径。"
        case .invalidCharacters: "路径不能包含 .、..、反斜杠或控制字符。"
        case .pathTooLong: "路径超过长度限制。"
        case .componentTooLong: "路径中的目录名超过长度限制。"
        case .windowsDrive, .systemPath: "此路径不属于可用的媒体库存储目录。"
        case .sameAsCurrent: "该路径已是当前媒体库位置。"
        case .insideData: "媒体库不能位于 /data 内。"
        case .overlapsProtectedPath: "目标路径与当前媒体库或受保护目录重叠。"
        case .outsideAllowedRoots: "路径不在允许的挂载范围内。"
        }
    }

    static func checks(_ probe: StorageProbeView, mode: StorageMigrationMode) -> [StatusPresentation] {
        let directory = probe.exists ? "目录已存在" : probe.creatable && mode == .migrate ? "迁移时将创建目录" : "需要可用的目标目录"
        let directoryOK = probe.exists || (probe.creatable && mode == .migrate)
        let writable = !probe.readOnlyFS && (probe.exists ? probe.writable : probe.creatable)
        let free = "可用空间 \(bytes(probe.freeBytes))"
        let requirement = probe.estimatedRequiredBytes.map { " · 迁移预计需 \(bytes($0))" } ?? ""
        let reserve = probe.reserveBytes.map { "（含预留 \(bytes($0))）" } ?? ""
        let spaceTone: StatusTone = probe.sufficientSpaceForMigrate == false ? (mode == .migrate ? .danger : .warn) : .ok
        let works = "已有归档 \(probe.existingWorksCount.formatted())\(probe.worksCountTruncated ? "+" : "") 个"
        let sample = " · 抽样匹配 \(probe.sampleMatchedWorks.formatted())/\(probe.sampleCheckedWorks.formatted())"
        let filesystem = [probe.fsType, probe.isNetworkFS == true ? "网络文件系统" : nil,
                          probe.supportsHardlink == true ? "支持硬链接" : nil,
                          probe.maxFileBytes.map { "单文件上限 \(bytes($0))" }].compactMap { $0 }.joined(separator: " · ")
        return [
            .init(directory, directoryOK ? .ok : .danger, "folder"),
            .init("\(writable ? "具备写入权限" : "无法写入") · UID \(probe.serviceUID) / GID \(probe.serviceGID)",
                  writable ? .ok : .danger, "lock.shield"),
            .init(free + requirement + reserve, spaceTone, "internaldrive"),
            .init(works + sample, probe.requiresMismatchConfirmation || probe.requiresNonEmptyConfirmation ? .warn : .neutral, "archivebox"),
            .init(filesystem.isEmpty ? "文件系统类型未知" : filesystem, probe.isNetworkFS == true ? .warn : .neutral, "externaldrive"),
            .init("路径在允许范围内", .ok, "checkmark.shield")
        ]
    }
}

struct StorageSwitchImpact {
    let message: String
    let tone: StatusTone
    var risky: Bool { tone == .danger || tone == .warn }
}

func switchImpact(probe: StorageProbeView) -> StorageSwitchImpact {
    let total = probe.dbReadyWorksCount
    let checked = probe.sampleCheckedWorks
    let matched = probe.sampleMatchedWorks
    if total == 0 { return .init(message: "库中暂无已归档作品。", tone: .neutral) }
    if !probe.exists || probe.isEmpty == true {
        return .init(message: "目标目录为空，切换后 \(total.formatted()) 个已归档作品的媒体将暂时无法播放。", tone: .danger)
    }
    if checked == 0 {
        return .init(message: "未能核对 \(total.formatted()) 个已归档作品的媒体。", tone: .warn)
    }
    let sample = "目标目录匹配 \(matched.formatted()) / \(checked.formatted()) 个已检查作品"
    if matched < checked { return .init(message: sample + "。缺少媒体的作品将暂时无法播放。", tone: .warn) }
    if checked < total { return .init(message: sample + "，尚有 \((total - checked).formatted()) 个作品未经检查。", tone: .warn) }
    return .init(message: sample + "，已覆盖全部已归档作品。", tone: .ok)
}

struct StorageMessage: View {
    let message: String
    let tone: StatusTone
    var icon = "info.circle"

    var body: some View {
        Label(message, systemImage: icon)
            .font(.subheadline)
            .foregroundStyle(tone.text)
            .padding(VaultSpacing.sm)
            .frame(maxWidth: .infinity, alignment: .leading)
            .vaultCard(radius: VaultRadius.md, fill: tone.fill)
    }
}
