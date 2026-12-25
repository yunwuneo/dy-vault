import DyVaultCore
import SwiftUI
#if os(iOS)
import UIKit
#elseif os(macOS)
import AppKit
#endif

extension WorkSummary {
    var displayTitle: String { descText.isEmpty ? (isStub ? "上游已失效（无正文快照）" : "无文案作品") : descText }
    var displayAuthor: String { authorNickname.isEmpty ? "未知作者" : authorNickname }
    var preserved: Bool { availability != .active && [.archived, .partial].contains(archiveStatus) }
    var metadataOnly: Bool { isStub || archiveStatus == .metadataOnly }
    var canRetryMedia: Bool {
        !isLocalID && awemeID.range(of: #"\A[0-9]{1,32}\z"#, options: .regularExpression) != nil
    }

    var trustedShareURL: URL? {
        guard let shareURL, let parts = URLComponents(string: shareURL), parts.scheme?.lowercased() == "https",
              parts.user == nil, parts.password == nil, parts.port == nil,
              let host = parts.host?.lowercased(),
              ["douyin.com", "iesdouyin.com"].contains(where: { host == $0 || host.hasSuffix("." + $0) })
        else { return nil }
        return parts.url
    }
}

extension WorksFilter {
    func advancedFilterCount(creatorPage: Bool = false) -> Int {
        [workType != nil, codec != .all, authorSecUID != nil, creatorID != nil && !creatorPage, publishedFrom != nil,
         publishedTo != nil, !includeRemovedRelations].filter { $0 }.count
    }

    func sourceOrderIssue(accounts: Int, accountsLoaded: Bool) -> String? {
        var candidate = self
        candidate.sort = .sourceOrder
        let count = accountsLoaded ? accounts : max(2, accounts)
        return switch candidate.sourceOrderIssue(allAccountsCount: count) {
        case .requiresSingleRemoteDimension: "请选择单一来源、收藏夹或博主"
        case .accountRequired: accountsLoaded ? "请先选择单个账号" : "正在确认账号范围"
        case nil: nil
        }
    }
}

extension VaultDestination {
    var defaultWorksFilter: WorksFilter {
        var filter = WorksFilter()
        switch self {
        case .unavailable:
            filter.availability = .unavailable
            filter.sort = .disappearedDesc
        case .creator(let id):
            filter.creatorID = id
        case .collection(let id):
            filter.collectionID = id
            filter.sort = .sourceOrder
        default: break
        }
        return filter
    }
}

extension WorkSourceFilter {
    var title: String {
        switch self {
        case .all: "全部"
        case .like: "点赞"
        case .bookmark: "收藏"
        case .manualURL: "手动"
        case .localImport: "导入"
        case .creator: "博主作品"
        }
    }
}

extension AvailabilityFilter {
    var title: String {
        switch self {
        case .all: "全部作品"
        case .unavailable: "全部失效"
        default: Availability(rawValue: rawValue)?.presentation.title ?? rawValue
        }
    }
}

extension WorkSort {
    var title: String {
        switch self {
        case .firstSeenDesc: "最近发现"
        case .publishedDesc: "最新发布"
        case .publishedAsc: "最早发布"
        case .disappearedDesc: "最近失效"
        case .sizeDesc: "体积最大"
        case .sourceOrder: "源列表顺序"
        case .random: "随机推荐"
        }
    }
}

extension WorksCodecFilter {
    var title: String {
        switch self {
        case .all: "全部"
        case .h264: "H.264"
        case .hevc: "HEVC（H.265）"
        case .other: "其他视频编码"
        }
    }
}

extension AssetStatus {
    var title: String {
        switch self {
        case .pending: "排队中"
        case .downloading: "下载中"
        case .ready: "已就绪"
        case .failed: "失败"
        case .unavailable: "不可用"
        }
    }
}

extension VaultFormat {
    static func mediaTime(_ seconds: Double) -> String {
        guard seconds.isFinite, seconds >= 0, seconds < Double(Int.max) else { return "—" }
        let whole = Int(seconds)
        if whole >= 3600 { return String(format: "%d:%02d:%02d", whole / 3600, whole / 60 % 60, whole % 60) }
        return String(format: "%02d:%02d", whole / 60, whole % 60)
    }

    static func shortDate(_ date: Date) -> String {
        let calendar = Calendar.current
        let sameYear = calendar.isDate(date, equalTo: .now, toGranularity: .year)
        return date.formatted(sameYear ? .dateTime.month(.twoDigits).day(.twoDigits) : .dateTime.year().month(.twoDigits).day(.twoDigits))
    }

    static func compactCount(_ value: Int64?) -> String {
        guard let value else { return "—" }
        if value >= 100_000_000 {
            return (Double(value) / 100_000_000).formatted(.number.precision(.fractionLength(0...1))) + "亿"
        }
        if value >= 10_000 {
            return (Double(value) / 10_000).formatted(.number.precision(.fractionLength(0...1))) + "万"
        }
        return value.formatted()
    }
}

@MainActor
func copyWorkText(_ text: String) {
    #if os(iOS)
    UIPasteboard.general.setItems([["public.utf8-plain-text": text]], options: [.localOnly: true])
    #elseif os(macOS)
    let board = NSPasteboard.general
    board.prepareForNewContents(with: .currentHostOnly)
    board.setString(text, forType: .string)
    #endif
}

struct WorkAvatarView: View {
    let session: VaultSession
    let work: WorkSummary
    var size: CGFloat = 20

    var body: some View {
        Group {
            if let path = work.authorAvatarURL {
                AuthenticatedImageView(session: session, path: path)
            } else {
                Text(work.displayAuthor.prefix(1))
                    .font(.system(size: size * 0.48, weight: .semibold)).foregroundStyle(VaultColors.textPrimary)
                    .frame(maxWidth: .infinity, maxHeight: .infinity).background(VaultColors.surfaceElevated)
            }
        }
        .frame(width: size, height: size)
        .clipShape(.circle)
        .accessibilityHidden(true)
    }
}

struct WorkRetryMenu: View {
    let workspace: VaultWorkspace
    let work: WorkSummary
    var title = "重试作品失败资产"

    var body: some View {
        let owners = Set(work.accounts.map(\.id))
        let accounts = workspace.accounts.filter { !$0.isArchived && (owners.isEmpty || owners.contains($0.id)) }
        if work.canRetryMedia {
            if accounts.count > 1 {
                Menu(title, systemImage: "arrow.clockwise") {
                    ForEach(accounts) { account in
                        Button(account.displayName) { workspace.retry(work, accountID: account.id) }
                            .disabled(!workspace.canRetry(account))
                    }
                }.disabled(workspace.mutationPending || workspace.writePause != nil)
            } else {
                Button(title, systemImage: "arrow.clockwise") {
                    workspace.retry(work, accountID: accounts.first?.id)
                }
                .disabled(workspace.mutationPending || workspace.writePause != nil || accounts.first.map(workspace.canRetry) != true)
            }
        }
    }
}

struct WorkDownloadProgress: View {
    let event: DownloadProgressEvent
    var compact = false

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            if let total = event.bytesTotal, total > 0 {
                ProgressView(value: VaultFormat.ratio(event.bytesDownloaded, total))
                    .accessibilityLabel("下载进度")
            } else {
                ProgressView().progressViewStyle(.linear).accessibilityLabel("下载中")
            }
            if !compact {
                Text([VaultFormat.bytes(event.bytesDownloaded), event.bytesTotal.map(VaultFormat.bytes)]
                    .compactMap { $0 }.joined(separator: " / "))
                    .vaultNumber(.caption).foregroundStyle(.secondary)
            }
        }
    }
}
