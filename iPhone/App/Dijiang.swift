import SwiftUI
import UniformTypeIdentifiers

@main struct DijiangApp: App {
    @StateObject private var model = PlayerModel()
    @Environment(\.scenePhase) private var phase
    var body: some Scene {
        WindowGroup {
            LibraryScreen()
                .environmentObject(model)
                .onChange(of: phase) { _, phase in
                    if phase != .active { model.remember() }
                }
        }
    }
}

enum Deck {
    static let gold = Color(red: 1, green: 0.9, blue: 0)
    static let ink = Color(red: 0.10, green: 0.11, blue: 0.13)
    static func accent(_ scheme: ColorScheme) -> Color {
        scheme == .dark ? gold : Color(red: 0.53, green: 0.35, blue: 0)
    }
    static func time(_ x: Double) -> String {
        let seconds = x.isFinite ? Int(max(0, min(9999999, x))) : 0
        if seconds >= 3600 { return String(format: "%d:%02d:%02d", seconds / 3600, seconds / 60 % 60, seconds % 60) }
        return String(format: "%d:%02d", seconds / 60, seconds % 60)
    }
}

struct Backdrop: View {
    @Environment(\.colorScheme) private var scheme
    var body: some View {
        ZStack {
            (scheme == .dark ? Color(red: 0.107, green: 0.115, blue: 0.127) : Color(red: 0.963, green: 0.97, blue: 0.977))
            Rectangle().fill(Color.clear)
                .overlay { Image("Contours").resizable().scaledToFill().opacity(scheme == .dark ? 0.22 : 0.10) }
                .clipped()
        }.ignoresSafeArea().allowsHitTesting(false).accessibilityHidden(true)
    }
}

struct RegisterStrip: View {
    var body: some View {
        GeometryReader { box in
            HStack(spacing: 0) {
                Color(red: 0.98, green: 0.09, blue: 0.76).frame(width: box.size.width * 0.35)
                Deck.gold.frame(width: box.size.width * 0.47)
                Color(red: 0, green: 0.76, blue: 0.69)
            }
        }.frame(height: 3).accessibilityHidden(true)
    }
}

struct Mark: View {
    var body: some View {
        Image("Triad").renderingMode(.template).resizable().scaledToFit()
            .foregroundStyle(Color.primary).frame(width: 34, height: 32)
            .overlay { Circle().fill(Deck.gold).frame(width: 8, height: 8) }
            .accessibilityHidden(true)
    }
}

struct Hazard: View {
    @Environment(\.colorScheme) private var scheme
    var body: some View {
        HStack(spacing: 3) {
            ForEach(0..<5, id: \.self) { _ in
                Rectangle().fill(Deck.accent(scheme)).frame(width: 3, height: 12).rotationEffect(.degrees(26))
            }
        }.accessibilityHidden(true)
    }
}

struct DeckAlert: ViewModifier {
    @EnvironmentObject private var model: PlayerModel
    func body(content: Content) -> some View {
        content.alert("帝江声轨", isPresented: Binding(get: { model.notice != nil }, set: { if !$0 { model.notice = nil } })) {
            Button("好") { model.notice = nil }
        } message: { Text(model.notice ?? "") }
    }
}

private enum LibraryPanel: Identifiable {
    case player, lists, edit(Track), sound
    var id: String {
        switch self {
        case .player: return "player"
        case .lists: return "lists"
        case .edit(let t): return "edit-" + t.id
        case .sound: return "sound"
        }
    }
}

struct LibraryScreen: View {
    @EnvironmentObject private var model: PlayerModel
    @Environment(\.colorScheme) private var scheme
    @State private var panel: LibraryPanel?
    @State private var query = ""
    @State private var searching = false
    @FocusState private var searchFocus: Bool
    @State private var folder = true
    @State private var importing = false
    @State private var deletion: Track?
    @State private var newListTrack: Track?

    private var filtered: [Track] {
        let q = query.trimmingCharacters(in: .whitespacesAndNewlines)
        let songs = model.songs(model.catalog.ids(in: model.shelf))
        return q.isEmpty ? songs : songs.filter { $0.searchable.localizedStandardContains(q) }
    }

    var body: some View {
        VStack(spacing: 0) {
            RegisterStrip()
            header
            if model.catalog.tracks.isEmpty {
                welcome
            } else {
                tabs
                if searching { searchField }
                library
                if let track = model.current {
                    MiniPlayer(engine: model.engine, track: track) { panel = .player }
                }
            }
        }
        .background(Backdrop())
        #if targetEnvironment(simulator) && DEBUG
        .task {
            guard ProcessInfo.processInfo.arguments.contains("-DijiangSmoke") else { return }
            do {
                try await SimulatorSmoke.importAndCheck(model)
                panel = .player
                try await Task.sleep(for: .seconds(1))
                try SimulatorSmoke.finish(model)
            } catch {
                try? String(describing: error).write(to: URL.documentsDirectory.appending(path: "failure.txt"), atomically: true, encoding: .utf8)
            }
        }
        #endif
        .buttonStyle(.plain)
        .tint(Deck.accent(scheme))
        .sheet(item: $panel) { selection in
            switch selection {
            case .player: PlayerScreen().presentationDragIndicator(.hidden)
            case .lists: PlaylistShelf()
            case .edit(let song): TrackEditor(track: song)
            case .sound: SoundSettings(engine: model.engine, track: model.current)
            }
        }
        .sheet(item: $newListTrack) { track in PlaylistEditor(list: Playlist(name: "", tracks: [track.id])) }
        .fileImporter(isPresented: $importing, allowedContentTypes: folder ? [.folder] : [.audio, .mpeg4Movie],
                      allowsMultipleSelection: !folder) { result in
            switch result {
            case .success(let urls): model.ingest(urls, folder: folder)
            case .failure(let e):
                if (e as NSError).code != NSUserCancelledError { model.notice = e.localizedDescription }
            }
        }
        .confirmationDialog("从手机曲库移除《\(deletion?.title ?? "")》？",
                            isPresented: Binding(get: { deletion != nil }, set: { if !$0 { deletion = nil } }),
                            titleVisibility: .visible, presenting: deletion) { song in
            Button("移除本机副本", role: .destructive) { model.delete(song) }
        } message: { _ in Text("同时从手机歌单移除，电脑和导入来源的文件保留。") }
        .overlay {
            if let progress = model.progress {
                ZStack {
                    Color.black.opacity(0.42).ignoresSafeArea()
                    VStack(spacing: 17) {
                        HStack { Text("导入曲库").bold(); Spacer(); Text(model.progressText).monospacedDigit() }
                        ProgressView(value: progress)
                        Button("取消导入", action: model.cancelImport)
                    }.padding(24).frame(maxWidth: 320).background(.regularMaterial, in: RoundedRectangle(cornerRadius: 9)).padding()
                }
            }
        }
        .modifier(DeckAlert())
    }

    private func pick(folder value: Bool) {
        folder = value
        importing = true
    }

    private var header: some View {
        HStack(spacing: 12) {
            Mark()
            Text("帝江声轨").font(.title3.bold()).lineLimit(1).minimumScaleFactor(0.75)
            Spacer()
            if !model.catalog.tracks.isEmpty {
                Button {
                    withAnimation(.easeInOut(duration: 0.18)) { searching.toggle() }
                    if !searching { query = "" }
                } label: { Image(systemName: searching ? "xmark" : "magnifyingglass").frame(width: 36, height: 44) }
                    .accessibilityLabel("搜索")
            }
            Button { panel = .sound } label: { Image(systemName: "slider.horizontal.3").frame(width: 36, height: 44) }
                .accessibilityLabel("均衡器与响度")
            Menu {
                Button { pick(folder: true) } label: { Label("导入电脑曲库", systemImage: "folder") }
                Button { pick(folder: false) } label: { Label("导入音频文件", systemImage: "music.note") }
            } label: {
                Image(systemName: "square.and.arrow.down").fontWeight(.medium).foregroundStyle(Deck.ink)
                    .frame(width: 40, height: 36).background(Deck.gold)
            }.accessibilityLabel("导入")
        }.padding(.horizontal, 16).padding(.vertical, 7)
    }

    private var welcome: some View {
        VStack(spacing: 0) {
            CrystalView(playing: false, levels: { (0,0,0) }).frame(maxWidth: 410, maxHeight: 400)
            VStack(alignment: .leading, spacing: 16) {
                HStack { Text("本地曲库").font(.title.bold()); Spacer(); Hazard() }
                Button { pick(folder: true) } label: {
                    Label("导入电脑曲库", systemImage: "folder").font(.headline)
                        .frame(maxWidth: .infinity, minHeight: 50).foregroundStyle(Deck.ink).background(Deck.gold)
                }
                Button { pick(folder: false) } label: {
                    Label("从「文件」选择音频", systemImage: "square.and.arrow.down")
                        .frame(maxWidth: .infinity, minHeight: 48).background(.primary.opacity(0.07))
                }
            }.padding(.horizontal, 24).frame(maxWidth: 480)
            Spacer(minLength: 18)
        }.frame(maxWidth: .infinity, maxHeight: .infinity)
    }

    private var tabs: some View {
        VStack(spacing: 14) {
            HStack(spacing: 10) {
                Button { panel = .lists } label: {
                    HStack(spacing: 8) {
                        Text(model.catalog.name(of: model.shelf)).font(.title2.bold()).lineLimit(1)
                        Image(systemName: "chevron.down").font(.callout.weight(.bold))
                    }
                }
                Spacer(minLength: 0)
                Text("\(filtered.count) 首").font(.caption.monospacedDigit()).foregroundStyle(.secondary)
                Hazard()
            }
            ScrollView(.horizontal, showsIndicators: false) {
                HStack(spacing: 6) {
                    Button { panel = .lists } label: {
                        Label("歌单", systemImage: "music.note.list").padding(.horizontal, 12).frame(height: 35)
                            .overlay(Rectangle().strokeBorder(.primary.opacity(0.22)))
                    }
                    ForEach(Shelf.reserved + model.catalog.playlists.map(\.id), id: \.self) { id in
                        let active = model.shelf == id
                        Button { model.shelf = id; query = "" } label: {
                            Text(model.catalog.name(of: id)).foregroundStyle(active ? Deck.ink : Color.primary)
                                .padding(.horizontal, 13).frame(height: 35)
                                .background(active ? Deck.gold : Color.primary.opacity(0.06))
                        }
                    }
                }.font(.subheadline.weight(.medium))
            }
        }.padding(.leading, 16).padding(.trailing, 14).padding(.vertical, 10)
        .onChange(of: model.shelf) { _, _ in query = "" }
    }

    private var searchField: some View {
        HStack {
            Image(systemName: "magnifyingglass").foregroundStyle(.secondary)
            TextField("搜索曲名、艺术家、标签或乐章", text: $query)
                .focused($searchFocus).submitLabel(.search).onAppear { searchFocus = true }
            if !query.isEmpty { Button { query = "" } label: { Image(systemName: "xmark.circle.fill") } }
        }.padding(10).background(.primary.opacity(0.06)).padding(.horizontal, 16)
    }

    private var library: some View {
        let tracks = filtered
        return List {
            ForEach(Array(tracks.enumerated()), id: \.element.id) { offset, track in
                let selected = model.current?.id == track.id
                HStack(spacing: 6) {
                    Button { model.play(track, source: model.shelf) } label: {
                        TrackRow(track: track, number: offset + 1, selected: selected)
                    }
                    Menu { actions(track) } label: {
                        Image(systemName: "ellipsis").frame(width: 38, height: 46).contentShape(Rectangle())
                    }.accessibilityLabel("歌曲操作")
                }
                .contextMenu { actions(track) }
                .listRowBackground(selected ? Deck.gold.opacity(scheme == .dark ? 0.12 : 0.18) : Color.clear)
                .listRowInsets(EdgeInsets(top: 5, leading: 10, bottom: 5, trailing: 8))
                .swipeActions(edge: .leading) {
                    Button { model.favorite(track.id) } label: { Image(systemName: model.catalog.favorites.contains(track.id) ? "heart.slash" : "heart") }
                        .tint(.pink)
                }
            }
        }.listStyle(.plain).scrollContentBackground(.hidden).scrollDismissesKeyboard(.immediately)
            .overlay { if tracks.isEmpty { ContentUnavailableView(query.isEmpty ? "暂无歌曲" : "未找到歌曲", systemImage: "music.note.list") } }
    }

    @ViewBuilder private func actions(_ track: Track) -> some View {
        Button { model.favorite(track.id) } label: {
            Label(model.catalog.favorites.contains(track.id) ? "取消喜欢" : "我喜欢", systemImage: "heart")
        }
        Menu("加入歌单", systemImage: "text.badge.plus") {
            Button("新建歌单") { newListTrack = track }
            ForEach(model.catalog.playlists) { list in
                Button {
                    var changed = list
                    changed.tracks.append(track.id)
                    model.savePlaylist(changed)
                } label: {
                    if list.tracks.contains(track.id) { Label(list.name, systemImage: "checkmark") }
                    else { Text(list.name) }
                }.disabled(list.tracks.contains(track.id))
            }
        }
        if let list = model.catalog.playlists.first(where: { $0.id == model.shelf }) {
            Button("从此歌单移除", systemImage: "text.badge.minus") {
                var changed = list
                changed.tracks.removeAll { $0 == track.id }
                model.savePlaylist(changed)
            }
        }
        Button("编辑歌曲与乐章", systemImage: "pencil") { panel = .edit(track) }
        Button("从本机移除", systemImage: "trash", role: .destructive) { deletion = track }
    }
}

struct TrackRow: View {
    var track: Track
    var number: Int
    var selected: Bool
    @Environment(\.colorScheme) private var scheme
    var body: some View {
        HStack(spacing: 10) {
            Group {
                if selected { Image(systemName: "waveform").foregroundStyle(Deck.accent(scheme)) }
                else { Text(String(format: "%02d", number)).font(.caption.monospacedDigit()).foregroundStyle(.secondary) }
            }.frame(width: 30)
            VStack(alignment: .leading, spacing: 5) {
                Text(track.title).font(.body.weight(selected ? .bold : .medium)).lineLimit(1)
                let extra = track.artist.isEmpty ? track.tags.prefix(3).joined(separator: " / ") : track.artist
                HStack(spacing: 8) {
                    if !extra.isEmpty { Text(extra).lineLimit(1) }
                    Text(track.format).font(.caption2.monospaced()).fixedSize()
                    if !track.chapters.isEmpty { Image(systemName: "list.bullet").font(.caption2) }
                }.font(.caption).foregroundStyle(.secondary)
            }
            Spacer(minLength: 0)
            Text(Deck.time(track.duration)).font(.caption.monospacedDigit()).foregroundStyle(.secondary)
        }.frame(minHeight: 51).contentShape(Rectangle())
    }
}

struct PlaylistShelf: View {
    @EnvironmentObject private var model: PlayerModel
    @Environment(\.dismiss) private var dismiss
    @State private var edit: Playlist?
    @State private var remove: Playlist?
    var body: some View {
        NavigationStack {
            List {
                ForEach(Shelf.reserved, id: \.self) { id in
                    Button { model.shelf = id; dismiss() } label: { row(id) }
                }
                Section("我的歌单") {
                    ForEach(model.catalog.playlists) { list in
                        HStack {
                            Button { model.shelf = list.id; dismiss() } label: { row(list.id) }
                            Button { edit = list } label: { Image(systemName: "pencil").frame(width: 36, height: 38) }
                                .accessibilityLabel("编辑歌单")
                        }.swipeActions {
                            Button("删除", role: .destructive) { remove = list }
                        }.contextMenu {
                            Button("编辑歌单") { edit = list }
                            Button("删除歌单", role: .destructive) { remove = list }
                        }
                    }
                }
            }.buttonStyle(.plain).navigationTitle("歌单")
                .toolbar {
                    ToolbarItem(placement: .cancellationAction) { Button("完成") { dismiss() } }
                    ToolbarItem(placement: .primaryAction) { Button("新建", systemImage: "plus") { edit = Playlist(name: "", tracks: []) } }
                }
                .sheet(item: $edit) { list in PlaylistEditor(list: list) }
                .confirmationDialog("删除歌单《\(remove?.name ?? "")》？歌曲仍在本机曲库中。",
                                    isPresented: Binding(get: { remove != nil }, set: { if !$0 { remove = nil } }),
                                    titleVisibility: .visible, presenting: remove) { list in
                    Button("删除歌单", role: .destructive) { model.removePlaylist(list.id) }
                }
        }
    }
    private func row(_ id: String) -> some View {
        HStack {
            Text(model.catalog.name(of: id)).lineLimit(2)
            Spacer()
            if model.shelf == id { Image(systemName: "checkmark") }
            Text("\(model.catalog.ids(in: id).count)").foregroundStyle(.secondary).monospacedDigit()
        }.frame(minHeight: 38).contentShape(Rectangle())
    }
}

struct PlaylistEditor: View {
    @EnvironmentObject private var model: PlayerModel
    @Environment(\.dismiss) private var dismiss
    @State var list: Playlist
    @State private var query = ""

    var body: some View {
        NavigationStack {
            List {
                Section {
                    TextField("歌单名称", text: $list.name)
                }
                Section("已选 \(list.tracks.count) 首") {
                    ForEach(model.songs(list.tracks)) { track in
                        Text(track.title).lineLimit(1)
                    }
                    .onDelete { list.tracks.remove(atOffsets: $0) }
                    .onMove { from, to in list.tracks.move(fromOffsets: from, toOffset: to) }
                }
                Section("添加歌曲") {
                    TextField("搜索曲库", text: $query)
                    ForEach(model.catalog.tracks.filter { !list.tracks.contains($0.id) && (query.isEmpty || $0.searchable.localizedStandardContains(query)) }) { track in
                        Button { list.tracks.append(track.id) } label: { Label(track.title, systemImage: "plus.circle").lineLimit(1) }
                    }
                }
            }.environment(\.editMode, .constant(.active))
                .navigationBarTitleDisplayMode(.inline).navigationTitle("编辑歌单")
                .toolbar {
                    ToolbarItem(placement: .cancellationAction) { Button("取消") { dismiss() } }
                    ToolbarItem(placement: .confirmationAction) {
                        Button("保存") {
                            list.name = list.name.trimmingCharacters(in: .whitespacesAndNewlines)
                            model.savePlaylist(list)
                            dismiss()
                        }.disabled(list.name.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
                    }
                }
        }
    }
}
