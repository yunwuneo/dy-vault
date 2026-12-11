import DyVaultCore
import SwiftUI

enum StatusTone: String {
    case ok, preserved, progress, warn, danger, neutral, codec

    var dot: Color {
        switch self {
        case .ok: VaultColors.okDot
        case .preserved: VaultColors.preservedDot
        case .progress: VaultColors.progressDot
        case .warn: VaultColors.warnDot
        case .danger: VaultColors.dangerDot
        case .neutral: VaultColors.neutralDot
        case .codec: VaultColors.codecText
        }
    }

    var text: Color {
        switch self {
        case .ok: VaultColors.okText
        case .preserved: VaultColors.preservedText
        case .progress: VaultColors.progressText
        case .warn: VaultColors.warnText
        case .danger: VaultColors.dangerText
        case .neutral: VaultColors.neutralText
        case .codec: VaultColors.codecText
        }
    }

    var fill: Color {
        switch self {
        case .ok: VaultColors.okBg
        case .preserved: VaultColors.preservedBg
        case .progress: VaultColors.progressBg
        case .warn: VaultColors.warnBg
        case .danger: VaultColors.dangerBg
        case .neutral: VaultColors.neutralBg
        case .codec: VaultColors.codecBg
        }
    }

    var border: Color {
        switch self {
        case .ok: VaultColors.okBorder
        case .preserved: VaultColors.preservedBorder
        case .progress: VaultColors.progressBorder
        case .warn: VaultColors.warnBorder
        case .danger: VaultColors.dangerBorder
        case .neutral: VaultColors.neutralBorder
        case .codec: VaultColors.codecBorder
        }
    }
}

struct StatusPresentation {
    let title: String
    let tone: StatusTone
    let icon: String
    var symbolColor: Color { tone.dot }

    init(_ title: String, _ tone: StatusTone, _ icon: String) {
        self.title = title
        self.tone = tone
        self.icon = icon
    }

    static let preserved = Self("已留存", .preserved, "shield.checkered")
}

struct StatusBadge: View {
    @Environment(\.colorSchemeContrast) private var contrast
    let status: StatusPresentation

    var pulse = false
    var dashed = false
    var dotOnly = false

    init(_ status: StatusPresentation, pulse: Bool = false, dashed: Bool = false, dotOnly: Bool = false) {
        self.status = status
        self.pulse = pulse
        self.dashed = dashed
        self.dotOnly = dotOnly
    }

    var body: some View {
        Label {
            Text(status.title)
        } icon: {
            if pulse || dotOnly { StatusIndicator(status: status, pulse: pulse) }
            else { Image(systemName: status.icon) }
        }
            .font(.caption2.weight(.semibold).monospacedDigit())
            .foregroundStyle(status.tone.text)
            .padding(.horizontal, 8)
            .padding(.vertical, 4)
            .background(status.tone.fill, in: .capsule)
            .overlay(Capsule().strokeBorder(contrast == .increased ? VaultColors.borderStrong : status.tone.border,
                                            style: StrokeStyle(lineWidth: contrast == .increased ? 2 : 1, dash: dashed ? [4, 3] : [])).allowsHitTesting(false))
    }
}

struct PreservedBadge: View {
    let availability: Availability
    let archiveStatus: ArchiveStatus
    var onMedia = false

    var body: some View {
        if availability != .active && [.archived, .partial].contains(archiveStatus) {
            if onMedia {
                MediaPreservedBadge(title: "已留存").accessibilityLabel("原作品已失效，本地已留存")
            } else {
                StatusBadge(.preserved)
            }
        }
    }
}

struct MediaPreservedBadge: View {
    let title: String

    var body: some View {
        Label {
            Text(title).foregroundStyle(VaultColors.overlayPreservedText)
        } icon: {
            Image(systemName: "shield.checkered").foregroundStyle(VaultColors.overlayPreservedIcon)
        }
        .font(.caption2.weight(.semibold))
        .padding(.horizontal, 8).padding(.vertical, 4)
        .background(VaultColors.overlayPreservedBg, in: Capsule(style: .continuous))
        .overlay(Capsule(style: .continuous).strokeBorder(VaultColors.overlayPreservedBorder, lineWidth: 1))
    }
}

struct StatusIndicator: View {
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @Environment(\.accessibilityDifferentiateWithoutColor) private var differentiate
    let status: StatusPresentation
    var pulse = false

    var body: some View {
        Group {
            if differentiate {
                Image(systemName: status.icon).font(.caption2)
            } else if pulse && !reduceMotion {
                Circle().frame(width: 7, height: 7)
                    .phaseAnimator([1.0, 0.4]) { dot, opacity in dot.opacity(opacity) }
            } else {
                Circle().frame(width: 7, height: 7)
            }
        }
        .foregroundStyle(status.symbolColor)
        .accessibilityHidden(true)
    }
}

extension AccountStatus {
    var presentation: StatusPresentation {
        switch self {
        case .active: .init("正常", .ok, "checkmark.circle.fill")
        case .unconfigured: .init("待配置", .neutral, "circle.dashed")
        case .pausedManual: .init("已暂停", .neutral, "pause.circle.fill")
        case .sessionExpired: .init("登录过期", .warn, "key.fill")
        case .verificationRequired: .init("需人工验证", .danger, "exclamationmark.shield.fill")
        case .error: .init("异常", .danger, "octagon.fill")
        }
    }

    var severity: Int {
        switch self {
        case .verificationRequired: 5
        case .error: 4
        case .sessionExpired: 3
        case .pausedManual: 2
        case .unconfigured: 1
        case .active: 0
        }
    }
}

extension Availability {
    var presentation: StatusPresentation {
        switch self {
        case .active: .init("可访问", .ok, "checkmark.circle.fill")
        case .missingFromSource: .init("列表消失", .preserved, "shield.checkered")
        case .deletedUpstream: .init("上游已删", .preserved, "shield.checkered")
        case .privateUpstream: .init("已设私密", .preserved, "shield.checkered")
        case .story25Filtered: .init("日常过期", .preserved, "shield.checkered")
        case .restrictedUpstream: .init("访问受限", .preserved, "shield.checkered")
        case .unknown: .init("状态未知", .preserved, "shield.checkered")
        }
    }
}

extension ArchiveStatus {
    var presentation: StatusPresentation {
        switch self {
        case .archived: .init("已归档", .ok, "checkmark.circle")
        case .downloading: .init("下载中", .progress, "arrow.down.circle")
        case .pending: .init("排队中", .neutral, "clock")
        case .partial: .init("部分完成", .warn, "circle.lefthalf.filled")
        case .metadataOnly: .init("仅元数据", .neutral, "archivebox")
        case .failed: .init("失败", .danger, "exclamationmark.circle")
        }
    }
}

extension WorkType {
    var presentation: StatusPresentation {
        switch self {
        case .video: .init("视频", .progress, "film")
        case .imageAlbum: .init("图文", .codec, "photo.on.rectangle")
        case .liveAlbum: .init("实况", .ok, "livephoto")
        case .unknown: .init("未知", .neutral, "doc")
        }
    }

    var chartColor: Color {
        switch self {
        case .video: VaultColors.chartVideo
        case .imageAlbum: VaultColors.chartImage
        case .liveAlbum: VaultColors.chartLive
        case .unknown: VaultColors.chartOther
        }
    }
}

extension JobStatus {
    var presentation: StatusPresentation {
        switch self {
        case .queued: .init("排队中", .neutral, "clock")
        case .running: .init("运行中", .progress, "arrow.trianglehead.2.clockwise")
        case .pausedAuth: .init("鉴权暂停", .warn, "key.fill")
        case .pausedVerification: .init("验证熔断", .danger, "exclamationmark.shield.fill")
        case .succeeded: .init("已完成", .ok, "checkmark.circle.fill")
        case .partialSucceeded: .init("部分成功", .warn, "exclamationmark.triangle.fill")
        case .failed: .init("失败", .danger, "xmark.circle.fill")
        case .canceled: .init("已取消", .neutral, "slash.circle")
        }
    }
}

extension ImportMatch {
    var presentation: StatusPresentation {
        switch self {
        case .new: .init("新建", .ok, "plus.circle")
        case .mergeMissing: .init("合并补全", .progress, "arrow.triangle.merge")
        case .duplicateSkip: .init("重复跳过", .neutral, "doc.on.doc")
        case .conflict: .init("冲突", .danger, "exclamationmark.triangle")
        case .error: .init("异常", .danger, "xmark.octagon")
        }
    }
}

extension EventLevel {
    var presentation: StatusPresentation {
        switch self {
        case .info: .init("信息", .progress, "info.circle.fill")
        case .warning: .init("警告", .warn, "exclamationmark.triangle.fill")
        case .error: .init("错误", .danger, "xmark.octagon.fill")
        }
    }
}

extension SourceBucket {
    var title: String {
        switch self {
        case .like: "点赞"
        case .bookmark: "默认收藏"
        case .collection: "收藏夹"
        case .manualURL: "手动入库"
        case .localImport: "本地导入"
        case .creator: "博主作品"
        }
    }
}

extension CodecBucket {
    var title: String {
        switch self {
        case .h264: "H.264"
        case .hevc: "HEVC"
        case .other: "其他"
        case .unknown: "未知"
        }
    }
}

extension AssetRole {
    var title: String {
        switch self {
        case .videoPrimary: "视频"
        case .imageSlide: "图片"
        case .livePhotoVideo: "实况片段"
        case .audioBgm: "背景音乐"
        case .coverOrigin: "原始封面"
        case .coverThumb: "封面缩略图"
        case .authorAvatar: "作者头像"
        }
    }
}

extension JobScope {
    var title: String {
        switch self {
        case .all: "全部来源"
        case .like: "点赞同步"
        case .bookmark: "收藏同步"
        case .collections: "收藏夹同步"
        case .singleCollection: "单个收藏夹"
        case .creators: "全部博主"
        case .singleCreator: "单个博主"
        case .manualURL: "单链归档"
        case .retryDownloads: "下载重试"
        }
    }

    var isListSync: Bool {
        switch self {
        case .all, .like, .bookmark, .collections, .singleCollection, .creators, .singleCreator: true
        case .manualURL, .retryDownloads: false
        }
    }
}

extension AccountView {
    var displayName: String { label.isEmpty ? nickname ?? "账号 \(id)" : label }
    var canSync: Bool { !isArchived && authStatus == .active }
}

extension AuthMethod {
    var title: String {
        switch self {
        case .local: "免密"
        case .sessionCookie: "密码会话"
        case .apiKey: "API Key"
        }
    }
}

func syncCursorTitle(_ key: String) -> String {
    if key.hasPrefix("creator:"), let id = RecordID(key.dropFirst("creator:".count)), id > 0 {
        return "博主 #\(id)"
    }
    return switch key {
    case "like": "点赞"
    case "bookmark": "默认收藏"
    case "collections": "全部收藏夹"
    case "creators": "全部博主"
    case "single_creator": "单个博主"
    default: Redactor.redact(key)
    }
}
