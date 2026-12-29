import DyVaultCore
import SwiftUI

enum WorkInteractionAction: Equatable {
    case like(Bool)
    case bookmark(Bool)
    case sync
}

extension InteractionSyncStatus {
    var title: String {
        switch self {
        case .synced: "已同步至抖音"
        case .localOnly: "仅本地保存"
        case .pendingSync: "同步中"
        case .syncFailed: "同步失败 · 已存本地"
        case .upstreamUnavailable: "原视频已失效 · 本地为准"
        }
    }

    var tone: StatusTone {
        switch self {
        case .synced: .ok
        case .pendingSync: .progress
        case .syncFailed: .warn
        case .upstreamUnavailable: .preserved
        case .localOnly: .neutral
        }
    }
}

func interactionSyncErrorReason(_ code: String?) -> String {
    switch code {
    case "SESSION_EXPIRED": "账号登录已过期，请重新导入 Cookie"
    case "VERIFICATION_REQUIRED": "触发平台验证，请人工处理后重试"
    case "RATE_LIMITED": "请求频率受限，请稍后再试"
    case "UPSTREAM_REQUEST_FAILED": "抖音接口请求失败"
    case "ACCOUNT_NOT_ACTIVE": "当前账号未处于可同步状态"
    case "ACCOUNT_ARCHIVED": "当前账号已归档"
    case "INTERACTION_UPSTREAM_SYNC_DISABLED": "「将点赞/收藏同步到抖音」已在设置中关闭"
    default: "同步至抖音失败"
    }
}

@MainActor
func formatInteractionToast(
    action: WorkInteractionAction,
    result: WorkInteractionResult,
    workspace: VaultWorkspace
) -> (message: String, tone: StatusTone) {
    let actionLabel: String = switch action {
    case .like(true): "点赞"
    case .like(false): "取消点赞"
    case .bookmark(true): "收藏"
    case .bookmark(false): "取消收藏"
    case .sync: "同步点赞收藏状态"
    }
    let prefix: String = if workspace.showAccountContext, let account = workspace.account(result.accountID) {
        "\(account.displayName) · "
    } else {
        ""
    }
    switch result.syncOutcome {
    case .synced:
        return (
            action == .sync ? "\(prefix)已同步抖音点赞与收藏状态" : "\(prefix)已\(actionLabel)并同步至抖音",
            .ok
        )
    case .upstreamUnavailable:
        return (
            action == .sync ? "原视频已在抖音失效，保留本地状态" : "原视频已在抖音失效，已在本地\(actionLabel)",
            .neutral
        )
    case .localOnly:
        return (
            action == .sync ? "本地作品仅保存在本应用中" : "已在本地\(actionLabel)",
            .neutral
        )
    case .syncFailed:
        let reason = interactionSyncErrorReason(result.syncErrorCode)
        return ("\(prefix)已在本地\(actionLabel)，但抖音同步失败：\(reason)", .warn)
    }
}

struct WorkInteractionBar: View {
    let workspace: VaultWorkspace
    let detail: WorkDetail
    var embeddedInDarkSheet = false
    var externalPending = false
    var onToggleLike: (() -> Void)? = nil
    var onToggleBookmark: (() -> Void)? = nil
    var onSyncInteraction: (() -> Void)? = nil
    var onInteractionUpdated: ((WorkInteractionResult) -> Void)? = nil

    @State private var localPending = false
    @State private var feedbackCount = 0

    private var work: WorkSummary { detail.summary }
    private var pending: Bool { externalPending || localPending }
    private var selectedAccountArchived: Bool { workspace.selectedAccount?.isArchived == true }
    private var canSyncUpstream: Bool {
        !work.isLocalID && !selectedAccountArchived && workspace.accounts.contains(where: \.canSync)
    }
    private var resolved: ResolvedWorkInteraction {
        work.resolvedInteraction(accountID: workspace.session.selectedAccountID, detail: detail)
    }

    private var syncStatusNote: String? {
        let likeStatus = resolved.likedSyncStatus
        let bookmarkStatus = resolved.bookmarkedSyncStatus
        if let likeStatus, let bookmarkStatus {
            if likeStatus == bookmarkStatus { return likeStatus.title }
            return "点赞：\(likeStatus.title) · 收藏：\(bookmarkStatus.title)"
        }
        if let likeStatus { return "点赞：\(likeStatus.title)" }
        if let bookmarkStatus { return "收藏：\(bookmarkStatus.title)" }
        return nil
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack(spacing: 8) {
                likeButton
                bookmarkButton
                if canSyncUpstream {
                    syncButton
                }
            }

            if selectedAccountArchived {
                Label("当前所选账号已归档，请切换账号后操作", systemImage: "archivebox")
                    .font(.caption)
                    .foregroundStyle(VaultColors.warnText)
            } else if let note = syncStatusNote {
                HStack(spacing: 5) {
                    let dotTone = (resolved.likedSyncStatus ?? resolved.bookmarkedSyncStatus)?.tone ?? .neutral
                    Circle()
                        .fill(dotTone.dot)
                        .frame(width: 6, height: 6)
                    Text(note)
                        .font(.caption)
                        .foregroundStyle(VaultColors.textSecondary)
                }
            }
        }
        .padding(10)
        .vaultCard(
            radius: VaultRadius.md,
            fill: embeddedInDarkSheet ? VaultColors.surfaceElevated : VaultColors.surfaceSubtle
        )
        #if os(iOS)
        .sensoryFeedback(.impact(flexibility: .soft), trigger: feedbackCount)
        #endif
    }

    private var likeButton: some View {
        let active = resolved.liked
        return Button {
            feedbackCount += 1
            if let onToggleLike {
                onToggleLike()
            } else {
                performLocalMutation(.like(!active))
            }
        } label: {
            HStack(spacing: 6) {
                Image(systemName: active ? "heart.fill" : "heart")
                    .font(.subheadline.weight(.semibold))
                    .foregroundStyle(active ? VaultColors.likeActive : VaultColors.textSecondary)
                    .symbolEffect(.bounce, value: active)
                Text(active ? "已点赞" : "点赞")
                    .font(.subheadline.weight(.medium))
                    .foregroundStyle(active ? VaultColors.likeActive : VaultColors.textPrimary)
                if let count = resolved.diggCount {
                    Text(VaultFormat.compactCount(count))
                        .vaultNumber(.caption.weight(.medium))
                        .foregroundStyle(active ? VaultColors.likeActive.opacity(0.9) : VaultColors.textSecondary)
                }
            }
            .frame(maxWidth: .infinity)
            .frame(minHeight: 38)
            .padding(.horizontal, 10)
            .background(
                active ? VaultColors.likeActiveBg : VaultColors.secondaryButtonFill,
                in: .rect(cornerRadius: 10, style: .continuous)
            )
            .overlay(
                RoundedRectangle(cornerRadius: 10, style: .continuous)
                    .strokeBorder(active ? VaultColors.likeActiveBorder : VaultColors.borderDefault, lineWidth: 1)
            )
        }
        .buttonStyle(.plain)
        .disabled(pending || selectedAccountArchived)
        .opacity(pending || selectedAccountArchived ? 0.65 : 1)
        .accessibilityLabel(active ? "取消点赞" : "点赞")
        .accessibilityAddTraits(active ? [.isSelected] : [])
    }

    private var bookmarkButton: some View {
        let active = resolved.bookmarked
        return Button {
            feedbackCount += 1
            if let onToggleBookmark {
                onToggleBookmark()
            } else {
                performLocalMutation(.bookmark(!active))
            }
        } label: {
            HStack(spacing: 6) {
                Image(systemName: active ? "star.fill" : "star")
                    .font(.subheadline.weight(.semibold))
                    .foregroundStyle(active ? VaultColors.bookmarkActive : VaultColors.textSecondary)
                    .symbolEffect(.bounce, value: active)
                Text(active ? "已收藏" : "收藏")
                    .font(.subheadline.weight(.medium))
                    .foregroundStyle(active ? VaultColors.bookmarkActiveText : VaultColors.textPrimary)
                if let count = resolved.collectCount {
                    Text(VaultFormat.compactCount(count))
                        .vaultNumber(.caption.weight(.medium))
                        .foregroundStyle(active ? VaultColors.bookmarkActiveText.opacity(0.9) : VaultColors.textSecondary)
                }
            }
            .frame(maxWidth: .infinity)
            .frame(minHeight: 38)
            .padding(.horizontal, 10)
            .background(
                active ? VaultColors.bookmarkActiveBg : VaultColors.secondaryButtonFill,
                in: .rect(cornerRadius: 10, style: .continuous)
            )
            .overlay(
                RoundedRectangle(cornerRadius: 10, style: .continuous)
                    .strokeBorder(active ? VaultColors.bookmarkActiveBorder : VaultColors.borderDefault, lineWidth: 1)
            )
        }
        .buttonStyle(.plain)
        .disabled(pending || selectedAccountArchived)
        .opacity(pending || selectedAccountArchived ? 0.65 : 1)
        .accessibilityLabel(active ? "取消收藏" : "收藏")
        .accessibilityAddTraits(active ? [.isSelected] : [])
    }

    private var syncButton: some View {
        Button {
            feedbackCount += 1
            if let onSyncInteraction {
                onSyncInteraction()
            } else {
                performLocalMutation(.sync)
            }
        } label: {
            Group {
                if pending {
                    ProgressView()
                        .controlSize(.small)
                } else {
                    Image(systemName: "arrow.triangle.2.circlepath")
                        .font(.subheadline.weight(.medium))
                        .foregroundStyle(VaultColors.textSecondary)
                }
            }
            .frame(width: 38, height: 38)
            .background(VaultColors.secondaryButtonFill, in: .rect(cornerRadius: 10, style: .continuous))
            .overlay(
                RoundedRectangle(cornerRadius: 10, style: .continuous)
                    .strokeBorder(VaultColors.borderDefault, lineWidth: 1)
            )
        }
        .buttonStyle(.plain)
        .disabled(pending)
        .help(workspace.settings?.interactionUpstreamSyncEnabled == true
              ? "检测原视频并双向同步抖音点赞与收藏状态"
              : "从抖音拉取当前点赞与收藏状态（写回同步已在设置中关闭）")
        .accessibilityLabel("同步抖音点赞与收藏状态")
    }

    private func performLocalMutation(_ action: WorkInteractionAction) {
        guard !localPending, !selectedAccountArchived else { return }
        localPending = true
        let accountID = workspace.session.selectedAccountID
        let workID = work.id
        Task {
            defer { localPending = false }
            do {
                let result: WorkInteractionResult = switch action {
                case .like(let next):
                    try await workspace.session.api.setWorkInteraction(
                        workID,
                        .init(accountID: accountID, liked: next)
                    )
                case .bookmark(let next):
                    try await workspace.session.api.setWorkInteraction(
                        workID,
                        .init(accountID: accountID, bookmarked: next)
                    )
                case .sync:
                    try await workspace.session.api.syncWorkInteraction(
                        workID,
                        .init(accountID: accountID, direction: .auto)
                    )
                }
                onInteractionUpdated?(result)
                let toast = formatInteractionToast(action: action, result: result, workspace: workspace)
                workspace.router.notify(toast.message, tone: toast.tone)
                await workspace.session.invalidations.invalidateSoon([.work(workID), .library, .stats])
            } catch {
                if workspace.session.authState == .authenticated && (error as? DyVaultError) != .cancelled {
                    workspace.router.notify(vaultErrorMessage(error), tone: .danger)
                }
            }
        }
    }
}
