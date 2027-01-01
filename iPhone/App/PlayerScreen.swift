import SwiftUI
import Combine

struct MiniPlayer: View {
    @EnvironmentObject private var model: PlayerModel
    @ObservedObject var engine: PlaybackEngine
    let track: Track
    let open: () -> Void

    var body: some View {
        VStack(spacing: 0) {
            GeometryReader { size in
                Rectangle().fill(.secondary.opacity(0.18))
                    .overlay(alignment: .leading) {
                        Deck.gold.frame(width: size.size.width * min(1, max(0, engine.position / max(track.duration, 0.001))))
                    }
            }.frame(height: 3)
            HStack(spacing: 8) {
                Button(action: open) {
                    HStack(spacing: 12) {
                        Image(systemName: "chevron.up").font(.headline)
                        VStack(alignment: .leading, spacing: 4) {
                            Text(track.title).font(.subheadline.bold()).lineLimit(1)
                            Text(Deck.time(engine.position) + "  /  " + Deck.time(track.duration))
                                .font(.caption.monospacedDigit()).foregroundStyle(.secondary)
                        }
                        Spacer(minLength: 0)
                    }.contentShape(Rectangle())
                }.accessibilityHint("展开播放器")
                Button(action: model.toggle) {
                    Image(systemName: engine.isPlaying ? "pause.fill" : "play.fill")
                        .foregroundStyle(Deck.ink).frame(width: 44, height: 44).background(Deck.gold, in: Circle())
                }.accessibilityLabel(engine.isPlaying ? "暂停" : "播放")
                Button { model.step() } label: { Image(systemName: "forward.end.fill").frame(width: 44, height: 44) }
                    .accessibilityLabel("下一首")
            }.padding(.leading, 20).padding(.trailing, 10).padding(.vertical, 11)
        }.background(.ultraThinMaterial)
    }
}

private enum PlayerPanel: String, Identifiable {
    case sound, edit, queue
    var id: String { rawValue }
}

struct PlayerScreen: View {
    @EnvironmentObject private var model: PlayerModel
    @Environment(\.dismiss) private var dismiss
    @Environment(\.colorScheme) private var scheme
    @State private var panel: PlayerPanel?

    var body: some View {
        GeometryReader { proxy in
            VStack(spacing: 0) {
                RegisterStrip()
                HStack {
                    Button { dismiss() } label: { Image(systemName: "chevron.down").font(.headline).frame(width: 44, height: 44) }
                        .accessibilityLabel("收起")
                    Text("NOW  PLAYING").font(.caption2.monospaced().bold())
                        .padding(.horizontal, 10).padding(.vertical, 4)
                        .foregroundStyle(scheme == .dark ? Deck.ink : .white)
                        .background(scheme == .dark ? Color.white : Deck.ink)
                    Hazard()
                    Spacer()
                    Button { panel = .sound } label: { Image(systemName: "slider.horizontal.3").frame(width: 44, height: 44) }
                        .accessibilityLabel("均衡器与响度")
                    Button { panel = .edit } label: { Image(systemName: "pencil").frame(width: 44, height: 44) }
                        .accessibilityLabel("编辑歌曲与乐章")
                }.padding(.horizontal, 8).padding(.top, 7)

                if let track = model.current {
                    let width = min(520, proxy.size.width)
                    let size = max(164, min(width * 1.09, proxy.size.height - 410))
                    ViewThatFits(in: .vertical) {
                        components(track, art: size)
                        ScrollView { components(track, art: max(146, size - 48)) }
                    }.frame(maxWidth: 540)
                }
            }.frame(maxWidth: .infinity)
        }
        .background(Backdrop()).buttonStyle(.plain)
        .sheet(item: $panel) { selection in
            switch selection {
            case .edit: if let track = model.current { TrackEditor(track: track) }
            case .sound: SoundSettings(engine: model.engine, track: model.current)
            case .queue: QueueScreen()
            }
        }
        .modifier(DeckAlert())
    }

    private func components(_ track: Track, art: CGFloat) -> some View {
        VStack(alignment: .leading, spacing: 0) {
            ReactiveArt(engine: model.engine).frame(maxWidth: .infinity).frame(height: art)
            VStack(alignment: .leading, spacing: 11) {
                HStack(alignment: .center) {
                    Text(track.title).font(.title.bold()).lineLimit(2).minimumScaleFactor(0.70)
                        .frame(maxWidth: .infinity, alignment: .leading)
                    let liked = model.catalog.favorites.contains(track.id)
                    Button { model.favorite(track.id) } label: {
                        Image(systemName: liked ? "heart.fill" : "heart")
                            .font(.title2).foregroundStyle(liked ? Deck.accent(scheme) : Color.primary)
                            .frame(width: 44, height: 44)
                    }.accessibilityLabel(liked ? "取消喜欢" : "我喜欢")
                }
                if !track.artist.isEmpty { Text(track.artist).lineLimit(1).foregroundStyle(.secondary) }
                HStack(spacing: 10) {
                    Text(track.format).font(.caption.monospaced().bold()).padding(.horizontal, 7).padding(.vertical, 3)
                        .overlay(Rectangle().stroke(.secondary, lineWidth: 0.5))
                    Text(track.tags.isEmpty ? model.catalog.name(of: model.catalog.source) : track.tags.joined(separator: "  /  "))
                        .lineLimit(1).font(.caption).foregroundStyle(.secondary)
                }
                Timeline(engine: model.engine, track: track) { panel = .edit }.id(track.id)
                Transport(engine: model.engine) { panel = .queue }
            }.padding(.horizontal, 24).padding(.vertical, 14)
        }
    }
}

private struct ReactiveArt: View {
    let engine: PlaybackEngine
    @State private var playing = false
    var body: some View {
        CrystalView(playing: playing, levels: { engine.levels() })
            .onReceive(engine.$isPlaying.removeDuplicates()) { playing = $0 }
    }
}

private struct Transport: View {
    @EnvironmentObject var model: PlayerModel
    @ObservedObject var engine: PlaybackEngine
    let queue: () -> Void
    var body: some View {
        HStack(spacing: 0) {
            Button(action: model.cycle) {
                Image(systemName: model.catalog.order.symbol).frame(width: 44, height: 44)
            }.accessibilityLabel(model.catalog.order.name).accessibilityHint("切换播放顺序")
            Spacer(minLength: 0)
            Button { model.step(back: true) } label: {
                Image(systemName: "backward.end.fill").frame(width: 44, height: 48)
            }.accessibilityLabel("上一首")
            Spacer(minLength: 0)
            Button(action: model.toggle) {
                Image(systemName: engine.isPlaying ? "pause.fill" : "play.fill").font(.title)
                    .foregroundStyle(Deck.ink).frame(width: 66, height: 66).background(Deck.gold, in: Circle())
            }.accessibilityLabel(engine.isPlaying ? "暂停" : "播放")
            Spacer(minLength: 0)
            Button { model.step() } label: {
                Image(systemName: "forward.end.fill").frame(width: 44, height: 48)
            }.accessibilityLabel("下一首")
            Spacer(minLength: 0)
            Button(action: queue) { Image(systemName: "music.note.list").frame(width: 44, height: 44) }
                .accessibilityLabel("播放队列")
        }.font(.title3).padding(.vertical, 7)
        Text(model.catalog.order.name + "   /   " + model.catalog.name(of: model.catalog.source))
            .font(.caption).lineLimit(1).foregroundStyle(.secondary).frame(maxWidth: .infinity)
    }
}

private struct Timeline: View {
    @EnvironmentObject var model: PlayerModel
    @Environment(\.colorScheme) var scheme
    @ObservedObject var engine: PlaybackEngine
    let track: Track
    let adjust: () -> Void
    @State private var scrub: Double?
    private var time: Double { scrub ?? engine.position }
    private var duration: Double { max(0.001, track.duration) }
    private var currentChapter: String { track.chapters.last { $0.start <= time + 0.05 }?.title ?? "乐章" }
    private var accent: Color { Deck.accent(scheme) }
    private var canTrim: Bool { track.start > 0 || track.end < track.duration - 0.01 }

    var body: some View {
        VStack(spacing: 0) {
            HStack(spacing: 12) {
                if !track.chapters.isEmpty {
                    Menu {
                        ForEach(Array(track.chapters.enumerated()), id: \.offset) { _, chapter in
                            Button(Deck.time(chapter.start) + "  " + chapter.title) { engine.seek(to: chapter.start) }
                                .disabled(track.trimEnabled && chapter.start >= track.end)
                        }
                    } label: {
                        HStack(spacing: 5) {
                            Text(currentChapter).lineLimit(1)
                            Image(systemName: "chevron.down").font(.caption2)
                        }.frame(minHeight: 36)
                    }
                }
                Spacer(minLength: 0)
                Button {
                    if !canTrim { adjust(); return }
                    var changed = track
                    changed.trimEnabled.toggle()
                    model.update(changed)
                } label: {
                    Text(canTrim ? (track.trimEnabled ? "演奏段" : "完整录音") : "微调")
                        .fixedSize().font(.caption.weight(.semibold))
                        .padding(.horizontal, 10).padding(.vertical, 6)
                        .background(canTrim && track.trimEnabled ? Deck.gold.opacity(0.19) : .primary.opacity(0.07))
                        .overlay(Rectangle().stroke(accent.opacity(0.5), lineWidth: 0.6))
                }
            }.font(.subheadline).foregroundStyle(accent).frame(minHeight: 38)
            GeometryReader { s in
                let width = max(1, s.size.width - 12)
                let x = 6 + width * CGFloat(min(1, max(0, time / duration)))
                ZStack(alignment: .topLeading) {
                    Rectangle().fill(.secondary.opacity(0.38)).frame(width: width, height: 3).offset(x: 6, y: 27)
                    Rectangle().fill(accent).frame(width: max(0, x - 6), height: 3).offset(x: 6, y: 27)
                    if canTrim {
                        ForEach([track.start, track.end], id: \.self) { mark in
                            Image(systemName: "arrowtriangle.down.fill").font(.system(size: 11))
                                .foregroundStyle(accent).opacity(track.trimEnabled ? 1 : 0.35)
                                .offset(x: width * CGFloat(mark / duration), y: 2)
                        }
                    }
                    ForEach(Array(track.chapters.enumerated()), id: \.offset) { _, chapter in
                        Circle().fill(.white).overlay(Circle().stroke(Deck.ink, lineWidth: 1))
                            .frame(width: 7, height: 7).offset(x: 2.5 + width * CGFloat(chapter.start / duration), y: 16)
                    }
                    Circle().fill(Deck.gold).overlay(Circle().stroke(Deck.ink, lineWidth: 1.2))
                        .frame(width: 13, height: 13).offset(x: x - 6.5, y: 22)
                }
                .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
                .contentShape(Rectangle())
                .gesture(DragGesture(minimumDistance: 0).onChanged { ev in
                    let raw = Double((ev.location.x - 6) / width) * duration
                    scrub = min(track.upper, max(track.lower, raw))
                }.onEnded { ev in
                    let raw = Double((ev.location.x - 6) / width) * duration
                    let near = track.chapters.min { abs($0.start - raw) < abs($1.start - raw) }
                    let tap = abs(ev.translation.width) < 4 && abs(ev.translation.height) < 5
                    if tap, let near, near.start < track.upper, abs(near.start - raw) * Double(width) < duration * 11 {
                        engine.seek(to: near.start)
                    } else { engine.seek(to: min(max(track.lower, track.upper - 0.05), scrub ?? raw)) }
                    scrub = nil
                })
            }.frame(height: 44)
            .accessibilityElement().accessibilityLabel("播放进度").accessibilityValue(Deck.time(time))
            .accessibilityAdjustableAction { direction in engine.seek(to: time + (direction == .increment ? 10 : -10)) }
            HStack {
                Text(Deck.time(time)).foregroundStyle(accent).bold()
                Spacer()
                if track.trimEnabled && canTrim {
                    Text(Deck.time(track.start) + " – " + Deck.time(track.end)).font(.caption2).foregroundStyle(.secondary)
                    Spacer()
                }
                Text(Deck.time(duration))
            }.monospacedDigit().font(.caption)
        }
    }
}

private struct QueueScreen: View {
    @EnvironmentObject var model: PlayerModel
    @Environment(\.dismiss) var dismiss
    var body: some View {
        NavigationStack {
            List {
                ForEach(Array(model.queued.enumerated()), id: \.element.id) { i, track in
                    Button {
                        model.play(track, source: model.catalog.source)
                        dismiss()
                    } label: {
                        TrackRow(track: track, number: i + 1, selected: model.current?.id == track.id)
                    }.buttonStyle(.plain)
                }
            }.listStyle(.plain).navigationTitle("播放队列")
                .navigationBarTitleDisplayMode(.inline)
                .toolbar { Button("完成") { dismiss() } }
        }.presentationDetents([.medium, .large])
    }
}
