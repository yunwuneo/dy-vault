import DyVaultCore
import SwiftUI

enum VaultDestination: Hashable, Identifiable {
    case dashboard, library, unavailable, collections, creators, imports, jobs, settings
    case collection(RecordID), creator(RecordID)

    static let primary: [Self] = [.dashboard, .library, .unavailable, .collections, .creators, .imports, .jobs, .settings]
    var id: Self { self }

    var title: String {
        switch self {
        case .dashboard: "概览"
        case .library: "作品库"
        case .unavailable: "已失效"
        case .collections, .collection: "收藏夹"
        case .creators, .creator: "博主"
        case .imports: "本地导入"
        case .jobs: "同步任务"
        case .settings: "设置"
        }
    }

    var icon: String {
        switch self {
        case .dashboard: "square.grid.2x2"
        case .library: "play.square.stack"
        case .unavailable: "shield.checkered"
        case .collections, .collection: "folder"
        case .creators, .creator: "person.crop.rectangle.stack"
        case .imports: "square.and.arrow.down"
        case .jobs: "arrow.trianglehead.2.clockwise"
        case .settings: "gearshape"
        }
    }

    var inheritsAccountScope: Bool {
        switch self {
        case .settings, .imports, .collection, .creator: false
        default: true
        }
    }
}

enum VaultSheet: String, Identifiable {
    case ingest, addCreator, servers, events, accounts, workDetail, immersive
    var id: Self { self }
}

enum JobRoute: Equatable {
    case triggerCreator(accountID: RecordID, creatorID: RecordID)
    case overview, activeDownloads, attentionDownloads, history(RecordID), events
}

enum StorageSettingsAnchor: Hashable, Sendable { case overview, migration }

struct ImportPreset: Equatable {
    var targetMode: ImportTargetMode = .creator
    var strategy: ImportCreatorStrategy = .singleCreator
    let accountID: RecordID
    let creatorID: RecordID
    var creatorName: String?
}

struct CreatorBindRequest: Equatable {
    let id: RecordID
    let text: String?
}

enum SettingsRoute: Hashable, Identifiable {
    case account(RecordID), credentials(RecordID), newAccount, section(SettingsSection)
    case storage(StorageSettingsAnchor = .overview)
    var id: Self { self }
}

struct VaultToast: Identifiable, Equatable {
    let id = UUID()
    let message: String
    let tone: StatusTone
}

enum VaultWorkPresentation: Identifiable {
    case workDetail(id: RecordID, seed: FeedSeed?)
    case immersive(seed: FeedSeed)

    var id: String {
        switch self {
        case .workDetail(let id, _): "detail-\(id)"
        case .immersive(let seed): "feed-\(seed.anchorWorkID)"
        }
    }

    var sheet: VaultSheet {
        switch self {
        case .workDetail: .workDetail
        case .immersive: .immersive
        }
    }
}

@MainActor @Observable
final class VaultRouter {
    #if os(iOS)
    private(set) var destination: VaultDestination = .library
    #else
    private(set) var destination: VaultDestination = .dashboard
    #endif
    private(set) var libraryFilter = WorksFilter()
    var libraryAuthorName: String?
    var libraryCreatorName: String?
    var creatorBindRequest: CreatorBindRequest?
    var importPreset: ImportPreset?
    var ingestPrefill: String?
    private(set) var jobRoute: JobRoute = .overview
    private(set) var jobRequest = 0
    private(set) var settingsRequest = 0
    private(set) var navigationRequest = 0
    private(set) var creatorReplacement: (from: RecordID, to: RecordID)?
    var settingsRoute: SettingsRoute?
    var passwordLoginRequested = false
    var sheet: VaultSheet?
    var workPresentation: VaultWorkPresentation?
    private var afterSheetDismissal: (() -> Void)?
    var workID: RecordID?
    var detailSeed: FeedSeed?
    var feedSeed: FeedSeed?
    var feedReturn: FeedSeed?
    var feedRequest = 0
    var unreadEventsOnly = true
    var searchText = ""
    var searchRequest = 0
    var refreshRequest = 0
    var sidebarVisibility: NavigationSplitViewVisibility = .all
    var toast: VaultToast?
    var isImportUploading = false
    var sheetDismissDisabled = false
    var pendingNavigation: (() -> Void)?
    var uploadWarning = ""
    var cancelUpload: (() async -> Void)?

    func navigate(_ destination: VaultDestination) {
        guard destination != self.destination else { return }
        allowLeavingImport {
            self.destination = destination
            self.searchText = ""
            self.libraryFilter = destination.defaultWorksFilter
            self.libraryAuthorName = nil
            self.libraryCreatorName = nil
            self.creatorBindRequest = nil
            self.settingsRoute = nil
            self.feedReturn = nil
            self.jobRoute = .overview
            self.navigationRequest += 1
        }
    }

    func syncPoppedDestination(_ destination: VaultDestination) {
        self.destination = destination
        switch destination {
        case .collection(let id):
            if self.libraryFilter.collectionID != id {
                self.libraryFilter = destination.defaultWorksFilter
            }
            self.libraryFilter.collectionID = id
            self.libraryFilter.accountID = nil
        case .unavailable:
            if [.all, .active].contains(self.libraryFilter.availability) {
                self.libraryFilter = destination.defaultWorksFilter
            }
        case .creator(let id):
            if self.libraryFilter.creatorID != id {
                self.libraryFilter = destination.defaultWorksFilter
            }
            self.libraryFilter.creatorID = id
            self.libraryFilter.accountID = nil
        case .jobs:
            self.jobRoute = .overview
        default:
            break
        }
        if destination != .settings { self.settingsRoute = nil }
    }

    func clearCreatorReplacement() {
        creatorReplacement = nil
    }

    func finishIngest(_ action: @escaping () -> Void) {
        afterClosingSheet(action)
    }

    func afterClosingSheet(_ action: @escaping () -> Void) {
        afterSheetDismissal = action
        sheet = nil
    }

    func completeSheetDismissal() {
        let action = afterSheetDismissal
        afterSheetDismissal = nil
        action?()
    }

    func openCollection(_ id: RecordID) {
        allowLeavingImport {
            self.destination = .collection(id)
            self.searchText = ""
            self.libraryFilter = VaultDestination.collection(id).defaultWorksFilter
            self.libraryAuthorName = nil
            self.libraryCreatorName = nil
            self.creatorBindRequest = nil
            self.settingsRoute = nil
            self.feedReturn = nil
            self.jobRoute = .overview
            self.navigationRequest += 1
        }
    }

    func openCreator(_ id: RecordID, openBind: Bool = false, initialBindText: String? = nil) {
        allowLeavingImport {
            self.destination = .creator(id)
            self.searchText = ""
            self.libraryFilter = VaultDestination.creator(id).defaultWorksFilter
            self.libraryAuthorName = nil
            self.libraryCreatorName = nil
            self.settingsRoute = nil
            self.feedReturn = nil
            self.jobRoute = .overview
            self.creatorBindRequest = openBind ? .init(id: id, text: initialBindText) : nil
            self.navigationRequest += 1
        }
    }

    func replaceWithCreator(from sourceID: RecordID, to targetID: RecordID) {
        creatorBindRequest = nil
        creatorReplacement = (from: sourceID, to: targetID)
        destination = .creator(targetID)
        libraryFilter = VaultDestination.creator(targetID).defaultWorksFilter
        libraryAuthorName = nil
        libraryCreatorName = nil
        navigationRequest += 1
    }

    func openIngest(prefill: String? = nil) {
        ingestPrefill = prefill
        sheet = .ingest
    }

    func openImport(preset: ImportPreset) {
        allowLeavingImport {
            self.importPreset = preset
            if self.destination == .imports {
                self.navigationRequest += 1
            } else {
                self.navigate(.imports)
            }
        }
    }

    func clearCreatorFilterForAccountChange() {
        if case .creator = destination { return }
        guard libraryFilter.creatorID != nil else { return }
        libraryFilter.creatorID = nil
        libraryCreatorName = nil
        notify("已清除与当前账号不匹配的博主筛选", tone: .warn)
    }

    func openLibrary(search: String? = nil, source: WorkSourceFilter = .all, archive: ArchiveStatus? = nil,
                     availability: AvailabilityFilter = .all, type: WorkType? = nil,
                     author: String? = nil, authorName: String? = nil, topic: String? = nil, collection: RecordID? = nil) {
        allowLeavingImport {
            let destination: VaultDestination = if let collection { .collection(collection) }
                else { availability == .all || availability == .active ? .library : .unavailable }
            var filter = destination.defaultWorksFilter
            filter.q = search ?? topic.map { "#\($0)" }
            filter.source = source
            filter.archiveStatus = archive
            if availability != .all { filter.availability = availability }
            filter.workType = type
            filter.authorSecUID = author
            filter.collectionID = collection
            self.libraryFilter = filter
            self.libraryAuthorName = author == nil ? nil : authorName
            self.libraryCreatorName = nil
            self.searchText = filter.q ?? ""
            self.feedReturn = nil
            self.destination = destination
            self.navigationRequest += 1
        }
    }

    func applySearch() {
        let value = searchText.trimmingCharacters(in: .whitespacesAndNewlines)
        let query = value.isEmpty ? nil : value
        switch destination {
        case .library, .unavailable, .collection, .creator: libraryFilter.q = query
        default: if let query { openLibrary(search: query) }
        }
    }

    func worksFilter(accountID: RecordID?) -> WorksFilter {
        var filter = libraryFilter
        if destination.inheritsAccountScope && filter.source != .localImport { filter.accountID = accountID }
        return filter
    }

    func updateLibraryFilter(_ filter: WorksFilter) {
        var filter = filter
        filter.accountID = nil
        if destination == .unavailable && [.all, .active].contains(filter.availability) {
            filter.availability = .unavailable
        }
        if filter.sort != .random {
            filter.randomSeed = nil
        }
        libraryFilter = filter
        if filter.creatorID == nil { libraryCreatorName = nil }
        if filter.authorSecUID == nil { libraryAuthorName = nil }
        searchText = filter.q ?? ""
        feedReturn = nil
    }

    func focusSearch() {
        guard sheet == nil else { return }
        if destination != .library && destination != .unavailable {
            switch destination {
            case .collection, .creator: break
            default: navigate(.library)
            }
        }
        searchRequest += 1
    }

    func openJobs(_ route: JobRoute) {
        allowLeavingImport {
            self.destination = .jobs
            self.settingsRoute = nil
            self.jobRoute = route
            self.jobRequest += 1
        }
    }

    func openEvents(unreadOnly: Bool = true) {
        unreadEventsOnly = unreadOnly
        openJobs(.events)
    }

    func openPasswordLogin() {
        allowLeavingImport(serverChange: true) {
            self.passwordLoginRequested = true
            self.sheet = .servers
        }
    }

    func openSettings(_ route: SettingsRoute) {
        allowLeavingImport {
            self.sheet = nil
            self.destination = .settings
            self.settingsRoute = route
            self.settingsRequest += 1
        }
    }

    func showWork(_ id: RecordID, seed: FeedSeed? = nil) {
        workID = id
        detailSeed = seed
        sheet = .workDetail
        workPresentation = .workDetail(id: id, seed: seed)
    }

    func showFeed(_ seed: FeedSeed) {
        feedSeed = seed
        feedReturn = nil
        sheet = .immersive
        workPresentation = .immersive(seed: seed)
    }

    func closeWorkPresentation() {
        if sheet == .workDetail || sheet == .immersive { sheet = nil }
        workPresentation = nil
        detailSeed = nil
        workID = nil
        feedSeed = nil
    }

    func closeCurrentContent() {
        guard !sheetDismissDisabled, sheet != .servers else { return }
        if sheet == .workDetail || sheet == .immersive || workPresentation != nil {
            closeWorkPresentation()
        } else {
            sheet = nil
            settingsRoute = nil
        }
    }

    func reset() {
        #if os(iOS)
        destination = .library
        #else
        destination = .dashboard
        #endif
        libraryFilter = .init()
        libraryAuthorName = nil
        libraryCreatorName = nil
        creatorBindRequest = nil
        importPreset = nil
        ingestPrefill = nil
        jobRoute = .overview
        settingsRoute = nil
        passwordLoginRequested = false
        afterSheetDismissal = nil
        sheet = nil
        workPresentation = nil
        workID = nil
        detailSeed = nil
        feedSeed = nil
        feedReturn = nil
        searchText = ""
        toast = nil
        isImportUploading = false
        sheetDismissDisabled = false
        pendingNavigation = nil
        cancelUpload = nil
    }

    func notify(_ message: String, tone: StatusTone = .ok) {
        toast = VaultToast(message: message, tone: tone)
    }

    func allowLeavingImport(serverChange: Bool = false, _ action: @escaping () -> Void) {
        guard isImportUploading else { action(); return }
        uploadWarning = serverChange
            ? "上传尚未结束。切换服务器会中断上传，确定继续吗？"
            : "上传尚未结束。离开本地导入会中断上传，确定离开吗？"
        pendingNavigation = action
    }

    func confirmLeavingImport() {
        let action = pendingNavigation
        pendingNavigation = nil
        Task {
            await cancelUpload?()
            action?()
        }
    }
}
