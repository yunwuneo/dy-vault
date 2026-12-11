import DyVaultCore
import SwiftUI

struct JobsConsoleView: View {
    private enum Anchor: String, Hashable { case queue, trigger, history, events }

    let workspace: VaultWorkspace
    let compact: Bool
    @State private var anchor = Anchor.queue
    @State private var filter = DownloadQueueFilter.active
    @State private var selectedJob: RecordID?
    @State private var jobPresented = false
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    private var router: VaultRouter { workspace.router }

    var body: some View {
        ScrollViewReader { proxy in
            VStack(spacing: 0) {
                if compact { picker }
                if compact && anchor == .events {
                    EventsFeedPanel(workspace: workspace, standaloneList: true)
                } else {
                    scrollContent
                }
            }
            .task(id: router.jobRequest) {
                var scrollTo: Anchor?
                switch router.jobRoute {
                case .overview: anchor = .queue
                case .triggerCreator: anchor = .queue; scrollTo = .trigger
                case .activeDownloads: anchor = .queue; filter = .active
                case .attentionDownloads: anchor = .queue; filter = .attention
                case .history(let id): anchor = .history; openJob(id)
                case .events: anchor = .events
                }
                if !compact || scrollTo == .trigger {
                    await Task.yield()
                    guard !Task.isCancelled else { return }
                    withAnimation(reduceMotion ? nil : .default) { proxy.scrollTo(scrollTo ?? anchor, anchor: .top) }
                }
            }
        }
        .onChange(of: workspace.authorized) { _, authorized in
            guard !authorized else { return }
            jobPresented = false
            selectedJob = nil
        }
        .sheet(isPresented: $jobPresented, onDismiss: { selectedJob = nil }) {
            if let selectedJob {
                JobDetailsSheet(workspace: workspace, id: selectedJob)
                    .id(selectedJob)
                    .overlay(alignment: .bottomTrailing) { ToastOverlay(router: router) }
            }
        }
    }

    private var scrollContent: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: VaultSpacing.lg) {
                GlobalBannersView(workspace: workspace)
                if !compact || anchor == .queue { queue.id(Anchor.queue) }
                if !compact || anchor == .history {
                    JobsHistoryPanel(workspace: workspace, compact: compact, openJob: openJob).id(Anchor.history)
                }
                if !compact { EventsFeedPanel(workspace: workspace).id(Anchor.events) }
            }
            .padding()
            .frame(maxWidth: 1500)
            .frame(maxWidth: .infinity)
        }
        .refreshable { await workspace.session.invalidations.invalidateNow([.jobs, .downloads, .events, .accounts, .stats]) }
    }

    private var picker: some View {
        let count = workspace.stats?.unacknowledgedEvents ?? 0
        return Picker("任务控制台", selection: $anchor) {
            Text("队列与同步").tag(Anchor.queue)
            Text("历史任务").tag(Anchor.history)
            Text(VaultFormat.badge(count).map { "系统事件 \($0)" } ?? "系统事件").tag(Anchor.events)
        }
        .pickerStyle(.segmented)
        .padding()
    }

    @ViewBuilder private var queue: some View {
        if compact {
            TriggerSyncCard(workspace: workspace).id(Anchor.trigger)
            DownloadQueuePanel(workspace: workspace, filter: $filter)
        } else {
            HStack(alignment: .top, spacing: VaultSpacing.lg) {
                TriggerSyncCard(workspace: workspace).id(Anchor.trigger)
                    .frame(minWidth: 240, idealWidth: 360, maxWidth: 460)
                DownloadQueuePanel(workspace: workspace, filter: $filter)
                    .frame(maxWidth: .infinity)
            }
        }
    }

    private func openJob(_ id: RecordID) {
        selectedJob = id
        jobPresented = true
    }
}

struct ConsolePanel<Content: View>: View {
    let title: String
    @ViewBuilder let content: Content

    var body: some View {
        VStack(alignment: .leading, spacing: VaultSpacing.md) {
            Text(title).font(.headline).accessibilityAddTraits(.isHeader)
            content
        }
        .padding(VaultSpacing.md)
        .frame(maxWidth: .infinity, alignment: .leading)
        .vaultCard()
    }
}

@MainActor @Observable
final class ConsolePages<Item: Codable & Equatable & Sendable & Identifiable> {
    private(set) var items: [Item] = []
    private(set) var total: Int64 = 0
    private(set) var loading = false
    private(set) var issue: String?
    private var page: Int32 = 0
    private var revision = 0

    func reset() {
        revision += 1
        items = []
        total = 0
        page = 0
        loading = false
        issue = nil
    }

    func load(more: Bool = false, fetch: (Int32) async throws -> Page<Item>) async {
        guard !more || (!loading && page > 0 && Int64(items.count) < total) else { return }
        revision += 1
        let request = revision
        loading = true
        issue = nil
        defer { if request == revision { loading = false } }
        do {
            let first = more ? page + 1 : 1
            let last = more ? first : max(1, page)
            var results = more ? items : []
            var ids = Set(results.map(\.id))
            for number in first...last {
                let result = try await fetch(number)
                try Task.checkCancellation()
                guard request == revision else { return }
                results.append(contentsOf: result.items.filter { ids.insert($0.id).inserted })
                if number == last || number >= max(1, (result.total - 1) / Int64(max(1, result.pageSize)) + 1) {
                    items = results
                    total = result.total
                    page = number
                    break
                }
            }
        } catch {
            if !Task.isCancelled && request == revision { issue = vaultErrorMessage(error) }
        }
    }
}

struct ConsolePageFooter<Item: Codable & Equatable & Sendable & Identifiable>: View {
    let pages: ConsolePages<Item>
    let empty: String
    let refresh: () async -> Void
    let loadMore: () async -> Void

    var body: some View {
        if let issue = pages.issue {
            VaultNotice(status: .init(issue, .warn, "exclamationmark.triangle")) {
                Button("重新载入") { Task { await refresh() } }
            }
        } else if pages.loading && pages.items.isEmpty {
            ProgressView("正在载入…")
        } else if pages.items.isEmpty {
            Text(empty).font(.subheadline).foregroundStyle(VaultColors.textSecondary)
        }
        if Int64(pages.items.count) < pages.total {
            Button("加载更多 · \(pages.items.count)/\(pages.total)") { Task { await loadMore() } }
                .disabled(pages.loading)
                .monospacedDigit()
        }
    }
}
