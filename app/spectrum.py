"""Causal stereo PCM analysis for the desktop player's live visualization."""
import math

import numpy as np


def silence():
    return dict(bands=[0.] * 40, bass=0., mid=0., high=0., level=0., onset=0.,
                rms=0., flux=0.)


class Spectrum:
    """One analysis frame per audio period. Operates entirely on the decoder thread."""

    def __init__(self, sample_rate, sample_width):
        self._rate = sample_rate
        self._type = '<i4' if sample_width == 4 else '<i2'
        self._scale = 1. / (1 << (sample_width * 8 - 1))
        # A 92 ms Hann window resolves bass notes while following fast passages.
        # Zero padding keeps even the narrowest display band sampled.
        size = round(sample_rate * .092)
        self._history = np.zeros((size, 2), dtype=np.float32)
        self._window = np.hanning(size).astype(np.float32)[:, None]
        self._nfft = 1 << math.ceil(math.log2(sample_rate / 5.7))
        self._norm = 1. / (self._nfft * float((self._window ** 2).sum()))
        centers = np.geomspace(40., 14000., 40)
        freq = np.fft.rfftfreq(self._nfft, 1 / sample_rate)
        self._range = slice(freq.searchsorted(36.), freq.searchsorted(15000.))
        # Each bin's power is shared between its nearest log-frequency centers.
        x = np.interp(np.log(freq[self._range]), np.log(centers), np.arange(40))
        self._lo = x.astype(np.intp)
        self._hi = np.minimum(self._lo + 1, 39)
        self._frac = x - self._lo
        self._bass = centers.searchsorted(180.)
        self._treble = centers.searchsorted(2400.)
        self._tilt = np.clip(3.5 * np.log10(centers / 120.), 0., 8.)
        self._smoothed = np.zeros(44)
        self._prev = np.zeros(40)
        self._prev_db = -110.
        self._peak = -52.
        self._pulse = 0.

    def frame(self, pcm):
        block = np.frombuffer(pcm, dtype=self._type).reshape(-1, 2).astype(np.float32)
        block *= self._scale
        dt = len(block) / self._rate
        rms_power = float((block * block).mean())
        self._peak = max(-52., self._peak - 2.5 * dt)
        if rms_power < 1e-10:
            # A digital rest must not display the previous note's FFT sidelobes.
            self._history.fill(0.)
            self._smoothed.fill(0.)
            self._prev.fill(0.)
            self._prev_db, self._pulse = -110., 0.
            return silence()

        history = self._history
        if len(block) >= len(history):
            history[:] = block[-len(history):]
        else:
            history[:-len(block)] = history[len(block):]
            history[-len(block):] = block
        bins = np.fft.rfft(history * self._window, n=self._nfft, axis=0)[self._range]
        # Add L/R powers instead of averaging samples, so wide stereo and
        # anti-phase content don't disappear when both channels are present.
        power = (bins.real ** 2 + bins.imag ** 2).sum(axis=1) * self._norm
        bands = (np.bincount(self._lo, power * (1. - self._frac), minlength=40)
                 + np.bincount(self._hi, power * self._frac, minlength=40))
        bass = bands[:self._bass].sum()
        mid = bands[self._bass:self._treble].sum()
        high = bands[self._treble:].sum()

        # Retain absolute dynamics while lifting quieter recordings by up to
        # 17 dB. The slowly falling reference resists pumping between beats.
        db = 10. * math.log10(rms_power)
        self._peak = max(self._peak, db)
        # A soft floor helps a pianissimo passage immediately after a loud one.
        lift = min(17., max(0., (-18. - self._peak) * .5, (-35. - db) * .34))
        gate = min(1., max(0., (db + 88.) / 24.))
        target = np.empty(44)
        target[:40] = (10. * np.log10(bands + 1e-14) + self._tilt + 61. + lift) / 55.
        broad = 10. * np.log10(np.array([bass, mid, high, rms_power]) + 1e-14)
        target[40:] = (broad + [58., 58., 65., 61.] + lift) / 55.
        target = np.clip(target, 0., 1.) * gate
        # Fast attack, gradual release. Use seconds so changes in sample rate
        # or device period do not alter the visual response.
        attack = 1. - math.exp(-dt / .022)
        release = 1. - math.exp(-dt / .145)
        delta = target - self._smoothed
        self._smoothed += np.where(delta > 0., attack, release) * delta

        # Positive spectral flux responds to new notes at unchanged loudness,
        # while the short RMS envelope catches percussive attacks immediately.
        mag = np.sqrt(bands)
        flux = np.maximum(mag - self._prev, 0.).sum() / (mag.sum() + 1e-9)
        rise = max((db - self._prev_db - 2.) / 10., (flux - .20) / .63)
        hit = min(1., max(0., rise)) * min(1., target[43] * 1.45)
        self._pulse = max(self._pulse * math.exp(-dt / .115), float(hit))
        self._prev, self._prev_db = mag, db
        values = self._smoothed.tolist()
        # These two instantaneous readings bypass the quiet-passage gain and
        # decay envelope. A display boost should never manufacture an accent.
        return dict(bands=values[:40], bass=values[40], mid=values[41], high=values[42],
                    level=values[43], onset=self._pulse, rms=min(1.,math.sqrt(rms_power)),
                    flux=min(1.,float(flux)))
