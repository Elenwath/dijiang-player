"""Read-only movements from chapters, a matching CUE, or acoustic transitions."""
import json
import math
from pathlib import Path
import re
import subprocess

import numpy as np

import music


_CLASSICAL = re.compile(
    r'协奏曲|交响[曲乐]|奏鸣曲|组曲|四重奏|五重奏|三重奏|室内乐|古典乐|古典音乐|'
    r'清唱剧|交響曲|協奏曲|ソナタ|\b(?:concerto|symphony|sinfonia|sonata|suite|quartet|quintet|trio|classical)\b', re.I)
_NON_MUSIC = re.compile(
    r'^(?:(?:第?\d+|chapter\s*\d+)\s*[:：.、\-]?\s*)?(?:观众)?'
    r'(?:掌声|谢幕|候场|开场白|片头|片尾|调音|主持人|中场休息|applause|credits|intermission|tuning)'
    r'(?:$|[\s(（:：])',re.I)
_RATE = 4000
_STEP = _RATE//10
_WINDOW = np.hanning(_STEP).astype(np.float32)
_BANDS = np.unique(np.rint(np.geomspace(7,190,19)).astype(int))[:-1]-7


def _number(x):
    try:
        n = float(x)
        if math.isfinite(n):
            return n
    except (ValueError,TypeError):
        pass
    return 0.


def _cue_path(path):
    for candidate in (path.with_suffix('.cue'),path.with_suffix(path.suffix+'.cue')):
        try:
            if candidate.is_file() and not candidate.is_symlink() and candidate.stat().st_size<=2**20:
                return candidate
        except OSError:
            continue
    return None


def _classical(track):
    return bool(_CLASSICAL.search(' '.join(str(track.get(k) or '') for k in
                ('title','filename','album','genre','tags'))))


def eligible(track):
    """Cheap scheduling check. Explicit chapter requests still work for short files."""
    duration = _number(track.get('duration'))
    path = track.get('path')
    return bool(path and (track.get('chapters') or duration>=600 or
                (duration>=210 and _classical(track)) or Path(path).suffix.lower()=='.m4b'
                or _cue_path(Path(path))))


def _title(index):
    digits = '零一二三四五六七八九'
    if index<10:
        label = digits[index]
    elif index<100:
        a,b = divmod(index,10)
        label = (digits[a] if a>1 else '')+'十'+(digits[b] if b else '')
    else:
        label = str(index)
    return f'第{label}乐章'


def _chapters(path):
    data = music._run('ffprobe',['-show_entries','chapter=start_time,end_time:chapter_tags=title',
                       '-of','json',str(path)],10)
    entries = json.loads(data).get('chapters',[])
    result = []
    for row in entries:
        if not isinstance(row,dict) or 'start_time' not in row:
            continue
        name = next((v for k,v in row.get('tags',{}).items() if k.lower()=='title'),'')
        result.append((_number(row['start_time']),_number(row.get('end_time')),name))
    return result


def _cue(path):
    """Read only the companion text; never open paths specified inside it."""
    source = _cue_path(path)
    if not source:
        return []
    raw = source.read_bytes()
    for encoding in ('utf-8-sig','utf-16' if raw.startswith((b'\xff\xfe',b'\xfe\xff')) else 'gb18030','cp932','cp1252'):
        try:
            text = raw.decode(encoding)
            break
        except UnicodeError:
            continue
    else:
        return []
    result = []
    accept,track,title = True,False,''
    for line in text.splitlines():
        parts = line.strip().split(None,1)
        if len(parts)!=2:
            continue
        key,value = parts[0].upper(),parts[1].strip()
        if key=='FILE':
            name = value.split('"')[1] if value.startswith('"') else value.rsplit(None,1)[0]
            # An original WAVE may have been converted to FLAC with the same stem.
            accept = Path(name.replace('\\','/')).stem.casefold()==path.stem.casefold()
            track = False
        elif key=='TRACK':
            title,track = '',accept and bool(re.fullmatch(r'\d+\s+AUDIO',value,re.I))
        elif track and key=='TITLE':
            title = value.strip('"').strip()
        elif track and key=='INDEX':
            match = re.fullmatch(r'0?1\s+(\d{1,6}):([0-5]\d):(\d\d)',value)
            if match and int(match[3])<75:
                m,s,f = map(int,match.groups())
                result.append((60*m+s+f/75.,0.,title))
                track = False
    return result


def _explicit(entries,start,end):
    result = []
    ordered = sorted(entries,key=lambda row:row[0])
    for i,(at,stop,title) in enumerate(ordered):
        name = str(title or '').strip()
        if not stop and i+1<len(ordered):
            stop = ordered[i+1][0]
        if at<0 or at>=end or (stop and stop<=start) or _NON_MUSIC.search(name):
            continue
        if at<start:
            result.clear()
        point = max(start,at)
        if result and point-result[-1]['start']<.02:
            continue
        result.append(dict(start=round(point,3),title=name or _title(len(result)+1),estimated=False))
    return result if len(result)>1 else []


def _levels(path,start,seconds,cancelled,profiles=None):
    """One streamed pass. No waveform or full similarity matrix is retained."""
    args = [str(music._tool('ffmpeg')),'-v','error','-nostdin',*music.INPUT,
            '-ss',str(start),'-threads','1','-i',str(path),'-map','0:a:0',
            '-t',str(seconds),'-vn','-sn','-dn','-ar',str(_RATE),'-ac','1','-f','s16le','pipe:1']
    result,flatness = [],[]
    with subprocess.Popen(args,stdin=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
                          stdout=subprocess.PIPE,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0)) as p:
        try:
            while True:
                if cancelled and cancelled():
                    return np.empty(0),np.empty(0)
                block = p.stdout.read(30*_RATE*2)
                n = len(block)//(2*_STEP)
                if not n:
                    break
                x = np.frombuffer(block,dtype='<i2',count=n*_STEP).reshape(n,_STEP)
                # The passband rejects DC, HVAC rumble and upper-band hiss.
                spectrum = np.fft.rfft(x*_WINDOW,axis=1)[:,7:190]/(_STEP*32768.)
                power = spectrum.real**2+spectrum.imag**2
                if profiles is not None:
                    bands = np.add.reduceat(power,_BANDS,axis=1)
                    # Unit-length square-root spectra discount recording gain.
                    profiles.append(np.sqrt(bands/(power.sum(axis=1,keepdims=True)+1e-14)).astype('f4'))
                if start==0:
                    flatness.append(10.*(np.log10(power+1e-12).mean(axis=1)
                                          -np.log10(power.mean(axis=1)+1e-12)))
                result.append(10.*np.log10(power.sum(axis=1)+1e-12))
            if p.wait(timeout=5)!=0:
                return np.empty(0),np.empty(0)
        finally:
            if p.poll() is None:
                p.kill()
    return (np.concatenate(result) if result else np.empty(0),
            np.concatenate(flatness) if flatness else np.empty(0))


def _preamble(db,flatness):
    """Fallback for an untrimmed concert: broad noise, room silence, tonal entrance."""
    if len(flatness)<160:
        return None
    levels = db[:len(flatness)]
    noise = (flatness>-5.7) & (levels>-56.)
    # Demand a sustained, non-tonal audience sound before the first music.
    blocks = np.flatnonzero(np.convolve(noise,np.ones(60),mode='valid')>=52)
    if not len(blocks) or blocks[0]>1200:
        return None
    first = blocks[0]
    if np.count_nonzero((flatness[:first]<-12.) & (levels[:first]>-60.))>18:
        return None
    # Take the end of the first continuous burst, not any later broad-band peak.
    end = np.split(blocks,np.flatnonzero(np.diff(blocks)>10)+1)[0][-1]+60
    local = np.median(levels[first:end])
    for k in range(end+12,min(end+400,len(levels)-10)):
        room = np.median(levels[k-18:k-3])
        if room>local-13. or levels[k]<room+6.:
            continue
        if np.count_nonzero((flatness[k:k+10]<-11.) & (levels[k:k+10]>=room+6.))>=7:
            return _onset(levels,k)
        # A sustained, barely tonal entrance can develop over several
        # seconds. Leave a little more room ahead of a pianissimo.
        if (room<-65. and k+30<=len(levels) and
                np.count_nonzero(flatness[k:k+30]<-10.)>=18 and
                np.count_nonzero(levels[k:k+30]>=room+6.)>=24):
            return max(end,_onset(levels,k)-28)
    return None


def _audience_tail(db,flatness):
    """Estimate a terminal burst of applause only for movement search."""
    if len(flatness)!=len(db) or len(db)<1800:return 0
    n=min(1800,len(db)//5)
    # A loud, broadband ending must remain dense up to the file edge.
    broad=(flatness[-n:][::-1]>-5.7) & (db[-n:][::-1]>-56.)
    if np.count_nonzero(broad[:80])<60:return 0
    dense=np.flatnonzero(np.convolve(broad,np.ones(60),mode='valid')>=38)
    if not len(dense) or dense[0]>15:return 0
    run=np.split(dense,np.flatnonzero(np.diff(dense)>40)+1)[0]
    return int(run[-1]+60) if run[-1]>=60 else 0


def _onset(db,edge):
    """Backtrack a gradual entrance but prefer a clear attack over an earlier rustle."""
    if edge<7:
        return 0
    for k in range(max(1,edge-3),edge+2):
        if db[k]-db[k-1]>13. and np.median(db[k:k+4])-db[k-1]>12.:
            return k
    base = np.percentile(db[max(0,edge-35):edge-5],25)
    for k in range(max(0,edge-17),edge):
        if db[k]>=base+6 and np.count_nonzero(db[k:k+5]>=base+6)>=4:
            return k
    return edge


def _contrast(profiles,a,b):
    """Two scales of Foote-style checkerboard contrast across a pause.

    With dot-product similarity, a weighted checkerboard sum is the squared
    distance between weighted means. Skip the pause itself on both sides.
    """
    if profiles is None or a<20 or len(profiles)-b<20:
        return None
    scores=[]
    for width in (80,200):
        n=min(width,a,len(profiles)-b)
        h=np.exp(-.5*(np.arange(n)/(.55*n))**2)
        h/=h.sum()
        d=np.sum((profiles[a-n:a][::-1]-profiles[b:b+n])*h[:,None],axis=0)
        scores.append(float(np.sum(d*d)))
    return .4*scores[0]+.6*scores[1]


def _gaps(db,profiles=None):
    """Find broad, deep valleys with a sustained musical passage on both sides."""
    if len(db)<1800:
        return []
    smooth = np.median(np.lib.stride_tricks.sliding_window_view(np.pad(db,2,mode='edge'),5),axis=1)
    # The thresholds are relative to this recording and its own noise floor.
    guard = min(900,max(400,len(db)//25))
    floor,mid = np.percentile(smooth[guard:-guard],[.1,50])
    if mid-floor<18.:
        return []
    threshold = mid-.47*(mid-floor)
    # Merge brief coughs, shuffling and other room noise within a long pause.
    # A second, slightly higher threshold locates the previous cadence when
    # the room gets louder between movements.
    intervals = np.flatnonzero(np.diff(np.r_[False,smooth<threshold,False])).reshape(-1,2)
    merged = []
    for a,b in intervals:
        if merged and a-merged[-1][1]<=6:
            merged[-1][1]=b
        else:
            merged.append([a,b])
    relaxed=np.flatnonzero(np.diff(np.r_[False,smooth<threshold+5.,False])).reshape(-1,2)
    for a,b in relaxed:
        if b-a<185:continue
        ends=[v for u,v in merged if a<=u and v<=b and b-v<=22 and v-u>=20]
        if ends and np.median(smooth[a:b])<=threshold-2.5:
            merged.append([a,max(ends)])
    choices = []
    for a,b in merged:
        if a<guard or b>=len(db)-guard or b-a<30:
            continue
        gap = smooth[a:b]
        digital = np.count_nonzero(gap<-99.)>=30
        depth = np.median(gap)
        near_floor = np.count_nonzero(gap<floor+5.5)
        if not digital:
            # Some recordings go from a short, very quiet room directly
            # into a fortissimo. Repeated attacks during a suspected gap
            # are instead evidence of a soft passage within the movement.
            jump=np.median(smooth[b:b+4])-np.median(gap[-12:])
            crisp=b-a>=45 and near_floor>=(b-a)*.55 and jump>=33.
            long_room=b-a>=175 and depth<=threshold-2.5
            attacks=np.count_nonzero(np.diff(db[a:b])>11.)
            if attacks>=max(4,.042*(b-a)):continue
            if not (crisp or long_room or (b-a>=57 and depth<=threshold-4. and near_floor>=8)):
                continue
        pre = np.percentile(smooth[a-150:a],65)
        post = np.percentile(smooth[b:b+150],65)
        if min(pre,post)<depth+7.5:
            continue
        contrast=_contrast(profiles,a,b)
        # For a marginal short pause, require either a pronounced attack
        # or a change in spectral texture. Long hall pauses stand alone.
        if (contrast is not None and not digital and b-a<100 and
                jump<20. and contrast<.05):
            continue
        score = min(160,b-a)+min(60,near_floor)+min(pre,post)-depth
        if contrast is not None:
            score+=min(40.,100.*contrast)
        choices.append((score,int(a),int(b)))
    if not choices:
        return []
    # A pause followed by one or two shorter rests is one transition.
    selected = []
    for score,a,b in sorted(choices,reverse=True):
        if all(abs(b-other)>guard for other in selected):
            selected.append(b)
    if len(selected)>min(18,len(db)//650):
        return []
    first = 0
    # The first notes can be far below the whole performance's median. Refine
    # against the room noise right at the supplied playback boundary as well.
    opening = min(threshold,max(-86.,np.median(smooth[:7]))+7.)
    leading = np.flatnonzero(smooth[:150]>=opening)
    if len(leading) and leading[0]>=8:
        first = _onset(db,int(leading[0]))
    return [first]+[_onset(db,b) for b in sorted(selected)]


def analyze(track,start=0.,end=None,cancelled=None):
    """Return absolute seconds. Never change playback bounds or the audio file."""
    if not track.get('path') or (cancelled and cancelled()):
        return []
    path = Path(track['path'])
    start = max(0.,_number(start))
    duration = _number(track.get('duration'))
    end = _number(end) if end is not None else duration
    if duration>0:
        end = min(duration,end)
    if end<=start:
        return []
    for read in (_chapters,_cue):
        if cancelled and cancelled():
            return []
        try:
            result = _explicit(read(path),start,end)
        except (ValueError,OSError,subprocess.SubprocessError):
            continue
        if result:
            return result
    if end-start<180 or not _classical(track):
        return []
    try:
        chunks=[]
        db,flatness = _levels(path,start,end-start,cancelled,chunks)
    except (OSError,ValueError,subprocess.SubprocessError):
        return []
    if (cancelled and cancelled()) or len(db)<(end-start-2.)*10:
        return []
    profiles=np.concatenate(chunks) if chunks else None
    stop=len(db)
    if start==0 and end>=duration-.1:
        stop-=_audience_tail(db,flatness)
    opening=_preamble(db,flatness[:1800]) if start==0 else None
    # Ignore a possible long pause between the applause and movement I.
    first=opening or 0
    points = _gaps(db[first:stop],profiles[first:stop] if profiles is not None else None)
    if points and opening is not None:
        points=[opening]+[first+k for k in points[1:]]
    # A saved cut already includes its own short lead-in. The first white
    # point should not jump past a very soft entrance when selected.
    if points and start>0 and 10<=points[0]<=38:points[0]=0
    return [dict(start=round(start+max(0.,k/10.-.4),3),title=_title(i),estimated=True)
            for i,k in enumerate(points,1)]
