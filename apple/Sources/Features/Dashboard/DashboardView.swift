import DyVaultCore
import SwiftUI

struct DashboardView: View {
    @Environment(\.dynamicTypeSize) private var dynamicType
    @AppStorage("dy_vault_dashboard_days") private var days = 14
    @State private var response: DashboardResponse?
    @State private var error: String?
    @State private var loading = true
    @State private var requestID = UUID()
    @State private var width: CGFloat = 0
    let workspace: VaultWorkspace

    private struct Query: Hashable {
        let accountID: RecordID?
        let days: Int
    }

    private var query: Query { .init(accountID: workspace.session.selectedAccountID, days: days == 30 ? 30 : 14) }
    private var scopedResponse: DashboardResponse? {
        guard let response, response.accountID == query.accountID else { return nil }
        return response
    }

    private var columns: Int { width >= 680 && !dynamicType.isAccessibilitySize ? 2 : 1 }
    private var primaryWeight: CGFloat { width >= 960 ? 7 : 6 }
    private var secondaryWeight: CGFloat { 12 - primaryWeight }

    var body: some View {
        ScrollView {
            LazyVStack(spacing: VaultSpacing.lg) {
                GlobalBannersView(workspace: workspace)
                if let error {
                    VaultNotice(status: .init(error, .danger, "exclamationmark.circle")) {
                        Button("重试") { Task { await load(query) } }
                    }
                }
                if let data = scopedResponse {
                    if columns == 2 {
                        DashboardPair(firstWeight: primaryWeight) {
                            DashboardHeroCard(data: data, workspace: workspace)
                            DashboardArchiveStatusCard(data: data, workspace: workspace)
                        }
                        DashboardPair(firstWeight: primaryWeight) {
                            DashboardTrendCard(trend: data.trend, days: $days, loading: loading)
                            DashboardStorageCard(storage: data.storage, codecs: data.distributions.byCodec, workspace: workspace)
                        }
                        DashboardPair(firstWeight: secondaryWeight) {
                            DashboardDistributionCard(distributions: data.distributions, workspace: workspace)
                            DashboardActivityCard(jobs: data.recentJobs, workspace: workspace)
                        }
                    } else {
                        DashboardHeroCard(data: data, workspace: workspace)
                        DashboardArchiveStatusCard(data: data, workspace: workspace)
                        DashboardTrendCard(trend: data.trend, days: $days, loading: loading)
                        DashboardStorageCard(storage: data.storage, codecs: data.distributions.byCodec, workspace: workspace)
                        DashboardActivityCard(jobs: data.recentJobs, workspace: workspace)
                        DashboardDistributionCard(distributions: data.distributions, workspace: workspace)
                    }
                } else if loading {
                    Group {
                        if columns == 2 {
                            DashboardPair(firstWeight: primaryWeight) {
                                DashboardSkeletonCard()
                                DashboardSkeletonCard()
                            }
                        } else {
                            DashboardSkeletonCard()
                            DashboardSkeletonCard()
                        }
                    }
                    .accessibilityElement(children: .ignore)
                    .accessibilityLabel("正在加载概览")
                }
            }
            .frame(maxWidth: 1420)
            .padding(.horizontal, columns == 1 ? VaultSpacing.lg : VaultSpacing.xl)
            .padding(.vertical, VaultSpacing.lg)
            .frame(maxWidth: .infinity)
        }
        .onGeometryChange(for: CGFloat.self) { $0.size.width - 2 * VaultSpacing.xl } action: { width = $0 }
        .refreshable { await load(query) }
        .task(id: query) {
            let currentQuery = query
            error = nil
            let updates = await workspace.session.invalidations.updates()
            await load(currentQuery)
            for await topics in updates {
                guard !Task.isCancelled else { return }
                if !topics.isDisjoint(with: [.stats, .jobs, .downloads, .resync, .accounts, .storage]) {
                    await load(currentQuery)
                }
            }
        }
    }

    private func load(_ query: Query) async {
        let token = UUID()
        requestID = token
        loading = true
        defer { if token == requestID { loading = false } }
        do {
            let result = try await workspace.session.api.dashboard(accountID: query.accountID, days: query.days, includeCreatorScopes: true)
            guard token == requestID, !Task.isCancelled, query == self.query else { return }
            response = result
            error = nil
        } catch {
            guard token == requestID, !Task.isCancelled, query == self.query,
                  workspace.session.authState == .authenticated else { return }
            self.error = vaultErrorMessage(error)
        }
    }
}

private struct DashboardPair: Layout {
    let firstWeight: CGFloat
    private let spacing = VaultSpacing.lg

    func sizeThatFits(proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) -> CGSize {
        guard subviews.count == 2 else { return .zero }
        let ideal = subviews.reduce(CGFloat.zero) { $0 + $1.sizeThatFits(.unspecified).width } + spacing
        let width = proposal.width ?? ideal
        let widths = columnWidths(width)
        let height = max(
            subviews[0].sizeThatFits(.init(width: widths.first, height: nil)).height,
            subviews[1].sizeThatFits(.init(width: widths.second, height: nil)).height
        )
        return CGSize(width: width, height: height)
    }

    func placeSubviews(in bounds: CGRect, proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) {
        guard subviews.count == 2 else { return }
        let widths = columnWidths(bounds.width)
        subviews[0].place(at: bounds.origin, anchor: .topLeading, proposal: .init(width: widths.first, height: bounds.height))
        subviews[1].place(at: .init(x: bounds.minX + widths.first + spacing, y: bounds.minY),
                          anchor: .topLeading, proposal: .init(width: widths.second, height: bounds.height))
    }

    private func columnWidths(_ width: CGFloat) -> (first: CGFloat, second: CGFloat) {
        let available = max(0, width - spacing)
        let first = available * firstWeight / 12
        return (first, available - first)
    }
}

struct DashboardCard<Header: View, Content: View>: View {
    let title: String
    @ViewBuilder var header: Header
    @ViewBuilder var content: Content

    var body: some View {
        VStack(alignment: .leading, spacing: VaultSpacing.lg) {
            ViewThatFits(in: .horizontal) {
                HStack(alignment: .firstTextBaseline) {
                    heading
                    Spacer(minLength: VaultSpacing.sm)
                    header
                }
                VStack(alignment: .leading, spacing: VaultSpacing.sm) {
                    heading
                    header
                }
            }
            content
        }
        .padding(VaultSpacing.xl)
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
        .vaultCard()
    }

    private var heading: some View {
        Text(title).font(.headline).accessibilityAddTraits(.isHeader)
    }
}

extension DashboardCard where Header == EmptyView {
    init(_ title: String, @ViewBuilder content: () -> Content) {
        self.init(title: title, header: { EmptyView() }, content: content)
    }
}

struct QuickSyncControl: View {
    let workspace: VaultWorkspace
    var iconOnly = false

    private var targets: [AccountView] { workspace.scopedAccounts.filter { !$0.isArchived } }

    var body: some View {
        if targets.count > 1 {
            Menu {
                ForEach(targets) { account in
                    Button(account.displayName) { workspace.sync([account]) }
                        .disabled(!workspace.canSync(account))
                }
                let ready = targets.filter(workspace.canSync)
                Button("同步全部可用账号（\(ready.count)）") { workspace.sync(ready) }
                    .disabled(ready.isEmpty)
            } label: {
                label
            }
            .disabled(workspace.mutationPending || workspace.writePause != nil)
        } else {
            Button {
                if let account = targets.first { workspace.sync([account]) }
            } label: {
                label
            }
            .disabled(workspace.mutationPending || !(targets.first.map(workspace.canSync) ?? false))
        }
    }

    private var label: some View {
        Label {
            if !iconOnly { Text("立即同步") }
        } icon: {
            Image(systemName: "arrow.trianglehead.2.clockwise")
                .accessibilityLabel(iconOnly ? "立即同步" : "")
        }
        .font(.caption.weight(.semibold))
        .vaultHitTarget()
    }
}
