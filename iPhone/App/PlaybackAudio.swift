import AVFoundation
import Foundation
import QuartzCore

// Bounds are [first, end) in the decoded file's frame clock. The UI uses
// absolute file seconds. The lock screen sees only the playable interval.
struct PlaybackSpan: Equatable {
    let first: AVAudioFramePosition
    let end: AVAudioFramePosition
    let rate: Double

    init?(track: Track, frames: AVAudioFramePosition, sampleRate: Double) {
        guard frames > 0, frames < Int64.max / 2,
              sampleRate.isFinite, sampleRate > 0 else { return nil }
        func frame(_ seconds: Double) -> AVAudioFramePosition {
            let scaled = max(0, min(Double(frames), seconds * sampleRate))
            return min(frames, AVAudioFramePosition(scaled.rounded()))
        }
        rate = sampleRate
        if track.trimEnabled {
            guard track.start.isFinite, track.end.isFinite else { return nil }
            first = frame(track.start)
            end = frame(track.end)
        } else {
            first = 0
            end = frames
        }
        guard end > first else { return nil }
    }

    var startTime: Double { Double(first) / rate }
    var endTime: Double { Double(end) / rate }

    func clampedFrame(_ seconds: Double) -> AVAudioFramePosition {
        guard seconds.isFinite, seconds > startTime else { return first }
        guard seconds < endTime else { return end }
        return max(first, min(end, AVAudioFramePosition((seconds * rate).rounded())))
    }
}

// Created with the file format after session activation. The main mixer owns
// any resampling needed when the output route uses a different sample rate.
final class PlaybackGraph {
    let engine = AVAudioEngine()
    let player = AVAudioPlayerNode()
    let eq = AVAudioUnitEQ(numberOfBands: PlaybackGain.frequencies.count)
    let meter: PlaybackMeter

    init(format: AVAudioFormat) {
        let monitor = PlaybackMeter(sampleRate: format.sampleRate)
        meter = monitor
        engine.attach(player)
        engine.attach(eq)
        engine.connect(player, to: eq, format: format)
        engine.connect(eq, to: engine.mainMixerNode, format: format)
        for (band, center) in zip(eq.bands, PlaybackGain.frequencies) {
            band.filterType = .parametric
            band.bandwidth = 1
            band.bypass = true
            if Double(center) < format.sampleRate * 0.48 { band.frequency = center }
        }
        eq.installTap(onBus: 0, bufferSize: 1024, format: nil) { buffer, _ in
            monitor.consume(buffer)
        }
    }

    deinit {
        engine.stop()
        eq.removeTap(onBus: 0)
    }
}

// Peak and integrated loudness are the measurements shipped with the file.
// Use static gain. The predicted output peak can vary with EQ transients.
enum PlaybackGain {
    static let frequencies: [Float] = [31, 63, 125, 250, 500, 1000, 2000, 4000, 8000, 16000]

    static func sanitized(_ values: [Float]) -> [Float] {
        frequencies.indices.map { i in
            guard values.indices.contains(i), values[i].isFinite else { return 0 }
            return min(12, max(-12, values[i]))
        }
    }

    static func match(lufs: Double?, peak: Double?, target: Double) -> Double {
        guard let lufs, let peak, lufs.isFinite, peak.isFinite, target.isFinite,
              (-70.0 ... 30.0).contains(lufs), (-100.0 ... 30.0).contains(peak) else { return 0 }
        return min(target - lufs, 6, -1.5 - peak)
    }

    // Approximate the combined response of one-octave peaking filters. Do not
    // rely on neighboring cuts to offset boosts. Sample on a log scale and at
    // the exact centers, with a margin for the system EQ's implementation.
    static func headroom(_ gains: [Float], sampleRate: Double) -> Double {
        guard sampleRate.isFinite, sampleRate > 0, gains.contains(where: { $0 > 0 }) else { return 0 }
        let scale = 2 * Double.pi / sampleRate
        var samples = (0 ... 288).map { 10.0 * exp2(Double($0) / 24) }
        samples += frequencies.map { Double($0) }
        let probes = samples.filter { $0 < sampleRate / 2 }.map { cos(scale * $0) }
        var response = [Double](repeating: 0, count: probes.count)
        for (frequency, db) in zip(frequencies, gains)
            where db > 0 && Double(frequency) < sampleRate * 0.48 {
            let w = scale * Double(frequency)
            let center = cos(w)
            let alpha = sin(w) * sinh(log(2.0) * 0.5 * w / sin(w))
            let power = pow(10.0, Double(db) / 20.0)
            for i in probes.indices {
                let delta = probes[i] - center
                let width = alpha * alpha * (1 - probes[i] * probes[i])
                response[i] += 10 * log10((delta * delta + width * power)
                    / (delta * delta + width / power))
            }
        }
        let boost = response.max() ?? 0
        return boost > 0 ? boost + 0.75 : 0
    }
}

// One meter per graph. No main-actor dispatch or observable changes in the tap.
// A contended lock drops a visualization frame without blocking the audio thread.
final class PlaybackMeter: @unchecked Sendable {
    typealias Levels = (low: Double, mid: Double, high: Double)
    private struct Channel {
        var bass: Float = 0
        var body: Float = 0
    }
    private var left = Channel()
    private var right = Channel()
    private let lowCoefficient: Float
    private let midCoefficient: Float
    private let lock = NSLock()
    private var value: Levels = (0, 0, 0)
    private var lastUpdate: CFTimeInterval = 0
    // Only the visible crystal requests snapshots. Stop spectral work automatically
    // when the sheet closes, the app is backgrounded or motion is reduced.
    private var requestedUntil: CFTimeInterval = 0

    init(sampleRate: Double) {
        lowCoefficient = Float(1 - exp(-2 * Double.pi * 200 / sampleRate))
        midCoefficient = Float(1 - exp(-2 * Double.pi * 2800 / sampleRate))
    }

    func consume(_ buffer: AVAudioPCMBuffer) {
        guard let data = buffer.floatChannelData, buffer.frameLength > 0,
              buffer.format.channelCount > 0, lock.try() else { return }
        defer { lock.unlock() }
        guard CACurrentMediaTime() < requestedUntil else { return }
        let frames = Int(buffer.frameLength)
        let channels = min(2, Int(buffer.format.channelCount))
        let count = min(4096, frames)
        let stride = buffer.stride
        var low: Float = 0, mid: Float = 0, high: Float = 0
        for index in 0 ..< channels {
            var state = index == 0 ? left : right
            let samples = data[index]
            for frame in (frames - count) ..< frames {
                let sample = samples[frame * stride]
                let x: Float = sample.isFinite ? sample : 0
                state.bass += lowCoefficient * (x - state.bass)
                state.body += midCoefficient * (x - state.body)
                let middle = state.body - state.bass
                let treble = x - state.body
                low += state.bass * state.bass
                mid += middle * middle
                high += treble * treble
            }
            if index == 0 { left = state } else { right = state }
        }
        // Use per-channel energy, so opposite stereo polarities never cancel.
        let n = Double(count * channels)
        let now = CACurrentMediaTime()
        let decay = exp(-max(0, now - lastUpdate) / 0.24)
        func level(_ sum: Float, _ previous: Double) -> Double {
            let db = 10 * log10(max(1e-10, Double(sum) / n))
            return min(1, max((db + 64) / 54, previous * decay))
        }
        value = (level(low, value.low), level(mid, value.mid), level(high, value.high))
        lastUpdate = now
    }

    func snapshot() -> Levels {
        lock.lock()
        let now = CACurrentMediaTime()
        if now >= requestedUntil {
            left = Channel()
            right = Channel()
            value = (0, 0, 0)
        }
        requestedUntil = now + 0.30
        let levels = value
        let time = lastUpdate
        lock.unlock()
        let scale = exp(-max(0, CACurrentMediaTime() - time - 0.08) / 0.22)
        return (levels.low * scale, levels.mid * scale, levels.high * scale)
    }
}
