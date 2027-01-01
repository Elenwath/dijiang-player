import Foundation

struct Chapter: Codable, Equatable, Hashable {
    var title: String
    var start: Double
}

struct Track: Codable, Equatable, Identifiable {
    let id: String
    var title: String
    var artist: String
    var file: String
    var duration: Double
    var start: Double
    var end: Double
    var trimEnabled: Bool
    var lufs: Double?
    var peak: Double?
    var tags: [String]
    var chapters: [Chapter]

    var lower: Double { trimEnabled ? start : 0 }
    var upper: Double { trimEnabled ? end : duration }
    var format: String { (file as NSString).pathExtension.uppercased() }
    var searchable: String { ([title, artist] + tags + chapters.map(\.title)).joined(separator: " ") }

    mutating func normalize() {
        end = end <= 0 ? duration : min(end, duration)
        start = max(0, start)
        if end <= start {
            start = 0
            end = duration
            trimEnabled = false
        }
        chapters = chapters.filter { $0.start >= 0 && $0.start < duration }.sorted { $0.start < $1.start }
    }
}

struct Playlist: Codable, Identifiable, Equatable {
    var id: String = UUID().uuidString
    var name: String
    var tracks: [String]
}

enum ImportFailure: LocalizedError {
    case invalid, noAudio, unknownVersion, missing(String), inCloud(String)
    var errorDescription: String? {
        switch self {
        case .invalid: return "曲库清单的文件名、时长或编号有误，未修改手机曲库。"
        case .unknownVersion: return "曲库版本不兼容，请更新导出工具或播放器。"
        case .noAudio: return "没有可导入的音频。请选取音频文件，或打开含 library.json 的导出文件夹。"
        case .missing(let file): return "找不到或无法播放 \(file)。请检查文件是否已传完。"
        case .inCloud(let file): return "\(file) 还在云端。请在“文件”中下载整个文件夹后重试。"
        }
    }
}

struct LibraryPackage: Codable {
    var version = 1
    var tracks: [Track] = []
    var playlists: [Playlist] = []
    var favorites: [String] = []

    static let formats: Set<String> = ["flac","mp3","m4a","aac","wav","caf","alac","aif","aiff","mp4"]
    static func validFile(_ file: String) -> Bool {
        let name = file as NSString
        return name.lastPathComponent == file && !file.hasPrefix(".") &&
            file.rangeOfCharacter(from: CharacterSet(charactersIn: "\\:/").union(.controlCharacters)) == nil &&
            formats.contains(name.pathExtension.lowercased())
    }

    func validate() throws {
        guard version == 1 else { throw ImportFailure.unknownVersion }
        guard !tracks.isEmpty else { throw ImportFailure.noAudio }
        guard Set(tracks.map(\.id)).count == tracks.count,
              Set(playlists.map(\.id)).count == playlists.count,
              playlists.allSatisfy({ !$0.id.isEmpty && !Shelf.reserved.contains($0.id) }),
              tracks.allSatisfy({ !$0.id.isEmpty && $0.duration.isFinite && $0.duration > 0 && $0.duration < 86400 * 30 &&
                                  !$0.title.isEmpty && Self.validFile($0.file) }) else { throw ImportFailure.invalid }
    }
}

enum Shelf {
    static let all = "@all", favorites = "@favorites", history = "@recent"
    static let reserved = [all, favorites, history]
}

extension Array where Element == String {
    func unique() -> Self {
        var seen = Set<String>()
        return filter { seen.insert($0).inserted }
    }
}

enum PlaybackOrder: String, Codable, CaseIterable {
    case loop, one, shuffle
    var symbol: String {
        switch self { case .loop: return "repeat"; case .one: return "repeat.1"; case .shuffle: return "shuffle" }
    }
    var name: String {
        switch self { case .loop: return "列表循环"; case .one: return "单曲循环"; case .shuffle: return "随机播放" }
    }
    var next: Self {
        switch self { case .loop: return .one; case .one: return .shuffle; case .shuffle: return .loop }
    }
}

struct PlayQueue {
    var ids: [String] = []
    var remaining: [String] = []
    var previous: [String] = []

    mutating func reset(_ tracks: [String], current: String?) {
        ids = tracks.unique()
        remaining = ids.filter { $0 != current }.shuffled()
        previous.removeAll()
    }

    mutating func advance(from current: String, order: PlaybackOrder, back: Bool = false, finished: Bool = false) -> String? {
        guard !ids.isEmpty else { return nil }
        if order == .one && finished && ids.contains(current) { return current }
        if order == .shuffle {
            if back, let old = previous.popLast() {
                remaining.removeAll { $0 == current }
                if ids.contains(current) { remaining.append(current) }
                return old
            }
            if remaining.isEmpty { remaining = ids.filter { $0 != current }.shuffled() }
            if ids.contains(current) {
                previous.append(current)
                if previous.count > 80 { previous.removeFirst() }
            }
            return remaining.popLast() ?? ids.first
        }
        guard let idx = ids.firstIndex(of: current) else { return back ? ids.last : ids.first }
        return ids[(idx + (back ? ids.count - 1 : 1)) % ids.count]
    }
}

struct Catalog: Codable {
    var tracks: [Track] = []
    var playlists: [Playlist] = []
    var favorites: [String] = []
    var history: [String] = []
    var editedTitle = Set<String>()
    var editedTags = Set<String>()
    var editedMarkers = Set<String>()
    var editedChapters = Set<String>()
    var editedPlaylists = Set<String>()
    var editedFavorites = Set<String>()
    var currentID: String?
    var source = Shelf.all
    var order = PlaybackOrder.loop

    func ids(in shelf: String) -> [String] {
        switch shelf {
        case Shelf.all: return tracks.map(\.id)
        case Shelf.favorites: return favorites
        case Shelf.history: return history
        default: return playlists.first { $0.id == shelf }?.tracks ?? []
        }
    }

    func name(of shelf: String) -> String {
        switch shelf {
        case Shelf.all: return "全部音乐"
        case Shelf.favorites: return "我喜欢"
        case Shelf.history: return "最近播放"
        default: return playlists.first { $0.id == shelf }?.name ?? "全部音乐"
        }
    }

    mutating func record(_ id: String) {
        history.removeAll { $0 == id }
        history.insert(id, at: 0)
        history = Array(history.prefix(200))
    }

    // Desktop files can be refreshed without discarding phone edits.
    mutating func merge(_ package: LibraryPackage) {
        let index = Dictionary(uniqueKeysWithValues: tracks.enumerated().map { ($1.id, $0) })
        for var item in package.tracks {
            let id = item.id
            if let i = index[id] {
                let old = tracks[i]
                if editedTitle.contains(id) { item.title = old.title; item.artist = old.artist }
                if editedTags.contains(id) { item.tags = old.tags }
                if editedMarkers.contains(id) { item.start = old.start; item.end = old.end; item.trimEnabled = old.trimEnabled }
                if editedChapters.contains(id) { item.chapters = old.chapters }
                item.normalize()
                tracks[i] = item
            } else {
                item.normalize()
                tracks.append(item)
            }
        }
        let known = Set(tracks.map(\.id))
        for var list in package.playlists where !editedPlaylists.contains(list.id) {
            list.tracks = list.tracks.filter(known.contains).unique()
            if let i = playlists.firstIndex(where: { $0.id == list.id }) {
                playlists[i] = list
            } else {
                playlists.append(list)
            }
        }
        let arrived = Set(package.tracks.map(\.id))
        favorites.removeAll { arrived.contains($0) && !editedFavorites.contains($0) }
        favorites = (favorites + package.favorites.filter { known.contains($0) && !editedFavorites.contains($0) }).unique()
    }

    mutating func removeTrack(_ id: String) {
        tracks.removeAll { $0.id == id }
        favorites.removeAll { $0 == id }
        history.removeAll { $0 == id }
        for i in playlists.indices { playlists[i].tracks.removeAll { $0 == id } }
        editedTitle.remove(id)
        editedTags.remove(id)
        editedChapters.remove(id)
        editedMarkers.remove(id)
        editedFavorites.remove(id)
        if currentID == id { currentID = nil }
    }
}
