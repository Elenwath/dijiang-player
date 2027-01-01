import SwiftUI
import Foundation
import Combine

struct CrystalView: View {
    let playing: Bool
    let levels: @MainActor () -> (low: Double, mid: Double, high: Double)

    @Environment(\.scenePhase) private var scene
    @Environment(\.colorScheme) private var scheme
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @State private var lowPower = ProcessInfo.processInfo.isLowPowerModeEnabled
    @State private var frame = CrystalFrame()

    private var fps: Int {
        guard playing, scene == .active, !reduceMotion else { return 0 }
        return lowPower ? 15 : 30
    }

    var body: some View {
        let rate = fps
        CrystalCanvas(frame: frame, light: scheme == .light, economical: lowPower)
            .equatable()
            .accessibilityHidden(true)
            .allowsHitTesting(false)
            .onReceive(NotificationCenter.default.publisher(for: .NSProcessInfoPowerStateDidChange)
                .receive(on: RunLoop.main)) { _ in
                lowPower = ProcessInfo.processInfo.isLowPowerModeEnabled
            }
            .task(id: rate) { @MainActor in
                // Cancellation freezes the last rendered frame, including its ripples.
                guard rate > 0 else { return }
                let interval = 1.0 / Double(rate)
                var last = ContinuousClock.now
                var first = true
                while !Task.isCancelled {
                    let now = ContinuousClock.now
                    let delta = last.duration(to: now).components
                    let elapsed = Double(delta.seconds) + Double(delta.attoseconds) * 1e-18
                    let dt = first ? interval : min(0.1, elapsed)
                    frame.advance(levels(), dt: dt, resuming: first)
                    last = now
                    first = false
                    do { try await Task.sleep(for: .seconds(interval)) }
                    catch { return }
                }
            }
    }
}

private struct CrystalFrame: Equatable {
    struct Wave: Equatable {
        var age = 0.0
        let strength: Double
    }

    var phase = 0.22
    var low = 0.0
    var mid = 0.0
    var high = 0.0
    var waves: [Wave] = []
    private var baseline = 0.0

    var accent: Double {
        guard let wave = waves.last else { return 0 }
        return wave.strength * exp(-wave.age * 7)
    }

    mutating func advance(_ levels: (low: Double, mid: Double, high: Double),
                          dt: Double, resuming: Bool) {
        func follow(_ sample: Double, previous: Double) -> Double {
            let value = sample.isFinite ? min(1, max(0, sample)) : 0
            if resuming { return value }
            let decay = value > previous ? 0.035 : 0.17
            return previous + (value - previous) * (1 - exp(-dt / decay))
        }
        low = follow(levels.low, previous: low)
        mid = follow(levels.mid, previous: mid)
        high = follow(levels.high, previous: high)
        for i in waves.indices { waves[i].age += dt }
        waves.removeAll { $0.age >= 1 }

        let energy = 0.65 * low + 0.35 * mid
        if resuming { baseline = energy }
        let rise = energy - baseline
        baseline += rise * (1 - exp(-dt / 0.32))
        if rise > 0.095, (waves.last?.age ?? 1) > 0.235 {
            waves.append(Wave(strength: min(1, rise * 3.6)))
        }
        phase += dt * (0.47 * low + 0.63 * mid + 0.2 * high + 0.48 * accent)
    }
}

private struct CrystalCanvas: View, Equatable {
    let frame: CrystalFrame
    let light: Bool
    let economical: Bool

    var body: some View {
        Canvas { context, size in
            let scale = min(size.width, size.height) / 356
            guard scale > 0 else { return }
            context.translateBy(x: size.width / 2, y: size.height / 2)
            context.scaleBy(x: scale, y: scale)
            let compact = scale < 0.55
            let painting = CrystalPainting(audio: frame, light: light, sparse: compact || economical)
            painting.draw(in: context)
        }
    }
}

private func tint(_ hex: Int) -> Color {
    Color(red: Double((hex >> 16) & 255) / 255,
          green: Double((hex >> 8) & 255) / 255,
          blue: Double(hex & 255) / 255)
}

private func polar(_ angle: Double, _ radius: Double) -> CGPoint {
    CGPoint(x: radius * cos(angle), y: radius * sin(angle))
}

private func polygon(_ vertices: [CGPoint]) -> Path {
    var path = Path()
    path.addLines(vertices)
    path.closeSubpath()
    return path
}

private func glow(_ context: GraphicsContext, _ p: CGPoint, _ radius: Double,
                  _ color: Color, _ intensity: Double) {
    let wash = Gradient(stops: [
        .init(color: color.opacity(intensity), location: 0),
        .init(color: color.opacity(intensity * 0.34), location: 0.24),
        .init(color: color.opacity(intensity * 0.09), location: 0.55),
        .init(color: color.opacity(0), location: 1)
    ])
    let box = CGRect(x: p.x - radius, y: p.y - radius, width: 2 * radius, height: 2 * radius)
    context.fill(Path(ellipseIn: box), with: .radialGradient(wash, center: p,
                                                             startRadius: 0, endRadius: radius))
}

/// Coordinates follow the desktop player's dial, with the origin at the stone's centre.
private struct CrystalPainting {
    let audio: CrystalFrame
    let light: Bool
    let sparse: Bool

    private var gold: Color { tint(light ? 0x995700 : 0xFFC649) }
    private var spark: Color { tint(light ? 0x613D0A : 0xFFF2BA) }
    private var ink: Color { tint(light ? 0x414C58 : 0xBFCDD5) }
    private var turn: Double { 0.66 * audio.phase + 1.03 }
    private var tilt: Double { atan2(0.485 * sin(turn), 0.8745) }
    private var depth: Double { 0.485 * cos(turn) }

    func draw(in context: GraphicsContext) {
        let intensity = 0.32 + 0.24 * audio.low + 0.18 * audio.accent
        glow(context, .zero, 176, tint(0xFFAD19), intensity)
        dial(context)
        response(context)
        shards(context)
        orbit(context, front: false)
        stone(context)
        orbit(context, front: true)
    }

    private static let ticks: [Path] = {
        var result = [Path(), Path(), Path(), Path()]
        for i in 0..<180 {
            let angle = Double(i) * .pi / 90
            let group = i % 15 == 0 ? 0 : i % 3 == 0 ? 1 : 2
            let length: Double = group == 0 ? 11 : group == 1 ? 6 : 3
            result[group].move(to: polar(angle, 160))
            result[group].addLine(to: polar(angle, 160 - length))
        }
        for x in [-140.0, 140.0] {
            for y in [-140.0, 140.0] {
                result[3].move(to: CGPoint(x: x - 5, y: y))
                result[3].addLine(to: CGPoint(x: x + 5, y: y))
                result[3].move(to: CGPoint(x: x, y: y - 5))
                result[3].addLine(to: CGPoint(x: x, y: y + 5))
            }
        }
        return result
    }()

    private func dial(_ context: GraphicsContext) {
        let ticks = Self.ticks
        context.stroke(ticks[0], with: .color(spark.opacity(0.74)), lineWidth: 1.5)
        context.stroke(ticks[1], with: .color(gold.opacity(0.58)), lineWidth: 1.1)
        if !sparse { context.stroke(ticks[2], with: .color(spark.opacity(0.39)), lineWidth: 0.8) }
        context.stroke(ticks[3], with: .color(ink.opacity(0.46)), lineWidth: 1)

        var rim = Path()
        rim.addEllipse(in: CGRect(x: -163, y: -163, width: 326, height: 326))
        context.stroke(rim, with: .color(ink.opacity(0.24)), lineWidth: 0.9)
        var arcs = Path()
        var pointers = Path()
        for i in 0..<3 {
            let a = audio.phase * 0.38 + 2.0943951 * Double(i) + 0.37
            arcs.move(to: polar(a, 168))
            arcs.addArc(center: .zero, radius: 168, startAngle: .radians(a),
                        endAngle: .radians(a + 0.92), clockwise: false)
            let t = a + 1.12
            pointers.addPath(polygon([polar(t, 157), polar(t - 0.026, 169), polar(t + 0.026, 169)]))
        }
        context.stroke(arcs, with: .color(gold.opacity(0.82)), lineWidth: 1.8)
        context.fill(pointers, with: .color(gold))
    }

    private func response(_ context: GraphicsContext) {
        // Each pair of mirrored sectors shares one measured band. The fine
        // undulations are a decorative envelope, not additional FFT samples.
        let bands = [audio.low, audio.mid, audio.high]
        let tones = [gold, spark, tint(light ? 0xA73C14 : 0xFF8258)]
        let count = sparse ? 48 : 84
        let step = 2 * Double.pi / Double(count)
        var rays = [Path(), Path(), Path()]
        var contour = Path()
        for i in 0..<count {
            let k = min(i, count - i - 1)
            let band = k * 6 / count
            let t = step * (Double(i) + 0.5) - .pi / 2
            let twist = 4 * audio.phase + 1.7 * Double(k)
            let reach = 0.65 + 0.23 * sin(twist) + 0.12 * cos(5 * t - audio.phase)
            let strength = bands[band] * reach
            let r = 119 + 4 * audio.low + 3 * audio.accent
            rays[band].move(to: polar(t, r))
            rays[band].addLine(to: polar(t, r + 4 + 24 * strength))
            let p = polar(t, r - 7 - 9 * strength)
            if i == 0 { contour.move(to: p) } else { contour.addLine(to: p) }
        }
        contour.closeSubpath()
        context.stroke(contour, with: .color(gold.opacity(0.25 + 0.35 * audio.mid)), lineWidth: 0.9)
        for i in 0..<3 {
            let color = tones[i].opacity(0.36 + 0.6 * bands[i])
            context.stroke(rays[i], with: .color(color), lineWidth: sparse ? 1.8 : 1.4)
        }

        for wave in audio.waves {
            let rest = 1 - wave.age
            let radius = 39 + 117 * (1 - rest * rest)
            var pulses = Path()
            for j in 0..<15 {
                let t = Double(j) * 2 * .pi / 15 + audio.phase * 0.25
                let r = radius + 7 * sin(11 * t)
                pulses.move(to: polar(t, r))
                pulses.addLine(to: polar(t + 0.09, r - 5))
                pulses.addLine(to: polar(t + 0.32, r + 3))
            }
            context.stroke(pulses, with: .color(gold.opacity(wave.strength * rest)), lineWidth: 1.55)
        }
    }

    private func shards(_ context: GraphicsContext) {
        var streaks = Path()
        for i in 0..<(sparse ? 12 : 38) {
            let t = Double(i) * 2.39996 - 0.22 * audio.phase
            let r = 60 + Double((i * 29) % 70) + 13 * audio.accent
            let end = r + 4 + Double(i % 8) + audio.high * 14
            streaks.move(to: polar(t, r))
            streaks.addLine(to: polar(t + 0.016, end))
        }
        context.stroke(streaks, with: .color(gold.opacity(0.28 + 0.56 * audio.high)), lineWidth: 0.9)

        for i in 0..<(sparse ? 6 : 10) {
            let angle = Double(i) * 2.39996 + 0.45 * audio.phase
            let shine = 0.5 + 0.5 * sin(3 * audio.phase + Double(i))
            let r = 66 + Double((i * 13) % 36) + 13 * audio.high + 21 * audio.accent
            let centre = polar(angle, r)
            let h = 6 + Double((i * 7) % 12) + audio.mid * 6
            let w = 1.1 + 3 * shine
            let tip = CGPoint(x: h, y: 0)
            let tail = CGPoint(x: -h * 0.65, y: 0)
            let a = CGPoint(x: -1, y: -w)
            let b = CGPoint(x: 1, y: w)
            var local = context
            local.translateBy(x: centre.x, y: centre.y)
            local.rotate(by: .radians(angle + 0.45))
            local.fill(polygon([tail, a, tip]), with: .color(tint(0x2E261F)))
            local.fill(polygon([tail, tip, b]), with: .color(gold.opacity(0.22 + shine * 0.73)))
            local.stroke(polygon([tail, a, tip, b]), with: .color(gold), lineWidth: 0.85)
            if !sparse && i % 2 == 0 {
                glow(local, tip, 8 + 6 * audio.high, tint(0xFFB72E), 0.25 + 0.53 * audio.high)
            }
        }
    }

    // Split on the depth sign. Only the near arc and its moving highlights
    // can cover the facets. Both halves meet at the same projected endpoints.
    private func orbit(_ context: GraphicsContext, front: Bool) {
        var ring = context
        ring.rotate(by: .radians(tilt - 0.14))
        let radius = 81 + audio.mid * 6
        let flatten = 0.305 + 0.265 * depth
        func point(_ t: Double) -> CGPoint {
            let z = sin(t)
            let r = radius / (1 - 0.146 * z)
            return CGPoint(x: r * cos(t), y: r * z * flatten)
        }
        let start = front ? 0.0 : Double.pi
        var arc = Path()
        arc.move(to: point(start))
        for i in 1...40 { arc.addLine(to: point(start + Double(i) * .pi / 40)) }
        if front {
            ring.stroke(arc, with: .color(tint(0x44260A).opacity(0.67)), lineWidth: 3)
        }
        ring.stroke(arc, with: .color(gold.opacity(front ? 0.98 : 0.60)), lineWidth: 1.2)
        let dashes = StrokeStyle(lineWidth: front ? 1.6 : 1.1, dash: [3.5, 6, 1, 3],
                                 dashPhase: -12 * audio.phase)
        let tone = front ? tint(0xFFFADA) : spark
        ring.stroke(arc, with: .color(tone.opacity(front ? 0.95 : 0.75)), style: dashes)
        for i in 0..<3 {
            let t = audio.phase * 1.36 + Double(i) * 2.0943951 + 0.6
            guard (sin(t) >= 0) == front else { continue }
            let p = point(t)
            glow(ring, p, 12 + 8 * audio.high, tint(0xFFB328), 0.88)
            let dot = CGRect(x: p.x - 1.5, y: p.y - 1.5, width: 3, height: 3)
            ring.fill(Path(ellipseIn: dot), with: .color(tint(0xFFFFDE)))
        }
    }

    private func stone(_ context: GraphicsContext) {
        var gem = context
        gem.rotate(by: .radians(tilt - 0.087))
        let length = sqrt(1 - depth * depth)
        gem.scaleBy(x: 0.96 + 0.08 * audio.low + 0.06 * audio.mid,
                    y: length * (0.97 + 0.05 * audio.mid + 0.06 * audio.accent))
        let top = CGPoint(x: 6, y: -92)
        let bottom = CGPoint(x: -9, y: 89)
        let waist = CGPoint(x: 4 + 12 * sin(audio.phase), y: -6 + audio.mid * 5 + depth * 18)
        let seam = CGPoint(x: -7 + 9 * sin(audio.phase + 0.7), y: 28 + depth * 9)
        let left = CGPoint(x: -37, y: -12)
        let right = CGPoint(x: 36, y: 1)
        let a = CGPoint(x: -19, y: -49)
        let b = CGPoint(x: 23, y: -33)
        let c = CGPoint(x: -27, y: 37)
        let d = CGPoint(x: 22, y: 46)
        let outline = polygon([top, b, right, d, bottom, c, left, a])
        gem.fill(outline, with: .color(tint(0x141318)))
        let edge = tint(0xFFD574).opacity(0.70 + 0.27 * audio.mid)

        func facet(_ p: CGPoint, _ q: CGPoint, _ r: CGPoint, _ from: Int, _ to: Int) {
            let path = polygon([p, q, r])
            let gradient = Gradient(colors: [tint(from), tint(to)])
            gem.fill(path, with: .linearGradient(gradient, startPoint: p, endPoint: r))
            gem.stroke(path, with: .color(edge), lineWidth: 0.75)
        }
        facet(top, a, waist, 0x0B1017, 0x685029)
        facet(top, waist, b, 0xFFEDA2, 0x98671F)
        facet(a, left, waist, 0xA47D38, 0x14151C)
        facet(b, waist, right, 0x10131D, 0x21252E)
        facet(right, waist, seam, 0x382E25, 0x08090C)
        facet(waist, left, seam, 0x10131A, 0x634523)
        facet(left, c, seam, 0x33383F, 0x0B0B0D)
        facet(right, seam, d, 0x9A702C, 0x17181E)
        facet(c, bottom, seam, 0xCCA748, 0x181818)
        facet(seam, bottom, d, 0x0A0E12, 0x715332)
        let glint = CGPoint(x: (waist.x + b.x * 2) / 3, y: (waist.y + b.y * 2) / 3)
        facet(top, waist, glint, 0xFFFFD5, 0xFFB513)
        facet(bottom, seam, CGPoint(x: -22, y: 46), 0xFFFFC6, 0xFFAB14)
        gem.stroke(outline, with: .color(tint(light ? 0x8B5909 : 0xFFE38C)), lineWidth: 1.15)

        if !sparse {
            var cuts = Path()
            for (u, v) in [(a, seam), (c, waist), (top, seam), (bottom, b), (c, right), (b, left)] {
                cuts.move(to: u)
                cuts.addLine(to: v)
            }
            gem.stroke(cuts, with: .color(tint(0xFFEAC5).opacity(0.54)), lineWidth: 0.6)
        }
        var fault = Path()
        fault.addLines([top, waist, CGPoint(x: 8, y: 9), seam, bottom])
        fault.move(to: left)
        fault.addLine(to: CGPoint(x: -15, y: 2))
        fault.addLine(to: waist)
        fault.addLine(to: CGPoint(x: 18, y: -1))
        fault.addLine(to: right)
        let power = 0.72 + 0.28 * audio.mid
        gem.stroke(fault, with: .color(tint(0xFF9A13).opacity(0.23)),
                   style: StrokeStyle(lineWidth: 5 * power, lineJoin: .round))
        gem.stroke(fault, with: .color(tint(0xFFDA62)),
                   style: StrokeStyle(lineWidth: 2 * power, lineJoin: .round))
        gem.stroke(fault, with: .color(tint(0xFFFFE5)),
                   style: StrokeStyle(lineWidth: power, lineJoin: .round))
        glow(gem, waist, 30 + 36 * audio.accent, tint(0xFFAF24), 0.44 + 0.34 * audio.accent)
        glow(gem, seam, 18 + audio.mid * 15, tint(0xFFCA3D), 0.59)
        for p in [top, bottom, waist] {
            glow(gem, p, 12 + audio.high * 11, tint(0xFFF6C0), 0.84)
            let reach = 5 + 5 * audio.high + 4 * audio.accent
            let flare = polygon([
                CGPoint(x: p.x - reach, y: p.y), CGPoint(x: p.x - 1, y: p.y - 1),
                CGPoint(x: p.x, y: p.y - reach), CGPoint(x: p.x + 1, y: p.y - 1),
                CGPoint(x: p.x + reach, y: p.y), CGPoint(x: p.x + 1, y: p.y + 1),
                CGPoint(x: p.x, y: p.y + reach), CGPoint(x: p.x - 1, y: p.y + 1)
            ])
            gem.fill(flare, with: .color(tint(0xFFFFE9)))
        }
    }
}
