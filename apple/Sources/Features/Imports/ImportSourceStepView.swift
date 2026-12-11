import DyVaultCore
import SwiftUI
import UniformTypeIdentifiers
#if os(iOS)
import AVFoundation
import CoreTransferable
import ImageIO
import Photos
import PhotosUI
#endif

struct ImportSourceStepView: View {
    let model: ImportWorkbench
    let config: ImportConfigView
    @State private var directoryMode = false
    @State private var showingPicker = false
    @State private var pickingFolders = false
    @State private var inspecting = false
    @State private var inspectionTask: Task<Void, Never>?
    @State private var selection: [ImportLocalFile] = []
    @State private var ignoredCount = 0
    @State private var subpath = ""
    @State private var browsePath = ""
    @State private var directories: ImportDirectoriesView?
    @State private var directoryIssue: String?
    @State private var loadingDirectories = false
    @State private var browseRevision = 0
    @State private var recursive = true
    @State private var note = ""
    #if os(iOS)
    @State private var photos: [PhotosPickerItem] = []
    #elseif os(macOS)
    @State private var dropTargeted = false
    #endif

    private var limits: MultipartFileBuilder.Limits { .init(config: config) }
    private var uploadable: [ImportLocalFile] { selection.filter { $0.warning(config: config) == nil } }
    private var total: Int64 {
        uploadable.reduce(0) { total, file in
            file.bytes <= Int64.max - total ? total + file.bytes : Int64.max
        }
    }
    private var exceedsBatch: Bool { uploadable.count > limits.batchFiles || total > limits.batchBytes }
    private var validNote: Bool { note.unicodeScalars.count <= 1_024 }
    private var batchNote: String? {
        let value = note.trimmingCharacters(in: .whitespacesAndNewlines)
        return value.isEmpty ? nil : value
    }
    private var validSubpath: Bool {
        subpath.isEmpty || (!subpath.hasPrefix("/") && (try? MultipartFileBuilder.normalizedPath(subpath)) != nil)
    }

    private var validTarget: Bool {
        model.target.isValid(accounts: model.workspace.accounts, directory: directoryMode, recursive: recursive)
    }

    private var forecastsCreators: Bool { model.target.mode == .creator && model.target.strategy == .autoDir }

    var body: some View {
        @Bindable var model = model
        VStack(alignment: .leading, spacing: 12) {
            Picker("导入来源", selection: $directoryMode) {
                Text("上传文件 / 文件夹").tag(false)
                Text("扫描服务器目录").tag(true)
            }.pickerStyle(.segmented)
            ImportTargetConfigCard(workspace: model.workspace, draft: $model.target, directory: directoryMode)
            if directoryMode { directorySource } else { uploadSource }
        }
        .disabled(model.busy)
        .fileImporter(isPresented: $showingPicker, allowedContentTypes: pickingFolders ? [.folder] : [.item],
                      allowsMultipleSelection: true) { result in
            switch result {
            case .success(let urls): inspect(urls.map { ImportFileAccess(url: $0) })
            case .failure(let error): model.issue = vaultErrorMessage(error)
            }
        }
        .task(id: DirectoryRequest(enabled: directoryMode && config.directoryScanEnabled, path: browsePath, revision: browseRevision)) {
            if directoryMode && config.directoryScanEnabled { await browse() }
        }
        #if os(iOS)
        .onChange(of: photos) { _, items in
            guard !items.isEmpty else { return }
            photos = []
            exportPhotos(items)
        }
        #endif
        .onDisappear { inspectionTask?.cancel() }
    }

    private var uploadSource: some View {
        VStack(alignment: .leading, spacing: 12) {
            #if os(macOS)
            VStack(spacing: 8) {
                Image(systemName: "tray.and.arrow.down").font(.largeTitle.weight(.light))
                    .foregroundStyle(VaultColors.accentText)
                Text("拖入文件或文件夹").font(.headline)
                pickerButtons
            }
            .frame(maxWidth: .infinity, minHeight: 168)
            .background(dropTargeted ? VaultColors.accentSoft : VaultColors.surfaceSubtle, in: .rect(cornerRadius: 16))
            .overlay(RoundedRectangle(cornerRadius: 16).strokeBorder(
                dropTargeted ? VaultColors.accent : VaultColors.borderStrong,
                style: .init(lineWidth: 1, dash: dropTargeted ? [] : [5, 4])
            ).allowsHitTesting(false))
            .onDrop(of: [.fileURL], isTargeted: $dropTargeted, perform: receiveDrop)
            #else
            pickerButtons
            #endif
            if inspecting { ProgressView("正在读取所选文件").controlSize(.small) }
            Text("单文件 ≤ \(config.maxUploadFileMB.formatted()) MiB · 单批 ≤ \(config.maxUploadFiles.formatted()) 个 / \(config.maxUploadBatchMB.formatted()) MiB")
                .vaultNumber(.caption)
            Text("支持 \(config.supportedExtensions.sorted().joined(separator: "、"))")
                .font(.caption).foregroundStyle(.secondary)
            if ignoredCount > 0 {
                Text("已过滤 \(ignoredCount.formatted()) 项系统杂项、重复路径或链接。")
                    .vaultNumber(.caption).foregroundStyle(.secondary)
            }
            selectionWarnings
            if !selection.isEmpty { fileList }
            if forecastsCreators && !uploadable.isEmpty {
                ImportCreatorForecastView(api: model.api, source: .upload(uploadable.map(\.upload.relativePath))) {
                    model.target.strategy = .singleCreator
                }
            }
            noteField
            Button("上传并智能识别 (\(uploadable.count))", systemImage: "arrow.up.circle") {
                model.startUpload(uploadable, note: batchNote, options: model.target.options)
            }.buttonStyle(.borderedProminent).disabled(inspecting || exceedsBatch || uploadable.isEmpty || !validNote || !validTarget || model.writesDisabled)
        }
        .frame(maxWidth: .infinity, alignment: .leading).padding(14).vaultCard()
    }

    private var pickerButtons: some View {
        ViewThatFits(in: .horizontal) {
            HStack { pickFiles; pickFolders; photoPicker }.fixedSize(horizontal: true, vertical: false)
            VStack(alignment: .leading) { pickFiles; pickFolders; photoPicker }
        }.disabled(inspecting)
    }

    private var pickFiles: some View {
        Button("选择文件", systemImage: "doc.badge.plus") { pickingFolders = false; showingPicker = true }
            .buttonStyle(.bordered)
    }

    private var pickFolders: some View {
        Button("选择文件夹", systemImage: "folder.badge.plus") { pickingFolders = true; showingPicker = true }
            .buttonStyle(.bordered)
    }

    @ViewBuilder private var photoPicker: some View {
        #if os(iOS)
        PhotosPicker(selection: $photos, maxSelectionCount: Int(clamping: max(1, config.maxUploadFiles)),
                     matching: .any(of: [.images, .videos]), preferredItemEncoding: .current) {
            Label("从相册选取", systemImage: "photo.on.rectangle")
        }.buttonStyle(.bordered)
        #endif
    }

    @ViewBuilder private var selectionWarnings: some View {
        if selection.contains(where: { $0.warning(config: config) != nil }) || exceedsBatch {
            VStack(alignment: .leading, spacing: 6) {
                if exceedsBatch {
                    Label("可上传文件超出批次配额，请移除部分文件。", systemImage: "exclamationmark.triangle")
                }
                if selection.contains(where: { $0.warning(config: config) == .unsupported }) {
                    Text("扩展名不受支持的文件将忽略。HEIC / HEIF 可另存为 JPEG 后导入。")
                }
                ViewThatFits(in: .horizontal) {
                    HStack { removalActions }.fixedSize(horizontal: true, vertical: false)
                    VStack(alignment: .leading) { removalActions }
                }
            }.font(.caption).foregroundStyle(VaultColors.warnText)
        }
    }

    @ViewBuilder private var removalActions: some View {
        if selection.contains(where: { $0.warning(config: config) == .oversize }) {
            Button("移除超限项") { selection.removeAll { $0.warning(config: config) == .oversize } }
        }
        if selection.contains(where: { $0.warning(config: config) == .path }) {
            Button("移除异常路径") { selection.removeAll { $0.warning(config: config) == .path } }
        }
    }

    private var fileList: some View {
        VStack(alignment: .leading, spacing: 7) {
            HStack {
                Text("\(selection.count.formatted()) 个已选文件 · \(VaultFormat.bytes(total)) 可上传").vaultNumber(.subheadline)
                Spacer()
                Button("清空") { selection = []; ignoredCount = 0 }.buttonStyle(.borderless)
            }
            ScrollView {
                LazyVStack(alignment: .leading, spacing: 4) {
                    ForEach(selection) { file in
                        HStack {
                            VStack(alignment: .leading, spacing: 3) {
                                Text(file.upload.relativePath).font(.caption.monospaced()).lineLimit(1)
                                    .truncationMode(.middle).privacySensitive()
                                Text(VaultFormat.bytes(file.bytes)).vaultNumber(.caption2).foregroundStyle(.secondary)
                            }
                            Spacer(minLength: 4)
                            if let warning = file.warning(config: config) {
                                StatusBadge(.init(warning.rawValue, .warn, "exclamationmark.triangle"))
                            } else if !file.ext.isEmpty {
                                Text(file.ext).font(.caption2.monospaced()).foregroundStyle(.secondary)
                            }
                            Button("移除文件", systemImage: "xmark.circle") { selection.removeAll { $0.id == file.id } }
                                .labelStyle(.iconOnly).buttonStyle(.borderless).vaultHitTarget()
                        }.padding(.horizontal, 3)
                    }
                }
            }.frame(maxHeight: 240)
        }
    }

    @ViewBuilder private var directorySource: some View {
        VStack(alignment: .leading, spacing: 12) {
            StatusBadge(config.directoryScanEnabled ? .init("/import 已就绪", .ok, "externaldrive")
                        : .init("/import 未挂载", .warn, "externaldrive.badge.xmark"))
            if config.directoryScanEnabled {
                HStack {
                    Text("/import/").font(.subheadline.monospaced())
                    TextField("留空扫描导入根目录", text: $subpath).textFieldStyle(.roundedBorder)
                    Button("浏览输入路径") { selectPath(subpath) }
                        .disabled(!validSubpath)
                }
                directoryBrowser
                if !validSubpath {
                    Text("请输入有效的相对目录路径。").foregroundStyle(VaultColors.warnText).font(.caption)
                }
                Toggle("递归扫描子目录", isOn: $recursive)
                if forecastsCreators && validSubpath {
                    if !recursive { Text("按子目录识别时需启用递归扫描。").font(.caption).foregroundStyle(VaultColors.warnText) }
                    ImportCreatorForecastView(api: model.api, source: .directory(subpath)) {
                        model.target.strategy = .singleCreator
                    }
                }
                Text("每批最多扫描 \(config.scanMaxFiles.formatted()) 个文件。").vaultNumber(.caption).foregroundStyle(.secondary)
                noteField
                Button("开始扫描并识别", systemImage: "folder.badge.magnifyingglass") {
                    model.startScan(.init(subpath: subpath, recursive: recursive, note: batchNote, options: model.target.options))
                }.buttonStyle(.borderedProminent).disabled(!validSubpath || !validNote || !validTarget || model.writesDisabled)
            } else {
                VaultEmptyState(title: "服务器导入目录未挂载或未启用", icon: "externaldrive.badge.xmark",
                                description: "将来源目录以只读方式挂载到容器后，再检测挂载状态。", tone: .warn) {
                    Button("改用上传文件") { directoryMode = false }.buttonStyle(.borderedProminent)
                    Button("重新检测") { Task { await model.refresh() } }.buttonStyle(.bordered)
                }
                DisclosureGroup("Docker 只读挂载配置指引") {
                    HStack {
                        Text("- ./import:/import:ro").font(.caption.monospaced()).textSelection(.enabled)
                        Button("复制挂载配置", systemImage: "document.on.document") {
                            copyWorkText("- ./import:/import:ro")
                            model.workspace.router.notify("已复制挂载配置")
                        }.labelStyle(.vaultIcon)
                    }.padding(.top, 5)
                }.font(.subheadline)
            }
        }.frame(maxWidth: .infinity, alignment: .leading).padding(14).vaultCard()
    }

    private var directoryBrowser: some View {
        VStack(alignment: .leading, spacing: 7) {
            ScrollView(.horizontal) {
                HStack(spacing: 7) {
                    Button("/import") { selectPath("") }
                    let parts = browsePath.split(separator: "/").map(String.init)
                    ForEach(parts.indices, id: \.self) { index in
                        Image(systemName: "chevron.right").font(.caption2).accessibilityHidden(true)
                        Button(parts[index]) { selectPath(parts.prefix(index + 1).joined(separator: "/")) }
                    }
                }.font(.caption.monospaced()).buttonStyle(.borderless)
            }.scrollIndicators(.hidden)
            if loadingDirectories {
                ProgressView("正在读取子目录").controlSize(.small)
            } else if let directoryIssue {
                VaultNotice(status: .init(directoryIssue, .warn, "exclamationmark.triangle")) {
                    Button("重试") { browseRevision += 1 }
                }
            } else if let directories {
                if directories.entries.isEmpty {
                    Text("该目录没有子目录").font(.caption).foregroundStyle(.secondary)
                }
                ForEach(directories.entries, id: \.subpath) { entry in
                    HStack {
                        Button { subpath = entry.subpath } label: {
                            VStack(alignment: .leading, spacing: 4) {
                                Label(entry.name, systemImage: subpath == entry.subpath ? "checkmark.circle.fill" : "folder")
                                Text("\(entry.directFileCount.formatted()) 个文件 · \(entry.directSubdirCount.formatted()) 个子目录")
                                    .vaultNumber(.caption2).foregroundStyle(.secondary)
                            }.frame(maxWidth: .infinity, alignment: .leading).contentShape(.rect)
                        }.buttonStyle(.plain)
                        Button("进入", systemImage: "chevron.right") { selectPath(entry.subpath) }
                            .buttonStyle(.borderless).font(.caption)
                    }.padding(8).vaultCard(radius: 8, fill: VaultColors.surfaceSubtle)
                }
            }
        }.padding(8).vaultCard(radius: 10, fill: VaultColors.surfaceSubtle)
    }

    private var noteField: some View {
        VStack(alignment: .leading, spacing: 3) {
            TextField("批次备注（选填）", text: $note, axis: .vertical).lineLimit(1...3).textFieldStyle(.roundedBorder)
            if !validNote {
                Text("备注最多 1,024 个字符。").font(.caption).foregroundStyle(VaultColors.warnText)
            }
        }
    }

    private func selectPath(_ path: String) {
        subpath = path
        browsePath = path
        browseRevision += 1
    }

    private func browse() async {
        let path = browsePath
        loadingDirectories = true
        directoryIssue = nil
        do {
            let result = try await model.api.importDirectories(subpath: path)
            guard !Task.isCancelled, browsePath == path else { return }
            directories = result
            loadingDirectories = false
        } catch {
            guard !Task.isCancelled, browsePath == path else { return }
            directoryIssue = vaultErrorMessage(error)
            loadingDirectories = false
        }
    }

    private func inspect(_ roots: [ImportFileAccess]) {
        guard !inspecting else { return }
        inspecting = true
        inspectionTask = Task {
            defer { inspecting = false; inspectionTask = nil }
            await readFiles(roots)
        }
    }

    private func readFiles(_ roots: [ImportFileAccess]) async {
        let discovery = Task.detached(priority: .utility) { ImportLocalFile.discover(roots) }
        let report = await withTaskCancellationHandler {
            await discovery.value
        } onCancel: {
            discovery.cancel()
        }
        guard !Task.isCancelled else { return }
        var paths = Set(selection.map(\.upload.relativePath))
        let unique = report.files.filter { paths.insert($0.upload.relativePath).inserted }
        ignoredCount += report.ignored + report.files.count - unique.count
        selection.append(contentsOf: unique)
        if report.unreadable > 0 {
            model.issue = "\(report.unreadable.formatted()) 个文件或文件夹无法读取。"
        }
    }

    #if os(macOS)
    private func receiveDrop(_ providers: [NSItemProvider]) -> Bool {
        guard !inspecting, !providers.isEmpty else { return false }
        inspecting = true
        inspectionTask = Task {
            defer { inspecting = false; inspectionTask = nil }
            var roots: [ImportFileAccess] = []
            for provider in providers {
                guard !Task.isCancelled else { return }
                let access = await withCheckedContinuation { (resume: CheckedContinuation<ImportFileAccess?, Never>) in
                    _ = provider.loadObject(ofClass: URL.self) { url, _ in
                        resume.resume(returning: url.map { ImportFileAccess(url: $0) })
                    }
                }
                if let access { roots.append(access) }
            }
            await readFiles(roots)
            if !Task.isCancelled, roots.count != providers.count { model.issue = "部分拖入的项目无法读取。" }
        }
        return true
    }
    #endif

    #if os(iOS)
    private func exportPhotos(_ items: [PhotosPickerItem]) {
        guard !inspecting else { return }
        let session = model.workspace.session
        let serverID = session.profile.id
        let temporary = session.temporary
        inspecting = true
        inspectionTask = Task {
            defer { inspecting = false; inspectionTask = nil }
            var roots: [ImportFileAccess] = []
            var failures = 0
            for item in items {
                do {
                    try Task.checkCancellation()
                    guard session.authState == .authenticated else { return }
                    if item.supportedContentTypes.contains(.livePhoto),
                       let photo = try await item.loadTransferable(type: PHLivePhoto.self) {
                        try Task.checkCancellation()
                        guard session.authState == .authenticated else { return }
                        roots.append(try await ImportPhoto.exportLive(photo, serverID: serverID, temporary: temporary))
                    } else if let file = try await item.loadTransferable(type: ImportPhoto.self) {
                        try Task.checkCancellation()
                        guard session.authState == .authenticated else { return }
                        roots.append(try file.access.movePhoto(to: serverID, in: temporary))
                    } else {
                        failures += 1
                    }
                } catch {
                    if Task.isCancelled { return }
                    failures += 1
                }
            }
            if !Task.isCancelled, session.authState == .authenticated { await readFiles(roots) }
            if !Task.isCancelled, failures > 0 {
                model.issue = "\(failures.formatted()) 个相册项目无法导出。"
            }
        }
    }
    #endif

    private struct DirectoryRequest: Equatable {
        let enabled: Bool
        let path: String
        let revision: Int
    }
}

struct ImportLocalFile: Identifiable, Sendable {
    let id = UUID()
    let upload: ImportUploadFile
    let bytes: Int64
    let ext: String
    let access: ImportFileAccess

    enum Warning: String {
        case path = "路径异常"
        case unsupported = "格式不支持 · 将忽略"
        case oversize = "单文件超限"
    }

    nonisolated func warning(config: ImportConfigView) -> Warning? {
        if (try? MultipartFileBuilder.normalizedPath(upload.relativePath)) == nil { return .path }
        if !config.supportedExtensions.contains(where: { $0.caseInsensitiveCompare(ext) == .orderedSame }) { return .unsupported }
        if bytes > MultipartFileBuilder.Limits(config: config).fileBytes { return .oversize }
        return nil
    }

    struct Discovery: Sendable {
        var files: [ImportLocalFile] = []
        var ignored = 0
        var unreadable = 0
    }

    nonisolated static func discover(_ roots: [ImportFileAccess]) -> Discovery {
        let values: Set<URLResourceKey> = [.isDirectoryKey, .isRegularFileKey, .isSymbolicLinkKey, .fileSizeKey,
                                           .contentModificationDateKey]
        let ignored: Set<String> = [".ds_store", "thumbs.db", "desktop.ini", "@eadir", "#recycle", ".git"]
        func shouldIgnore(_ url: URL) -> Bool {
            let name = url.lastPathComponent.lowercased()
            return ignored.contains(name) || name.hasPrefix("._")
        }
        func file(_ url: URL, path: String, metadata: URLResourceValues, root: ImportFileAccess) -> ImportLocalFile? {
            guard metadata.isRegularFile == true, let bytes = metadata.fileSize, bytes >= 0 else { return nil }
            let timestamp = metadata.contentModificationDate
                .flatMap { Int64(exactly: ($0.timeIntervalSince1970 * 1_000).rounded(.down)) }
                .flatMap { $0 >= 0 ? $0 : nil }
            let ext = url.pathExtension.isEmpty ? "" : "." + url.pathExtension.lowercased()
            return .init(upload: .init(url: url, relativePath: path, lastModifiedMS: timestamp),
                         bytes: Int64(bytes), ext: ext, access: root)
        }
        var result = Discovery()
        for root in roots {
            guard !Task.isCancelled else { break }
            let url = root.url
            guard let metadata = try? url.resourceValues(forKeys: values) else { result.unreadable += 1; continue }
            if shouldIgnore(url) || metadata.isSymbolicLink == true { result.ignored += 1; continue }
            if metadata.isDirectory == true {
                var failed = 0
                let enumerator = FileManager.default.enumerator(at: url, includingPropertiesForKeys: Array(values), options: []) { _, _ in
                    failed += 1
                    return true
                }
                guard let enumerator else { result.unreadable += 1; continue }
                let prefix = url.deletingLastPathComponent().pathComponents.count
                for case let child as URL in enumerator {
                    guard !Task.isCancelled else { break }
                    if shouldIgnore(child) {
                        enumerator.skipDescendants()
                        result.ignored += 1
                        continue
                    }
                    guard let metadata = try? child.resourceValues(forKeys: values) else { result.unreadable += 1; continue }
                    if metadata.isSymbolicLink == true {
                        enumerator.skipDescendants()
                        result.ignored += 1
                    } else if metadata.isDirectory != true {
                        let path = child.pathComponents.dropFirst(prefix).joined(separator: "/")
                        if let candidate = file(child, path: path, metadata: metadata, root: root) { result.files.append(candidate) }
                        else { result.unreadable += 1 }
                    }
                }
                result.unreadable += failed
            } else if let candidate = file(url, path: url.lastPathComponent, metadata: metadata, root: root) {
                result.files.append(candidate)
            } else { result.unreadable += 1 }
        }
        return result
    }
}

#if os(iOS)
private struct ImportPhoto: Transferable {
    let access: ImportFileAccess

    static var transferRepresentation: some TransferRepresentation {
        FileRepresentation(importedContentType: .movie) { try copy($0.file) }
        FileRepresentation(importedContentType: .image) { try copy($0.file) }
    }

    private nonisolated static func copy(_ source: URL) throws -> Self {
        let directory = try ImportFileAccess.makePhotoDirectory(in: FileManager.default.temporaryDirectory)
        do {
            let target = directory.appending(path: source.lastPathComponent)
            try FileManager.default.copyItem(at: source, to: target)
            return .init(access: .init(url: target, temporaryDirectory: directory))
        } catch {
            try? FileManager.default.removeItem(at: directory)
            throw error
        }
    }

    static func exportLive(_ photo: PHLivePhoto, serverID: UUID, temporary: URL) async throws -> ImportFileAccess {
        let resources = PHAssetResource.assetResources(for: photo)
        guard let still = resources.first(where: { $0.type == .photo }),
              let paired = resources.first(where: { $0.type == .pairedVideo }) else { throw CocoaError(.fileReadUnknown) }
        let directory = try ImportFileAccess.makePhotoDirectory(for: serverID, in: temporary)
        let origin = directory.appending(path: "source", directoryHint: .isDirectory)
        let stem = URL(fileURLWithPath: still.originalFilename).deletingPathExtension().lastPathComponent
        let name = (try? MultipartFileBuilder.normalizedPath(stem)) ?? "Live Photo"
        let album = directory.appending(path: "upload", directoryHint: .isDirectory)
            .appending(path: name, directoryHint: .isDirectory)
        defer { try? FileManager.default.removeItem(at: origin) }
        do {
            try FileManager.default.createDirectory(at: origin, withIntermediateDirectories: false)
            try FileManager.default.createDirectory(at: album, withIntermediateDirectories: true)
            let originalImage = origin.appending(path: "photo")
            let originalVideo = origin.appending(path: "paired.mov")
            try await PHAssetResourceManager.default().writeData(for: still, toFile: originalImage, options: nil)
            try Task.checkCancellation()
            try await PHAssetResourceManager.default().writeData(for: paired, toFile: originalVideo, options: nil)
            try Task.checkCancellation()
            let jpeg = album.appending(path: "001.jpg")
            try await Task.detached(priority: .utility) {
                guard let source = CGImageSourceCreateWithURL(originalImage as CFURL, nil),
                      let destination = CGImageDestinationCreateWithURL(jpeg as CFURL, UTType.jpeg.identifier as CFString, 1, nil)
                else { throw CocoaError(.fileReadCorruptFile) }
                CGImageDestinationAddImageFromSource(destination, source, 0, nil)
                guard CGImageDestinationFinalize(destination) else { throw CocoaError(.fileWriteUnknown) }
            }.value
            try Task.checkCancellation()
            let asset = AVURLAsset(url: originalVideo)
            guard let exporter = AVAssetExportSession(asset: asset, presetName: AVAssetExportPresetHighestQuality) else {
                throw CocoaError(.fileReadCorruptFile)
            }
            try await exporter.export(to: album.appending(path: "001_live.mp4"), as: .mp4)
            try Task.checkCancellation()
            return .init(url: album, temporaryDirectory: directory)
        } catch {
            try? FileManager.default.removeItem(at: directory)
            throw error
        }
    }

}
#endif
