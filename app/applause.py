"""Conservative, read-only playback bounds for a live recording."""
import math
import subprocess

import numpy as np

import music
from yamnet_local import scores


_RATE = 16000
_WINDOW = 96.0
_LONG = 8 * 60.
_ORCHESTRA = 179
_HOP = .48
_HALF = .48
# Indices from tensorflow/models/research/audioset/yamnet/yamnet_class_map.csv.
_SPEECH, _CLAP, _APPLAUSE, _SILENCE = 0, 58, 62, 494


def _read_wave(path, offset, length):
    args = [str(music._tool('ffmpeg')), '-v', 'error', '-nostdin', *music.INPUT,
            '-ss', f'{offset:.6f}', '-i', str(path), '-t', f'{length:.6f}',
            '-map', '0:a:0', '-vn', '-sn', '-dn', '-ac', '1', '-ar', str(_RATE),
            '-f', 'f32le', 'pipe:1']
    try:
        data = subprocess.run(args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL, check=True, timeout=45,
                              creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0)).stdout
    except (OSError, subprocess.SubprocessError) as exc:
        raise RuntimeError('无法读取音频，请检查文件和 FFmpeg。') from exc
    wave = np.frombuffer(data, dtype='<f4')
    if not len(wave) or not np.isfinite(wave).all():
        raise RuntimeError('音频片段为空或损坏。')
    return wave


def _analyze(path, offset, length):
    wave = _read_wave(path,offset,length)
    result = np.asarray(scores(wave))
    if (result.ndim != 2 or result.shape[1] != 521 or not len(result)
            or not np.isfinite(result).all()):
        raise RuntimeError('掌声检测模型返回了无效结果。')
    centers = np.arange(len(result)) * _HOP + _HALF
    return result, centers, len(wave) / _RATE


def _music(v):
    return np.maximum.reduce((v[:, 24:33].max(axis=1), v[:, 132:195].max(axis=1),
                              v[:, 232:234].max(axis=1)))


def _counts(mask, width):
    if len(mask) < width:
        return np.empty(0, dtype=int)
    return np.convolve(mask, np.ones(width, dtype=int), mode='valid')


def _anchor(v, musical):
    """High entry threshold, lower continuation threshold for quiet sustains.

    Adapted from the two-threshold/duration approach of XTrack (SMC 2024).
    These thresholds are for this player's music and audience channels.
    """
    clear = (v[:, _CLAP] < .24) & (v[:, _APPLAUSE] < .24) & (v[:, _SPEECH] < .35)
    clean = (musical >= .40) & clear
    strong = _counts(clean, 12)
    held = _counts((musical >= .16) & clear, 12)
    sustained = (strong >= 9) | ((strong >= 6) & (held >= 11))
    starts = np.flatnonzero(sustained & clean[:-11])
    return int(starts[0]) if len(starts) else None


def _notes(musical):
    possible = musical >= .16
    pair = (musical[1:] >= .075) & (musical[:-1] >= .075)
    possible[:-1] |= pair
    possible[1:] |= pair
    return possible


def _rounds(v, t, limit):
    """Find audience bouts, from the edge towards the work. Never split a
    round on an isolated low-scoring frame or truncate it at the 1/3 mark."""
    cl, ap = v[:, _CLAP], v[:, _APPLAUSE]
    hard = (ap >= .36) | (cl >= .63)
    support = (ap >= .14) | (cl >= .33)
    hits = np.flatnonzero(hard)
    if not len(hits):
        return []
    groups = np.split(hits, np.flatnonzero(np.diff(hits) > 6) + 1)
    bouts = []
    for g in groups:
        if len(g) < 4 or t[g[0]] > limit:
            continue
        a, b = int(g[0]), int(g[-1])
        # A dense short round, or repeated evidence from a distant microphone.
        if not (np.any(g[3:] - g[:-3] <= 5) or
                (len(g) >= 7 and np.any(g[5:] - g[:-5] <= 17))):
            continue
        for i in range(b+1, min(b+9, len(t))):
            if i-b > 3: break
            if support[i]: b = i
        if t[b] > limit+.48:
            continue
        strength = float(np.median(np.maximum(ap[g], cl[g])))
        if strength < .39:
            continue
        bouts.append((a,b,strength))
    return bouts


def _a_concentration(path, t, indexes):
    """Fraction of mid-band energy near octave copies of concert A.
    Analyse only ambiguous opening passages. Never write any decoded samples.
    """
    if path is None or len(indexes) < 6:
        return None
    times = t[indexes]
    begin = max(0., float(times[0])-.20)
    size = 5760
    wave = _read_wave(path, begin, float(times[-1])+.21-begin)
    if len(wave)<size:
        return None
    ids = np.rint((times-begin)*_RATE-size*.5).astype(int)
    ids = ids[(ids>=0)&(ids+size<=len(wave))]
    if len(ids)<6:
        return None
    x = np.lib.stride_tricks.sliding_window_view(wave,size)
    bins = np.fft.rfftfreq(8192,1./_RATE)
    band = (bins>=100.) & (bins<1000.)
    cents = np.abs((1200*np.log2(bins[band]/441.4)+600.)%1200.-600.)
    window = np.hanning(size+1)[:-1].astype('f')
    ratio = []
    for i in range(0,len(ids),64):
        power = np.abs(np.fft.rfft(x[ids[i:i+64]]*window,n=8192)[:,band])**2
        ratio.extend(power[:,cents<30.].sum(1)/np.maximum(power.sum(1),1.e-12))
    return float(np.mean(ratio)),float(np.mean(np.asarray(ratio)>.25))


def _tuning(v, t, music, outer, first, path):
    """A long held A alone cannot license removing an earlier performance."""
    if path is None or len(outer)<14 or t[outer[-1]]-t[outer[0]]>112.:
        return False
    # Multiple weak audience noises are common. Compare actual musical frames
    # on either side of the applause and leave substantial earlier music alone.
    outer = outer[music[outer]>=.40]
    inner = np.flatnonzero((t>=t[first]) & (t<t[first]+45.) & (music>=.40)
                          & (v[:,_CLAP]<.24) & (v[:,_APPLAUSE]<.24))
    if min(len(inner),len(outer))<14:
        return False
    before = float(v[outer,_ORCHESTRA].mean())
    after = float(v[inner,_ORCHESTRA].mean())
    if before>.14 or after<max(.075,before+.035):
        return False
    a = _a_concentration(path,t,outer)
    b = _a_concentration(path,t,inner)
    return bool(a and b and a[0]>=.29 and a[1]>=.45 and a[0]-b[0]>=.10)


def _weak_intro(path, t, last, seconds):
    # The event classifier can lag during a very quiet crescendo. On a slow
    # sustained rise, back up into the preceding noise floor, not the applause.
    if path is None or seconds-t[last]<5.:
        return seconds
    begin=max(float(t[last])+.60,seconds-9.)
    if seconds-begin<4.:
        return seconds
    wave=_read_wave(path,begin,seconds-begin+.30)
    width=_RATE//4
    n=len(wave)//width
    if n<16:
        return seconds
    rms=10.*np.log10(np.maximum(np.mean(wave[:n*width].reshape(n,width)**2,axis=1),1.e-12))
    if np.median(rms[-4:])>-43.:
        return seconds
    # A short bump (cough) without a continued rise cannot pull the start back.
    smooth=np.convolve(rms,np.ones(4)/4,'valid')
    trough=int(np.argmin(smooth[:-6]))
    if (smooth[trough] < -47. and smooth[-1]-smooth[trough]>=4.
            and np.median(smooth[-5:])>=smooth[trough]+3.):
        return max(seconds-5.5,begin+trough*.25-2.10)
    return seconds


def _concert(v, t, duration, path=None, tail=False):
    """The innermost credible round in each outer third surrounds the main work.

    Reversing the tail before this function turns the last opening applause
    and the first closing applause into exactly the same search direction.
    """
    music=_music(v)
    note=_notes(music)
    audience=np.maximum(v[:,_CLAP],v[:,_APPLAUSE])
    for a,b,strength in reversed(_rounds(v,t,duration/3.)):
        # Actual performance must be present on the inside of the applause.
        near=b+1
        stop=int(np.searchsorted(t,t[b]+55.,'right'))
        local=_anchor(v[near:stop],music[near:stop])
        if local is None:
            continue
        anchor=near+local
        if t[anchor]-t[b]>47.:
            continue
        if np.count_nonzero(audience[near:anchor]>.36)>=4:
            continue
        if np.count_nonzero((audience[a:b+1]>.32)&note[a:b+1])>=max(4,(b-a+1)*.34):
            continue
        first=anchor
        for i in np.flatnonzero(note[a:anchor])[::-1]+a:
            if t[first]-t[i]>2.:break
            first=int(i)
        # Keep the outermost quiet note even when the audience starts early.
        # If positives extend through the entire applause, keep the full edge.
        if first<=a+1:
            continue
        seconds=float(t[first]-_HALF-.27)
        if seconds<1.4 or seconds>duration/3.+min(45.,duration*.05):
            continue
        prior=np.flatnonzero(note[:a] & (audience[:a]<.24))
        if len(prior):
            instruments=v[prior,133:195].max(axis=1)
            significant=(len(prior)>3 or np.count_nonzero(instruments>=.25)>=2
                         or (len(prior)>=2 and t[prior[-1]]-t[prior[0]]>=3.))
            if significant:
                if tail:
                    # Keep the first sustained ovation even when it is followed
                    # by an encore. A brief mid-movement clap is not an ovation.
                    if t[b]-t[a]<10. or np.count_nonzero(audience[a:b+1]>=.36)<15:
                        continue
                elif not _tuning(v,t,music,prior,first,path):
                    continue
        if not tail:
            seconds=_weak_intro(path,t,b,seconds)
            if duration<_LONG and (t[a]>6.5 or t[anchor]-t[b]>19.):
                continue
        return round(seconds,3),round(strength,4)
    return 0.,0.


def _scan(path,duration,tail=False):
    """Outer third plus context to confirm music. Retain only event scores.

    Adjacent calls overlap by the difference between the decoded window and
    the next hop. Centre times stay on the original 480 ms grid.
    """
    span=min(duration/2.,math.ceil((duration/3.+55.)/_HOP)*_HOP)
    begin=duration-span if tail else 0.
    offset=begin
    frames=[]
    times=[]
    earliest=None
    locked=None
    while offset<begin+span-.47:
        length=min(_WINDOW,begin+span-offset)
        result,t,actual=_analyze(path,offset,length)
        if abs(actual-length)>.5:
            return 0.,0.
        frames.append(result)
        times.append(t+offset)
        if not tail:
            # After >112 s of established music, _tuning cannot discard it.
            # Leave each prior round its complete 55 s lookahead before stopping.
            good=(_music(result)>=.40)&(result[:,_CLAP]<.24)&(result[:,_APPLAUSE]<.24)
            positions=times[-1][good]
            if len(positions):
                if earliest is None:earliest=positions[0]
                fixed=positions[positions>earliest+112.]
                if locked is None and len(fixed):
                    locked=fixed[0]
            if locked is not None and times[-1][-1]>locked+55.:
                # Rare ambient blips alone are insufficient to prove an earlier
                # passage. Keep searching when the prefix is mostly room noise.
                strong=sum(np.count_nonzero((_music(v)>=.40)&(v[:,_CLAP]<.24)
                           &(v[:,_APPLAUSE]<.24)&(ts<=locked)) for v,ts in zip(frames,times))
                if strong>=20:break
        if length<_WINDOW or offset+length>=begin+span-.01:break
        offset+=len(t)*_HOP
    v,t=np.vstack(frames),np.concatenate(times)
    if tail:
        v,t=v[::-1],duration-t[::-1]
    return _concert(v,t,duration,path,tail)


def _edge(values, times, duration):
    """Analyze frames in order from the outer edge towards the music.

    Each timestamp is the distance of the frame center from that edge.
    A nonzero score is the median of the detected applause/clap scores,
    not a calibrated probability that the chosen time is exact.
    """
    if duration>=_LONG:
        return _concert(values,times,duration)
    valid = (times >= 0) & (times <= _WINDOW)
    v, t = values[valid], times[valid]
    if len(v) < 10:
        return 0., 0.
    clap, applause = v[:, _CLAP], v[:, _APPLAUSE]
    # Protect even quiet vocal, instrumental, orchestral and operatic passages.
    musical = _music(v)
    possible_note = _notes(musical)
    protected = possible_note | (v[:, _SPEECH] >= .38)
    first = int(np.argmax(protected)) if protected.any() else len(t)

    # Cheering or audience noise alone is insufficient. Isolated hand claps
    # can be rhythmic percussion, so require a stronger score for that class.
    hard = np.flatnonzero((applause[:first] >= .36) | (clap[:first] >= .63))
    if len(hard) < 4:
        return 0., 0.
    # Four positive observations within six hops, then extend a continuous
    # run through brief classifier dropouts without crossing a musical frame.
    dense = np.flatnonzero(hard[3:] - hard[:-3] <= 5)
    if not len(dense):
        return 0., 0.
    begin = hard[dense[0]]
    last = hard[dense[0] + 3]
    if t[begin] > 6.5 or (t[begin] > 3 and np.mean(v[:begin, _SILENCE] > .4) < .6):
        return 0., 0.
    support = (applause >= .14) | (clap >= .33)
    for i in range(last + 1, first):
        if i - last > 3:
            break
        if support[i]:
            last = i
    core = slice(begin, last + 1)
    if support[core].mean() < .62:
        return 0., 0.
    strength = np.maximum(applause, clap)
    confidence = float(np.median(strength[core][support[core]]))
    if confidence < .39:
        return 0., 0.

    # Confirm a transition to several seconds of identifiable music. A long
    # mixed passage, speech, or a crowd-only recording provides no such anchor.
    after = (t > t[last]) & (t <= t[last] + 19)
    clean = ((musical >= .40) & (strength < .24) & (v[:, _SPEECH] < .35))[after]
    if len(clean) < 5 or np.convolve(clean.astype(int), np.ones(5), 'valid').max() < 4:
        return 0., 0.
    if np.count_nonzero((strength[after] > .32) & (musical[after] > .2)) >= 4:
        return 0., 0.
    # Keep the entire first possibly musical frame and an extra safety margin.
    # A silence after applause is left intact, including the room ambience.
    seconds = min(t[last] + .20, t[first] - _HALF - .24)
    if seconds < 1.4 or seconds > min(duration / 3., _WINDOW - 3):
        return 0., 0.
    return round(float(seconds), 3), round(confidence, 4)


def detect(path: str, duration: float, on_opening=None):
    """Return playback bounds only. Decoder and model failures are reported."""
    duration = float(duration)
    if not math.isfinite(duration) or duration < 0:
        raise ValueError('音频时长无效。')
    unchanged = dict(start=0., end=duration, lead=0., tail=0.)
    if duration < 10:
        return unchanged
    if duration<=2.*_WINDOW:
        v,t,length=_analyze(path,0.,duration)
        start,lead=_edge(v,t,duration)
        trim,tail=0.,0.
        if abs(length-duration)<=.5:
            trim,tail=_edge(v[::-1],duration-t[::-1],duration)
    else:
        start,lead=_scan(path,duration)
        if on_opening is not None:on_opening(start,lead)
        trim,tail=_scan(path,duration,True)
    end=round(duration-trim,3) if trim else duration
    if end-start<max(8.,duration/3.):
        return unchanged
    return dict(start=start,end=end,lead=lead,tail=tail)
