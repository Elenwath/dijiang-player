import AVFoundation
import SwiftUI

@MainActor
struct SoundSettings: View {
    @ObservedObject var engine: PlaybackEngine
    let track: Track?
    @Environment(\.dismiss) private var dismiss
    @Environment(\.colorScheme) private var scheme
    @State private var sampleRate: Double?

    init(engine: PlaybackEngine, track: Track?) {
        self.engine = engine
        self.track = track
    }

    private var gold: Color {
        scheme == .dark ? Color(red: 1, green: 0.78, blue: 0.29)
                        : Color(red: 0.57, green: 0.32, blue: 0)
    }

    var body: some View {
        NavigationStack {
            Form {
                loudness
                equalizer
            }
            .navigationTitle("音效")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .confirmationAction) {
                    Button("完成") { dismiss() }
                }
            }
        }
        .tint(gold)
        .task(id: track?.file) {
            sampleRate = nil
            guard let track else { return }
            let url = LocalFiles.audio(track)
            // Read only the format, once per file. Keep this off the UI thread.
            let rate = await Task.detached(priority: .utility) { () -> Double? in
                let file = try? AVAudioFile(forReading: url)
                return file?.processingFormat.sampleRate
            }.value
            if !Task.isCancelled { sampleRate = rate }
        }
    }

    private var loudness: some View {
        Section {
            Toggle("智能响度匹配", isOn: $engine.loudnessEnabled)
            VStack(spacing: 4) {
                LabeledContent("目标响度") {
                    Text(targetText).monospacedDigit().foregroundStyle(gold)
                }
                Slider(value: $engine.targetLUFS, in: -30 ... -12, step: 1)
                    .accessibilityLabel("目标响度")
                    .accessibilityValue(Text(targetText))
            }
            .disabled(!engine.loudnessEnabled)
            if let track {
                VStack(alignment: .leading, spacing: 8) {
                    Text(track.title).font(.subheadline.weight(.medium)).lineLimit(2)
                    measurements(track)
                        .font(.footnote)
                        .monospacedDigit()
                }
                .padding(.vertical, 3)
            } else {
                Text("选择曲目后可查看响度和真峰值。").font(.footnote).foregroundStyle(.secondary)
            }
        } footer: {
            Text("每首最多提升 6 dB。播放器会根据原曲的真峰值限制增益，让预计峰值不超过 −1.5 dBTP。")
        }
    }

    private var targetText: String {
        String(format: "%.0f LUFS", engine.targetLUFS)
    }

    @ViewBuilder
    private func measurements(_ track: Track) -> some View {
        if let lufs = track.lufs, let peak = track.peak,
           (-70.0 ... 30.0).contains(lufs), (-100.0 ... 30.0).contains(peak) {
            let gain = engine.loudnessEnabled
                ? PlaybackGain.match(lufs: lufs, peak: peak, target: engine.targetLUFS) : 0
            LabeledContent("原曲响度", value: String(format: "%.1f LUFS", lufs))
            LabeledContent("真峰值", value: String(format: "%.1f dBTP", peak))
            LabeledContent("匹配增益") {
                Text(decibels(gain)).foregroundStyle(gold)
            }
        } else {
            Text("本曲缺少测量数据，跳过响度匹配。").foregroundStyle(.secondary)
        }
    }

    private var equalizer: some View {
        Section {
            Toggle("十段均衡器", isOn: $engine.eqEnabled)
            HStack {
                Menu {
                    ForEach(SoundPreset.allCases, id: \.self) { preset in
                        Button {
                            engine.bands = preset.gains
                            engine.eqEnabled = true
                        } label: {
                            if engine.bands == preset.gains {
                                Label(preset.rawValue, systemImage: "checkmark")
                            } else {
                                Text(preset.rawValue)
                            }
                        }
                    }
                } label: {
                    Label(presetTitle, systemImage: "slider.horizontal.3")
                }
                .accessibilityLabel(Text("均衡器预设，\(presetTitle)"))
                Spacer()
                Button("全部归零") {
                    engine.bands = PlaybackGain.sanitized([])
                }
                .disabled(!engine.bands.contains(where: { $0 != 0 }))
            }
            .buttonStyle(.borderless)
            if engine.eqEnabled, let sampleRate {
                let reserve = PlaybackGain.headroom(engine.bands, sampleRate: sampleRate)
                if reserve > 0 {
                    LabeledContent("均衡器余量", value: String(format: "%.1f dB", reserve))
                        .font(.footnote)
                        .monospacedDigit()
                }
            }
            ForEach(PlaybackGain.frequencies.indices, id: \.self) { index in
                band(index)
            }
        } footer: {
            Text("相邻频段的提升会叠加，播放器会自动降低整体增益来留出余量。关闭均衡器后保留调节值。")
        }
    }

    private var presetTitle: String {
        SoundPreset.allCases.first { $0.gains == engine.bands }?.rawValue ?? "自定义"
    }

    private func band(_ index: Int) -> some View {
        let center = Int(PlaybackGain.frequencies[index])
        let name = center < 1000 ? "\(center) Hz" : "\(center / 1000) kHz"
        let available = sampleRate.map { Double(center) < $0 * 0.48 } ?? true
        let text = available ? decibels(Double(engine.bands[index])) : "超出频带"
        let slider = Slider(value: $engine.bands[index], in: -12 ... 12, step: 0.5)
            .accessibilityLabel(Text("\(center) 赫兹"))
            .accessibilityValue(Text(text))
        return ViewThatFits(in: .horizontal) {
            HStack(spacing: 10) {
                Text(name).fixedSize().frame(minWidth: 57, alignment: .leading)
                slider.frame(minWidth: 112)
                Text(text).fixedSize().frame(minWidth: 67, alignment: .trailing)
            }
            VStack(spacing: 4) {
                LabeledContent(name, value: text)
                slider
            }
        }
        .font(.footnote)
        .monospacedDigit()
        .disabled(!engine.eqEnabled || !available)
        .foregroundStyle(engine.eqEnabled && available ? Color.primary : Color.secondary)
    }

    private func decibels(_ db: Double) -> String {
        abs(db) < 0.05 ? "0.0 dB" : String(format: "%+.1f dB", db)
    }
}

private enum SoundPreset: String, CaseIterable, Hashable {
    case flat = "平直"
    case warm = "温暖"
    case voice = "人声清晰"
    case bass = "低频增强"

    var gains: [Float] {
        switch self {
        case .flat:  return [0, 0, 0, 0, 0, 0, 0, 0, 0, 0]
        case .warm:  return [0, 1, 2, 1.5, 0.5, 0, -0.5, -1, -0.5, 0]
        case .voice: return [-2, -1.5, -1, -0.5, 0, 1, 2, 1, 0.5, 0]
        case .bass:  return [2, 3, 2, 0.5, 0, 0, 0, 0, 0, 0]
        }
    }
}
