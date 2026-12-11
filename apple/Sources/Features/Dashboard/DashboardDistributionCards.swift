import DyVaultCore
import SwiftUI

struct DashboardStorageCard: View {
    @State private var selected: WorkType?
    @State private var hovered: WorkType?
    let storage: DashboardStorage
    let codecs: [String: Int64]
    let workspace: VaultWorkspace

    private var segments: [WorkSegment] { WorkSegment.from(storage.byWorkType) }
    private var highlighted: WorkType? { hovered ?? selected }
    private var health: StorageHealth {
        if workspace.stats?.storageStatus == .offline || storage.storageStatus == .offline || workspace.storageOffline {
            return .offline
        }
        if workspace.writePause == .storageUnavailable(readOnly: true)
            || workspace.stats?.storageStatus == .readOnly || storage.storageStatus == .readOnly {
            return .readOnly
        }
        return workspace.storageStatus?.health ?? storage.storageStatus
    }
    private var storagePath: String? { workspace.storageStatus?.configuredPath }

    var body: some View {
        DashboardCard(title: "存储空间") {
            Text(VaultFormat.bytes(storage.totalSizeBytes)).vaultNumber(.subheadline.weight(.semibold))
        } content: {
            if segments.isEmpty {
                Text("暂无已归档媒体").font(.subheadline).foregroundStyle(VaultColors.textSecondary)
            } else {
                WorkSegmentBar(segments: segments, height: 13, highlighted: highlighted, onTap: toggle) { type in
                    hovered = type
                }
                LazyVGrid(columns: [GridItem(.adaptive(minimum: 142), alignment: .leading)], spacing: 4) {
                    ForEach(segments) { segment in
                        Button {
                            toggle(segment.type)
                        } label: {
                            HStack(spacing: 5) {
                                Circle().fill(segment.type.chartColor).frame(width: 7, height: 7)
                                Text(segment.title)
                                Spacer(minLength: 0)
                                Text(VaultFormat.bytes(segment.value)).monospacedDigit()
                                if highlighted == segment.type {
                                    Text(VaultFormat.ratio(segment.value, storage.totalSizeBytes)
                                        .formatted(.percent.precision(.fractionLength(1)))).monospacedDigit()
                                }
                            }.vaultHitTarget()
                        }
                        .font(.caption)
                        .buttonStyle(.plain)
                        .onHover { hovered = $0 ? segment.type : nil }
                    }
                }
            }
            codecSummary
            Divider()
            storageLocation
            if health == .offline || health == .readOnly {
                Button("排查媒体库存储", systemImage: "arrow.right") {
                    workspace.router.openSettings(.storage(.overview))
                }.buttonStyle(.borderless)
            } else if let free = storage.libraryFreeBytes {
                volume("媒体库卷", path: nil, free: free, total: storage.libraryTotalBytes)
            }
            if let free = storage.dataFreeBytes {
                volume("数据卷", path: "/data", free: free, total: storage.dataTotalBytes)
            }
        }
    }

    private var storageLocation: some View {
        VStack(alignment: .leading, spacing: 6) {
            if let storagePath {
                StoragePathView(path: storagePath, compact: true, external: workspace.storageStatus?.isExternalStorage == true)
            }
            VaultFlowLayout {
                if workspace.storageStatus?.isExternalStorage == true {
                    StatusBadge(.init("外部存储", .ok, "externaldrive"))
                }
                if health != .online {
                    Button { workspace.router.openSettings(.storage(.overview)) } label: {
                        StatusBadge(StoragePresentation.health(health))
                    }.buttonStyle(.plain)
                }
                if let active = workspace.storageStatus?.activeMigration?.summary {
                    let status = StoragePresentation.operation(active, workspace: workspace)
                    Button { workspace.router.openSettings(.storage(.migration)) } label: {
                        StatusBadge(status, pulse: status.tone == .progress)
                    }.buttonStyle(.plain)
                } else if workspace.storageOperationActive || (workspace.storageStatus == nil && storage.storageMigrationActive) {
                    Button { workspace.router.openSettings(.storage(.migration)) } label: {
                        StatusBadge(.init("迁移中", .progress, "arrow.left.arrow.right"), pulse: true)
                    }.buttonStyle(.plain)
                }
            }
        }
    }

    @ViewBuilder private var codecSummary: some View {
        let available = CodecBucket.allCases.filter { codecs[$0.rawValue, default: 0] > 0 }
        if !available.isEmpty {
            Text((["编码"] + available.map { "\($0.title) \(codecs[$0.rawValue, default: 0].formatted())" }).joined(separator: " · "))
                .vaultNumber(.caption)
                .foregroundStyle(VaultColors.codecText)
        }
    }

    private func volume(_ title: String, path: String?, free: Int64, total: Int64?) -> some View {
        let low = workspace.settings.map { Double(free) < Double($0.minFreeDiskMB) * 1_048_576 } ?? false
        return VStack(alignment: .leading, spacing: 5) {
            ViewThatFits(in: .horizontal) {
                HStack {
                    Text(title)
                    if let path { Text(path).font(.caption2.monospaced()) }
                    Spacer()
                    capacity(free, total)
                }
                VStack(alignment: .leading, spacing: 4) {
                    Text(title)
                    capacity(free, total)
                }
            }.font(.caption)
            if let total, total > 0 {
                ProgressView(value: VaultFormat.ratio(free, total))
                    .tint(low ? VaultColors.warnDot : VaultColors.progressDot)
                    .accessibilityLabel("\(title)可用比例")
            }
            if low {
                Button("低于预留阈值 · 调整设置", systemImage: "exclamationmark.triangle") {
                    workspace.router.openSettings(.storage(.overview))
                }
                .buttonStyle(.plain).font(.caption).foregroundStyle(VaultColors.warnText)
            }
        }
    }

    private func capacity(_ free: Int64, _ total: Int64?) -> Text {
        if let total, total > 0 {
            Text("可用 \(VaultFormat.bytes(free)) / 共 \(VaultFormat.bytes(total))").monospacedDigit()
        } else {
            Text("可用 \(VaultFormat.bytes(free))").monospacedDigit()
        }
    }

    private func toggle(_ type: WorkType) { selected = selected == type ? nil : type }
}

struct DashboardDistributionCard: View {
    let distributions: DashboardDistributions
    let workspace: VaultWorkspace

    var body: some View {
        DashboardCard("来源分布") {
            let maximum = distributions.bySource.values.max() ?? 0
            ForEach(SourceBucket.allCases, id: \.self) { source in
                let value = distributions.bySource[source.rawValue, default: 0]
                Button {
                    open(source)
                } label: {
                    HStack(spacing: VaultSpacing.sm) {
                        Text(source.title).frame(minWidth: 60, alignment: .leading)
                        ProgressView(value: VaultFormat.ratio(value, maximum))
                            .tint(VaultColors.chartVideo)
                            .accessibilityHidden(true)
                        Text(source == .localImport && workspace.session.selectedAccountID != nil
                             ? "跨账号" : value.formatted())
                            .monospacedDigit().foregroundStyle(VaultColors.textSecondary)
                    }
                    .vaultHitTarget()
                }
                .font(.caption)
                .buttonStyle(.plain)
            }
            Divider()
            Text("作品类型").font(.subheadline.weight(.semibold))
            let segments = WorkSegment.from(distributions.byWorkType)
            WorkSegmentBar(segments: segments, height: 8, highlighted: nil,
                           onTap: { workspace.router.openLibrary(type: $0) })
            LazyVGrid(columns: [GridItem(.adaptive(minimum: 96))], alignment: .leading, spacing: 4) {
                ForEach(segments) { segment in
                    Button {
                        workspace.router.openLibrary(type: segment.type)
                    } label: {
                        HStack(spacing: 5) {
                            Image(systemName: segment.type.presentation.icon).foregroundStyle(segment.type.chartColor)
                            Text(segment.title)
                            Text(segment.value.formatted()).monospacedDigit()
                        }.vaultHitTarget()
                    }
                    .font(.caption)
                    .buttonStyle(.bordered)
                }
            }
        }
    }

    private func open(_ source: SourceBucket) {
        switch source {
        case .creator: workspace.router.openLibrary(source: .creator)
        case .collection: workspace.router.navigate(.collections)
        case .localImport: workspace.router.openLibrary(source: .localImport)
        case .like: workspace.router.openLibrary(source: .like)
        case .bookmark: workspace.router.openLibrary(source: .bookmark)
        case .manualURL: workspace.router.openLibrary(source: .manualURL)
        }
    }
}

private struct WorkSegment: Identifiable {
    let type: WorkType
    let value: Int64
    var id: WorkType { type }
    var title: String { type == .unknown ? "其他" : type.presentation.title }

    static func from(_ counts: [String: Int64]) -> [Self] {
        WorkType.allCases.compactMap { type in
            let value = counts[type.rawValue, default: 0]
            return value > 0 ? Self(type: type, value: value) : nil
        }
    }
}

private struct WorkSegmentBar: View {
    let segments: [WorkSegment]
    let height: CGFloat
    let highlighted: WorkType?
    let onTap: (WorkType) -> Void
    var onHover: (WorkType?) -> Void = { _ in }

    var body: some View {
        GeometryReader { geometry in
            let total = segments.reduce(0.0) { $0 + Double($1.value) }
            let remaining = max(0, geometry.size.width - CGFloat(segments.count * 4 + max(0, segments.count - 1) * 2))
            HStack(spacing: 2) {
                ForEach(segments) { segment in
                    Button { onTap(segment.type) } label: {
                        Rectangle().fill(segment.type.chartColor)
                            .opacity(highlighted == nil || highlighted == segment.type ? 1 : 0.30)
                            .frame(width: 4 + remaining * Double(segment.value) / total)
                    }
                    .buttonStyle(.plain)
                    .onHover { onHover($0 ? segment.type : nil) }
                    .accessibilityLabel(segment.title)
                    .accessibilityValue((Double(segment.value) / total).formatted(.percent.precision(.fractionLength(1))))
                }
            }
            .frame(maxWidth: .infinity, maxHeight: .infinity)
        }
        .background(VaultColors.chartTrack)
        .clipShape(.capsule)
        .frame(height: height)
        .accessibilityHidden(segments.isEmpty)
    }
}

struct DashboardActivityCard: View {
    let jobs: [DashboardJobItem]
    let workspace: VaultWorkspace

    private var accounts: [AccountView] {
        workspace.scopedAccounts.filter { !$0.isArchived }.sorted { $0.authStatus.severity > $1.authStatus.severity }
    }

    var body: some View {
        DashboardCard("账号健康") {
            if accounts.isEmpty {
                Text("当前视角没有在用账号").font(.caption).foregroundStyle(VaultColors.textSecondary)
            }
            ForEach(accounts.prefix(3)) { account in healthRow(account) }
            if accounts.count > 3 {
                DisclosureGroup("其余 \(accounts.count - 3) 个账号") {
                    ForEach(accounts.dropFirst(3)) { account in healthRow(account) }
                }.font(.subheadline)
            }
            Divider()
            Text("最近同步").font(.subheadline.weight(.semibold))
            if jobs.isEmpty {
                Text("暂无同步记录").font(.caption).foregroundStyle(VaultColors.textSecondary)
            }
            ForEach(jobs.prefix(5)) { job in
                VStack(alignment: .leading, spacing: 3) {
                    jobRow(job)
                    if job.scope == .singleCreator, let ref = job.targetRef, let id = RecordID(ref), id > 0 {
                        Button(job.targetCreatorNickname ?? "查看博主", systemImage: "person.crop.circle") {
                            workspace.router.openCreator(id)
                        }.buttonStyle(.borderless).font(.caption)
                    }
                }
            }
        }
    }

    private func jobRow(_ job: DashboardJobItem) -> some View {
        Button {
            workspace.router.openJobs(.history(job.id))
        } label: {
            HStack(spacing: VaultSpacing.sm) {
                StatusIndicator(status: job.status.presentation)
                VStack(alignment: .leading, spacing: 3) {
                    Text(jobTitle(job)).font(.subheadline.weight(.medium)).lineLimit(1)
                    Text(jobSummary(job))
                        .vaultNumber(.caption).foregroundStyle(VaultColors.textSecondary)
                }
                Spacer(minLength: 0)
                Text((job.finishedAt ?? job.startedAt ?? job.createdAt).formatted(.relative(presentation: .named)))
                    .vaultNumber(.caption2).foregroundStyle(VaultColors.textTertiary)
                Image(systemName: "chevron.right").font(.caption2).foregroundStyle(VaultColors.textTertiary)
            }.vaultHitTarget()
        }
        .buttonStyle(.plain)
    }

    private func healthRow(_ account: AccountView) -> some View {
        HStack {
            VaultAccountBadge(account: account)
            Spacer(minLength: 0)
            StatusBadge(account.authStatus.presentation)
            if account.authStatus != .active {
                Button(account.authStatus == .sessionExpired ? "更新 Cookie" : "处理") {
                    workspace.router.openSettings(account.authStatus == .sessionExpired ? .credentials(account.id) : .account(account.id))
                }.font(.caption).buttonStyle(.bordered)
            }
        }
        .padding(.vertical, 2)
    }

    private func jobTitle(_ job: DashboardJobItem) -> String {
        if workspace.session.selectedAccountID == nil && workspace.accounts.count > 1 {
            return "\(job.scope.title) · \(job.accountLabel)"
        }
        return job.scope.title
    }

    private func jobSummary(_ job: DashboardJobItem) -> String {
        switch job.status {
        case .queued: return "等待执行"
        case .running:
            return job.worksSeen > 0 ? "已检查 \(job.worksSeen.formatted()) 件作品" : "正在处理"
        case .pausedAuth: return "账号登录态需要处理，同步已暂停"
        case .pausedVerification: return "等待人工验证，同步已暂停"
        case .canceled: return job.status.presentation.title
        default: break
        }
        var parts: [String] = []
        if job.status == .failed || job.status == .partialSucceeded {
            let title = job.status.presentation.title
            parts.append(job.errorCode.map { ErrorMessageCatalog.message(for: $0, fallback: title) } ?? title)
        }
        if job.worksCreated > 0 { parts.append("新发现 \(job.worksCreated.formatted()) 件") }
        if job.worksUpdated > 0 { parts.append("更新 \(job.worksUpdated.formatted()) 件") }
        if job.worksDisappeared > 0 { parts.append("\(job.worksDisappeared.formatted()) 件从来源消失") }
        if job.assetsDownloaded > 0 { parts.append("下载 \(job.assetsDownloaded.formatted()) 个媒体") }
        if job.assetsFailed > 0 { parts.append("\(job.assetsFailed.formatted()) 个媒体下载失败") }
        return parts.isEmpty ? "已完成，未发现新变更" : parts.joined(separator: " · ")
    }
}
