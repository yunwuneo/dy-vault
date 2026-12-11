import Foundation
import Testing
@testable import DyVaultCore

@Test func rejectInvalidImportRelativePaths() throws {
    for path in ["../a.mp4", "a/../b.mp4", "a\\b.mp4", "B:drive.mp4", "album/B:clip.mp4", "a/B:/b.mp4", "a//b.mp4", "./a.mp4",
                 "a/\u{7F}b.mp4", Array(repeating: "a", count: 17).joined(separator: "/"),
                 String(repeating: "中", count: 86) + ".mp4"] {
        #expect(throws: DyVaultError.self) { try MultipartFileBuilder.normalizedPath(path) }
    }
    #expect(try MultipartFileBuilder.normalizedPath("/[合集]/a.mp4") == "[合集]/a.mp4")
}

@Test func multipartPreservesLivePhotoPathsAcrossUploadChunks() throws {
    let paths = try testPaths()
    defer { try? FileManager.default.removeItem(at: paths.temporary) }
    let data = paths.temporary.appending(path: "fixture")
    try Data("sample".utf8).write(to: data)
    let boundaryName = String(repeating: "中", count: 83) + "\"a.jpg"
    #expect(boundaryName.utf8.count == 255)
    let album = "[假日]/实况"
    var files = (0..<99).map { ImportUploadFile(url: data, relativePath: "Videos/\($0)/clip.mp4") }
    files.append(.init(url: data, relativePath: "\(album)/001.jpg", lastModifiedMS: .max))
    files.append(.init(url: data, relativePath: "\(album)/001_live.mp4"))
    files.append(.init(url: data, relativePath: "Photos/\(boundaryName)"))
    let serverID = UUID()
    let builder = MultipartFileBuilder(temporaryDirectory: paths.temporary, serverID: serverID)
    let chunks = try builder.chunks(for: files)
    #expect(chunks.map(\.count) == [100, 2])
    #expect(chunks.joined().map(\.relativePath) == files.map(\.relativePath))
    for chunk in chunks {
        let multipart = try builder.build(chunk)
        defer { multipart.remove() }
        let body = String(decoding: try Data(contentsOf: multipart.url), as: UTF8.self)
        let fields = body.components(separatedBy: "name=\"relative_paths\"\r\n\r\n").dropFirst()
        let submitted = fields.compactMap { field in
            field.range(of: "\r\n").map { String(field[..<$0.lowerBound]) }
        }
        #expect(submitted == chunk.map(\.relativePath))
        if chunk.count == 2 {
            let escaped = boundaryName.replacingOccurrences(of: "\"", with: "%22")
            #expect(body.contains("filename=\"\(escaped)\"\r\n"))
        }
    }
    let uploadDirectory = MultipartFileBuilder.directory(for: serverID, in: paths.temporary)
    #expect(try FileManager.default.contentsOfDirectory(atPath: uploadDirectory.path).isEmpty)
}

@Test func photoExportDirectorySurvivesUntilLastUploadOwnerReleasesIt() throws {
    let paths = try testPaths()
    defer { try? FileManager.default.removeItem(at: paths.temporary) }
    let directory = paths.temporary.appending(path: "photo-export", directoryHint: .isDirectory)
    try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
    let file = directory.appending(path: "001.jpg")
    try Data([1]).write(to: file)
    var selectionOwner: ImportFileAccess? = ImportFileAccess(url: file, temporaryDirectory: directory)
    var uploadOwner = selectionOwner
    selectionOwner = nil
    #expect(FileManager.default.fileExists(atPath: try #require(uploadOwner).url.path))
    uploadOwner = nil
    #expect(!FileManager.default.fileExists(atPath: directory.path))
}

@Test func chunkAndStreamBracketFilename() throws {
    let paths = try testPaths()
    defer { try? FileManager.default.removeItem(at: paths.temporary) }
    let video = paths.temporary.appending(path: "a.mp4")
    try Data("fixture payload".utf8).write(to: video)
    let files = (0..<102).map { ImportUploadFile(url: video, relativePath: "\($0)/a.mp4") }
    let builder = MultipartFileBuilder(temporaryDirectory: paths.temporary, serverID: UUID())
    #expect(try builder.chunks(for: files).map(\.count) == [100, 2])
    let sized = MultipartFileBuilder(temporaryDirectory: paths.temporary, serverID: UUID(), limits: .init(chunkBytes: 20))
    #expect(try sized.chunks(for: Array(files.prefix(3))).map(\.count) == [1, 1, 1])
    let extensions = MultipartFileBuilder(temporaryDirectory: paths.temporary, serverID: UUID(), limits: .init(supportedExtensions: [".mp4"]))
    let heic = ImportUploadFile(url: video, relativePath: "portrait.heic")
    #expect(throws: DyVaultError.self) { try extensions.chunks(for: [files[0], heic]) }
    #expect(throws: DyVaultError.self) { try builder.chunks(for: [files[0], files[0]]) }
    let bracket = ImportUploadFile(url: video, relativePath: "[合集]/a.mp4", lastModifiedMS: .max)
    let ignored = ImportUploadFile(url: video, relativePath: ".DS_Store")
    let ignoredSidecar = ImportUploadFile(url: video, relativePath: "album/._a.mp4")
    let multipart = try builder.build([bracket, ignored, ignoredSidecar])
    #expect(multipart.fileCount == 1)
    let body = String(decoding: try Data(contentsOf: multipart.url), as: UTF8.self)
    #expect(body.contains("name=\"relative_paths\"\r\n\r\n[\"[合集]/a.mp4\"]\r\n"))
    #expect(body.contains("name=\"last_modified_ms\"\r\n\r\n9223372036854775807\r\n"))
    #expect(body.contains("filename=\"a.mp4\""))
    #expect(body.contains("fixture payload"))
    multipart.remove()
    #expect(!FileManager.default.fileExists(atPath: multipart.url.path))
}
