import DyVaultCore
import SwiftUI

@MainActor
struct CreatorLibraryHeader {
    let workspace: VaultWorkspace
    let creator: CreatorView
    let refresh: () async -> Void

    func content(total: Int64, feedButton: some View) -> some View {
        CreatorDetailHeaderView(workspace: workspace, creator: creator, total: total, feedButton: feedButton)
    }
}

struct CreatorDetailHeaderView<FeedButton: View>: View {
    let workspace: VaultWorkspace
    let creator: CreatorView
    let total: Int64
    let feedButton: FeedButton
    var onStartFeed: (() -> Void)? = nil
    @Environment(\.horizontalSizeClass) private var sizeClass
    @Environment(\.openURL) private var openURL
    @State private var signatureExpanded = false
    @State private var signatureTruncated = false
    @State private var editing = false
    @State private var removing = false
    @State private var confirmingDeep = false
    @State private var pending = false

    private var mutable: Bool { creator.accountArchivedAt == nil && creator.state != .merged }
    private var secUID: String? { creator.secUID.flatMap { $0.isEmpty ? nil : $0 } }
    private var statusSuffix: String? {
        if creator.state == .merged { return "已合并" }
        if creator.isUpstreamUnavailable { return "主页失效" }
        if creator.state == .unsubscribed { return creator.kind == .local ? "本地归档" : "已移出" }
        if creator.accountArchivedAt != nil { return "账号归档" }
        if creator.kind == .online && !creator.syncEnabled { return "已暂停" }
        return nil
    }

    private var handleSubtitle: String {
        let base: String
        if let handle = creator.uniqueID, !handle.isEmpty {
            base = "@\(handle)"
        } else if creator.kind == .local {
            base = "本地博主"
        } else {
            base = creator.accountLabel
        }
        if let statusSuffix {
            return "\(base) · \(statusSuffix)"
        }
        return base
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            if sizeClass != .compact {
                Button("博主", systemImage: "chevron.left") { workspace.router.navigate(.creators) }
                    .buttonStyle(.plain)
                    .foregroundStyle(VaultColors.textSecondary)
            }

            // Layer 1: 64pt avatar + 20pt bold nickname + @handle / status suffix
            HStack(spacing: 14) {
                CreatorAvatarView(
                    session: workspace.session,
                    source: .archived(path: creator.avatarURL),
                    nickname: creator.nickname,
                    size: 64
                )

                VStack(alignment: .leading, spacing: 4) {
                    Text(creator.displayName)
                        .font(.system(size: 20, weight: .bold))
                        .foregroundStyle(VaultColors.textPrimary)
                        .lineLimit(1)
                    Text(handleSubtitle)
                        .font(.system(size: 13))
                        .foregroundStyle(VaultColors.textSecondary)
                        .lineLimit(1)
                }
                Spacer(minLength: 0)
            }

            // Layer 2: max 2 lines signature (tap to expand/collapse with visible toggle when truncated)
            if let signature = creator.signature, !signature.isEmpty {
                VStack(alignment: .leading, spacing: 4) {
                    Text(signature)
                        .font(.subheadline)
                        .foregroundStyle(VaultColors.textSecondary)
                        .lineLimit(signatureExpanded ? nil : 2)
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .background {
                            GeometryReader { visibleProxy in
                                Text(signature)
                                    .font(.subheadline)
                                    .fixedSize(horizontal: false, vertical: true)
                                    .frame(width: visibleProxy.size.width, alignment: .leading)
                                    .hidden()
                                    .onGeometryChange(for: CGFloat.self) { $0.size.height } action: { fullHeight in
                                        signatureTruncated = fullHeight > visibleProxy.size.height + 2
                                    }
                            }
                        }
                    if signatureExpanded || signatureTruncated {
                        Text(signatureExpanded ? "收起" : "展开")
                            .font(.caption.weight(.semibold))
                            .foregroundStyle(VaultColors.textPrimary)
                    }
                }
                .contentShape(.rect)
                .onTapGesture {
                    if signatureExpanded || signatureTruncated {
                        signatureExpanded.toggle()
                    }
                }
            }

            // Layer 3: tabular-nums metrics row + 1 primary + 1 secondary button
            HStack(spacing: 20) {
                if let followers = creator.followerCount {
                    metricItem(value: VaultFormat.compactCount(followers), label: "粉丝")
                }
                metricItem(value: creator.archivedWorks.formatted(), label: "已归档")
                if creator.unavailableWorks > 0 {
                    metricItem(value: creator.unavailableWorks.formatted(), label: "已留存")
                } else if let reported = creator.reportedAwemeCount {
                    metricItem(value: reported.formatted(), label: "上游")
                }
                Spacer(minLength: 0)
            }

            HStack(spacing: 10) {
                primaryButton
                    .frame(maxWidth: .infinity)
                    .disabled(pending)

                if sizeClass != .compact && (creator.state != .unsubscribed && mutable) {
                    feedButton
                }

                overflowMenu
            }

            if creator.kind == .online, let issue = workspace.creatorAccountIssue(creator.accountID) {
                Button {
                    workspace.router.openSettings(.account(creator.accountID))
                } label: {
                    HStack(spacing: 6) {
                        Image(systemName: "exclamationmark.triangle")
                            .font(.caption)
                        Text(issue)
                            .font(.caption)
                            .lineLimit(2)
                    }
                    .foregroundStyle(VaultColors.warnText)
                }
                .buttonStyle(.plain)
            }
        }
        .sheet(isPresented: $editing) { EditCreatorSheet(workspace: workspace, creator: creator) }
        .confirmationDialog(
            creator.kind == .local ? "归档本地博主？" : "移出订阅？",
            isPresented: $removing,
            titleVisibility: .visible
        ) {
            Button(creator.kind == .local ? "归档" : "移出订阅", role: .destructive) { change(remove: true) }
        } message: {
            Text("所有已归档作品与媒体都会保留。")
        }
        .alert("深度全量同步？", isPresented: $confirmingDeep) {
            Button("取消", role: .cancel) {}
            Button("开始深度全量") { workspace.triggerCreatorSync(creator, mode: .deep) }
        } message: {
            Text("会逐页检查全部可访问作品，可能需要较长时间。")
        }
    }

    private func metricItem(value: String, label: String) -> some View {
        HStack(alignment: .firstTextBaseline, spacing: 4) {
            Text(value)
                .vaultNumber(.system(size: 17, weight: .bold))
                .foregroundStyle(VaultColors.textPrimary)
            Text(label)
                .font(.system(size: 12))
                .foregroundStyle(VaultColors.textSecondary)
        }
    }

    @ViewBuilder private var primaryButton: some View {
        if creator.state == .unsubscribed && mutable {
            Button {
                change(sync: creator.kind == .online && !creator.isUpstreamUnavailable, reactivate: true)
            } label: {
                primaryButtonLabel(creator.kind == .local ? "恢复博主" : "重新订阅")
            }
            .buttonStyle(.plain)
        } else if creator.kind == .local && creator.state == .active && mutable {
            Button {
                workspace.router.openCreator(creator.id, openBind: true)
            } label: {
                primaryButtonLabel("绑定抖音主页")
            }
            .buttonStyle(.plain)
        } else if creator.kind == .online && creator.state == .active && mutable {
            let canSync = workspace.creatorAccountIssue(creator.accountID) == nil
                && workspace.account(creator.accountID).map(workspace.canSync) == true
                && !workspace.mutationPending
            Button {
                workspace.triggerCreatorSync(creator, mode: .incremental)
            } label: {
                primaryButtonLabel(creator.isUpstreamUnavailable ? "重新检测主页" : "立即同步")
                    .opacity(canSync ? 1 : 0.45)
            }
            .buttonStyle(.plain)
            .disabled(!canSync)
        } else {
            feedButton
                .frame(height: 38)
        }
    }

    private func primaryButtonLabel(_ title: String) -> some View {
        Text(title)
            .font(.subheadline.weight(.semibold))
            .foregroundStyle(VaultColors.ctaForeground)
            .frame(maxWidth: .infinity)
            .frame(height: 38)
            .background(VaultColors.ctaFill, in: .rect(cornerRadius: 10, style: .continuous))
    }

    private var overflowMenu: some View {
        Menu {
            if creator.kind == .online && creator.state == .active && mutable {
                if !creator.isUpstreamUnavailable {
                    Button("深度全量同步", systemImage: "arrow.trianglehead.2.clockwise.rotate.90") {
                        confirmingDeep = true
                    }
                    .disabled(workspace.writePause != nil || workspace.creatorAccountIssue(creator.accountID) != nil)
                }
                Button("在任务台中同步", systemImage: "arrow.trianglehead.2.clockwise") {
                    workspace.router.openJobs(.triggerCreator(accountID: creator.accountID, creatorID: creator.id))
                }
            }
            if creator.archivedWorks > 0 && sizeClass == .compact {
                Button("沉浸刷库", systemImage: "play.rectangle.on.rectangle") {
                    if let onStartFeed { onStartFeed() }
                    else { workspace.router.feedRequest += 1 }
                }
            }
            if mutable {
                Button("导入作品", systemImage: "square.and.arrow.down") {
                    workspace.router.openImport(preset: .init(
                        accountID: creator.accountID,
                        creatorID: creator.id,
                        creatorName: creator.displayName
                    ))
                }
                .disabled(workspace.writePause != nil)

                if creator.state == .active && creator.kind == .online {
                    Button(
                        creator.syncEnabled ? "暂停同步" : "恢复同步",
                        systemImage: creator.syncEnabled ? "pause.circle" : "play.circle"
                    ) {
                        change(sync: !creator.syncEnabled)
                    }
                }
                Button("编辑资料", systemImage: "pencil") { editing = true }
            }
            if let secUID {
                Divider()
                Button("复制 sec_uid", systemImage: "document.on.document") {
                    copyWorkText(secUID)
                    workspace.router.notify("已复制 sec_uid")
                }
                if let url = trustedProfileURL(secUID) {
                    Button("在抖音打开主页", systemImage: "arrow.up.right.square") { openURL(url) }
                }
            }
            if mutable && creator.state != .unsubscribed {
                Divider()
                Button(
                    creator.kind == .local ? "归档本地博主" : "移出订阅",
                    systemImage: "archivebox",
                    role: .destructive
                ) {
                    removing = true
                }
            }
        } label: {
            Image(systemName: "ellipsis")
                .font(.system(size: 16, weight: .semibold))
                .foregroundStyle(VaultColors.textPrimary)
                .frame(width: 38, height: 38)
                .background(VaultColors.secondaryButtonFill, in: .rect(cornerRadius: 10, style: .continuous))
                .overlay(
                    RoundedRectangle(cornerRadius: 10, style: .continuous)
                        .strokeBorder(VaultColors.borderDefault, lineWidth: 1)
                )
        }
        .accessibilityLabel("更多博主操作")
    }

    private func trustedProfileURL(_ secUID: String) -> URL? {
        guard secUID.range(of: #"\A[A-Za-z0-9_-]{1,256}\z"#, options: .regularExpression) != nil,
              !["self", "detail", "profile"].contains(secUID.lowercased()) else { return nil }
        return URL(string: "https://www.douyin.com/user/\(secUID)")
    }

    private func change(sync: Bool? = nil, reactivate: Bool = false, remove: Bool = false) {
        guard !pending, mutable else { return }
        pending = true
        Task {
            defer { pending = false }
            do {
                if remove { _ = try await workspace.session.api.unsubscribeCreator(creator.id) }
                else { _ = try await workspace.session.api.patchCreator(creator.id, .init(syncEnabled: sync, reactivate: reactivate)) }
                await workspace.invalidateCreators([creator.id])
                workspace.router.notify(remove ? "博主已移出，已归档作品与媒体已保留" : "已更新博主")
            } catch {
                workspace.router.notify(vaultErrorMessage(error), tone: .danger)
            }
        }
    }
}
