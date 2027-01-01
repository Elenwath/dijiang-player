import Foundation

@main struct LibraryTests {
    static func main() throws {
        let sample = Track(id: "alpha", title: "片段", artist: "A", file: "01.flac", duration: 80, start: 5, end: 63,
                           trimEnabled: true, lufs: -20, peak: -2, tags: ["钢琴"], chapters: [Chapter(title: "第一乐章", start: 8)])
        var package = LibraryPackage(tracks: [sample], playlists: [Playlist(id: "p", name: "钢琴", tracks: ["alpha","missing","alpha"])], favorites: ["alpha"])
        try package.validate()
        var catalog = Catalog()
        catalog.merge(package)
        precondition(catalog.tracks[0].lower == 5 && catalog.tracks[0].upper == 63)
        precondition(catalog.ids(in: "p") == ["alpha"] && catalog.favorites == ["alpha"])
        catalog.editedMarkers.insert("alpha")
        catalog.editedChapters.insert("alpha")
        catalog.editedTitle.insert("alpha")
        catalog.editedFavorites.insert("alpha")
        catalog.editedPlaylists.insert("p")
        catalog.tracks[0].title = "手机重命名"
        catalog.tracks[0].start = 6
        catalog.tracks[0].chapters[0].start = 9
        catalog.favorites = []
        catalog.playlists.removeAll()
        catalog.merge(package)
        precondition(catalog.tracks.count == 1 && catalog.tracks[0].title == "手机重命名")
        precondition(catalog.tracks[0].start == 6 && catalog.tracks[0].chapters[0].start == 9)
        precondition(catalog.favorites.isEmpty && catalog.playlists.isEmpty)
        let data = try JSONEncoder().encode(catalog)
        let read = try JSONDecoder().decode(Catalog.self, from: data)
        precondition(read.tracks == catalog.tracks)
        for file in ["../secret.flac", "bar/file.aac", "a\\b.mp3", "/a.wav", ".hidden.aac", "test.exe", "A:1.mp3"] {
            precondition(!LibraryPackage.validFile(file))
        }
        package.tracks.append(sample)
        do { try package.validate(); fatalError("duplicate id") } catch ImportFailure.invalid {}
        var queue = PlayQueue()
        let ids = (1...20).map { String($0) }
        queue.reset(ids, current: ids.first)
        precondition(queue.advance(from: "20", order: .loop) == "1")
        precondition(queue.advance(from: "1", order: .loop, back: true) == "20")
        precondition(queue.advance(from: "7", order: .one, finished: true) == "7")
        precondition(queue.advance(from: "7", order: .one) == "8")
        for _ in 0..<100 {
            queue.reset(ids, current: ids.first)
            var items = ["1"]
            for _ in 1..<ids.count {
                items.append(queue.advance(from: items.last!, order: .shuffle)!)
            }
            precondition(Set(items) == Set(ids))
            precondition(queue.advance(from: items.last!, order: .shuffle, back: true) == items[18])
        }
        catalog.removeTrack("alpha")
        precondition(catalog.tracks.isEmpty)
        if CommandLine.arguments.count == 2 {
            let fixture = try Data(contentsOf: URL(fileURLWithPath: CommandLine.arguments[1]))
            let imported = try JSONDecoder().decode(LibraryPackage.self, from: fixture)
            try imported.validate()
            catalog.merge(imported)
            precondition(catalog.tracks.count == imported.tracks.count)
        }
        print("PASS: import, persistence, phone edits, queue and 100 shuffle cycles")
    }
}
