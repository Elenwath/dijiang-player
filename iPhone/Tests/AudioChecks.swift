import AVFoundation
import Foundation

// Standalone macOS checks. No playback device, local library or networking.
@main
struct AudioChecks {
    static func main() {
        boundsChecks()
        gainChecks()
        meterChecks()
        print("Audio checks passed")
    }

    static func boundsChecks() {
        var track = Track(id: "a", title: "Test", artist: "", file: "a.wav",
                          duration: 11, start: 1.25, end: 5.75, trimEnabled: true,
                          lufs: nil, peak: nil, tags: [], chapters: [])
        let span = PlaybackSpan(track: track, frames: 480_000, sampleRate: 48_000)!
        precondition(span.first == 60_000 && span.end == 276_000)
        precondition(span.startTime == 1.25 && span.endTime == 5.75)
        precondition(span.clampedFrame(-1) == span.first)
        precondition(span.clampedFrame(.nan) == span.first)
        precondition(span.clampedFrame(3.5) == 168_000)
        precondition(span.clampedFrame(15) == span.end)
        track.end = 11
        let short = PlaybackSpan(track: track, frames: 480_000, sampleRate: 48_000)!
        precondition(short.end == 480_000)
        track.end = track.start
        precondition(PlaybackSpan(track: track, frames: 480_000, sampleRate: 48_000) == nil)
        track.trimEnabled = false
        let full = PlaybackSpan(track: track, frames: 480_000, sampleRate: 48_000)!
        precondition(full.first == 0 && full.end == 480_000)
        precondition(PlaybackSpan(track: track, frames: 0, sampleRate: 48_000) == nil)
        precondition(PlaybackSpan(track: track, frames: 480_000, sampleRate: .nan) == nil)
        let long = PlaybackSpan(track: track, frames: 5_000_000_000, sampleRate: 96_000)!
        precondition(long.clampedFrame(50_000) == 4_800_000_000)
    }

    static func gainChecks() {
        precondition(PlaybackGain.match(lufs: -14, peak: 0, target: -18) == -4)
        precondition(PlaybackGain.match(lufs: -30, peak: -13, target: -18) == 6)
        precondition(PlaybackGain.match(lufs: -23, peak: -2, target: -18) == 0.5)
        precondition(PlaybackGain.match(lufs: -20, peak: 1, target: -18) == -2.5)
        precondition(PlaybackGain.match(lufs: -20, peak: nil, target: -18) == 0)
        precondition(PlaybackGain.match(lufs: .nan, peak: -10, target: -18) == 0)
        let clean = PlaybackGain.sanitized([30, -50, .nan])
        precondition(clean == [12, -12, 0, 0, 0, 0, 0, 0, 0, 0])
        var bands = [Float](repeating: 0, count: 10)
        precondition(PlaybackGain.headroom(bands, sampleRate: 44_100) == 0)
        bands[9] = 6
        precondition(PlaybackGain.headroom(bands, sampleRate: 32_000) == 0)
        bands[9] = 0
        bands[5] = 6
        let single = PlaybackGain.headroom(bands, sampleRate: 48_000)
        precondition(abs(single - 6.75) < 0.001)
        bands[6] = 6
        let combined = PlaybackGain.headroom(bands, sampleRate: 48_000)
        precondition(combined > single && combined < 12.75)
    }

    static func meterChecks() {
        let rate = 48_000.0
        let format = AVAudioFormat(standardFormatWithSampleRate: rate, channels: 2)!
        let buffer = AVAudioPCMBuffer(pcmFormat: format, frameCapacity: 8192)!
        buffer.frameLength = buffer.frameCapacity
        let samples = buffer.floatChannelData!
        func measure(_ hz: Double) -> PlaybackMeter.Levels {
            // Deliberately opposite polarities to catch accidental mono summing.
            for i in 0 ..< Int(buffer.frameLength) {
                let x = Float(0.1 * sin(2 * Double.pi * Double(i) * hz / rate))
                samples[0][i] = x
                samples[1][i] = -x
            }
            let meter = PlaybackMeter(sampleRate: rate)
            meter.consume(buffer)
            let asleep = meter.snapshot()
            precondition(asleep.low == 0 && asleep.mid == 0 && asleep.high == 0)
            meter.consume(buffer)
            let value = meter.snapshot()
            for level in [value.low, value.mid, value.high] {
                precondition(level.isFinite && level >= 0 && level <= 1)
            }
            return value
        }
        let silence = measure(0)
        precondition(silence.low == 0 && silence.mid == 0 && silence.high == 0)
        let bass = measure(60), body = measure(800), treble = measure(9000)
        precondition(bass.low > max(bass.mid, bass.high))
        precondition(body.mid > max(body.high, body.low))
        precondition(treble.high > max(treble.low, treble.mid))
    }
}
