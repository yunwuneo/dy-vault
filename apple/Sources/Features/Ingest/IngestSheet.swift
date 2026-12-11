import DyVaultCore
import SwiftUI
#if os(iOS)
import UIKit
#elseif os(macOS)
import AppKit
#endif

struct IngestSheet: View {
    let workspace: VaultWorkspace
    @Environment(\.horizontalSizeClass) private var horizontalSizeClass
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @State private var accountID: RecordID?
    @State private var inputText = ""
    @State private var pending = false
    @State private var clipboardLink = false
    @State private var usedPrefill = false
    @State private var issue: IngestIssue?
    @State private var result: IngestView?
    @State private var job: JobView?
    @State private var archive: ArchiveStatus?
    @State private var downloads: [RecordID: LiveIngestDownload] = [:]
    @State private var downloadIssue: IngestIssue?
    @State private var revision = 0

    private var router: VaultRouter { workspace.router }
    private var accounts: [AccountView] { workspace.accounts.filter(\.canSync) }
    private var account: AccountView? { accounts.first { $0.id == accountID } }
    private var listSyncRunning: Bool {
        workspace.activeJobs.contains { $0.accountID == accountID && $0.status == .running && $0.scope.isListSync }
    }
    private var complete: Bool { result?.status != .queued || archive == .archived }
    private var terminal: Bool { job.map { $0.status != .queued && $0.status != .running } ?? false }
    private var stage: Int {
        if complete { return 3 }
        if archive == .downloading || job?.currentStage == "downloading" || (job?.assetsDownloaded ?? 0) > 0 || !downloads.isEmpty {
            return 2
        }
        return job?.status == .running ? 1 : 0
    }

    var body: some View {
        #if os(iOS)
        if horizontalSizeClass == .compact {
            sheet.presentationDetents([.medium, .large])
        } else {
            sheet.presentationSizing(.form)
        }
        #elseif os(macOS)
        sheet.frame(width: 500, height: 450)
        #endif
    }

    private var sheet: some View {
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: 12) {
                    if let result { tracking(result) }
                    else { input }
                }
                .padding(16)
                .frame(maxWidth: .infinity, alignment: .leading)
            }
            .background(VaultColors.vaultCanvas)
            .safeAreaInset(edge: .bottom, spacing: 0) { VaultGlassGroup { footer }.padding(12) }
            .navigationTitle("单链归档")
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("关闭") { router.sheet = nil }.disabled(pending)
                }
            }
        }
        .interactiveDismissDisabled(pending)
        .onChange(of: pending) { _, busy in router.sheetDismissDisabled = busy }
        .onDisappear { router.sheetDismissDisabled = false }
        #if os(macOS)
        .onExitCommand { if !pending { router.sheet = nil } }
        #endif
        .task(id: accounts.map(\.id)) {
            guard result == nil, !pending, account == nil else { return }
            accountID = accounts.first { $0.id == workspace.session.selectedAccountID }?.id ?? accounts.first?.id
        }
        .task {
            if let prefill = workspace.router.ingestPrefill {
                usedPrefill = true
                fill(prefill)
                router.ingestPrefill = nil
            } else if !usedPrefill {
                await detectClipboard()
            }
        }
        .task(id: result?.jobID) { await listen() }
        .task(id: result?.jobID) {
            guard let result, result.status == .queued else { return }
            repeat {
                await refresh(result)
                if terminal || complete { return }
                do { try await Task.sleep(for: .seconds(5)) } catch { return }
            } while !Task.isCancelled
        }
        .onChange(of: inputText) {
            if inputText.unicodeScalars.count > 16_384 {
                inputText = String(inputText.unicodeScalars.prefix(16_384))
            }
        }
        #if os(iOS)
        .sensoryFeedback(.success, trigger: result?.workID) { _, next in next != nil }
        #endif
    }

    private var input: some View {
        VStack(alignment: .leading, spacing: 12) {
            if let pause = workspace.writePause {
                VaultNotice(status: .init(pause.message, .warn, "externaldrive.badge.exclamationmark")) {
                    Button("查看存储") { showSettings(.storage(.overview)) }
                }
            }
            if !workspace.accountsLoaded {
                ProgressView("正在读取账号状态")
            } else if accounts.isEmpty {
                let scoped = workspace.selectedAccount ?? workspace.accounts.first
                VaultNotice(status: .init(scoped.map { "\($0.displayName) · \($0.isArchived ? "已归档" : $0.authStatus.presentation.title)" }
                                         ?? "尚未配置抖音账号", .warn, "person.crop.circle.badge.exclamationmark"),
                            message: "已有本地视频或 JSON 文件？可以直接使用本地导入。") {
                    Button("前往账号设置") { showSettings(scoped.map { .account($0.id) } ?? .newAccount) }
                }
            } else if let account {
                if let selected = workspace.selectedAccount, !selected.canSync, selected.id != account.id {
                    VaultNotice("已切换至「\(account.displayName)」", tone: .neutral, icon: "person.crop.circle")
                }
                if listSyncRunning {
                    VaultNotice("列表同步正在运行。单链归档会排入同一账号的任务队列。", tone: .neutral, icon: "clock")
                }
            }
            clipboardSuggestion
            if workspace.showAccountContext, !accounts.isEmpty {
                Picker("目标账号", selection: $accountID) {
                    if accountID == nil { Text("请选择账号").tag(nil as RecordID?) }
                    ForEach(accounts) { account in Text(account.displayName).tag(Optional(account.id)) }
                }
            }
            ZStack(alignment: .topLeading) {
                if inputText.isEmpty {
                    Text("可直接粘贴整段分享口令，例如包含 https://v.douyin.com/… 的文本")
                        .foregroundStyle(.secondary).padding(.horizontal, 12).padding(.vertical, 13)
                        .allowsHitTesting(false).accessibilityHidden(true)
                }
                TextEditor(text: $inputText)
                    .scrollContentBackground(.hidden)
                    .autocorrectionDisabled()
                    .accessibilityLabel("抖音分享口令")
                    .privacySensitive()
                    .padding(6)
                    #if os(iOS)
                    .textInputAutocapitalization(.never)
                    .keyboardType(.URL)
                    #endif
            }.frame(height: 120).vaultCard()
            if Self.recognizes(inputText) {
                Label("已检测到候选链接，提交后由服务端验证。", systemImage: "link")
                    .font(.footnote).foregroundStyle(VaultColors.okText)
            }
            if let issue { notice(issue) }
        }.disabled(pending)
    }

    @ViewBuilder private var clipboardSuggestion: some View {
        if clipboardLink && !usedPrefill {
            HStack(spacing: 8) {
                Label("剪贴板中检测到链接", systemImage: "link")
                    .font(.footnote).foregroundStyle(VaultColors.okText)
                    .padding(8)
                    .background(VaultColors.okBg, in: .capsule)
                Spacer(minLength: 2)
                #if os(iOS)
                PasteButton(payloadType: String.self) { values in fill(values.first) }
                    .accessibilityLabel("一键填入")
                #elseif os(macOS)
                Button("一键填入") { fill(NSPasteboard.general.string(forType: .string)) }.buttonStyle(.plain)
                #endif
            }
                .transition(.opacity.combined(with: .move(edge: .top)))
        }
        #if os(macOS)
        if !clipboardLink || usedPrefill {
            Button("粘贴剪贴板", systemImage: "clipboard") { fill(NSPasteboard.general.string(forType: .string)) }
                .buttonStyle(.borderless)
        }
        #endif
    }

    private func tracking(_ result: IngestView) -> some View {
        VStack(alignment: .leading, spacing: 12) {
            if result.status != .queued {
                VaultNotice(result.status == .alreadyArchived ? "作品已在本地完整归档" : "已补充「手动入库」来源记录",
                            tone: .ok, icon: "checkmark.circle.fill", message: result.awemeID)
            } else {
                VStack(alignment: .leading, spacing: 12) {
                    HStack {
                        Text("作品 \(result.awemeID)").vaultNumber(.subheadline.weight(.semibold)).textSelection(.enabled)
                        Spacer(minLength: 4)
                        StatusBadge(complete ? .init("已归档", .ok, "checkmark.circle") : (job?.status ?? .queued).presentation)
                    }
                    VaultWorkflowSteps(titles: ["已入队", "抓取元数据", "下载媒体", "归档完成"],
                                       current: stage, finished: complete, active: !terminal)
                    if !terminal && !complete {
                        ForEach(downloads.values.sorted { $0.event.id < $1.event.id }, id: \.event.id) { sample in
                            WorkDownloadProgress(event: sample.event)
                            if let bytesPerSecond = sample.bytesPerSecond {
                                Text("\(VaultFormat.bytes(bytesPerSecond))/秒").vaultNumber(.caption).foregroundStyle(.secondary)
                            }
                        }
                    }
                }.padding(12).vaultCard()
                if !complete, let job, terminal, job.status != .succeeded {
                    notice(.init(code: job.errorCode, message: job.errorMessage ?? job.status.presentation.title, status: job.status))
                } else if terminal, job?.status == .succeeded, archive == .metadataOnly {
                    VaultNotice("任务完成，已保存元数据存根。", tone: .neutral, icon: "doc")
                } else if let downloadIssue, !terminal, !complete {
                    notice(downloadIssue)
                }
            }
        }
    }

    private var footer: some View {
        ViewThatFits(in: .horizontal) {
            HStack { leadingActions; Spacer(); trailingActions }.fixedSize(horizontal: true, vertical: false)
            VStack(alignment: .leading, spacing: 8) { leadingActions; trailingActions }
                .frame(maxWidth: .infinity, alignment: .leading)
        }.frame(maxWidth: .infinity)
    }

    @ViewBuilder private var leadingActions: some View {
        if let result {
            if complete || terminal {
                Button("继续归档下一条", action: reset).vaultGlassButton()
            } else {
                Button("后台继续") { router.sheet = nil }.vaultGlassButton()
            }
            if let jobID = result.jobID, !complete || result.status == .queued {
                Button("前往任务台") {
                    router.finishIngest { router.openJobs(.history(jobID)) }
                }.vaultGlassButton()
            }
        } else {
            Button("批量导入本地文件", systemImage: "arrow.right") {
                router.finishIngest { router.navigate(.imports) }
            }.buttonStyle(.plain).foregroundStyle(VaultColors.accentText).disabled(pending)
        }
    }

    @ViewBuilder private var trailingActions: some View {
        if let result {
            if complete || terminal {
                Button("查看作品详情") {
                    router.finishIngest { router.showWork(result.workID) }
                }.vaultGlassButton(prominent: true)
            }
        } else {
            #if os(macOS)
            Text("⌘Enter").font(.caption).foregroundStyle(.secondary)
            #endif
            Button(pending ? "正在安全展开链接…" : "开始归档", action: submit)
                .vaultGlassButton(prominent: true)
                .keyboardShortcut(.return, modifiers: .command)
                .disabled(pending || workspace.writePause != nil || account == nil || inputText.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
        }
    }

    private func notice(_ issue: IngestIssue) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            VaultNotice(status: .init(issue.title, .warn, "exclamationmark.triangle")) {
                if let code = issue.code, ["STORAGE_OFFLINE", "STORAGE_READ_ONLY", "STORAGE_MIGRATION_ACTIVE", "DISK_SPACE_LOW"].contains(code) {
                    Button("查看存储设置") { showSettings(.storage(code == "STORAGE_MIGRATION_ACTIVE" ? .migration : .overview)) }
                } else if let id = accountID {
                    if issue.status == .pausedAuth || issue.code == "ACCOUNT_SESSION_EXPIRED" {
                        Button("更新 Cookie") { showSettings(.credentials(id)) }
                    } else if issue.status == .pausedVerification || issue.code?.hasPrefix("ACCOUNT_") == true {
                        Button("处理账号状态") { showSettings(.account(id)) }
                    }
                }
            }
            if let code = issue.code {
                DisclosureGroup("详情") {
                    HStack {
                        Text(Redactor.redact(code)).monospaced().textSelection(.enabled)
                        Button("复制错误码", systemImage: "document.on.document") { copyWorkText(Redactor.redact(code)) }
                            .labelStyle(.vaultIcon)
                    }
                    Text(Redactor.redact(issue.message)).textSelection(.enabled)
                }.font(.caption)
            }
        }
    }

    private func showSettings(_ route: SettingsRoute) {
        router.finishIngest { router.openSettings(route) }
    }

    private static func recognizes(_ text: String) -> Bool {
        text.range(of: #"https?://(?:[\w.-]+\.)?(?:douyin|iesdouyin)\.com(?=[:/\s]|\z)"#,
                   options: [.regularExpression, .caseInsensitive]) != nil
    }

    private func detectClipboard() async {
        #if os(iOS)
        let patterns = try? await UIPasteboard.general.detectedPatterns(for: [\.probableWebURL])
        #elseif os(macOS)
        let patterns = try? await NSPasteboard.general.detectedPatterns(for: [\.probableWebURL])
        #endif
        let found = patterns?.contains(\.probableWebURL) == true
        withAnimation(reduceMotion ? nil : .spring()) { clipboardLink = found }
    }

    private func fill(_ value: String?) {
        guard let value else { return }
        inputText = String(value.unicodeScalars.prefix(16_384))
        clipboardLink = false
    }

    private func reset() {
        result = nil
        job = nil
        archive = nil
        downloads = [:]
        downloadIssue = nil
        issue = nil
        inputText = ""
    }

    private func submit() {
        guard let account, !pending, workspace.writePause == nil else { return }
        let value = inputText.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !value.isEmpty else { return }
        pending = true
        issue = nil
        Task {
            defer { pending = false }
            guard workspace.writePause == nil else { return }
            do {
                result = try await workspace.session.api.ingest(.init(accountID: account.id, inputText: value))
                inputText = ""
                await workspace.session.invalidations.invalidateSoon([.stats, .jobs, .library])
            } catch {
                if case .api(_, let code, let message, _, _) = error as? DyVaultError {
                    issue = .init(code: code, message: message)
                } else {
                    issue = .init(code: nil, message: vaultErrorMessage(error))
                }
            }
        }
    }

    private func listen() async {
        guard let target = result, target.status == .queued else { return }
        let updates = await workspace.session.sse.updates()
        for await update in updates {
            guard !Task.isCancelled, result == target else { return }
            switch update {
            case .event(.jobUpdated(let next)) where next.id == target.jobID:
                revision += 1
                job = next
                if terminal { await refresh(target) }
            case .event(.workArchived(let event)) where event.workID == target.workID:
                revision += 1
                archive = event.archiveStatus
            case .event(.downloadProgress(let event)) where belongs(event, to: target):
                apply(event)
            case .event(.downloadUpdated(let event)) where belongs(event.progress, to: target):
                apply(event.progress)
                downloadIssue = event.errorCode.map { .init(code: $0, message: event.lastError ?? $0) }
            case .resync:
                await refresh(target)
            default:
                break
            }
        }
    }

    private func belongs(_ event: DownloadProgressEvent, to target: IngestView) -> Bool {
        event.workID == target.workID && (event.jobID == target.jobID || event.jobID == nil && event.accountID == accountID)
    }

    private func apply(_ event: DownloadProgressEvent) {
        if event.status == .running {
            let now = Date.now
            let prior = downloads[event.id]
            let elapsed = prior.map { now.timeIntervalSince($0.observedAt) } ?? 0
            let speed = prior.flatMap { prior in
                elapsed > 0 && event.bytesDownloaded > prior.event.bytesDownloaded
                    ? Int64(exactly: ((Double(event.bytesDownloaded - prior.event.bytesDownloaded) / elapsed).rounded(.down)))
                    : prior.bytesPerSecond
            }
            downloads[event.id] = .init(event: event, observedAt: now, bytesPerSecond: speed)
        } else {
            downloads[event.id] = nil
        }
    }

    private func refresh(_ target: IngestView) async {
        guard let id = target.jobID else { return }
        let version = revision
        async let loadedJob = try? workspace.session.api.job(id)
        async let loadedWork = try? workspace.session.api.work(target.workID)
        let (currentJob, work) = await (loadedJob, loadedWork)
        guard !Task.isCancelled, target == result, version == revision else { return }
        if let currentJob { job = currentJob }
        if let work, archive != .archived { archive = work.summary.archiveStatus }
    }
}

private struct LiveIngestDownload {
    let event: DownloadProgressEvent
    let observedAt: Date
    let bytesPerSecond: Int64?
}

private struct IngestIssue {
    let code: String?
    let message: String
    var status: JobStatus?

    var title: String {
        if let code { return ErrorMessageCatalog.message(for: code, fallback: Redactor.redact(message)) }
        return Redactor.redact(message)
    }
}
