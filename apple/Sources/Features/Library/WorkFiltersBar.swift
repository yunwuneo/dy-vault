import DyVaultCore
import SwiftUI

struct WorkFiltersBar: View {
    @Environment(\.horizontalSizeClass) private var sizeClass
    let workspace: VaultWorkspace
    let destination: VaultDestination
    let availableWidth: CGFloat
    @Binding var filter: WorksFilter
    @Binding var authorName: String?
    @Binding var creatorName: String?
    let reset: () -> Void
    @State private var showAdvanced = false
    private var creatorPage: Bool { if case .creator = destination { true } else { false } }
    private var compact: Bool {
        #if os(iOS)
        sizeClass == .compact
        #else
        false
        #endif
    }

    private static let orderedSources: [WorkSourceFilter] = [
        .all, .like, .bookmark, .creator, .manualURL, .localImport,
    ]

    private var unavailable: Bool { destination == .unavailable }
    private var sourceOrderIssue: String? {
        filter.sourceOrderIssue(accounts: workspace.accounts.count, accountsLoaded: workspace.accountsLoaded)
    }

    var body: some View {
        VStack(alignment: .leading, spacing: compact ? 6 : 4) {
            if compact {
                horizontalFilters { compactSourceRow }
            } else if availableWidth >= 880 {
                horizontalFilters {
                    HStack(spacing: 10) { sourceRow; controls }
                }
            } else {
                horizontalFilters { sourceRow }
                horizontalFilters { controls }
            }
            if unavailable {
                horizontalFilters {
                    HStack(spacing: 8) {
                        ForEach(AvailabilityFilter.allCases.filter { $0 != .all && $0 != .active }, id: \.self) { reason in
                            if compact {
                                compactPill(reason.title, selected: filter.availability == reason, preserved: true) {
                                    filter.availability = reason
                                }
                            } else {
                                filterButton(reason.title, selected: filter.availability == reason, preserved: true) {
                                    filter.availability = reason
                                }
                            }
                        }
                    }
                }
            }
            activeFilters
        }
        .padding(.horizontal, availableWidth < 600 ? 12 : 20)
        .padding(.vertical, compact ? 4 : 5)
        .onChange(of: workspace.authorized) { _, authorized in
            if !authorized { showAdvanced = false }
        }
        .popover(isPresented: $showAdvanced, arrowEdge: .top) {
            AdvancedFilterSheet(filter: $filter, authorName: $authorName, creatorName: $creatorName,
                                workspace: workspace, fixedCreator: creatorPage)
                .presentationCompactAdaptation(.sheet)
        }
    }

    private func horizontalFilters<Content: View>(@ViewBuilder content: () -> Content) -> some View {
        ScrollView(.horizontal) { content().padding(.vertical, compact ? 2 : 3) }
            .scrollIndicators(.hidden)
            .fixedSize(horizontal: false, vertical: true)
    }

    private var compactSourceRow: some View {
        HStack(spacing: 8) {
            ForEach(Self.orderedSources, id: \.self) { source in
                compactPill(compactSourceTitle(source), selected: filter.source == source) {
                    selectSource(source)
                }
            }
            if destination == .library || unavailable {
                compactPill("已失效", icon: "shield.checkered", selected: unavailable, preserved: true) {
                    if unavailable { workspace.router.navigate(.library) }
                    else { workspace.router.navigate(.unavailable) }
                }
            }
        }
        .fixedSize(horizontal: true, vertical: false)
    }

    private func compactSourceTitle(_ source: WorkSourceFilter) -> String {
        switch source {
        case .all: "全部"
        case .like: "点赞"
        case .bookmark: "收藏"
        case .creator: "博主"
        case .manualURL: "手动"
        case .localImport: "本地"
        }
    }

    private func compactPill(_ title: String, icon: String? = nil, selected: Bool, preserved: Bool = false,
                             action: @escaping () -> Void) -> some View {
        Button(action: action) {
            HStack(spacing: 4) {
                if let icon { Image(systemName: icon).font(.caption2) }
                Text(title)
            }
            .font(.subheadline.weight(selected ? .semibold : .regular))
            .foregroundStyle(
                selected
                    ? (preserved ? VaultColors.preservedText : VaultColors.accentForeground)
                    : (preserved ? VaultColors.preservedText : VaultColors.textPrimary)
            )
            .padding(.horizontal, 13)
            .frame(minHeight: 34)
            .background(
                selected
                    ? (preserved ? VaultColors.preservedBg : VaultColors.accent)
                    : VaultColors.vaultCard,
                in: .capsule
            )
            .overlay {
                Capsule().strokeBorder(
                    selected
                        ? (preserved ? VaultColors.preservedBorder : Color.clear)
                        : VaultColors.borderSubtle,
                    lineWidth: 0.75
                )
            }
            .contentShape(.capsule)
        }
        .buttonStyle(.plain)
        .accessibilityAddTraits(selected ? [.isSelected] : [])
    }

    private var sourceRow: some View {
        VaultGlassGroup(spacing: 8) {
            HStack(spacing: 8) {
                if destination.inheritsAccountScope && workspace.showAccountContext && filter.source != .localImport {
                    Button {
                        workspace.router.sheet = .accounts
                    } label: {
                        Label(workspace.selectedAccount?.displayName ?? "全部账号", systemImage: "person.crop.circle")
                            .lineLimit(1).padding(.horizontal, 9).vaultHitTarget()
                    }
                    .buttonStyle(.plain)
                    .vaultGlass(in: .capsule, interactive: true)
                }
                ForEach(WorkSourceFilter.allCases, id: \.self) { source in
                    filterButton(source.title, selected: filter.source == source) { selectSource(source) }
                }
                if destination == .library || unavailable {
                    filterButton("已失效", icon: "shield.checkered", selected: unavailable, preserved: true) {
                        if unavailable { workspace.router.navigate(.library) }
                        else { workspace.router.navigate(.unavailable) }
                    }
                }
            }.fixedSize(horizontal: true, vertical: false)
        }
    }

    private var controls: some View {
        VaultGlassGroup(spacing: 8) {
            HStack(spacing: 8) {
                Menu {
                    Button("全部归档状态") { filter.archiveStatus = nil }
                    ForEach(ArchiveStatus.allCases, id: \.self) { status in
                        Button {
                            filter.archiveStatus = status
                        } label: {
                            Label(status.presentation.title, systemImage: filter.archiveStatus == status ? "checkmark" : status.presentation.icon)
                        }
                    }
                } label: {
                    chromeLabel(filter.archiveStatus?.presentation.title ?? "归档状态", "tray")
                }
                .accessibilityLabel("归档状态")
                .menuStyle(.borderlessButton)
                .vaultGlass(in: .capsule, interactive: true)
                Menu {
                    ForEach(WorkSort.allCases, id: \.self) { sort in
                        Button {
                            filter.sort = sort
                        } label: {
                            if sort == .sourceOrder, let sourceOrderIssue {
                                Text("\(sort.title) · \(sourceOrderIssue)")
                            } else if filter.sort == sort {
                                Label(sort.title, systemImage: "checkmark")
                            } else {
                                Text(sort.title)
                            }
                        }
                        .disabled(sort == .sourceOrder && sourceOrderIssue != nil)
                    }
                } label: {
                    chromeLabel(filter.sort.title, "arrow.up.arrow.down")
                }
                .accessibilityLabel("排序")
                .menuStyle(.borderlessButton)
                .vaultGlass(in: .capsule, interactive: true)
                Button {
                    showAdvanced = true
                } label: {
                    let count = filter.advancedFilterCount(creatorPage: creatorPage)
                    chromeLabel(count == 0 ? "筛选" : "筛选 · \(count)", "slider.horizontal.3").monospacedDigit()
                }
                .buttonStyle(.plain)
                .vaultGlass(in: .capsule, interactive: true)
            }.fixedSize()
        }
    }

    private func chromeLabel(_ title: String, _ icon: String) -> some View {
        Label(title, systemImage: icon).font(.subheadline).padding(.horizontal, 9).vaultHitTarget()
    }

    private func filterButton(_ title: String, icon: String? = nil, selected: Bool, preserved: Bool = false,
                              action: @escaping () -> Void) -> some View {
        Button(action: action) {
            Label {
                Text(title)
            } icon: {
                if let icon { Image(systemName: icon) }
            }
                .font(.subheadline.weight(selected ? .semibold : .regular))
                .foregroundStyle(preserved ? VaultColors.preservedText : VaultColors.textPrimary)
                .padding(.horizontal, 9).vaultHitTarget()
        }
        .buttonStyle(.plain)
        .vaultGlass(in: .capsule, tint: selected ? (preserved ? VaultColors.preservedDot.opacity(0.24) : VaultColors.accentSoft) : nil,
                    interactive: true, fallbackFill: selected ? (preserved ? VaultColors.preservedBg : VaultColors.accentSoft) : VaultColors.glassPillSolid)
        .accessibilityAddTraits(selected ? [.isSelected] : [])
    }

    private var activeFilters: some View {
        let chips = chips
        return Group {
            if !chips.isEmpty || filter.source != .all || filter.sort != destination.defaultWorksFilter.sort
                || (unavailable && filter.availability != .unavailable) {
                horizontalFilters {
                    HStack(spacing: 8) {
                        ForEach(chips) { chip in
                            Button(action: chip.clear) {
                                HStack(spacing: 5) {
                                    Text(chip.text).lineLimit(1)
                                    Image(systemName: "xmark").imageScale(.small)
                                }
                                .font(.caption).padding(.horizontal, 8).padding(.vertical, 5)
                                .foregroundStyle(chip.preserved ? VaultColors.preservedText : VaultColors.accentText)
                                .background(chip.preserved ? VaultColors.preservedBg : VaultColors.accentSoft, in: .capsule)
                                .vaultHitTarget()
                            }
                            .accessibilityLabel("移除\(chip.text)")
                            .buttonStyle(.plain)
                        }
                        Button("重置", action: reset).font(.caption).vaultHitTarget()
                    }.fixedSize(horizontal: true, vertical: false)
                }
            }
        }
    }

    private struct Chip: Identifiable {
        let id: String
        let text: String
        var preserved = false
        let clear: () -> Void
    }

    private var chips: [Chip] {
        var chips: [Chip] = []
        if !unavailable && filter.availability != .all {
            let availability = filter.availability
            chips.append(.init(id: "availability", text: availability == .unavailable ? "已失效" : availability.title,
                               preserved: availability != .active, clear: { filter.availability = .all }))
        }
        if let q = filter.q { chips.append(.init(id: "q", text: "搜索 · \(q)", clear: { filter.q = nil })) }
        if let status = filter.archiveStatus {
            chips.append(.init(id: "status", text: status.presentation.title, clear: { filter.archiveStatus = nil }))
        }
        if let type = filter.workType {
            chips.append(.init(id: "type", text: type.presentation.title, clear: { filter.workType = nil }))
        }
        if filter.codec != .all {
            chips.append(.init(id: "codec", text: filter.codec.title, clear: { filter.codec = .all }))
        }
        if filter.authorSecUID != nil {
            chips.append(.init(id: "author", text: authorName.map { "作者 · \($0)" } ?? "指定作者",
                               clear: { filter.authorSecUID = nil; authorName = nil }))
        }
        if filter.creatorID != nil && !creatorPage {
            chips.append(.init(id: "creator", text: creatorName.map { "博主 · \($0)" } ?? "指定博主",
                               clear: { filter.creatorID = nil; creatorName = nil }))
        }
        if let date = filter.publishedFrom {
            chips.append(.init(id: "from", text: "发布起日 \(date.formatted(date: .numeric, time: .omitted))",
                               clear: { filter.publishedFrom = nil }))
        }
        if let date = filter.publishedTo {
            chips.append(.init(id: "to", text: "发布止日 \(date.formatted(date: .numeric, time: .omitted))",
                               clear: { filter.publishedTo = nil }))
        }
        if !filter.includeRemovedRelations {
            chips.append(.init(id: "relations", text: "仅源列表仍存在", clear: { filter.includeRemovedRelations = true }))
        }
        return chips
    }

    private func selectSource(_ source: WorkSourceFilter) {
        var next = filter
        next.source = source
        if source == .localImport, next.accountID != nil, destination.inheritsAccountScope {
            workspace.chooseAccount(nil)
            next.accountID = nil
            workspace.router.notify("已切换至全部账号视角，显示本地导入作品。", tone: .neutral)
        }
        if next.sort == .sourceOrder,
           next.sourceOrderIssue(accounts: workspace.accounts.count, accountsLoaded: workspace.accountsLoaded) != nil {
            next.sort = unavailable ? .disappearedDesc : .firstSeenDesc
        }
        filter = next
    }
}
