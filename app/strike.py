"""Measure musical accents in a local recording, independently of the audio device.

Only times and weights survive analysis. Stereo here is a private, low-rate
measurement stream. The player still decodes the original file for playback.
"""
from bisect import bisect_right
import subprocess
import numpy as np

import music
from pulse import Pulse

VERSION = 2
RATE = 16000
HOP = RATE // 100
N = HOP * 4


class Score:
    """Immutable absolute event times. A seek does not fabricate an onset."""
    def __init__(self, pairs, beats=()):
        self.pulse = Pulse(beats)
        self.times = tuple(t for t, _ in pairs)
        self.hits = []
        for j, (at, power) in enumerate(pairs):
            # Shorten the light envelope when strokes follow each other closely.
            # Never suppress another attack, and leave airborne shards alone.
            gap = min(at - self.times[j-1] if j else 1.,
                      self.times[j+1] - at if j+1 < len(pairs) else 1.)
            pace = max(.42, min(1., gap / .40))
            self.hits.append((at, power, pace))

    def between(self, previous, now):
        return self.hits[bisect_right(self.times, previous):bisect_right(self.times, now)]


def _db(amplitude):
    return 20. * np.log10(np.maximum(1e-7, amplitude))


def _smooth(lo, hi, v):
    u = np.clip((v-lo)/(hi-lo), 0., 1.)
    return u*u*(3.-2.*u)


def _measure(pcm, window, weight):
    from scipy.fft import rfft
    from scipy.ndimage import maximum_filter1d
    samples = np.frombuffer(pcm, dtype='<i2').reshape(-1, 2).astype('f') / 32768.
    frames = np.lib.stride_tricks.sliding_window_view(samples, N, axis=0)[::HOP]
    z = rfft(frames * window, axis=-1, workers=1)
    # Add L/R energies so out-of-phase or wide recordings are not lost.
    p = np.square(z.real).sum(1) + np.square(z.imag).sum(1)
    p *= 1. / (N * np.sum(window*window))
    m = np.sqrt(p) * weight
    # A sustained violin can move energy to a neighbouring FFT bin. Compare
    # with the loudest neighbour 30 and 60 ms ago to reject that motion.
    past = maximum_filter1d(m, size=3, axis=1)
    rise = np.maximum(m[6:] - np.maximum(.89*past[:-6], past[3:-3]), 0.)
    m = m[6:]
    wide = m.sum(1)
    new = rise.sum(1)
    raw = 10.*np.log10(np.maximum(1e-14, p[6:].sum(1)))
    weighted = _db(np.sqrt(np.square(m).sum(1)))
    body = .55*weighted + .45*_db(wide)
    edge = .68*_db(new) + .32*_db(np.sqrt(np.square(rise).sum(1)))
    return np.column_stack([np.maximum(raw, weighted), body, edge, new/(wide+1e-10)])


def measure(path, cancelled=lambda: False):
    # Decode small batches. Retain only four scalar measurements per 10 ms.
    cmd = [str(music._tool('ffmpeg')), '-nostdin', '-v', 'error', *music.INPUT,
           '-threads', '1', '-i', str(path), '-map', '0:a:0', '-vn', '-sn', '-dn',
           '-ac', '2', '-ar', str(RATE), '-f', 's16le', 'pipe:1']
    window = np.hanning(N).astype('f')
    weight = np.interp(np.fft.rfftfreq(N, 1/RATE),
                       [0, 45, 80, 160, 400, 1200, 3200, 6200, 8000],
                       [0., .27, .48, .83, 1., 1.27, 1.56, 1.36, .85]).astype('f')
    rows = []
    # Leading two hops centre the first frame, six more supply its history.
    buf = bytes(8*HOP*4)
    keep = (N+5*HOP)*4
    flags = getattr(subprocess, 'CREATE_NO_WINDOW', 0) | getattr(subprocess, 'BELOW_NORMAL_PRIORITY_CLASS', 0)
    with subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                          stdin=subprocess.DEVNULL, creationflags=flags) as proc:
        try:
            while True:
                if cancelled():
                    raise InterruptedError('分析已取消')
                part = proc.stdout.read(700*HOP*4)
                if not part:
                    break
                buf += part
                if len(buf) > keep:
                    rows.append(_measure(buf, window, weight))
                buf = buf[-keep:]
            if proc.wait():
                raise ValueError('无法读取音频')
        finally:
            if proc.poll() is None:
                proc.kill()
    return np.vstack(rows) if rows else np.empty((0, 4), 'f')


def _neighbourhood(edge, indices):
    # Approximate the 97th percentile in a centred 3 s phrase, every 100 ms.
    # This is a reference level, not a spacing constraint between events.
    j = np.arange(0, len(edge), 10)
    windows = np.lib.stride_tricks.sliding_window_view(
        np.pad(edge, 150, mode='edge'), 300)[::10][:len(j)]
    return np.interp(indices, j, np.partition(windows, 290, axis=1)[:, 290])


def decide(features):
    """Separate musical intensity from onset timing and scale each real hit."""
    from scipy.ndimage import gaussian_filter1d, maximum_filter1d, minimum_filter1d, uniform_filter1d
    if len(features) < 15:
        return []
    level, body, edge, fraction = features.T
    # Smooth the detector itself. The peaks below are free to be as close
    # as the signal warrants. A constant forte and a gradual swell have none.
    edge = _db(gaussian_filter1d(10.**(edge/20.), sigma=1.35))
    i = np.flatnonzero((edge[1:-1] > edge[:-2]) & (edge[1:-1] >= edge[2:])) + 1
    rise = edge[i] - minimum_filter1d(edge, 11, origin=5)[i]
    fall = edge[i] - minimum_filter1d(edge, 11, origin=-5)[i]
    relief = np.minimum(rise, fall)
    keep = relief >= 3.
    i, relief = i[keep], relief[keep]
    if not len(i):
        return []
    # Sustained intensity is relative to THIS recording. An isolated beat in
    # an otherwise quiet verse cannot pass just by having a loud 40 ms peak.
    section = uniform_filter1d(body.clip(-50.), size=221)
    median, base, upper, high = np.percentile(section, [50, 82, 91, 98])
    dynamic = _smooth(4.5, 12., upper-median)
    section_floor = max(base, high-6.)
    heat = _smooth(section_floor-.8, upper+.9, section[i])
    accent_floor, strong, ceiling = np.percentile(level, [85, 96, 99])
    floor = max(-25., accent_floor-2., ceiling-9.)
    peak = maximum_filter1d(level, 10, origin=-4)[i]
    prior = uniform_filter1d(level.clip(-60.), 30, origin=14)[np.maximum(0, i-4)]
    delta = peak-prior
    fp = maximum_filter1d(fraction, 5)[i]
    local = _neighbourhood(edge, i)
    salience = edge[i]+.22*np.clip(relief-9., -5., 5.)+np.clip((fp-.22)*8., -.9, 1.5)
    # Adapt a little more conservatively to recordings with little headroom.
    gate = max(-19., np.percentile(salience, 96.5)-dynamic*1.85)
    margin = np.minimum(salience-gate, salience-local+.10)
    attack = ((section[i] >= section_floor) & (peak >= floor) & (relief > 5.4) &
              (fp > .13) & (margin >= 1.5*(1.-heat)))
    # Broad orchestral stresses can be quite emphatic without a sharp click.
    swell = ((dynamic > .45) & (heat > .66) & (peak >= max(floor, strong)) &
             (delta >= 3.1) & (fp > .13) & (relief > 6.5) &
             (edge[i] > gate-4.1) & (edge[i] > local-2.6))
    # A real entrance following near-silence (e.g. a first downbeat) can
    # precede the rise in section energy. Require a sustained sound after it.
    after = uniform_filter1d(level.clip(-60.), 16, origin=-7)[i]
    quiet = uniform_filter1d(level.clip(-60.), 7, origin=3)[np.maximum(0, i-3)]
    entry = ((prior < -36.) & (quiet < -33.) & (after-prior > 14.) &
             (after >= -24.) & (peak >= floor) & (relief >= 8.) & (fp > .42))
    # A short recording can consist entirely of similarly forceful attacks.
    # Equal peaks have no percentile advantage. Accept their actual valleys.
    repeated = ((upper-median < 1.5) & (peak >= max(-14., floor)) &
                (section[i] >= section_floor-1.) & (relief >= 8.) &
                (fp >= .4) & (edge[i] >= -14.) & (salience >= local-.2))
    valid = (attack | swell | entry | repeated) & (i >= 4)
    power = (.47+.30*_smooth(-.4, 5., margin)+.13*_smooth(1., 5., delta)
             +.1*_smooth(.14, .42, fp))
    power = np.where(entry, .71, power)
    # Do not relaunch on a shoulder of a previous peak unless the onset
    # energy actually returned to a valley. No cooldown or invented beat.
    events = []
    for k in np.flatnonzero(valid):
        pos, amp = int(i[k]), float(power[k])
        if events:
            last, old = events[-1]
            if np.min(edge[last:pos+1]) > min(edge[last], edge[pos])-6.:
                if amp > old:
                    events[-1] = (pos, amp)
                continue
        events.append((pos, amp))
    return [(tick/100., round(amp, 3)) for tick, amp in events]
