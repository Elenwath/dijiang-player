#if targetEnvironment(simulator) && DEBUG
import Foundation
import AVFoundation

// Isolated simulator only. Use generated silence, with no network or user files.
@MainActor enum SimulatorSmoke {
    enum Fault: Error { case busy, loading, lostState, playback, invalidImport }
    static func silentAudio(_ url: URL) throws {
        let format = AVAudioFormat(standardFormatWithSampleRate: 44100, channels: 2)!
        let file = try AVAudioFile(forWriting: url, settings: format.settings)
        let pcm = AVAudioPCMBuffer(pcmFormat: format, frameCapacity: 44100)!
        pcm.frameLength = pcm.frameCapacity
        for c in 0..<2 { memset(pcm.floatChannelData![c], 0, 44100 * MemoryLayout<Float>.size) }
        for _ in 0..<16 { try file.write(from: pcm) }
    }

    static func importAndCheck(_ model: PlayerModel) async throws {
        guard model.catalog.tracks.isEmpty else { throw Fault.busy }
        let dir = URL.temporaryDirectory.appending(path: "Test-" + UUID().uuidString, directoryHint: .isDirectory)
        try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: false)
        defer { try? FileManager.default.removeItem(at: dir) }
        try silentAudio(dir.appending(path: "test.wav"))
        let sample = Track(id: "fixture", title: "第一钢琴协奏曲", artist: "模拟器 · 静音测试", file: "test.wav", duration: 16,
                           start: 1, end: 14, trimEnabled: true, lufs: -21, peak: -2,
                           tags: ["钢琴", "协奏曲"], chapters: [Chapter(title: "第一乐章", start: 1), Chapter(title: "第二乐章", start: 8)])
        let list = Playlist(id: "demo", name: "协奏曲", tracks: [sample.id])
        let packet = LibraryPackage(tracks: [sample], playlists: [list], favorites: [sample.id])
        try JSONEncoder().encode(packet).write(to: dir.appending(path: "library.json"))
        model.ingest([dir], folder: true)
        for _ in 0..<120 where model.progress != nil { try await Task.sleep(for: .milliseconds(100)) }
        guard let track = model.current, track.id == sample.id, model.queued.count == 1,
              model.catalog.favorites == [sample.id], model.catalog.ids(in: "demo") == [sample.id],
              track.chapters == sample.chapters, model.engine.position == 1, model.engine.duration > 15.9
        else { throw Fault.loading }
        let loaded = try LocalFiles.read()
        guard loaded.tracks == [track] else { throw Fault.lostState }
        model.play(track, source: "demo")
        guard model.engine.isPlaying else { throw Fault.playback }
        model.engine.seek(to: 8)
        model.engine.eqEnabled = true
        model.engine.bands[4] = 1.5
        model.engine.loudnessEnabled = true
        guard model.engine.position >= 8 && model.engine.isPlaying else { throw Fault.playback }
    }

    static func finish(_ model: PlayerModel) throws {
        guard model.engine.isPlaying, model.engine.errorMessage == nil, model.engine.position >= 8 else { throw Fault.playback }
        model.engine.pause()
        model.remember()
        try "OK".write(to: URL.documentsDirectory.appending(path: "smoke.txt"), atomically: true, encoding: .utf8)
    }
}
#endif
