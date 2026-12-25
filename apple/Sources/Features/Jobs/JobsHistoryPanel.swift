import DyVaultCore
import SwiftUI

struct JobsHistoryPanel: View {
    let workspace: VaultWorkspace
    let compact: Bool
    let openJob: (RecordID) -> Void
    @State private var pages = ConsolePages<JobView>()
    @State private var status: JobStatus?
    @State private var scope: JobScope?
    @State private var selection: RecordID?

    private struct Query: Equatable {
        let status: JobStatus?
        let scope: JobScope?
        let accountID: RecordID?
    }
    private var query: Query { .init(status: status, scope: scope, accountID: workspace.session.selectedAccountID) }

    var body: some View {
        ConsolePanel(title: "历史同步任务") {
            ViewThatFits(in: .horizontal) {
                HStack { filters; Spacer() }
                VStack(alignment: .leading) { filters }
            }
            if compact {
                ForEach(pages.items) { job in
                    Divider()
                    compactRow(job)
                }
            } else if !pages.items.isEmpty {
                historyTable
            }
            ConsolePageFooter(pages: pages, empty: "当前筛选下没有历史任务", refresh: { await load() },
                              loadMore: { await load(more: true) })
        }
        .task(id: query) {
            pages.reset()
            let updates = await workspace.session.invalidations.updates()
            await load()
            for await topics in updates where !topics.isDisjoint(with: [.jobs, .resync]) { await load() }
        }
    }

    @ViewBuilder private var filters: some View {
        Picker("状态", selection: $status) {
            Text("全部状态").tag(nil as JobStatus?)
            ForEach(JobStatus.allCases, id: \.self) { Text($0.presentation.title).tag(Optional($0)) }
        }.pickerStyle(.menu)
        Picker("范围", selection: $scope) {
            Text("全部范围").tag(nil as JobScope?)
            ForEach(JobScope.allCases, id: \.self) { Text($0.title).tag(Optional($0)) }
        }.pickerStyle(.menu)
        Button("刷新任务", systemImage: "arrow.clockwise") { Task { await load() } }
            .labelStyle(.iconOnly).vaultHitTarget().disabled(pages.loading)
    }

    private var historyTable: some View {
        Table(pages.items, selection: $selection) {
            TableColumn("任务") { job in jobTitle(job) }.width(min: 120, ideal: 175)
            if workspace.session.selectedAccountID == nil && workspace.showAccountContext {
                TableColumn("账号") { job in
                    Button(job.accountNickname ?? job.accountLabel) { workspace.chooseAccount(job.accountID) }
                        .buttonStyle(.plain)
                }.width(min: 75, ideal: 105)
            }
            TableColumn("状态") { job in
                VStack(alignment: .leading, spacing: 2) {
                    StatusBadge(job.status.presentation)
                    if let stage = job.currentStage { Text(jobStageTitle(stage)).font(.caption).lineLimit(1) }
                    if job.errorCode != nil {
                        Button("查看原因") { openJob(job.id) }.buttonStyle(.plain).foregroundStyle(VaultColors.accentText).font(.caption)
                    }
                }
            }.width(min: 85, ideal: 100)
            TableColumn("作品") { job in
                VStack(alignment: .trailing, spacing: 2) {
                    Text("\(job.worksSeen) / +\(job.worksCreated) / \(job.worksUpdated)")
                    Text("\(job.pagesFetched) 页").font(.caption)
                    if job.worksDisappeared > 0 {
                        Text("\(job.worksDisappeared) 新失效").font(.caption).foregroundStyle(VaultColors.preservedText)
                    }
                }.monospacedDigit().frame(maxWidth: .infinity, alignment: .trailing)
            }.width(min: 85, ideal: 100)
            TableColumn("下载") { job in
                VStack(alignment: .trailing, spacing: 2) {
                    Text(job.assetsDownloaded.formatted())
                    if job.assetsFailed > 0 {
                        Text("\(job.assetsFailed) 失败").font(.caption).foregroundStyle(VaultColors.dangerText)
                    }
                }.monospacedDigit().frame(maxWidth: .infinity, alignment: .trailing)
            }.width(min: 55, ideal: 65)
            TableColumn("时间 / 耗时") { job in
                VStack(alignment: .leading, spacing: 2) {
                    Text(job.createdAt.formatted(date: .abbreviated, time: .shortened)).lineLimit(1)
                    JobElapsed(job: job)
                }.vaultNumber(.caption)
            }.width(min: 90, ideal: 120)
            TableColumn("操作") { job in JobCancelControl(workspace: workspace, job: job) }
                .width(min: 65, ideal: 80)
        }
        .frame(height: min(560, CGFloat(pages.items.count) * 68 + 36))
        .onChange(of: selection) { _, value in
            if let value { selection = nil; openJob(value) }
        }
    }

    private func compactRow(_ job: JobView) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack(alignment: .top) {
                jobTitle(job)
                Spacer()
                StatusBadge(job.status.presentation)
            }
            if workspace.session.selectedAccountID == nil && workspace.showAccountContext {
                Button(job.accountNickname ?? job.accountLabel) { workspace.chooseAccount(job.accountID) }
                    .buttonStyle(.plain).foregroundStyle(VaultColors.accentText).font(.caption)
            }
            ViewThatFits(in: .horizontal) {
                HStack(spacing: 12) { summary(job) }
                VStack(alignment: .leading, spacing: 4) { summary(job) }
            }
            .vaultNumber(.caption)
            .foregroundStyle(VaultColors.textSecondary)
            HStack {
                if let stage = job.currentStage { Text(jobStageTitle(stage)).font(.caption) }
                Spacer()
                JobCancelControl(workspace: workspace, job: job)
            }
        }
    }

    @ViewBuilder private func summary(_ job: JobView) -> some View {
        Text("发现 \(job.worksSeen) / 新增 \(job.worksCreated)")
        Text("下载 \(job.assetsDownloaded) / 失败 \(job.assetsFailed)")
        JobElapsed(job: job)
    }

    private func jobTitle(_ job: JobView) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            Button(jobScopeTitle(job)) { openJob(job.id) }
                .buttonStyle(.plain).foregroundStyle(VaultColors.accentText).fontWeight(.medium)
            Text("#\(job.id) · \(job.modeTitle) · \(job.trigger.title)")
                .vaultNumber(.caption).foregroundStyle(VaultColors.textSecondary)
                .lineLimit(compact ? 2 : 1)
        }
    }

    private func load() async {
        await load(more: false)
    }

    private func load(more: Bool) async {
        let query = query
        await pages.load(more: more) { page in
            try await workspace.session.api.jobs(status: query.status, scope: query.scope, accountID: query.accountID,
                                                     includeCreatorScopes: true, page: page)
        }
    }
}

struct JobDetailsSheet: View {
    let workspace: VaultWorkspace
    let id: RecordID
    @Environment(\.dismiss) private var dismiss
    @State private var job: JobView?
    @State private var error: String?

    var body: some View {
        NavigationStack {
            Form {
                if let error {
                    VaultNotice(status: .init(error, .warn, "exclamationmark.triangle")) {
                        Button("重试") { Task { await reload() } }
                    }
                }
                if let job {
                    Section("任务") {
                        LabeledContent("状态") { StatusBadge(job.status.presentation) }
                        LabeledContent("账号", value: job.accountNickname ?? job.accountLabel)
                        LabeledContent("范围", value: jobScopeTitle(job))
                        LabeledContent("模式", value: job.modeTitle)
                        LabeledContent("触发方式", value: job.trigger.title)
                        LabeledContent("创建于", value: job.createdAt.formatted(date: .abbreviated, time: .standard)).monospacedDigit()
                        LabeledContent("耗时") { JobElapsed(job: job) }
                        related(job)
                        JobCancelControl(workspace: workspace, job: job) { self.job = $0 }
                    }
                    Section("处理统计") {
                        LabeledContent("扫描页数", value: job.pagesFetched.formatted())
                        LabeledContent("发现作品", value: job.worksSeen.formatted())
                        LabeledContent("新增作品", value: job.worksCreated.formatted())
                        LabeledContent("更新作品", value: job.worksUpdated.formatted())
                        LabeledContent("新失效作品", value: job.worksDisappeared.formatted())
                        LabeledContent("已下载资产", value: job.assetsDownloaded.formatted())
                        LabeledContent("下载失败", value: job.assetsFailed.formatted())
                    }.monospacedDigit()
                    if let errorMessage = job.errorMessage {
                        VaultNotice(Redactor.redact(errorMessage))
                    }
                    if job.currentStage != nil || job.errorCode != nil || job.targetRef != nil {
                        DisclosureGroup("调试详情") {
                            if let stage = job.currentStage { LabeledContent("当前阶段", value: jobStageTitle(stage)) }
                            if let code = job.errorCode { LabeledContent("错误代码", value: Redactor.redact(code)) }
                            if let ref = job.targetRef { LabeledContent("目标", value: Redactor.redact(ref)) }
                        }.font(.caption.monospaced()).textSelection(.enabled)
                    }
                } else if error == nil { ProgressView("正在载入任务…") }
            }
            .formStyle(.grouped)
            .navigationTitle("同步任务 #\(id)")
            .toolbar { ToolbarItem(placement: .cancellationAction) { Button("关闭") { dismiss() } } }
            .refreshable { await reload() }
            .task(id: id) {
                let updates = await workspace.session.invalidations.updates()
                await reload()
                for await topics in updates where !topics.isDisjoint(with: [.job(id), .resync]) { await reload() }
            }
        }
        #if os(macOS)
        .frame(minWidth: 480, minHeight: 560)
        #endif
    }

    @ViewBuilder private func related(_ job: JobView) -> some View {
        if let ref = job.targetRef {
            if job.scope == .singleCreator, let id = RecordID(ref), id > 0 {
                Button(job.targetCreatorNickname.map { "查看博主 · " + $0 } ?? "查看博主", systemImage: "person.crop.circle") {
                    dismiss()
                    workspace.router.openCreator(id)
                }
            } else if job.scope == .singleCollection, let id = RecordID(ref) {
                Button("打开收藏夹", systemImage: "folder") { dismiss(); workspace.router.openCollection(id) }
            } else if job.scope == .manualURL, ref.range(of: #"\A[0-9]{1,32}\z"#, options: .regularExpression) != nil {
                Button("在作品库中查找", systemImage: "magnifyingglass") { dismiss(); workspace.router.openLibrary(search: ref) }
            }
        }
    }

    private func reload() async {
        do {
            let next = try await workspace.session.api.job(id)
            guard !Task.isCancelled else { return }
            job = next
            error = nil
        } catch {
            if !Task.isCancelled { self.error = vaultErrorMessage(error) }
        }
    }
}

private struct JobCancelControl: View {
    let workspace: VaultWorkspace
    let job: JobView
    var didCancel: (JobView) -> Void = { _ in }
    @State private var confirmingJobID: RecordID?
    @State private var pending = false
    @State private var requested = false

    private var canCancel: Bool {
        !pending && !requested && job.canCancel(authState: workspace.session.authState,
                                                selectedAccountID: workspace.session.selectedAccountID,
                                                accountIsArchived: workspace.account(job.accountID)?.isArchived == true)
    }

    var body: some View {
        if job.status == .running || job.status == .queued {
            Button(job.currentStage == "canceling" || requested ? "正在取消" : "取消", role: .destructive) {
                if job.mode == .deep { confirmingJobID = job.id }
                else { cancel() }
            }
            .disabled(!canCancel)
            .confirmationDialog("取消\(job.modeTitle) #\(confirmingJobID ?? job.id)？", isPresented: Binding(
                get: { confirmingJobID == job.id }, set: { if !$0 { confirmingJobID = nil } }
            ), titleVisibility: .visible, presenting: confirmingJobID) { id in
                Button("确认取消任务", role: .destructive) { cancel(confirmedJobID: id) }
                Button("继续运行", role: .cancel) {}
            } message: { _ in
                Text("任务将在当前操作完成后协作停止，并跳过本次失效对账。")
            }
        }
    }

    private func cancel(confirmedJobID: RecordID? = nil) {
        guard canCancel, job.mode != .deep || confirmedJobID == job.id else { return }
        pending = true
        Task {
            defer { pending = false }
            do {
                let result = try await workspace.session.api.cancelJob(job.id)
                requested = true
                didCancel(result)
                workspace.router.notify(result.status == .canceled ? "任务已取消" : "已请求协作停止")
                await workspace.session.invalidations.invalidateNow([.jobs, .job(job.id), .downloads])
            } catch {
                workspace.router.notify(vaultErrorMessage(error), tone: .warn)
            }
        }
    }
}

private struct JobElapsed: View {
    let job: JobView

    var body: some View {
        if let start = job.startedAt {
            if let finish = job.finishedAt { Text(elapsed(start, finish)).monospacedDigit() }
            else if job.status == .running {
                TimelineView(.periodic(from: .now, by: 1)) { Text(elapsed(start, $0.date)).monospacedDigit() }
            } else { Text("—") }
        } else { Text("尚未开始") }
    }

    private func elapsed(_ from: Date, _ to: Date) -> String {
        let seconds = max(0, Int(to.timeIntervalSince(from)))
        return Duration.seconds(seconds).formatted(.time(pattern: seconds >= 3600 ? .hourMinuteSecond : .minuteSecond))
    }
}

private extension JobView {
    var modeTitle: String {
        switch mode {
        case .incremental: "增量"
        case .deep: scope == .creators || scope == .singleCreator ? "深度全量" : "深度对账"
        case .single: "单次"
        }
    }
}

private extension JobTrigger {
    var title: String {
        switch self { case .manual: "手动"; case .scheduled: "定时"; case .startupRecovery: "启动恢复" }
    }
}

private func jobStageTitle(_ stage: String) -> String {
    if stage.hasPrefix("creator:") { return "正在同步 " + syncCursorTitle(stage) }
    return switch stage {
    case "canceling": "正在取消"
    case "starting": "正在启动"
    case "downloading": "正在下载"
    case "like": "扫描点赞"
    case "bookmark": "扫描默认收藏"
    case "collections": "扫描收藏夹"
    case "creators": "扫描全部博主作品"
    case "single_creator": "扫描单个博主作品"
    default: Redactor.redact(stage)
    }
}

private func jobScopeTitle(_ job: JobView) -> String {
    guard job.scope == .singleCreator, let nickname = job.targetCreatorNickname, !nickname.isEmpty else { return job.scope.title }
    return "单个博主 · " + nickname
}
