import Foundation
import Combine

@MainActor final class PlayerModel: ObservableObject {
    let engine = PlaybackEngine()
    @Published private(set) var catalog = Catalog()
    @Published var shelf = Shelf.all
    @Published var notice: String?
    @Published var progress: Double?
    @Published var progressText = ""
    private var queue = PlayQueue()
    private var cancellables = Set<AnyCancellable>()
    private var readOnly = false
    private var job: Task<PreparedImport, Error>?

    var current: Track? { catalog.tracks.first { $0.id == catalog.currentID } }
    var queued: [Track] { songs(queue.ids) }

    init() {
        engine.onEnded = { [weak self] in self?.step(finished: true) }
        engine.onNext = { [weak self] in self?.step() }
        engine.onPrevious = { [weak self] in self?.step(back: true) }
        engine.$errorMessage.compactMap { $0 }.receive(on: DispatchQueue.main)
            .sink { [weak self] message in self?.notice = message }.store(in: &cancellables)
        do {
            catalog = try LocalFiles.read()
            shelf = catalog.source
            regroup()
            if let track = current {
                let defaults = UserDefaults.standard
                let resume = defaults.string(forKey: "resumeID") == track.id ? defaults.double(forKey: "resumeAt") : track.lower
                engine.load(url: LocalFiles.audio(track), track: track, autoplay: false, at: resume)
            }
        } catch {
            readOnly = true
            notice = "无法读取手机曲库，写入已暂停。\(error.localizedDescription)"
        }
        engine.$isPlaying.removeDuplicates().receive(on: DispatchQueue.main)
            .sink { [weak self] _ in self?.remember() }.store(in: &cancellables)
        engine.$position.map { Int($0 / 15) }.removeDuplicates().receive(on: DispatchQueue.main)
            .sink { [weak self] _ in self?.remember() }.store(in: &cancellables)
    }

    func remember() {
        guard let id = catalog.currentID, engine.duration > 0 else { return }
        UserDefaults.standard.set(id, forKey: "resumeID")
        UserDefaults.standard.set(engine.position, forKey: "resumeAt")
    }

    func songs(_ ids: [String]) -> [Track] {
        let lookup = Dictionary(uniqueKeysWithValues: catalog.tracks.map { ($0.id, $0) })
        return ids.compactMap { lookup[$0] }
    }

    @discardableResult private func commit(_ draft: Catalog) -> Bool {
        guard !readOnly else { notice = "曲库读取失败，请先检查手机储存空间。"; return false }
        do {
            try LocalFiles.save(draft)
            catalog = draft
            return true
        } catch {
            notice = "保存失败。\(error.localizedDescription)"
            return false
        }
    }

    private func regroup() {
        let ids = catalog.ids(in: catalog.source)
        queue.reset(ids.isEmpty ? catalog.ids(in: Shelf.all) : ids, current: catalog.currentID)
    }

    func play(_ track: Track, source: String) {
        var draft = catalog
        draft.source = source
        draft.currentID = track.id
        draft.record(track.id)
        guard commit(draft) else { return }
        regroup()
        engine.load(url: LocalFiles.audio(track), track: track, autoplay: true)
    }

    func step(back: Bool = false, finished: Bool = false) {
        guard let id = catalog.currentID,
              let next = queue.advance(from: id, order: catalog.order, back: back, finished: finished),
              let track = catalog.tracks.first(where: { $0.id == next }) else { return }
        var draft = catalog
        draft.currentID = track.id
        draft.record(track.id)
        guard commit(draft) else { return }
        engine.load(url: LocalFiles.audio(track), track: track, autoplay: true)
    }

    func toggle() {
        if let current, engine.duration > 0 { engine.toggle(); if engine.isPlaying && catalog.history.first != current.id {
            var draft = catalog
            draft.record(current.id)
            commit(draft)
        } } else if let track = current ?? catalog.tracks.first { play(track, source: catalog.source) }
    }

    func cycle() {
        var draft = catalog
        draft.order = draft.order.next
        if commit(draft) { regroup() }
    }

    func favorite(_ id: String) {
        var draft = catalog
        if draft.favorites.contains(id) { draft.favorites.removeAll { $0 == id } }
        else { draft.favorites.insert(id, at: 0) }
        draft.editedFavorites.insert(id)
        if draft.source == Shelf.favorites && draft.favorites.isEmpty { draft.source = Shelf.all }
        if commit(draft), catalog.source == Shelf.favorites || queue.ids.contains(id) && draft.source == Shelf.all && queue.ids.count != draft.tracks.count { regroup() }
    }

    func update(_ track: Track) {
        var draft = catalog
        guard let i = draft.tracks.firstIndex(where: { $0.id == track.id }) else { return }
        let old = draft.tracks[i]
        if old.title != track.title || old.artist != track.artist { draft.editedTitle.insert(track.id) }
        if old.tags != track.tags { draft.editedTags.insert(track.id) }
        if old.chapters != track.chapters { draft.editedChapters.insert(track.id) }
        if old.start != track.start || old.end != track.end || old.trimEnabled != track.trimEnabled {
            draft.editedMarkers.insert(track.id)
        }
        draft.tracks[i] = track
        draft.tracks[i].normalize()
        if commit(draft), current?.id == track.id { engine.updateTrack(draft.tracks[i]) }
    }

    func delete(_ track: Track) {
        let active = current?.id == track.id
        var draft = catalog
        draft.removeTrack(track.id)
        if draft.ids(in: draft.source).isEmpty { draft.source = Shelf.all }
        guard commit(draft) else { return }
        if active { engine.stop() }
        regroup()
        LocalFiles.discard([LocalFiles.audio(track)])
    }

    func savePlaylist(_ list: Playlist) {
        var draft = catalog
        if let index = draft.playlists.firstIndex(where: { $0.id == list.id }) {
            draft.playlists[index] = list
        } else {
            draft.playlists.append(list)
        }
        draft.editedPlaylists.insert(list.id)
        let active = draft.source == list.id
        if active && list.tracks.isEmpty { draft.source = Shelf.all }
        if commit(draft) && active { regroup() }
    }

    func removePlaylist(_ id: String) {
        var draft = catalog
        draft.playlists.removeAll { $0.id == id }
        draft.editedPlaylists.insert(id)
        if draft.source == id { draft.source = Shelf.all }
        if commit(draft) {
            if shelf == id { shelf = Shelf.all }
            regroup()
        }
    }

    func cancelImport() { job?.cancel() }

    func ingest(_ urls: [URL], folder: Bool) {
        guard progress == nil, !urls.isEmpty, !readOnly else { return }
        progress = 0
        progressText = "读取曲库"
        let work = Task.detached(priority: .userInitiated) { [weak self] in
            try await LocalFiles.prepare(urls, folder: folder) { [weak self] n, total in
                Task { @MainActor [weak self] in
                    guard let self, self.progress != nil else { return }
                    self.progress = Double(n) / Double(total)
                    self.progressText = "\(n) / \(total)"
                }
            }
        }
        job = work
        Task {
            defer { progress = nil; job = nil }
            do {
                let result = try await work.value
                guard !work.isCancelled else { LocalFiles.discard(result.copies); return }
                let replacing = Set(result.library.tracks.map(\.id))
                let old = catalog.tracks.filter { replacing.contains($0.id) }
                let before = current
                var draft = catalog
                draft.merge(result.library)
                if draft.currentID == nil { draft.currentID = draft.tracks.first?.id }
                if draft.ids(in: draft.source).isEmpty { draft.source = Shelf.all }
                guard commit(draft) else { LocalFiles.discard(result.copies); return }
                if let active = current, active.file != before?.file {
                    engine.load(url: LocalFiles.audio(active), track: active, autoplay: engine.isPlaying,
                                at: before?.id == active.id ? engine.position : nil)
                }
                regroup()
                LocalFiles.discard(old.map(LocalFiles.audio))
                shelf = Shelf.all
                if !result.skipped.isEmpty {
                    notice = "已导入 \(result.library.tracks.count) 首，跳过 \(result.skipped.count) 首。\n" + result.skipped.prefix(3).joined(separator: "\n")
                }
            } catch is CancellationError { }
            catch { notice = "导入失败。\(error.localizedDescription)" }
        }
    }
}
