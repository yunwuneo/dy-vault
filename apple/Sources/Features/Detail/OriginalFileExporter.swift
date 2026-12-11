import DyVaultCore
import SwiftUI
#if os(iOS)
import UIKit
#elseif os(macOS)
import AppKit
#endif

struct OriginalFileExporter: View {
    let session: VaultSession
    let asset: AssetView
    let awemeID: String
    var title = "导出原文件"
    var iconOnly = false
    var openExternally = false
    @State private var transferring = false
    @State private var progress: DownloadFileProgress?
    @State private var exported: ExportedFile?
    @State private var issue: String?

    var body: some View {
        Group {
            if transferring {
                Button { transferring = false } label: {
                    Image(systemName: "xmark.circle").vaultHitTarget()
                }
                    .accessibilityLabel("取消导出")
                    .overlay(alignment: .bottom) {
                        if let progress, let total = progress.total, total > 0 {
                            ProgressView(value: VaultFormat.ratio(progress.received, total))
                                .accessibilityLabel("导出进度")
                        } else { ProgressView().controlSize(.mini).allowsHitTesting(false) }
                    }
            } else {
                if iconOnly {
                    Button { transferring = true } label: {
                        Image(systemName: "square.and.arrow.up").vaultHitTarget()
                    }
                    .accessibilityLabel(title)
                } else {
                    Button(title, systemImage: openExternally ? "arrow.up.right.square" : "square.and.arrow.up") {
                        transferring = true
                    }
                }
            }
        }
        .disabled(asset.status != .ready || asset.downloadURL == nil)
        .task(id: transferring) {
            guard transferring else { return }
            progress = nil
            do {
                for try await update in session.mediaDownloads.transfer(asset, awemeID: awemeID) {
                    try Task.checkCancellation()
                    switch update {
                    case .progress(let value): progress = value
                    case .finished(let url):
                        #if os(macOS)
                        if openExternally {
                            if !NSWorkspace.shared.open(url) { issue = "找不到可打开此文件的应用。" }
                            continue
                        }
                        #endif
                        exported = .init(url: url)
                    }
                }
            } catch {
                if !Task.isCancelled { issue = vaultErrorMessage(error) }
            }
            if !Task.isCancelled { transferring = false }
        }
        .sheet(item: $exported) { file in
            #if os(iOS)
            OriginalActivitySheet(url: file.url)
                .presentationDetents([.medium, .large])
            #elseif os(macOS)
            MacOriginalFileActions(file: file.url)
            #endif
        }
        .alert("无法导出原文件", isPresented: Binding(get: { issue != nil }, set: { if !$0 { issue = nil } })) {
            Button("确定", role: .cancel) {}
        } message: { Text(issue ?? "") }
    }

    private struct ExportedFile: Identifiable {
        let url: URL
        var id: URL { url }
    }
}

#if os(iOS)
private struct OriginalActivitySheet: UIViewControllerRepresentable {
    let url: URL

    func makeUIViewController(context: Context) -> UIActivityViewController {
        UIActivityViewController(activityItems: [url], applicationActivities: nil)
    }

    func updateUIViewController(_ controller: UIActivityViewController, context: Context) {}
}
#elseif os(macOS)
private struct MacOriginalFileActions: View {
    @Environment(\.dismiss) private var dismiss
    let file: URL
    @State private var issue: String?
    @State private var saving = false

    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            Label(file.lastPathComponent, systemImage: "doc").font(.headline)
            if let issue { VaultNotice(issue) }
            HStack {
                Button("另存为…", systemImage: "arrow.down.to.line", action: save)
                    .buttonStyle(.borderedProminent).disabled(saving)
                ShareLink(item: file)
                Button("在外部应用中打开") { NSWorkspace.shared.open(file) }
                Button("完成") { dismiss() }.keyboardShortcut(.cancelAction)
            }
        }
        .padding(22)
        .frame(minWidth: 420)
    }

    private func save() {
        let panel = NSSavePanel()
        panel.nameFieldStringValue = file.lastPathComponent
        panel.canCreateDirectories = true
        saving = true
        Task { @MainActor in
            defer { saving = false }
            guard await panel.begin() == .OK, let output = panel.url else { return }
            do {
                let source = file
                try await Task.detached(priority: .utility) {
                    let manager = FileManager.default
                    if manager.fileExists(atPath: output.path) {
                        let folder = try manager.url(for: .itemReplacementDirectory, in: .userDomainMask,
                                                     appropriateFor: output, create: true)
                        defer { try? manager.removeItem(at: folder) }
                        let staged = folder.appending(path: output.lastPathComponent)
                        try manager.copyItem(at: source, to: staged)
                        _ = try manager.replaceItemAt(output, withItemAt: staged)
                    } else {
                        try manager.copyItem(at: source, to: output)
                    }
                }.value
                dismiss()
            } catch { issue = vaultErrorMessage(error) }
        }
    }
}
#endif
