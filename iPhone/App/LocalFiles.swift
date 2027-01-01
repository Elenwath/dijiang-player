import Foundation
import AVFoundation
import CryptoKit

struct PreparedImport {
    let library: LibraryPackage
    let skipped: [String]
    var copies: [URL]
}

enum LocalFiles {
    static let root = URL.applicationSupportDirectory.appending(path: "Dijiang", directoryHint: .isDirectory)
    static let media = root.appending(path: "Media", directoryHint: .isDirectory)
    static let manifest = root.appending(path: "catalog-v1.json")

    static func read() throws -> Catalog {
        let fm = FileManager.default
        try fm.createDirectory(at: media, withIntermediateDirectories: true)
        var folder = media
        var values = URLResourceValues()
        values.isExcludedFromBackup = true
        try folder.setResourceValues(values)
        guard fm.fileExists(atPath: manifest.path) else { return Catalog() }
        let c = try JSONDecoder().decode(Catalog.self, from: Data(contentsOf: manifest))
        guard c.tracks.allSatisfy({ LibraryPackage.validFile($0.file) }),
              Set(c.tracks.map(\.id)).count == c.tracks.count else { throw ImportFailure.invalid }
        return c
    }

    static func save(_ catalog: Catalog) throws {
        try JSONEncoder().encode(catalog).write(to: manifest, options: [.atomic, .completeFileProtectionUntilFirstUserAuthentication])
    }

    static func audio(_ track: Track) -> URL { media.appending(path: track.file, directoryHint: .notDirectory) }

    static func discard(_ urls: [URL]) {
        for file in urls where file.deletingLastPathComponent().standardizedFileURL.path == media.standardizedFileURL.path {
            try? FileManager.default.removeItem(at: file)
        }
    }

    private static func regularFile(_ url: URL) throws {
        let info = try url.resourceValues(forKeys: [.isRegularFileKey, .isSymbolicLinkKey, .ubiquitousItemDownloadingStatusKey])
        if info.ubiquitousItemDownloadingStatus == .notDownloaded { throw ImportFailure.inCloud(url.lastPathComponent) }
        guard info.isRegularFile == true, info.isSymbolicLink != true else { throw ImportFailure.invalid }
    }

    // Copy to a fresh path. Only replace the catalog after the entire import succeeds.
    private static func copyAudio(_ source: URL) throws -> (URL, Double) {
        try regularFile(source)
        let dest = media.appending(path: UUID().uuidString).appendingPathExtension(source.pathExtension.lowercased())
        let fm = FileManager.default
        do {
            try fm.copyItem(at: source, to: dest)
            try regularFile(dest)
            try fm.setAttributes([.protectionKey: FileProtectionType.completeUntilFirstUserAuthentication], ofItemAtPath: dest.path)
            let audio = try AVAudioFile(forReading: dest)
            let seconds = Double(audio.length) / audio.processingFormat.sampleRate
            guard seconds.isFinite && seconds > 0 else { throw ImportFailure.missing(source.lastPathComponent) }
            return (dest, seconds)
        } catch {
            discard([dest])
            throw error
        }
    }

    private static func standalone(_ url: URL, original: String, duration: Double) async throws -> Track {
        let handle = try FileHandle(forReadingFrom: url)
        defer { try? handle.close() }
        var hash = SHA256()
        while let block = try handle.read(upToCount: 524288), !block.isEmpty {
            try Task.checkCancellation()
            hash.update(data: block)
        }
        let id = "local-" + hash.finalize().map { String(format: "%02x", $0) }.joined()
        let asset = AVURLAsset(url: url)
        let meta = (try? await asset.load(.commonMetadata)) ?? []
        func value(_ key: AVMetadataKey) async -> String? {
            guard let item = meta.first(where: { $0.commonKey == key }),
                  let text = try? await item.load(.stringValue), !text.isEmpty else { return nil }
            return text
        }
        let title = await value(.commonKeyTitle) ?? original
        let artist = await value(.commonKeyArtist) ?? ""
        var chapters: [Chapter] = []
        if let groups = try? await asset.loadChapterMetadataGroups(bestMatchingPreferredLanguages: Locale.preferredLanguages) {
            for group in groups {
                let key = group.items.first { $0.commonKey == .commonKeyTitle }
                let label = try? await key?.load(.stringValue)
                let start = group.timeRange.start.seconds
                if start.isFinite && start >= 0 && start < duration {
                    chapters.append(Chapter(title: label ?? "第 \(chapters.count + 1) 乐章", start: start))
                }
            }
        }
        return Track(id: id, title: title, artist: artist, file: url.lastPathComponent, duration: duration,
                     start: 0, end: duration, trimEnabled: false, lufs: nil, peak: nil, tags: [], chapters: chapters)
    }

    static func prepare(_ selected: [URL], folder: Bool, progress: @Sendable (Int, Int) -> Void) async throws -> PreparedImport {
        var created: [URL] = []
        var skipped: [String] = []
        var library = LibraryPackage()
        var found = Set<String>()
        do {
            if folder, let dir = selected.first {
                let granted = dir.startAccessingSecurityScopedResource()
                defer { if granted { dir.stopAccessingSecurityScopedResource() } }
                let index = dir.appending(path: "library.json", directoryHint: .notDirectory)
                guard FileManager.default.fileExists(atPath: index.path) else { throw ImportFailure.noAudio }
                try regularFile(index)
                let length = try index.resourceValues(forKeys: [.fileSizeKey]).fileSize ?? 0
                guard length < 32 * 1024 * 1024 else { throw ImportFailure.invalid }
                library = try JSONDecoder().decode(LibraryPackage.self, from: Data(contentsOf: index))
                try library.validate()
                for i in library.tracks.indices {
                    try Task.checkCancellation()
                    let original = library.tracks[i].file
                    let source = dir.appending(path: original, directoryHint: .notDirectory)
                    guard FileManager.default.fileExists(atPath: source.path) else { throw ImportFailure.missing(original) }
                    let (file, duration) = try copyAudio(source)
                    created.append(file)
                    library.tracks[i].file = file.lastPathComponent
                    library.tracks[i].duration = duration
                    library.tracks[i].normalize()
                    progress(i + 1, library.tracks.count)
                }
            } else {
                for (i, source) in selected.enumerated() {
                    try Task.checkCancellation()
                    let granted = source.startAccessingSecurityScopedResource()
                    defer {
                        if granted { source.stopAccessingSecurityScopedResource() }
                        progress(i + 1, selected.count)
                    }
                    guard LibraryPackage.formats.contains(source.pathExtension.lowercased()) else {
                        skipped.append(source.lastPathComponent)
                        continue
                    }
                    do {
                        let (file, duration) = try copyAudio(source)
                        created.append(file)
                        let track = try await standalone(file, original: source.deletingPathExtension().lastPathComponent, duration: duration)
                        if found.insert(track.id).inserted { library.tracks.append(track) }
                        else { discard([created.removeLast()]) }
                    } catch let error as CancellationError { throw error }
                    catch {
                        if created.count > library.tracks.count { discard([created.removeLast()]) }
                        if selected.count == 1 { throw error }
                        skipped.append(source.lastPathComponent)
                    }
                }
            }
            try library.validate()
            try Task.checkCancellation()
            return PreparedImport(library: library, skipped: skipped, copies: created)
        } catch {
            discard(created)
            throw error
        }
    }
}
