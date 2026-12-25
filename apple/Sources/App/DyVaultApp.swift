import DyVaultCore
import SwiftUI
#if os(macOS)
import AppKit
#endif

@main
struct DyVaultApp: App {
    @AppStorage(ThemePreference.storageKey) private var theme = ThemePreference.defaultValue
    @State private var app = VaultAppState()
    @State private var startup = VaultStartup()

    var body: some Scene {
        WindowGroup(id: "vault") {
            VaultWindow(app: app, startup: startup)
                .preferredColorScheme(theme.colorScheme)
                .tint(VaultColors.accent)
                #if os(macOS)
                .onChange(of: theme, initial: true) { _, value in
                    NSApp.appearance = switch value {
                    case .system: nil
                    case .light: NSAppearance(named: .aqua)
                    case .dark: NSAppearance(named: .darkAqua)
                    }
                }
                #endif
        }
        #if os(macOS)
        .defaultSize(width: 1280, height: 820)
        .commands { VaultCommands() }
        #endif
    }
}

@MainActor @Observable
private final class VaultStartup {
    var ready = false
    var error: String?
    private var restoring = false
    @ObservationIgnored private var foregroundWindows: Set<UUID> = []
    @ObservationIgnored private var foregroundSessionID: UUID?
    @ObservationIgnored private var foreground = false
    #if os(macOS)
    @ObservationIgnored private var sleeping = false
    @ObservationIgnored private var sleepObservers: [NSObjectProtocol] = []
    #endif

    func restore(_ app: VaultAppState) async {
        guard !restoring, !ready else { return }
        restoring = true
        error = nil
        defer { restoring = false }
        #if os(macOS)
        installSleepObservers(app)
        #endif
        do {
            try await app.restore()
            ready = true
        } catch {
            self.error = vaultErrorMessage(error)
        }
    }

    func setWindow(_ id: UUID, active: Bool, app: VaultAppState) {
        if active { foregroundWindows.insert(id) } else { foregroundWindows.remove(id) }
        updateForeground(app)
    }

    private func updateForeground(_ app: VaultAppState, immediate: Bool = false, resync: Bool = false) {
        let active = !foregroundWindows.isEmpty
        #if os(macOS)
        let next = active && !sleeping
        #else
        let next = active
        #endif
        let session = app.session
        let sessionID = session?.sessionInstanceID
        let changed = foreground != next || foregroundSessionID != sessionID
        guard changed || immediate || resync else { return }
        foreground = next
        foregroundSessionID = sessionID
        Task {
            guard let session, app.session === session, foreground == next else { return }
            if changed || immediate { await session.setForeground(next, grace: immediate ? .zero : .seconds(5)) }
            if resync && next && foreground { await session.invalidations.invalidateNow([.resync]) }
        }
    }

    #if os(macOS)
    private func installSleepObservers(_ app: VaultAppState) {
        guard sleepObservers.isEmpty else { return }
        let center = NSWorkspace.shared.notificationCenter
        sleepObservers.append(center.addObserver(forName: NSWorkspace.willSleepNotification, object: nil, queue: .main) { [weak self] _ in
            Task { @MainActor in
                self?.sleeping = true
                self?.updateForeground(app, immediate: true)
            }
        })
        sleepObservers.append(center.addObserver(forName: NSWorkspace.didWakeNotification, object: nil, queue: .main) { [weak self] _ in
            Task { @MainActor in
                self?.sleeping = false
                self?.updateForeground(app, resync: true)
            }
        })
    }
    #endif
}

private struct VaultWindow: View {
    @Environment(\.scenePhase) private var scenePhase
    @State private var router = VaultRouter()
    @State private var windowID = UUID()
    let app: VaultAppState
    let startup: VaultStartup

    var body: some View {
        RootShellView(app: app, router: router, ready: startup.ready, startupError: startup.error,
                      retryStartup: { Task { await startup.restore(app) } })
            .task { await startup.restore(app) }
            .onChange(of: LifecycleState(phase: scenePhase, session: app.session?.sessionInstanceID), initial: true) { _, lifecycle in
                startup.setWindow(windowID, active: lifecycle.phase == .active, app: app)
            }
            .onDisappear { startup.setWindow(windowID, active: false, app: app) }
            #if os(macOS)
            .frame(minWidth: 480, minHeight: 360)
            #endif
    }

    private struct LifecycleState: Equatable {
        let phase: ScenePhase
        let session: UUID?
    }
}
