import AVFoundation
import Combine
import Foundation
import MediaPlayer

@MainActor
final class PlaybackEngine: ObservableObject {
    @Published private(set) var isPlaying = false
    @Published private(set) var position: Double = 0
    @Published private(set) var duration: Double = 0
    @Published private(set) var errorMessage: String?
    @Published var eqEnabled: Bool { didSet { saveSound() } }
    @Published var bands: [Float] {
        didSet {
            let clean = PlaybackGain.sanitized(bands)
            if clean != bands { bands = clean }
            saveSound()
        }
    }
    @Published var loudnessEnabled: Bool { didSet { saveSound() } }
    @Published var targetLUFS: Double {
        didSet {
            let value = Self.safeTarget(targetLUFS)
            if value != targetLUFS { targetLUFS = value }
            saveSound()
        }
    }

    var onEnded: (() -> Void)?
    var onNext: (() -> Void)?
    var onPrevious: (() -> Void)?

    private var track: Track?
    private var file: AVAudioFile?
    private var span: PlaybackSpan?
    private var graph: PlaybackGraph?
    private var scheduledFrom: Double = 0
    private var generation: UInt64 = 0
    private var clock: Timer?
    private var sessionActive = false
    private var resumeAfterInterruption = false
    private var observations: [NSObjectProtocol] = []
    private var commands: [(MPRemoteCommand, Any)] = []

    init() {
        let store = UserDefaults.standard
        eqEnabled = store.bool(forKey: "sound.eq")
        let saved = store.array(forKey: "sound.bands") as? [NSNumber] ?? []
        bands = PlaybackGain.sanitized(saved.map { $0.floatValue })
        loudnessEnabled = store.bool(forKey: "sound.match")
        targetLUFS = Self.safeTarget((store.object(forKey: "sound.target") as? NSNumber)?.doubleValue ?? -18)
        observeSession()
        installCommands()
    }

    deinit {
        clock?.invalidate()
        for token in observations { NotificationCenter.default.removeObserver(token) }
        for (command, token) in commands { command.removeTarget(token) }
    }

    func clearError() { errorMessage = nil }

    func levels() -> (low: Double, mid: Double, high: Double) {
        guard isPlaying, let graph else { return (0, 0, 0) }
        return graph.meter.snapshot()
    }

    func load(url: URL, track: Track, autoplay: Bool, at seconds: Double? = nil) {
        resumeAfterInterruption = false
        cancelSchedule()
        graph = nil
        file = nil
        self.track = nil
        span = nil
        position = 0
        duration = 0
        clearError()
        do {
            let source = try AVAudioFile(forReading: url, commonFormat: .pcmFormatFloat32,
                                         interleaved: false)
            let format = source.processingFormat
            guard format.channelCount > 0, format.sampleRate > 0,
                  format.sampleRate.isFinite, source.length > 0 else {
                fail("无法读取《\(track.title)》的音频格式或时长。")
                return
            }
            file = source
            self.track = track
            duration = Double(source.length) / format.sampleRate
            guard let range = bounds(for: track, file: source) else {
                fail("《\(track.title)》的播放区间无效，请调整起止点。")
                return
            }
            span = range
            let initial = range.clampedFrame(seconds ?? range.startTime)
            position = initial == range.end ? range.startTime : Double(initial) / range.rate
            if autoplay {
                play()
            } else {
                releaseSession()
                refreshNowPlaying()
            }
        } catch {
            fail("无法打开《\(track.title)》。\(error.localizedDescription)")
        }
    }

    func updateTrack(_ track: Track) {
        guard self.track?.id == track.id, self.track?.file == track.file,
              let file else { return }
        self.track = track
        guard let range = bounds(for: track, file: file) else {
            span = nil
            fail("播放区间无效，请调整起止点。")
            return
        }
        if span != range {
            readPosition()
            let outside = position < range.startTime || range.clampedFrame(position) == range.end
            let mustSchedule = range.end != span?.end || outside
            span = range
            clearError()
            if mustSchedule {
                seek(to: outside ? range.startTime : position)
            }
        }
        applySound()
        refreshNowPlaying()
    }

    func play() {
        guard !isPlaying, let file, let span else { return }
        resumeAfterInterruption = false
        clearError()
        do {
            if !sessionActive {
                let session = AVAudioSession.sharedInstance()
                try session.setCategory(.playback, mode: .default)
                try session.setActive(true)
                sessionActive = true
            }
            if graph == nil {
                graph = PlaybackGraph(format: file.processingFormat)
                applySound()
            }
            guard let graph else { return }
            if !graph.engine.isRunning {
                graph.engine.prepare()
                try graph.engine.start()
            }
            guard graph.engine.isRunning else {
                fail("当前音频输出不可用，请检查耳机或扬声器。")
                return
            }
            let frame = span.clampedFrame(position)
            schedule(file, graph: graph, range: span, from: frame == span.end ? span.first : frame)
        } catch {
            fail("无法启动播放。\(error.localizedDescription)")
        }
    }

    func pause() {
        resumeAfterInterruption = false
        readPosition()
        cancelSchedule()
        releaseSession()
        refreshNowPlaying()
    }

    func toggle() {
        if isPlaying { pause() } else { play() }
    }

    func seek(to seconds: Double) {
        guard let span, seconds.isFinite else { return }
        let frame = span.clampedFrame(seconds)
        let running = isPlaying
        if running { cancelSchedule() }
        position = Double(frame) / span.rate
        if running && frame == span.end {
            complete()
        } else if running {
            play()
        } else {
            refreshNowPlaying()
        }
    }

    func stop() {
        resumeAfterInterruption = false
        cancelSchedule()
        graph = nil
        file = nil
        track = nil
        span = nil
        position = 0
        duration = 0
        releaseSession()
        refreshNowPlaying()
    }

    private func bounds(for track: Track, file: AVAudioFile) -> PlaybackSpan? {
        PlaybackSpan(track: track, frames: file.length, sampleRate: file.processingFormat.sampleRate)
    }

    // Each stop resets the AVAudioPlayerNode timeline to zero. Only the final
    // chunk of this exact schedule may advance the playlist.
    private func schedule(_ file: AVAudioFile, graph: PlaybackGraph, range: PlaybackSpan,
                          from first: AVAudioFramePosition) {
        generation &+= 1
        let token = generation
        scheduledFrom = Double(first) / range.rate
        position = scheduledFrom
        var cursor = first
        let maximum = AVAudioFramePosition(AVAudioFrameCount.max)
        while range.end - cursor > maximum {
            graph.player.scheduleSegment(file, startingFrame: cursor, frameCount: .max,
                                         at: nil, completionHandler: nil)
            cursor += maximum
        }
        graph.player.scheduleSegment(file, startingFrame: cursor,
                                     frameCount: AVAudioFrameCount(range.end - cursor),
                                     at: nil, completionCallbackType: .dataPlayedBack) { @Sendable [weak self] _ in
            // The system may also invoke this on cancellation. Never stop the
            // node synchronously from its callback.
            Task { @MainActor [weak self] in
                guard let self, self.generation == token, self.isPlaying,
                      self.graph?.engine.isRunning == true else { return }
                self.complete()
            }
        }
        graph.player.play()
        isPlaying = true
        let timer = Timer(timeInterval: 0.2, repeats: true) { [weak self] _ in
            Task { @MainActor [weak self] in self?.readPosition() }
        }
        timer.tolerance = 0.03
        clock = timer
        RunLoop.main.add(timer, forMode: .common)
        refreshNowPlaying()
    }

    private func readPosition() {
        guard isPlaying, let span, let graph, graph.engine.isRunning,
              let render = graph.player.lastRenderTime,
              let time = graph.player.playerTime(forNodeTime: render),
              time.isSampleTimeValid, time.sampleRate > 0, time.sampleTime >= 0 else { return }
        let rendered = scheduledFrom + Double(time.sampleTime) / time.sampleRate
        position = min(span.endTime, max(position, rendered))
    }

    private func cancelSchedule() {
        generation &+= 1
        clock?.invalidate()
        clock = nil
        graph?.player.stop()
        isPlaying = false
    }

    private func complete() {
        cancelSchedule()
        position = span?.endTime ?? 0
        refreshNowPlaying()
        onEnded?()
        // Preserve the active session if the owner started the next song.
        if !isPlaying { releaseSession() }
    }

    private func fail(_ message: String) {
        cancelSchedule()
        graph = nil
        releaseSession()
        refreshNowPlaying()
        errorMessage = message
    }

    private func releaseSession() {
        graph?.engine.pause()
        guard sessionActive else { return }
        try? AVAudioSession.sharedInstance().setActive(false, options: .notifyOthersOnDeactivation)
        sessionActive = false
    }

    private static func safeTarget(_ value: Double) -> Double {
        value.isFinite ? min(-12, max(-30, value)) : -18
    }

    private func saveSound() {
        let store = UserDefaults.standard
        store.set(eqEnabled, forKey: "sound.eq")
        store.set(bands, forKey: "sound.bands")
        store.set(loudnessEnabled, forKey: "sound.match")
        store.set(targetLUFS, forKey: "sound.target")
        applySound()
    }

    private func applySound() {
        guard let graph, let track, let span else { return }
        let gain = loudnessEnabled
            ? PlaybackGain.match(lufs: track.lufs, peak: track.peak, target: targetLUFS) : 0
        let reserve = eqEnabled ? PlaybackGain.headroom(bands, sampleRate: span.rate) : 0
        let setting = Float(max(-96, gain - reserve))
        let eq = graph.eq
        if setting < eq.globalGain { eq.globalGain = setting }
        for (i, band) in eq.bands.enumerated() {
            let usable = Double(PlaybackGain.frequencies[i]) < span.rate * 0.48
            band.gain = bands[i]
            band.bypass = !eqEnabled || !usable || bands[i] == 0
        }
        eq.globalGain = setting
    }
}

private extension PlaybackEngine {
    func installCommands() {
        let center = MPRemoteCommandCenter.shared()
        bind(center.playCommand) { audio, _ in audio.play() }
        bind(center.pauseCommand) { audio, _ in audio.pause() }
        bind(center.togglePlayPauseCommand) { audio, _ in audio.toggle() }
        bind(center.nextTrackCommand) { audio, _ in audio.onNext?() }
        bind(center.previousTrackCommand) { audio, _ in audio.onPrevious?() }
        bind(center.changePlaybackPositionCommand) { audio, relative in
            guard let span = audio.span else { return }
            audio.seek(to: span.startTime + relative)
        }
    }

    func bind(_ command: MPRemoteCommand,
              _ action: @escaping @MainActor @Sendable (PlaybackEngine, Double) -> Void) {
        command.isEnabled = false
        let target = command.addTarget { @Sendable [weak self] event in
            guard let self else { return .commandFailed }
            let time = (event as? MPChangePlaybackPositionCommandEvent)?.positionTime ?? 0
            guard time.isFinite else { return .commandFailed }
            Task { @MainActor in action(self, time) }
            return .success
        }
        commands.append((command, target))
    }

    func refreshNowPlaying() {
        let center = MPNowPlayingInfoCenter.default()
        let ready = track != nil && span != nil
        for (command, _) in commands where command.isEnabled != ready { command.isEnabled = ready }
        guard let track, let span else {
            center.nowPlayingInfo = nil
            return
        }
        let length = span.endTime - span.startTime
        center.nowPlayingInfo = [
            MPMediaItemPropertyTitle: track.title,
            MPMediaItemPropertyArtist: track.artist,
            MPMediaItemPropertyPlaybackDuration: length,
            MPNowPlayingInfoPropertyElapsedPlaybackTime: min(length, max(0, position - span.startTime)),
            MPNowPlayingInfoPropertyDefaultPlaybackRate: 1.0,
            MPNowPlayingInfoPropertyPlaybackRate: isPlaying ? 1.0 : 0.0
        ]
    }

    func observeSession() {
        let center = NotificationCenter.default
        let session = AVAudioSession.sharedInstance()
        observations.append(center.addObserver(forName: AVAudioSession.interruptionNotification,
                                                object: session, queue: nil) { [weak self] event in
            guard let raw = event.userInfo?[AVAudioSessionInterruptionTypeKey] as? UInt else { return }
            let flags = event.userInfo?[AVAudioSessionInterruptionOptionKey] as? UInt ?? 0
            Task { @MainActor [weak self] in
                self?.interruption(raw, flags: flags)
            }
        })
        observations.append(center.addObserver(forName: AVAudioSession.routeChangeNotification,
                                                object: session, queue: nil) { [weak self] event in
            guard let raw = event.userInfo?[AVAudioSessionRouteChangeReasonKey] as? UInt,
                  AVAudioSession.RouteChangeReason(rawValue: raw) == .oldDeviceUnavailable else { return }
            Task { @MainActor [weak self] in self?.pause() }
        })
        observations.append(center.addObserver(forName: AVAudioSession.mediaServicesWereResetNotification,
                                                object: nil, queue: nil) { [weak self] _ in
            Task { @MainActor [weak self] in
                guard let self else { return }
                self.sessionActive = false
                if let url = self.file?.url, let track = self.track {
                    self.load(url: url, track: track, autoplay: false, at: self.position)
                } else {
                    self.stop()
                }
            }
        })
        observations.append(center.addObserver(forName: .AVAudioEngineConfigurationChange,
                                                object: nil, queue: nil) { [weak self] event in
            guard let engine = event.object as? AVAudioEngine else { return }
            let changed = ObjectIdentifier(engine)
            Task { @MainActor [weak self] in
                // Let a route-loss or phone interruption cancel playback first.
                try? await Task.sleep(nanoseconds: 200_000_000)
                guard let self, self.isPlaying, let graph = self.graph,
                      ObjectIdentifier(graph.engine) == changed, !graph.engine.isRunning else { return }
                self.cancelSchedule()
                self.graph = nil
                self.play()
            }
        })
    }

    func interruption(_ raw: UInt, flags: UInt) {
        guard let event = AVAudioSession.InterruptionType(rawValue: raw) else { return }
        switch event {
        case .began:
            sessionActive = false
            guard isPlaying else { return }
            resumeAfterInterruption = true
            readPosition()
            cancelSchedule()
            graph?.engine.pause()
            refreshNowPlaying()
        case .ended:
            let resume = resumeAfterInterruption
            resumeAfterInterruption = false
            if resume && AVAudioSession.InterruptionOptions(rawValue: flags).contains(.shouldResume) {
                play()
            }
        @unknown default:
            break
        }
    }
}
