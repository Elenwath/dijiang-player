"""Local beat timing for the small crystals. Uses the accent analysis pass,
but neither requires strong accents nor contributes any of its own.
"""
from bisect import bisect_right
import numpy as np

# The onset envelope from strike.measure has one sample per 10 ms.
HZ = 100
STEP = 50


def _novelty(features):
    from scipy.ndimage import gaussian_filter1d, uniform_filter1d
    level, body, edge, fraction = features.T
    # Changes of timbre can mark a beat even when the volume stays constant.
    # Refer them to the surrounding sound, so a quiet piano still has a pulse.
    reference = uniform_filter1d(body.clip(-55.), HZ)
    flux = 10.**(np.clip(edge-reference, -60., 6.)/29.)
    rise = np.clip((body-np.pad(body, (5, 0), mode='edge')[:-5])/18., 0., 1.)
    gate = np.clip((level+64.)/24., 0., 1.)
    edge = gaussian_filter1d((flux+.80*fraction+.30*rise)*gate, 1.25)
    peaks = np.maximum(edge-uniform_filter1d(edge, 29), 0.)
    scale = np.sqrt(uniform_filter1d(peaks*peaks, 240).clip(0.))
    return np.minimum(3.5, peaks/(.021+scale))


def _period(signal):
    """Track tempo across overlapping nine-second windows, every half second."""
    from scipy.fft import rfft, irfft
    from scipy.ndimage import gaussian_filter1d
    radius = 450
    taper = np.hanning(2*radius).astype('f')**.54
    windows = np.lib.stride_tricks.sliding_window_view(
        np.pad(signal, radius), 2*radius)[::STEP]
    # Integer periods cover roughly 48-222 BPM. A subdivision as prominent
    # as the candidate period favours the faster reading of a steady pulse.
    lags = np.arange(27, 126)
    cost = np.empty((len(windows), len(lags)), dtype='f')
    for start in range(0, len(windows), 128):
        buf = windows[start:start+128]
        z = rfft((buf-buf.mean(1, keepdims=True))*taper, n=1280, workers=1)
        corr = irfft(z.real*z.real+z.imag*z.imag, n=1280, workers=1)
        corr /= np.maximum(corr[:, :1], 1.)
        half = .5*(corr[:, lags//2]+corr[:, (lags+1)//2])
        cost[start:start+len(buf)] = (corr[:, lags]+.52*corr[:, 2*lags]
                                     +.26*corr[:, 3*lags]
                                     -.16*np.maximum(3.*half-2.*corr[:, lags], 0.))
    # Prefer a consistent pulse to octave flips from one bar to the next.
    # The capped penalty lets a new movement start at an unrelated tempo.
    octave = np.log2(lags/56.)
    penalty = np.minimum(2.8, 3.2*np.abs(octave[:,None]-octave)).astype('f')
    evidence = cost - .085*octave.astype('f')**2
    previous = np.empty(evidence.shape, dtype=np.uint8)
    value = evidence[0]
    for i in range(1, len(evidence)):
        scores = value[None,:]-penalty
        previous[i] = scores.argmax(1)
        value = scores.max(1)+evidence[i]
    path = np.empty(len(evidence), dtype=int)
    path[-1] = value.argmax()
    for i in range(len(path)-1, 0, -1):
        path[i-1] = previous[i, path[i]]
    peak = cost[np.arange(len(path)), path]
    quality = np.clip((peak-.105)/.35, 0., 1.)
    return gaussian_filter1d(lags[path].astype(float), 1.05), gaussian_filter1d(quality, .9)


def track(features):
    """Return beat positions in centiseconds and their visual strengths."""
    from scipy.ndimage import gaussian_filter1d
    if len(features) < HZ:
        return []
    signal = _novelty(features)
    if signal.max() < .05:
        return []
    period, confidence = _period(signal)
    anchors = np.arange(len(period))*STEP
    ticks = np.arange(len(signal))
    # Uniform spacing in this coordinate follows accelerandi and ritardandi.
    # Link the strongest onsets near successive predicted beats. Quiet gaps
    # preserve the time base but receive no bounce.
    beats = np.cumsum(1./np.interp(ticks, anchors, period))
    resolution = 32
    times = np.interp(np.arange(0., beats[-1], 1./resolution), beats, ticks)
    strength = np.interp(times, ticks, gaussian_filter1d(signal, 1.45))
    value = strength.copy()
    previous = np.zeros(len(times), dtype=np.int32)
    # A small local shift can align with a played beat. A whole subdivision
    # cannot cheaply double the pulse or restart it on an off-beat.
    delta = np.arange(-8, 9)
    cost = (delta/5.)**2
    for i in range(resolution, len(times)):
        begin = i-resolution-8
        a = max(0, begin)
        scores = value[a:begin+17]-cost[a-begin:]
        best = scores.argmax()
        value[i] += scores[best]
        previous[i] = a+best
    i = max(0, len(times)-resolution)+value[-resolution:].argmax()
    positions = []
    while True:
        positions.append(round(times[i]))
        if i < resolution:
            break
        i = previous[i]
    positions = np.array(positions[::-1], dtype=int)
    quality = np.interp(positions, anchors, confidence)
    sound = gaussian_filter1d(np.clip((features[:,0]+49.)/20., 0., 1.), 14.)[positions]
    support = np.clip(gaussian_filter1d(signal, 2.)[positions]/1.3, 0., 1.)
    weight = np.rint(100*sound*(.15+.85*quality)*(.22+.78*support))
    return [[int(t), int(w)] for t,w in zip(positions, weight)]


class Pulse:
    """Read-only playback lookup. One unit of phase is one local beat."""
    def __init__(self, beats):
        last = None
        for tick, strength in beats:
            if (type(tick) is not int or tick < 0 or tick > 10**12 or
                    type(strength) is not int or not 0 <= strength <= 100 or
                    (last is not None and not 12 <= tick-last <= 200)):
                raise ValueError('无效节拍索引')
            last = tick
        self.times = tuple(t/HZ for t,w in beats)
        self.power = tuple(w*.01 for t,w in beats)

    def at(self, now):
        if len(self.times) < 2:
            return None
        k = min(len(self.times)-2, max(0, bisect_right(self.times, now)-1))
        interval = self.times[k+1]-self.times[k]
        phase = (now-self.times[k])/interval
        # Match the angular velocity on both sides of a played beat. This
        # monotone cubic crosses exactly one turn of beat phase per interval.
        left = 2.*interval/(self.times[k+1]-self.times[k-1]) if k else 1.
        right = 2.*interval/(self.times[k+2]-self.times[k]) if k+2 < len(self.times) else 1.
        spin = k+phase
        if 0. < phase < 1.:
            spin += phase*(1.-phase)*((left-1.)*(1.-phase)-(right-1.)*phase)
        # Fast lift and eased return. No jump in a rest.
        height = 0.
        if 0. <= phase < .76:
            attack = min(.15, .040/interval)
            u = phase/attack if phase < attack else (.76-phase)/(.76-attack)
            height = self.power[k]*u*u*(3.-2.*u)
        return spin, height


class LivePulse:
    """Short causal estimate for new imports while the complete index builds."""
    def __init__(self):
        self.times = []
        self.values = []
        self.previous = self.next_check = 0.
        self.hz = 1.5

    def sample(self, now, frame):
        hit = frame['onset']
        self.times.append(now)
        self.values.append(max(0., hit-self.previous)+.3*frame.get('flux', 0.))
        self.previous = hit
        if now >= self.next_check:
            self.next_check = now+.5
            start = bisect_right(self.times, now-7.)
            self.times = self.times[start:]
            self.values = self.values[start:]
            if now-self.times[0] >= 2.4:
                x = np.interp(np.arange(self.times[0], now, .02), self.times, self.values)
                x -= x.mean()
                ac = np.correlate(x, x, mode='full')[len(x)-1:]
                # Ignore unstructured noise and hold the last stable speed.
                lag = 14+int(ac[14:61].argmax())
                if ac[lag] > .19*ac[0]+.01:
                    self.hz += .44*(50./lag-self.hz)
        return self.hz, .75*hit
