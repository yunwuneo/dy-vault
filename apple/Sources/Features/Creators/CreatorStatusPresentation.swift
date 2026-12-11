import DyVaultCore
import SwiftUI

struct CreatorStatusPresentation {
    let status: StatusPresentation
    var pulse = false
    var dashed = false
    var dotOnly = false

    init(_ creator: CreatorView, job: JobView?) {
        self = switch true {
        case creator.state == .merged: .init(.init("已合并", .neutral, "arrow.triangle.merge"))
        case job?.status == .queued: .init(.init("同步排队中", .progress, "clock"), dotOnly: true)
        case job?.status == .running: .init(.init("同步中", .progress, "arrow.trianglehead.2.clockwise"), pulse: true, dotOnly: true)
        case creator.isUpstreamUnavailable: .init(.init("主页失效 · 已留存", .preserved, "shield.checkered"))
        case creator.state == .unsubscribed:
            .init(.init(creator.kind == .local ? "本地已归档" : "已移出订阅", .neutral, "archivebox"), dashed: true)
        case creator.accountArchivedAt != nil: .init(.init("账号已归档", .neutral, "archivebox"))
        case creator.kind == .local: .init(.init("本地导入", .neutral, "folder.badge.plus"))
        case !creator.syncEnabled: .init(.init("已暂停", .neutral, "pause.circle"))
        default: .init(.init("在线同步", .ok, "checkmark.circle"), dotOnly: true)
        }
    }

    private init(_ status: StatusPresentation, pulse: Bool = false, dashed: Bool = false, dotOnly: Bool = false) {
        self.status = status
        self.pulse = pulse
        self.dashed = dashed
        self.dotOnly = dotOnly
    }

    @MainActor var badge: some View { StatusBadge(status, pulse: pulse, dashed: dashed, dotOnly: dotOnly) }
}

extension CreatorView {
    var displayName: String { nickname.isEmpty ? "未命名博主" : nickname }
    var isUpstreamUnavailable: Bool { isPrivate || [.private, .banned, .notFound].contains(upstreamStatus) }
    var isActiveOnline: Bool { kind == .online && state == .active && !isUpstreamUnavailable }
    var recentActivity: Date? {
        [lastIncrementalAt, lastDeepSyncAt, lastImportAt].compactMap { $0 }.max()
    }
    var expectedWorks: Int64 {
        let localOnly = max(0, totalWorks - remoteWorks)
        let remote = max(remoteWorks, reportedAwemeCount ?? 0)
        let (count, overflow) = remote.addingReportingOverflow(localOnly)
        return overflow ? .max : max(totalWorks, count)
    }

    func activeJob(in jobs: [JobView]) -> JobView? {
        jobs.first {
            $0.accountID == accountID && [.queued, .running].contains($0.status)
                && (($0.scope == .singleCreator && $0.targetRef == String(id)) || $0.currentStage == "creator:\(id)")
        }
    }
}

extension VaultWorkspace {
    func creatorAccountIssue(_ id: RecordID) -> String? {
        guard let account = account(id) else { return "请选择可用账号" }
        if account.isArchived { return "账号已归档 · 只读" }
        if account.authStatus != .active { return "账号\(account.authStatus.presentation.title)，请前往设置处理" }
        if let cooldown = account.cooldownUntil, cooldown > .now { return "账号正在冷却，请稍后重试" }
        return nil
    }

    func invalidateCreators(_ ids: [RecordID] = []) async {
        await session.invalidations.invalidateNow(Set(ids.map(InvalidationTopic.creator))
            .union([.creators, .accounts, .stats, .library, .jobs]))
    }
}

func creatorErrorCode(_ error: any Error) -> String? {
    if case .api(_, let code, _, _, _) = error as? DyVaultError { return code }
    return nil
}

struct CreatorCoverageView: View {
    let creator: CreatorView

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            HStack {
                Text("已归档 \(creator.archivedWorks.formatted()) / \(creator.expectedWorks.formatted())")
                Spacer(minLength: 4)
                if let date = creator.recentActivity { Text(date, style: .relative).accessibilityLabel(date.formatted()) }
            }.vaultNumber(.caption).foregroundStyle(VaultColors.textSecondary)
            ProgressView(value: Double(max(0, creator.archivedWorks)), total: Double(max(1, creator.expectedWorks, creator.archivedWorks)))
                .tint(VaultColors.accent)
                .accessibilityLabel("归档覆盖度")
        }
    }
}
