import SwiftUI
import Foundation

private let markerYellow = Color(red: 1, green: 223.0 / 255, blue: 0)

private enum TrackPoint: Hashable, Identifiable {
    case start, end, chapter(Int), newChapter
    var id: Self { self }
    var name: String {
        switch self {
        case .start: return "片段起点"
        case .end: return "片段终点"
        case .chapter: return "编辑标记"
        case .newChapter: return "添加标记"
        }
    }
}

private enum TrackTime {
    static func parts(_ value: Double) -> (minutes: String, seconds: String) {
        let ms = Int((value * 1000).rounded())
        return (String(ms / 60000), String(format: "%02d.%03d", ms / 1000 % 60, ms % 1000))
    }

    static func label(_ value: Double) -> String {
        let t = parts(value)
        return "\(t.minutes):\(t.seconds)"
    }
}

@MainActor
struct TrackEditor: View {
    @EnvironmentObject var model: PlayerModel
    @Environment(\.dismiss) private var dismiss
    @Environment(\.colorScheme) private var scheme
    @State var track: Track
    @State private var tags: String
    @State private var point: TrackPoint?
    @State private var saveError: String?
    // The player can advance to the next song while this sheet is open.
    @State private var original: Track

    init(track: Track) {
        _original = State(initialValue: track)
        _track = State(initialValue: track)
        _tags = State(initialValue: track.tags.joined(separator: "\n"))
    }

    private var title: String { track.title.trimmingCharacters(in: .whitespacesAndNewlines) }
    private var changed: Bool { track != original || tags != original.tags.joined(separator: "\n") }

    var body: some View {
        NavigationStack {
            Form {
                Section("曲目信息") {
                    LabeledContent("曲名") {
                        TextField("必填", text: $track.title, axis: .vertical)
                            .multilineTextAlignment(.trailing)
                    }
                    LabeledContent("艺术家") {
                        TextField("选填", text: $track.artist, axis: .vertical)
                            .multilineTextAlignment(.trailing)
                    }
                    LabeledContent("标签") {
                        TextField("每行一个", text: $tags, axis: .vertical)
                            .multilineTextAlignment(.trailing)
                            .lineLimit(1...6)
                    }
                    if title.isEmpty { Text("请填写曲名").foregroundStyle(.red).font(.footnote) }
                }
                Section {
                    Toggle("只播放指定片段", isOn: $track.trimEnabled).tint(markerYellow)
                    pointButton(.start, label: "起点", time: track.start)
                    pointButton(.end, label: "终点", time: track.end)
                    if track.start != 0 || track.end != track.duration {
                        Button("恢复完整时长") {
                            track.start = 0
                            track.end = track.duration
                        }
                    }
                } header: {
                    Text("播放片段")
                } footer: {
                    Text("全曲 \(TrackTime.label(track.duration)) · 片段 \(TrackTime.label(track.end - track.start))")
                        .monospacedDigit()
                }
                Section {
                    Button { point = .newChapter } label: {
                        Label("添加乐章标记", systemImage: "plus.circle.fill")
                    }
                    ForEach(Array(track.chapters.enumerated()), id: \.offset) { index, chapter in
                        pointButton(.chapter(index), label: chapter.title, time: chapter.start)
                    }
                    .onDelete { track.chapters.remove(atOffsets: $0) }
                } header: {
                    Text("乐章标记 · \(track.chapters.count)")
                } footer: {
                    Text("时间从全曲开头算起。轻点标记可改名和调节位置，左滑可删除。")
                }
            }
            .scrollDismissesKeyboard(.interactively)
            .navigationTitle("编辑曲目")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("取消") { dismiss() }
                }
                ToolbarItem(placement: .confirmationAction) {
                    Button("保存", action: save).disabled(title.isEmpty)
                }
            }
            .sheet(item: $point) { target in
                TrackPointEditor(track: track, point: target, current: currentTime) { result in
                    point = nil
                    track = result
                }
            }
            .alert("未能保存", isPresented: Binding(get: { saveError != nil }, set: { if !$0 { saveError = nil } })) {
                Button("好", role: .cancel) { saveError = nil }
            } message: {
                Text(saveError ?? "")
            }
        }
        .tint(scheme == .dark ? markerYellow : Color(red: 0.49, green: 0.33, blue: 0))
        .interactiveDismissDisabled(changed)
    }

    private func pointButton(_ target: TrackPoint, label: String, time: Double) -> some View {
        Button { point = target } label: {
            HStack {
                Text(label).foregroundStyle(.primary).lineLimit(2)
                Spacer(minLength: 6)
                Text(TrackTime.label(time))
                    .font(.subheadline.monospacedDigit())
                    .foregroundStyle(.black)
                    .padding(.horizontal, 7)
                    .padding(.vertical, 4)
                    .background(markerYellow, in: RoundedRectangle(cornerRadius: 4))
                    .fixedSize()
            }
        }
    }

    private func currentTime() -> Double? {
        guard model.catalog.currentID == track.id, model.engine.duration > 0 else { return nil }
        return min(track.duration, max(0, model.engine.position))
    }

    private func save() {
        guard !title.isEmpty else { return }
        guard model.catalog.tracks.first(where: { $0.id == track.id }) == original else {
            saveError = "曲目已经变更，请重新打开编辑页。"
            return
        }
        var result = track
        result.title = title
        result.artist = track.artist.trimmingCharacters(in: .whitespacesAndNewlines)
        if tags != original.tags.joined(separator: "\n") {
            result.tags = tags.components(separatedBy: .newlines)
                .map { $0.trimmingCharacters(in: .whitespaces) }
                .filter { !$0.isEmpty }
                .unique()
        }
        result.normalize()
        model.update(result)
        if model.catalog.tracks.first(where: { $0.id == result.id }) == result {
            dismiss()
        } else {
            saveError = model.notice ?? "曲库写入失败，请重试。"
        }
    }
}

@MainActor
private struct TrackPointEditor: View {
    @Environment(\.dismiss) private var dismiss
    @Environment(\.colorScheme) private var scheme
    let track: Track
    let point: TrackPoint
    let current: @MainActor () -> Double?
    let apply: (Track) -> Void
    @State private var name: String
    @State private var exact: Double
    @State private var minutes: String
    @State private var seconds: String
    private enum Field: Hashable { case name, minutes, seconds }
    @FocusState private var field: Field?

    init(track: Track, point: TrackPoint, current: @escaping @MainActor () -> Double?,
         apply: @escaping (Track) -> Void) {
        self.track = track
        self.point = point
        self.current = current
        self.apply = apply
        let time: Double
        var title = ""
        switch point {
        case .start: time = track.start
        case .end: time = track.end
        case .chapter(let index):
            let marker = track.chapters.indices.contains(index) ? track.chapters[index] : nil
            time = marker?.start ?? 0
            title = marker?.title ?? ""
        case .newChapter:
            title = "第 \(track.chapters.count + 1) 乐章"
            if let playhead = current() {
                time = playhead
            } else if let last = track.chapters.last, last.start >= track.lower {
                time = (last.start + track.duration) / 2
            } else {
                time = track.lower
            }
        }
        let fields = TrackTime.parts(time)
        _name = State(initialValue: title)
        _exact = State(initialValue: time)
        _minutes = State(initialValue: fields.minutes)
        _seconds = State(initialValue: fields.seconds)
    }

    private var isChapter: Bool { point != .start && point != .end }
    private var cleanName: String { name.trimmingCharacters(in: .whitespacesAndNewlines) }

    private var value: Double? {
        // Renaming a chapter must preserve the original audio timestamp,
        // including any precision beyond the three displayed decimals.
        let original = TrackTime.parts(exact)
        if minutes == original.minutes, seconds == original.seconds { return exact }
        let text = seconds.replacingOccurrences(of: ",", with: ".")
        let pieces = text.split(separator: ".", omittingEmptySubsequences: false)
        guard !text.isEmpty, minutes.allSatisfy(\.isNumber), let m = Int(minutes),
              pieces.count <= 2, pieces.allSatisfy({ $0.allSatisfy(\.isNumber) }),
              pieces.count == 1 || pieces[1].count <= 3,
              let s = Double(text), s >= 0, s < 60 else { return nil }
        let time = ((Double(m) * 60 + s) * 1000).rounded() / 1000
        if point == .end, time == (track.duration * 1000).rounded() / 1000 {
            return track.duration
        }
        return time
    }

    private var problem: String? {
        guard let value else { return "请填写分和秒。秒数应小于 60，最多保留三位小数。" }
        guard value >= 0, value <= track.duration else { return "时间超出全曲时长。" }
        if point == .start && value >= track.end { return "起点需早于终点。" }
        if point == .end && value <= track.start { return "终点需晚于起点。" }
        if isChapter {
            guard !cleanName.isEmpty else { return "请填写乐章名称。" }
            guard value < track.duration else { return "标记需放在曲目结束前。" }
            for (i, marker) in track.chapters.enumerated() where point != .chapter(i) {
                if (marker.start * 1000).rounded() == (value * 1000).rounded() {
                    return "这个位置已有标记，请换一个时间。"
                }
            }
        }
        return nil
    }

    private func setTime(_ time: Double) {
        let ms = (time * 1000).rounded() / 1000
        let bounded = time >= track.duration ? track.duration : max(0, min(track.duration, ms))
        let fields = TrackTime.parts(bounded)
        exact = bounded
        minutes = fields.minutes
        seconds = fields.seconds
    }

    var body: some View {
        NavigationStack {
            Form {
                if isChapter {
                    Section("乐章名称") {
                        TextField("乐章名称", text: $name, axis: .vertical)
                            .focused($field, equals: .name)
                    }
                }
                Section {
                    HStack {
                        TextField("0", text: $minutes)
                            .keyboardType(.numberPad)
                            .accessibilityLabel("分")
                            .focused($field, equals: .minutes)
                        Text("分")
                        TextField("00.000", text: $seconds)
                            .keyboardType(.decimalPad)
                            .accessibilityLabel("秒")
                            .focused($field, equals: .seconds)
                        Text("秒")
                    }
                    .multilineTextAlignment(.center)
                    .monospacedDigit()
                    .textFieldStyle(.roundedBorder)
                    positionControl
                    if current() != nil {
                        Button {
                            if let time = current() { setTime(time) }
                        } label: {
                            Label("取当前播放位置", systemImage: "scope")
                        }
                    }
                } header: {
                    Text("时间位置")
                } footer: {
                    if let problem {
                        Text(problem).foregroundStyle(.red)
                    } else {
                        Text("拖动滑块定位，或输入精确时间。微调单位为秒。")
                    }
                }
                if case .chapter(let index) = point {
                    Button("删除标记", role: .destructive) {
                        guard track.chapters.indices.contains(index) else { return }
                        var result = track
                        result.chapters.remove(at: index)
                        apply(result)
                    }
                }
            }
            .scrollDismissesKeyboard(.interactively)
            .navigationTitle(point.name)
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) { Button("取消") { dismiss() } }
                ToolbarItem(placement: .confirmationAction) {
                    Button("完成", action: commit).disabled(problem != nil)
                }
                ToolbarItemGroup(placement: .keyboard) {
                    Spacer()
                    Button("收起键盘") { field = nil }
                }
            }
        }
        .tint(scheme == .dark ? markerYellow : Color(red: 0.49, green: 0.33, blue: 0))
    }

    private var positionControl: some View {
        VStack(spacing: 8) {
            Slider(value: Binding(get: { min(track.duration, value ?? exact) }, set: setTime),
                   in: 0...track.duration)
                .tint(markerYellow)
                .accessibilityLabel(point.name)
                .accessibilityValue(TrackTime.label(min(track.duration, value ?? exact)))
            HStack {
                Text("0:00")
                Spacer()
                Text(TrackTime.label(track.duration))
            }
            .font(.caption.monospacedDigit())
            .foregroundStyle(.secondary)
            HStack(spacing: 6) {
                nudge("−1", by: -1)
                nudge("−0.1", by: -0.1)
                nudge("+0.1", by: 0.1)
                nudge("+1", by: 1)
            }
            .buttonStyle(.bordered)
        }
    }

    private func nudge(_ label: String, by delta: Double) -> some View {
        Button {
            setTime((value ?? exact) + delta)
        } label: {
            Text(label).font(.subheadline.monospacedDigit()).frame(maxWidth: .infinity)
        }
        .accessibilityLabel("\(label) 秒")
    }

    private func commit() {
        guard problem == nil, let value else { return }
        var result = track
        switch point {
        case .start: result.start = value
        case .end: result.end = value
        case .newChapter: result.chapters.append(Chapter(title: cleanName, start: value))
        case .chapter(let i):
            guard result.chapters.indices.contains(i) else { return }
            result.chapters[i] = Chapter(title: cleanName, start: value)
        }
        result.chapters.sort { $0.start < $1.start }
        apply(result)
    }
}
