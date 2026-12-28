"""Six-play walk window, model churn and muted Qt transport."""
import json
import random
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch
import wave
import numpy as np

import test_playback_policy as qa
from test_playback_policy import desktop, markers, cluster_tags, music, cluster_model as cm
from PyQt5.QtTest import QTest


def linear(ids):
    # A and B are mutual nearest neighbours with a gap to all other tracks.
    pos=np.arange(len(ids),dtype=float)
    if len(pos)>=2:pos[1]=.01
    return dict(ids=list(ids),distances=np.abs(pos[:,None]-pos)/max(1,len(ids)))


def model_check():
    rng=random.Random(387)
    steps=0
    for n in (1,2,3,4,5,6,7,8,12,43):
        ids=[f's{i}' for i in range(n)]
        m=linear(ids)
        for model in (m,{'ids':ids}):
            for temperature in (0.,.15,.7,1.,None):
                heard=[ids[0]]
                for i in range(140):
                    t=rng.random() if temperature is None else temperature
                    # Both clients are legal: include the current ID or omit it.
                    trail=heard if i%2 else heard[:-1]
                    key=cm.choose_next(model,heard[-1],t,trail,rng)
                    if len(ids)>1:
                        assert key not in heard[-min(5,n-1):],(n,t,heard[-6:],key)
                    heard.append(key)
                    steps+=1
                if n<=6:assert set(heard[:n])==set(ids)
                if n==6:assert heard[6]==heard[0]
    m=linear('ABCDEFGH')
    seq=['A']
    for i in range(5):seq.append(cm.choose_next(m,seq[-1],0.,seq,rng))
    assert seq==list('ABCDEF'),seq
    assert cm.choose_next(m,'F',0.,seq,rng,available=set('ABCDEF'))=='A'
    # C is missing and a stale ID or a manual replay cannot consume a slot.
    for t in (0.,1.):
        assert cm.choose_next(m,'F',t,list('XXABCDFEFEF'),rng,available=set('ABDEFG'))=='G'
        assert cm.choose_next(m,'X',t,'ABCDFE',rng,available=set('ABCDEF'))=='A'
        assert cm.choose_next(m,'B',t,'ABCFD',rng,available=set()) is None
        assert cm.choose_next(m,'A',t,'XYZ',rng,available={'B'})=='B'
    assert cm.choose_next(m,'F',0.,'FG',rng,available=set('ABDFG'))=='D'
    # At 1.00 the remaining candidates are still uniformly sampled.
    draws=[cm.choose_next(m,'E',1.,'ABCD',rng) for _ in range(3000)]
    assert set(draws)==set('FGH') and all(900<draws.count(x)<1100 for x in 'FGH')
    print('PASS',steps,'seeded steps, including mutual nearest pair', ''.join(seq),'all windows unique')


def append_silence():
    for key in 'fgh':
        with wave.open(str(desktop.HOME/f'quiet-{key}.wav'),'wb') as out:
            out.setparams((1,2,48000,0,'NONE','NONE'))
            out.writeframes(bytes(48000*2*9))
    tags=json.loads(cluster_tags.FILE.read_text('utf8'))
    cues=json.loads(markers.FILE.read_text('utf8'))
    for t in music.library():
        t['path']=music._sources[t['src']][0]
        tags.setdefault(t['id'],dict(labels=['quiet',t['title']],_confirmed=True))
        cues.setdefault(t['id'],dict(start=0.,end=t['duration'],enabled=True,auto=False,
                                   analyzed=True,file=markers.signature(t)))
    cluster_tags.FILE.write_text(json.dumps(tags),'utf8')
    markers.FILE.write_text(json.dumps(cues),'utf8')


def transport_check(folder):
    a,b,c,d,e,first,second=qa.fixture(folder)
    append_silence()
    w=qa.launch()
    u=w.universe
    try:
        keys=list(w.byid)
        assert w.song==a and len(keys)==8
        w.toggle()
        qa.wait(lambda:w.playing)
        assert list(u.recent)==[a]
        w.enter_universe()
        u.temp.setValue(0)
        ids=[a,b,c,d,e]+[k for k in keys if k not in (a,b,c,d,e)]
        m=linear(ids)
        u.model=m
        heard=[w.song]
        for i in range(20):
            if i==2:
                w.finish_return()
                assert w.mode=='repeat'
                w.enter_universe()
            if i==5:u.temp.setValue(100)
            if i==8:u.model=None
            if i==12:u.model={'ids':[], 'fallback':m}
            if i==16:u.model=linear(['deleted']+ids)
            if i%2:w.step(1)
            else:w.ended()
            assert w.song in keys and w.song not in heard[-5:]
            heard.append(w.song)
        assert heard[:4]==[a,b,c,d]
        # The Back stack may shrink while the recently heard set must not.
        u.model=m
        for key in (a,b,c,d,e):
            if key!=w.song:u.pick(key)
        w.step(-1)
        assert w.song==d
        w.step(1)
        assert w.song not in {a,b,c,d,e}
        u.pick(a)
        assert w.song==a
        excluded=set(list(u.recent)[-5:])
        w.step(1)
        assert w.song not in excluded
        u.model=linear([a,b,c,'deleted'])
        assert u.walk_pool() is u.model
        for i in range(6):
            w.step(1)
            assert w.song in {a,b,c}
            if i>=2:assert set(list(u.recent)[-3:])=={a,b,c}
        u.model=linear(['deleted',b])
        assert set(u.walk_pool()['ids'])==set(w.byid)
        # Playlist playback remains unrestricted. Re-entry starts from the
        # actual current song and considers plays made while the map was hidden.
        u.model=m
        w.finish_return()
        w.navigate('all')
        w.switch_mode('single')
        if w.song!=a:w.play_view(a)
        else:w.play_id(a)
        w.ended()
        assert w.song==a
        w.play_view(e)
        w.enter_universe()
        u.temp.setValue(0)
        excluded=set(list(u.recent)[-5:])
        w.step(1)
        assert a in excluded and e in excluded and w.song not in excluded
        print('PASS 8-song muted transport, natural/next, return, manual, Back, scan and fallback')
    finally:
        w.close()
        QTest.qWait(110)


if __name__=='__main__':
    sys.excepthook=qa.fail
    model_check()
    app=desktop.make_app()
    with tempfile.TemporaryDirectory() as folder, \
         patch.object(desktop.AccentIndex,'scan',return_value=None), \
         patch.object(cluster_tags,'analyze',side_effect=lambda rows,cancelled:cluster_tags.get_records(rows)):
        transport_check(Path(folder))
