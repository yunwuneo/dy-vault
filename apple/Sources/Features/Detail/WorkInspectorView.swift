import DyVaultCore
import SwiftUI

enum WorkInspectorTab: String, CaseIterable {
    case overview = "概览"
    case files = "文件与详情"
}

struct WorkInspectorView: View {
    let workspace: VaultWorkspace
    let detail: WorkDetail
    @Binding var tab: WorkInspectorTab
    @Binding var rawExpanded: Bool
    @Binding var rawVariant: RawVariant
    var showsSegmentedHeader = true
    var embeddedInDarkSheet = false
    var interactionPending = false
    var onToggleLike: (() -> Void)? = nil
    var onToggleBookmark: (() -> Void)? = nil
    var onSyncInteraction: (() -> Void)? = nil
    var onInteractionUpdated: ((WorkInteractionResult) -> Void)? = nil
    var onNavigate: () -> Void = {}
    @State private var moreTopics = false
    @State private var moreRelations = false
    @State private var fullSignature = false
    @State private var signatureTruncated = false

    private var work: WorkSummary { detail.summary }
    private var orderedAssets: [AssetView] {
        let order = Dictionary(uniqueKeysWithValues: AssetRole.allCases.enumerated().map { ($0.element, $0.offset) })
        return detail.mediaAssets.sorted { (order[$0.role, default: .max], $0.sortOrder, $0.id)
            < (order[$1.role, default: .max], $1.sortOrder, $1.id) }
    }

    var body: some View {
        VStack(spacing: 0) {
            if showsSegmentedHeader {
                Picker("检视栏", selection: $tab) {
                    Text(WorkInspectorTab.overview.rawValue).tag(WorkInspectorTab.overview)
                    Text(detail.mediaAssets.contains(where: { $0.status == .failed })
                         ? WorkInspectorTab.files.rawValue + " •" : WorkInspectorTab.files.rawValue).tag(WorkInspectorTab.files)
                }
                .pickerStyle(.segmented).labelsHidden().padding(.horizontal, 12).padding(.vertical, 8)
            }
            ScrollViewReader { reader in
                ScrollView {
                    VStack(alignment: .leading, spacing: 14) {
                        Color.clear.frame(height: 0).id("inspector-top")
                        switch tab {
                        case .overview: overview
                        case .files: files
                        }
                    }
                    .padding(14)
                    .frame(maxWidth: .infinity, alignment: .leading)
                }
                .onChange(of: tab) { reader.scrollTo("inspector-top", anchor: .top) }
                .onChange(of: rawExpanded) {
                    if (tab == .files || embeddedInDarkSheet) && rawExpanded {
                        reader.scrollTo("inspector-raw", anchor: .top)
                    }
                }
                .defaultScrollAnchor(rawExpanded && tab == .files ? .bottom : .top, for: .initialOffset)
            }
        }
        .background(embeddedInDarkSheet ? Color.clear : VaultColors.surface)
    }

    private var overview: some View {
        Group {
            if work.preserved {
                VaultNotice(status: .init("\(work.availability.presentation.title) · 已留存", .preserved, "shield.checkered")) {
                    Text("本地媒体与快照可离线查看。")
                    if let date = work.disappearedAt { Text(date.formatted()).vaultNumber(.caption) }
                }
            } else if work.metadataOnly {
                Label("仅元数据存根", systemImage: "archivebox").font(.subheadline)
                    .frame(maxWidth: .infinity, alignment: .leading).padding(10)
                    .overlay(RoundedRectangle(cornerRadius: 9).strokeBorder(VaultColors.borderDefault,
                                                                           style: StrokeStyle(lineWidth: 1, dash: [4, 3])))
            }
            attention
            author
            Text(work.displayTitle).font(.body).textSelection(.enabled)
            topics
            if let title = detail.music.title ?? work.musicTitle, !title.isEmpty {
                Label([title, detail.music.author ?? detail.musicAuthor].compactMap { $0 }.joined(separator: " — "),
                      systemImage: "music.note").font(.subheadline)
            }
            WorkInteractionBar(
                workspace: workspace,
                detail: detail,
                embeddedInDarkSheet: embeddedInDarkSheet,
                externalPending: interactionPending,
                onToggleLike: onToggleLike,
                onToggleBookmark: onToggleBookmark,
                onSyncInteraction: onSyncInteraction,
                onInteractionUpdated: onInteractionUpdated
            )
            WorkSnapshotMetrics(counts: detail.statistics, capturedAt: detail.snapshots.first?.capturedAt ?? work.lastSeenAt)
            sources
            if let url = work.shareURL, work.trustedShareURL == nil {
                Text(url).font(.caption).foregroundStyle(.secondary).textSelection(.enabled)
            }
            dates
            if !detail.snapshots.isEmpty {
                WorkSnapshotHistory(work: work, snapshots: detail.snapshots)
            }
            if embeddedInDarkSheet {
                Divider().overlay(VaultColors.borderDefault).padding(.vertical, 4)
                files
            }
        }
    }

    @ViewBuilder private var attention: some View {
        let failed = detail.mediaAssets.filter { $0.status == .failed }
        let required = failed.filter { !isOptional($0) }.count
        let optional = failed.count - required
        let pending = detail.mediaAssets.filter { $0.status == .pending || $0.status == .downloading }.count
        if let pause = workspace.writePause {
            VaultNotice(pause.message, tone: .warn, icon: "externaldrive.badge.exclamationmark")
        }
        if required > 0 || optional > 0 || pending > 0 {
            let parts = [required > 0 ? "\(required) 个必需资产失败" : nil,
                         optional > 0 ? "\(optional) 个可选资产失败" : nil,
                         pending > 0 ? "\(pending) 个待下载" : nil].compactMap { $0 }
            VaultNotice(status: .init(parts.joined(separator: " · "), failed.isEmpty ? .progress : .warn,
                                      failed.isEmpty ? "arrow.down.circle" : "exclamationmark.triangle")) {
                if !failed.isEmpty { WorkRetryMenu(workspace: workspace, work: work) }
            }
        }
    }

    private var author: some View {
        VStack(alignment: .leading, spacing: 7) {
            HStack(alignment: .top, spacing: 10) {
                WorkAvatarView(session: workspace.session, work: work, size: 42)
                VStack(alignment: .leading, spacing: 3) {
                    Text(work.displayAuthor).font(.headline)
                    let meta = [detail.author.uniqueID.map { "@\($0)" }, detail.ipLabel].compactMap { $0 }
                    if !meta.isEmpty { Text(meta.joined(separator: " · ")).font(.caption).foregroundStyle(.secondary) }
                }
                Spacer(minLength: 0)
                if let uid = detail.author.secUID ?? work.authorSecUID, !uid.isEmpty {
                    Button("查看作者") {
                        onNavigate()
                        workspace.router.openLibrary(author: uid, authorName: work.displayAuthor)
                    }.buttonStyle(.bordered)
                }
            }
            if let signature = detail.author.signature ?? detail.authorSignature, !signature.isEmpty {
                Text(signature)
                    .font(.subheadline)
                    .lineLimit(fullSignature ? nil : 2)
                    .textSelection(.enabled)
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
                if fullSignature || signatureTruncated {
                    Button(fullSignature ? "收起签名" : "展开签名") { fullSignature.toggle() }.font(.caption)
                }
            }
            if let first = detail.creators.first(where: { $0.state == .present }) ?? detail.creators.first {
                Button("博主主页", systemImage: "person.crop.rectangle") { openCreator(first.creatorID) }
                    .buttonStyle(.bordered).font(.caption)
            }
        }.padding(12).vaultCard(radius: VaultRadius.lg, fill: embeddedInDarkSheet ? VaultColors.surfaceElevated : VaultColors.vaultCard)
    }

    @ViewBuilder private var topics: some View {
        if !work.hashtags.isEmpty {
            let tags = Array((moreTopics ? work.hashtags[...] : work.hashtags.prefix(6)).enumerated())
            if embeddedInDarkSheet {
                VaultFlowLayout(spacing: 6) {
                    ForEach(tags, id: \.offset) { _, topic in
                        Button {
                            onNavigate()
                            workspace.router.openLibrary(topic: topic.trimmingCharacters(in: CharacterSet(charactersIn: "#")))
                        } label: {
                            Text(topic.hasPrefix("#") ? topic : "#" + topic)
                                .lineLimit(1)
                                .padding(.horizontal, 10)
                                .padding(.vertical, 5)
                                .background(VaultColors.surfaceSubtle, in: .capsule)
                                .overlay(Capsule().strokeBorder(VaultColors.borderDefault, lineWidth: 0.5))
                        }
                        .buttonStyle(.plain)
                        .foregroundStyle(VaultColors.textSecondary)
                    }
                }
                .font(.caption)
            } else {
                LazyVGrid(columns: [GridItem(.adaptive(minimum: 90), alignment: .leading)], alignment: .leading, spacing: 5) {
                    ForEach(tags, id: \.offset) { _, topic in
                        Button {
                            onNavigate()
                            workspace.router.openLibrary(topic: topic.trimmingCharacters(in: CharacterSet(charactersIn: "#")))
                        } label: {
                            Text(topic.hasPrefix("#") ? topic : "#" + topic).lineLimit(1)
                                .padding(.horizontal, 8).padding(.vertical, 4)
                                .background(VaultColors.accentSoft, in: .capsule)
                        }
                        .buttonStyle(.plain).foregroundStyle(VaultColors.accentText)
                    }
                }.font(.caption)
            }
            if work.hashtags.count > 6 {
                Button(moreTopics ? "收起话题" : "展开其余 \((work.hashtags.count - 6).formatted()) 个话题") { moreTopics.toggle() }
                    .font(.caption.monospacedDigit())
            }
        }
    }

    private var sources: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text("所属来源、收藏夹与博主").font(.headline)
            if detail.relations.isEmpty && detail.collections.isEmpty && detail.creators.isEmpty { Text("暂无归属").foregroundStyle(.secondary) }
            ForEach(detail.relations.prefix(moreRelations ? detail.relations.count : 6)) { relation in
                let title = SourceBucket(rawValue: relation.sourceType.rawValue)?.title ?? relation.sourceType.rawValue
                let label = relationTitle(title, account: relation.accountLabel ?? relation.accountNickname,
                                          archived: relation.accountArchivedAt != nil, removed: relation.state != .present)
                if let source = WorkSourceFilter(rawValue: relation.sourceType.rawValue) {
                    Button(label, systemImage: relation.sourceType == .localImport ? "externaldrive" : "link") {
                        onNavigate()
                        if source == .localImport { workspace.chooseAccount(nil) }
                        else if let account = relation.accountID { workspace.chooseAccount(account) }
                        workspace.router.openLibrary(source: source)
                    }.buttonStyle(.plain).foregroundStyle(VaultColors.accentText)
                } else {
                    Label(label, systemImage: "link")
                }
            }
            ForEach(detail.collections.prefix(moreRelations ? detail.collections.count : max(0, 6 - detail.relations.count))) { membership in
                Button(relationTitle(membership.name, account: membership.accountLabel ?? membership.accountNickname,
                                     archived: membership.accountArchivedAt != nil,
                                     removed: membership.state != .present || membership.collectionState != .present,
                                     snapshot: true), systemImage: "folder") {
                    onNavigate()
                    workspace.router.openCollection(membership.collectionID)
                }.buttonStyle(.plain).foregroundStyle(VaultColors.accentText)
            }
            VaultFlowLayout {
                ForEach(detail.creators.prefix(moreRelations ? detail.creators.count : 6)) { membership in
                    Button { openCreator(membership.creatorID) } label: {
                        CreatorChipView(session: workspace.session, nickname: relationTitle(membership.nickname,
                                        account: membership.accountLabel ?? membership.accountNickname,
                                        archived: membership.accountArchivedAt != nil,
                                        removed: membership.state != .present || membership.creatorState == .unsubscribed),
                                        isLocal: membership.isLocal)
                    }.buttonStyle(.plain)
                }
            }
            if detail.relations.count + detail.collections.count > 6 || detail.creators.count > 6 {
                Button(moreRelations ? "收起来源" : "展开全部来源") { moreRelations.toggle() }
            }
            if work.hasImportSource {
                Button("查看导入原始元数据", systemImage: "doc.text") { showRaw(.importSource) }
            }
        }.font(.subheadline)
    }

    private func openCreator(_ id: RecordID) {
        onNavigate()
        workspace.router.openCreator(id)
    }

    private var dates: some View {
        VStack(alignment: .leading, spacing: 6) {
            dateRow("发布", work.publishedAt)
            dateRow("归档", work.archivedAt)
            if work.disappearedAt != nil { dateRow("失效", work.disappearedAt) }
        }
        .font(.subheadline)
    }

    private var files: some View {
        Group {
            VStack(alignment: .leading, spacing: 6) {
                Text("技术参数").font(.headline)
                copyRow("作品 ID", value: work.awemeID, annotation: work.isLocalID ? "本地生成" : nil)
                LabeledContent("类型", value: work.workType.presentation.title)
                let primary = orderedAssets.first(where: { $0.role == .videoPrimary })
                if let primary, !primary.technicalFacts.isEmpty { LabeledContent("画质", value: primary.technicalFacts).monospacedDigit() }
                if let duration = work.durationMS {
                    LabeledContent("时长", value: VaultFormat.mediaTime(Double(duration) / 1_000)).monospacedDigit()
                }
                LabeledContent("总大小", value: VaultFormat.bytes(work.totalSizeBytes)).monospacedDigit()
            }
            Text("资产清单").font(.headline)
            if orderedAssets.isEmpty { Text("暂无媒体资产").font(.subheadline).foregroundStyle(.secondary) }
            ForEach(orderedAssets) { asset in assetCard(asset) }
            DisclosureGroup("高级标识与存储路径") {
                VStack(alignment: .leading, spacing: 6) {
                    LabeledContent("归档状态", value: work.archiveStatus.presentation.title)
                    LabeledContent("可用状态", value: work.availability.presentation.title)
                    LabeledContent("存根", value: work.isStub ? "是" : "否")
                    if let bitrate = work.primaryBitrate { LabeledContent("主码率", value: "\((bitrate / 1000).formatted()) kb/s").monospacedDigit() }
                    if let reason = work.upstreamReason { Text(Redactor.redact(reason)).textSelection(.enabled) }
                    copyRow("存储路径", value: detail.storageRelDir)
                }.padding(.top, 6)
            }.font(.subheadline)
            DisclosureGroup("原始快照 JSON", isExpanded: $rawExpanded) {
                if rawExpanded {
                    RawJsonViewer(workspace: workspace, work: work, variant: $rawVariant, onNavigate: onNavigate).padding(.top, 9)
                }
            }.id("inspector-raw")
        }
    }

    private func assetCard(_ asset: AssetView) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack(alignment: .top) {
                let order = asset.sortOrder > 0 ? String(format: " #%03d", asset.sortOrder) : ""
                Text(asset.role.title + order).vaultNumber(.subheadline.weight(.semibold))
                Spacer()
                HStack(spacing: 5) {
                    if asset.status == .failed {
                        Circle().fill(VaultColors.dangerDot).frame(width: 6, height: 6)
                    }
                    Text(asset.status.title).font(.caption)
                        .foregroundStyle(asset.status == .failed ? VaultColors.dangerText : .secondary)
                }
                if asset.status == .ready {
                    OriginalFileExporter(session: workspace.session, asset: asset, awemeID: work.awemeID, iconOnly: true)
                        .buttonStyle(.borderless)
                }
            }
            if !asset.technicalFacts.isEmpty {
                Text(asset.technicalFacts).vaultNumber(.caption).foregroundStyle(.secondary)
            }
            if let progress = workspace.liveDownloads.first(where: { $0.assetID == asset.id }) {
                WorkDownloadProgress(event: progress)
            }
            retryStatus(asset)
            if asset.status == .failed { WorkRetryMenu(workspace: workspace, work: work).font(.caption) }
            DisclosureGroup("校验与参数") {
                VStack(alignment: .leading, spacing: 6) {
                    if isOptional(asset) { Text("可选资产") }
                    if let mime = asset.mimeType { LabeledContent("MIME", value: mime).monospaced() }
                    if let audio = asset.audioCodec { LabeledContent("音频编码", value: audio) }
                    if let path = asset.relPath { copyRow("相对路径", value: path) }
                    if let sha = asset.sha256 {
                        let short = sha.count > 20 ? "\(sha.prefix(8))…\(sha.suffix(8))" : sha
                        copyRow("SHA-256", value: sha, shown: short)
                    }
                    if let error = asset.errorCode { copyRow("错误码", value: Redactor.redact(error)) }
                    if let error = asset.lastError { Text(Redactor.redact(error)).textSelection(.enabled) }
                }.padding(.top, 5)
            }.font(.caption)
        }
        .padding(10)
        .vaultCard(radius: VaultRadius.md, fill: embeddedInDarkSheet ? VaultColors.surfaceElevated : VaultColors.surfaceSubtle)
    }

    @ViewBuilder private func retryStatus(_ asset: AssetView) -> some View {
        if asset.retryState != .none {
            TimelineView(.periodic(from: .now, by: 1)) { clock in
                let state: String = switch asset.retryState {
                case .scheduled: asset.nextRetryAt.map {
                    let delta = max(0, $0.timeIntervalSince(clock.date))
                    return delta > 0 ? "重试倒计时 \(VaultFormat.mediaTime(delta))" : "等待重试"
                } ?? "等待重试"
                case .pausedAccount: "账号暂停，等待恢复"
                case .exhausted: "已达重试上限"
                case .nonRetryable: "无法自动重试"
                case .none: ""
                }
                let attempts = asset.attemptCount.flatMap { count in asset.maxAttempts.map { "第 \(count)/\($0) 次" } }
                HStack(spacing: 5) {
                    Circle().fill(asset.retryState == .exhausted || asset.retryState == .nonRetryable
                                  ? VaultColors.dangerDot : VaultColors.warnDot)
                        .frame(width: 6, height: 6)
                    Label([state, attempts].compactMap { $0 }.joined(separator: " · "), systemImage: "clock.arrow.circlepath")
                        .vaultNumber(.caption)
                        .foregroundStyle(asset.retryState == .exhausted ? VaultColors.dangerText : VaultColors.warnText)
                }
            }
        }
    }

    private func showRaw(_ variant: RawVariant) {
        rawVariant = variant
        if !embeddedInDarkSheet {
            tab = .files
        }
        rawExpanded = true
    }

    private func dateRow(_ label: String, _ date: Date?) -> some View {
        LabeledContent(label, value: date?.formatted(date: .abbreviated, time: .standard) ?? "—").monospacedDigit()
    }

    private func copyRow(_ title: String, value: String, shown: String? = nil, annotation: String? = nil) -> some View {
        LabeledContent(title) {
            HStack {
                VStack(alignment: .trailing) {
                    Text(shown ?? value).font(.caption.monospaced()).textSelection(.enabled)
                    if let annotation { Text(annotation).font(.caption2).foregroundStyle(.secondary) }
                }
                Button("复制\(title)", systemImage: "document.on.document") {
                    copyWorkText(value)
                    workspace.router.notify("已复制\(title)")
                }.labelStyle(.vaultIcon).buttonStyle(.borderless)
            }
        }
    }

    private func isOptional(_ asset: AssetView) -> Bool {
        asset.role == .coverThumb || asset.role == .authorAvatar || (work.workType == .video && asset.role == .audioBgm)
    }

    private func relationTitle(_ title: String, account: String?, archived: Bool, removed: Bool, snapshot: Bool = false) -> String {
        var parts = [title]
        if workspace.showAccountContext, let account { parts.insert(account, at: 0) }
        if archived { parts.append("归档账号") }
        if removed { parts.append(snapshot ? "只读快照" : "已移出") }
        return parts.joined(separator: " · ")
    }
}

struct WorkSnapshotMetrics: View {
    let counts: Counts
    let capturedAt: Date

    var body: some View {
        HStack(spacing: 3) {
            ForEach(WorkMetric.metrics(counts)) { metric in
                WorkMetricButton(metric: metric, capturedAt: capturedAt)
            }
        }
        .padding(8).vaultCard(radius: 12, fill: VaultColors.surfaceSubtle)
    }
}

struct WorkMetric: Identifiable {
    let title: String
    let icon: String
    let value: Int64?
    var id: String { title }

    static func metrics(_ counts: Counts) -> [Self] {
        [.init(title: "点赞", icon: "heart.fill", value: counts.digg),
         .init(title: "评论", icon: "bubble.right.fill", value: counts.comment),
         .init(title: "收藏", icon: "star.fill", value: counts.collect),
         .init(title: "分享", icon: "arrowshape.turn.up.right.fill", value: counts.share)]
    }
}

struct WorkMetricButton: View {
    let metric: WorkMetric
    let capturedAt: Date
    var immersive = false
    @State private var open = false

    var body: some View {
        Button {
            open.toggle()
        } label: {
            VStack(spacing: 3) {
                if immersive {
                    Image(systemName: metric.icon).vaultHitTarget()
                        .vaultGlass(in: .circle, variant: .clear, interactive: true)
                }
                Text(VaultFormat.compactCount(metric.value))
                    .vaultNumber(.caption.weight(.semibold))
                    .shadow(color: .black.opacity(immersive ? 0.45 : 0), radius: 1.5)
                if !immersive { Text(metric.title).font(.caption2).foregroundStyle(.secondary) }
            }
            .frame(maxWidth: immersive ? nil : .infinity)
            .vaultHitTarget()
        }
        .buttonStyle(.plain)
        .accessibilityLabel("\(metric.title)归档快照")
        .accessibilityValue(metric.value?.formatted() ?? "无记录")
        .help(description)
        .popover(isPresented: $open) {
            Text(description).font(.subheadline).monospacedDigit().padding(14)
                .presentationCompactAdaptation(.popover)
        }
    }

    private var description: String {
        "\(metric.title) · \(metric.value?.formatted() ?? "无记录")\n归档快照 · \(capturedAt.formatted())"
    }
}

private struct WorkSnapshotHistory: View {
    let work: WorkSummary
    let snapshots: [SnapshotView]
    @State private var expanded = false

    var body: some View {
        DisclosureGroup("归档记录与变更历史 · \(snapshots.count.formatted()) 条快照", isExpanded: $expanded) {
            if expanded {
                VStack(alignment: .leading, spacing: 10) {
                    LabeledContent("首次发现", value: work.firstSeenAt.formatted()).monospacedDigit()
                    LabeledContent("最近确认", value: work.lastSeenAt.formatted()).monospacedDigit()
                    ForEach(snapshots.indices, id: \.self) { index in
                        SnapshotHistoryRow(snapshot: snapshots[index],
                                           previous: snapshots.indices.contains(index + 1) ? snapshots[index + 1] : nil)
                    }
                }.padding(.top, 8)
            }
        }.font(.subheadline)
    }
}

private struct SnapshotHistoryRow: View {
    let snapshot: SnapshotView
    let previous: SnapshotView?
    @State private var compare = false

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            Label(title, systemImage: "clock").font(.subheadline.weight(.medium))
            Text(snapshot.capturedAt.formatted()).vaultNumber(.caption).foregroundStyle(.secondary)
            if snapshot.reason == .metadataChanged {
                DisclosureGroup("查看正文快照") {
                    if let name = snapshot.authorNickname { Text(name).font(.caption.weight(.semibold)) }
                    if let previous, let original = previous.descText, let current = snapshot.descText, original != current {
                        Toggle("对比相邻快照", isOn: $compare)
                        if compare {
                            Text(diff(original: original, current: current)).textSelection(.enabled)
                        } else { Text(current).textSelection(.enabled) }
                    } else { Text(snapshot.descText ?? "无文案快照").textSelection(.enabled) }
                }.font(.caption)
            }
        }.frame(maxWidth: .infinity, alignment: .leading).padding(8).vaultCard(radius: 8, fill: VaultColors.surfaceSubtle)
    }

    private var title: String {
        switch snapshot.reason {
        case .initial: "首次归档"
        case .metadataChanged: "元数据变更"
        case .availabilityChanged: "状态变更 · \(snapshot.availability.presentation.title)"
        case .tombstone: "失效存根"
        }
    }

    private func diff(original: String, current: String) -> AttributedString {
        let before = original.split(separator: "\n", omittingEmptySubsequences: false)
        let after = current.split(separator: "\n", omittingEmptySubsequences: false)
        let changes = after.difference(from: before)
        var removals: Set<Int> = []
        var additions: Set<Int> = []
        for change in changes {
            switch change {
            case .remove(let offset, _, _): removals.insert(offset)
            case .insert(let offset, _, _): additions.insert(offset)
            }
        }
        var result = AttributedString()
        var oldIndex = 0
        var newIndex = 0
        while oldIndex < before.count || newIndex < after.count {
            if removals.contains(oldIndex) {
                var line = AttributedString(String(before[oldIndex]) + "\n")
                line.strikethroughStyle = .single
                line.backgroundColor = VaultColors.dangerBg
                result += line
                oldIndex += 1
            } else if additions.contains(newIndex) {
                var line = AttributedString(String(after[newIndex]) + "\n")
                line.backgroundColor = VaultColors.okBg
                result += line
                newIndex += 1
            } else {
                if newIndex < after.count { result += AttributedString(String(after[newIndex]) + "\n") }
                oldIndex += 1
                newIndex += 1
            }
        }
        return result
    }
}
