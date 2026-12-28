"""Track the colours of musical groups independently of the model's group IDs."""
from collections import Counter
from functools import lru_cache
import json
from pathlib import Path
from math import tanh

from PyQt5.QtCore import QIODevice, QSaveFile


# Positive values index the measured red-to-blue locus. Zero is reserved for
# the uncoloured atlas. Fractional indices interpolate in linear light.
FOCUS = -1.
_MEASURED = tuple(tuple(row) for row in json.loads(
    Path(__file__).with_name('stellar.json').read_text('utf-8'))['linear'])
# Grade only the warm tip for display. Preserve the observed values on disk
# and join the untouched locus at the amber reference with zero slope change.
def _red_tip(i, rgb):
    if i >= 161:
        return rgb
    u=i/161.
    r,g,b=rgb
    return r,g*(.40+.60*u*u*(3.-2.*u)),b


_LUT=tuple(_red_tip(i,rgb) for i,rgb in enumerate(_MEASURED))
_LAST = len(_LUT)
# Reference positions, not fixed colours. Leave space on each side of
# amber and ice blue for within-family differences and new neighbours.
_FIRST = (162., 468., 315., 28., 391., 95., 239., 513., 1.)


def _wheel(count):
    """Preserve previous colour slots when the number of families changes."""
    tones=list(_FIRST[:count])
    bounds=sorted(tones)
    while len(tones)<count:
        _, i=max((b-a, i) for i, (a,b) in enumerate(zip(bounds,bounds[1:])))
        x=(bounds[i]+bounds[i+1])*.5
        bounds.insert(i+1, x)
        tones.append(x)
    return tones


@lru_cache(maxsize=1024)
def photons(tone):
    """Unit-peak, linear sRGB of the display-graded locus, ready for light mixing."""
    x=min(_LAST-1.,max(0.,tone-1.))
    i=int(x)
    if i==x:return _LUT[i]
    return tuple(a+(b-a)*(x-i) for a,b in zip(_LUT[i],_LUT[i+1]))


def _encode(c):
    return 12.92*c if c<=.0031308 else 1.055*c**(1./2.4)-.055


@lru_cache(maxsize=1024)
def _rgb(tone,amount=1.,level=1.):
    return '#%02x%02x%02x' % tuple(
        round(255*level*_encode(1.+amount*(c-1.))) for c in photons(tone))


def tint(tone,night):
    if tone==FOCUS:return '#fff8ad' if night else '#895e0d'
    return _rgb(tone) if night else _rgb(tone,1.,.53)


def caption(tone,night):
    if tone==FOCUS:return '#fffac8' if night else '#623f06'
    return _rgb(tone,.45,.98) if night else _rgb(tone,.72,.23)


def _mix(a,b,t):
    # A crossover follows the measured locus without winding around a hue wheel.
    return round(a+(b-a)*min(1.,max(0.,t)),3)


def _transition_colors(groups, model, tones):
    """Map the *continuous* music coordinates onto the measured stellar locus."""
    profiles=model.get('light_profiles',{})
    blends=model.get('crossovers',{})
    result={}
    for g,members in groups.items():
        anchor=tones[g]
        for k in members:
            if k in blends:
                a,b,w=blends[k]
                if a in tones and b in tones:
                    result[k]=_mix(tones[a],tones[b],w)
                    continue
            single,axis=profiles.get(k,(0.,()))
            if axis and all(h in tones for h,_ in axis):
                value=sum(tones[h]*v for h,v in axis)
            else:
                value=anchor+101.*tanh(3.*single)
            # Smooth rolloff at the two ends, never wrap into a different hue.
            low,high=1.+44.,_LAST-44.
            if value<low:value=low+44.*tanh((value-low)/44.)
            if value>high:value=high+44.*tanh((value-high)/44.)
            result[k]=round(value,3)
    return result


class GemPalette:
    def __init__(self, path=None):
        self.path = Path(path) if path is not None else None
        self.members = {}
        if self.path is not None:
            try:
                old = json.loads(self.path.read_text('utf-8'))
                if (not isinstance(old, dict) or
                        # Slots can outlive earlier groups after files leave
                        # the library. Keep the surviving colours on restart.
                        any(type(i) is not int or not 0 <= i < max(1024,len(old)) for i in old.values())):
                    raise ValueError()
                self.members = old
            except FileNotFoundError:
                pass
            except (ValueError, OSError):
                self.path = None  # Preserve unreadable settings. Use session colours.

    def assign(self, records, groups, model):
        if not groups:
            return {}, {}
        order = sorted(groups, key=lambda g: (-len(groups[g]), min(groups[g])))
        votes = {g: Counter(self.members[k] for k in groups[g] if k in self.members)
                 for g in order}
        matches = sorted(((n, g, i) for g in order for i, n in votes[g].items()),
                         key=lambda m: -m[0])
        slots, taken = {}, set()
        for n, g, i in matches:
            if g not in slots and i not in taken:
                slots[g] = i
                taken.add(i)
        free = (i for i in range(len(order)) if i not in taken)
        for g in order:
            if g not in slots:
                slots[g] = next(free)
        wheel = _wheel(max(slots.values())+1)
        tones = {g: wheel[i] for g, i in slots.items()}
        current = {k: slots[g] for g in order for k in groups[g]}
        if current != self.members:
            self.members = current
            if self.path is not None:
                # Only stable track IDs and colour slots go to disk, never
                # transient group numbers, playback, labels or blended tones.
                output = QSaveFile(str(self.path))
                data = json.dumps(current, sort_keys=True).encode('utf-8')
                if output.open(QIODevice.WriteOnly):
                    if output.write(data) == len(data):
                        output.commit()
                    else:
                        output.cancelWriting()
        return tones, _transition_colors(groups, model, tones)
