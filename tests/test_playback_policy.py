"""Offscreen handoffs using a temporary library of silent local WAVs.

Run with -B -s from the project virtual environment.
"""
import json
import os
from pathlib import Path
import sys
import tempfile
import time
import traceback
from unittest.mock import patch
import wave

os.environ['QT_QPA_PLATFORM']='offscreen'
root=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(root/'app'))
import desktop, music, markers, playlists, cluster_tags, cluster_model
from PyQt5.QtTest import QTest
from PyQt5.QtCore import QPointF


def fail(kind, value, tb):
    traceback.print_exception(kind,value,tb)
    os._exit(8)


def wait(check, seconds=12):
    start=time.monotonic()
    while not check():
        QTest.qWait(20)
        assert time.monotonic()-start<seconds,'offscreen test timed out'


def fixture(profile):
    desktop.DATA=data=profile/'data'
    data.mkdir()
    desktop.PREFS=data/'desktop.json'
    desktop.HOME=profile/'Downloads'
    desktop.HOME.mkdir()
    # Resolve project-local FFmpeg before redirecting the library to the test directory.
    for tool in ('ffmpeg', 'ffprobe'):
        music._tool(tool)
    music.ROOT=profile
    playlists.FILE=data/'playlists.json'
    markers.FILE=data/'markers.json'
    cluster_tags.DATA=data
    cluster_tags.FILE=data/'cluster-tags.json'
    cluster_tags.CACHE=data/'cluster-analysis.json'
    for name in 'abcde':
        with wave.open(str(desktop.HOME/f'quiet-{name}.wav'),'wb') as f:
            f.setparams((1,2,48000,0,'NONE','NONE'))
            f.writeframes(bytes(48000*2*25))
    tracks=music.library()
    for t in tracks:t['path']=music._sources[t['src']][0]
    a,b,c,d,e=(t['id'] for t in sorted(tracks,key=lambda t:t['filename']))
    first,second='2'*24,'1'*24
    def write(path,obj):
        path.write_text(json.dumps(obj,ensure_ascii=False),encoding='utf-8')
    write(playlists.FILE,dict(revision='t',favorites=[a,e],playlists=[
        dict(id=first,name='First',tracks=[b,a,c]),
        dict(id=second,name='Second',tracks=[a,d,b])]))
    write(desktop.PREFS,dict(muted=True,volume=0,song=a,view=second,source=second,
                             mode='single',pos=1.5,temperature=70,audio_weight=28,
                             library_order=[c,e,d,b,a]))
    write(markers.FILE,{t['id']:dict(start=0.,end=t['duration'],enabled=True,auto=False,
          analyzed=True,file=markers.signature(t)) for t in tracks})
    write(cluster_tags.FILE,{t['id']:dict(labels=['quiet',str(n)],_confirmed=True)
                               for n,t in enumerate(tracks)})
    return a,b,c,d,e,first,second


def launch():
    w=desktop.Player()
    w.scanner.stop()
    w.autoTheme.stop()
    w.resize(1100,680)
    w.show()
    w.activateWindow()
    wait(lambda:w.loaded and w.universe.records and not w.universe.analyzing)
    assert not w.playing and w.sound._gain==0
    return w


def run(profile):
    a,b,c,d,e,first,second=fixture(profile)
    saved=playlists.FILE.read_bytes()
    w=launch()
    u=w.universe
    notices=[]
    w.notice=notices.append
    states=[]
    w.sound.playingChanged.connect(states.append)
    def fast(reverse):
        current=w.song,w.attached,w.playing,w.pos,w.sound._decoder,len(states)
        (w.leave_universe if reverse else w.open_universe)()
        assert w.portal.isVisible() and w.walking!=reverse and w.in_universe==reverse
        w.portal.frame(1.)
        assert not w.portal.isVisible() and w.in_universe==w.walking== (not reverse)
        assert current==(w.song,w.attached,w.playing,w.pos,w.sound._decoder,len(states))
        assert not notices
    try:
        assert w.song==a and w.mode=='single' and w.queue==[a,d,b]
        # A filtered, sorted queue cannot bleed into the map or the return route.
        w.search.setText('quiet-a')
        w.order='title'
        w.render()
        w.play_view(a)
        wait(lambda:w.playing and w.pos>.12)
        assert w.queue==[a]
        u.temp.setValue(70)
        u.weight.setValue(36)
        u.change_weight(36)
        wait(lambda:not u.reweight.isActive() and not u.analyzing)
        stream=w.sound._decoder
        pos=w.pos
        states.clear()
        w.open_universe()
        assert w.walking and not w.in_universe and w.modeBtn.key=='single'
        assert set(w.queue)=={a,b,c,d,e}
        wait(lambda:not w.portal.isVisible())
        assert w.in_universe and w.walking and w.modeBtn.key=='cluster'
        w.leave_universe()
        assert w.in_universe and not w.walking and w.modeBtn.key=='cluster'
        assert w.source==first and w.mode=='repeat' and w.queue==[b,a,c]
        wait(lambda:not w.portal.isVisible())
        assert w.view==first and w.modeBtn.key=='repeat' and not w.queueQuery
        assert not w.search.text() and not w.in_universe and not notices
        assert w.sound._decoder is stream and w.playing and not states and w.pos>pos+2.
        print('PASS uninterrupted two-way film, 0.70, playlist order and query reset',round(w.pos-pos,2))
        w.ended()
        assert w.song==c
        w.ended()
        assert w.song==b
        w.switch_mode('single')
        w.ended()
        assert w.song==b
        w.step(1)
        assert w.song==a
        w.switch_mode('shuffle')
        w.bag=[b,c]
        w.history=[b]
        w.open_universe()
        w.escape()
        assert not w.walking and not w.in_universe and w.mode=='shuffle'
        assert w.queue==[b,a,c] and w.history==[b] and w.bag==[b,c]
        w.ended()
        assert w.song==c
        w.switch_mode('single')
        with patch.object(cluster_model,'choose_next',return_value=a) as choose:
            w.open_universe()
            # An actual track end may occur while the old page is still visible.
            w.ended()
            choose.assert_called_once()
            assert choose.call_args.args[1:3]==(c,.7)
            assert u.history==[c] and w.song==a
            w.portal.frame(1.)
            assert u.history==[c]
        w.leave_universe()
        w.escape()
        assert w.walking and w.in_universe and w.mode=='single'
        assert set(w.queue)=={a,b,c,d,e}
        w.leave_universe()
        w.ended()
        assert not w.walking and w.in_universe and w.song==c
        w.portal.frame(1.)
        assert w.song==c and w.view==first and w.queue==[b,a,c]
        print('PASS shuffle recovery, walk/playlist during animation, Esc and normal controls')
        fast(False)
        assert u.history==[c] and (u.temp.value(),u.weight.value())==(70,36)
        u.temp.setValue(71)
        u.pick(b)
        assert w.song==b
        walk_history=list(u.history)
        fast(True)
        assert (w.view,w.source,w.mode,w.order,w.queueSort)==('all','all','shuffle','custom','custom')
        assert w.queue==[c,e,d,b,a] and not w.history and not w.bag
        w.ended()
        assert w.song!=b and w.history==[b]
        w.step(-1)
        assert w.song==b
        fast(False)
        assert u.history==walk_history and (u.temp.value(),u.weight.value())==(71,36)
        w.step(-1)
        assert w.song==c
        u.temp.setValue(0)
        u.pick(e)
        w.toggle()
        assert w.song==e and not w.playing and w.attached
        fast(True)
        assert w.source==w.view=='all' and w.mode=='repeat' and w.queue==[c,e,d,b,a]
        assert w.song==e and w.attached and not w.playing
        fast(False)
        u.pick(d)
        fast(True)
        assert w.queue==[a,d,b] and w.view==second and w.mode=='repeat'
        fast(False)
        u.temp.setValue(100)
        w.leave_universe()
        with patch.object(desktop.random,'shuffle',side_effect=lambda xs:xs.sort()):
            w.step(1)
        assert w.song==max(k for k in [a,b,c,e]) and w.mode=='shuffle'
        w.portal.frame(1.)
        assert w.view=='all' and w.mode=='shuffle'
        print('PASS 0.71, 1.00, no custom playlist, only second playlist, pause and history')
        # Let the real output stream reach EOF during both directions of a cut.
        # Hold the visual clock before its reveal for deterministic timing.
        w.switch_mode('single')
        w.play_id(a)
        u.temp.setValue(70)
        with patch.object(cluster_model,'choose_next',return_value=c) as choose:
            w.seek(w.byid[a]['duration']-.35)
            w.open_universe()
            w.portal.timer.stop()
            wait(lambda:w.song!=a,4)
            assert w.walking and not w.in_universe and w.song==c and w.playing
            choose.assert_called_once()
            w.portal.frame(1.)
            w.seek(w.byid[c]['duration']-.35)
            w.leave_universe()
            w.portal.timer.stop()
            wait(lambda:w.song!=c,4)
            assert not w.walking and w.in_universe and w.song==b and w.playing
            choose.assert_called_once()
            w.portal.frame(1.)
        assert w.view==first and w.mode=='repeat'
        print('PASS natural playback completion in both transition directions')

        # A manually rotated, deep view must still start at the optical centre
        # and return to the same framing. Never strand a new song offscreen.
        fast(False)
        p=u.plane
        p._fit=False
        p._rotate(1.31,-.37)
        nearest=min(p._target,key=lambda key:p._coords(key)[2])
        w.play_id(nearest)
        w.toggle()
        p._camera=p._coast=p._dolly=None
        x,y,z=p._coords(nearest)
        p._center=QPointF(x,y)
        p._scale=p._zoom_at(z+max(.042*p._world,abs(z)*.62))
        saved_view=p._turn,p._pitch,p._scale,QPointF(p._center)
        fast(True)
        fast(False)
        assert p._resume_entry and p._motion
        assert saved_view==(p._turn,p._pitch,p._scale,p._center)
        with patch('cluster_plane.monotonic',return_value=p._motion[0]):
            p.grab()
            assert (p._visible[nearest]-p._portal_center()).manhattanLength()<.01
        wait(lambda:not p._motion)
        p.grab()
        assert (p._visible[nearest]-QPointF(p.width()/2,p.height()/2)).manhattanLength()<1.
        fast(True)
        uid=next(key for key in p._target if key!=nearest)
        w.play_id(uid)
        p._center=QPointF(-1.e5,1.e5)
        fast(False)
        wait(lambda:not p._motion)
        p.grab()
        assert (p._turn,p._pitch)==saved_view[:2] and uid in p._visible
        assert p.rect().contains(p._visible[uid].toPoint())
        fast(True)
        print('PASS resumed 3-D camera, screen-space launch and new current song recentering')
        w.enter_universe()
        assert w.walking and w.in_universe
        w.universe.temp.setValue(30)
        w.universe.weight.setValue(62)
        w.save_conf()
        assert not notices
        w.close()
        QTest.qWait(60)
        w=launch()
        assert w.walking and w.in_universe and w.universe.temp.value()==30
        assert not w.playing and w.universe.weight.value()==62
        song=w.song
        w.finish_return()
        assert not w.walking and not w.in_universe and w.mode=='repeat' and w.song==song
        assert playlists.FILE.read_bytes()==saved
        print('PASS direct transitions, restored session, playlist bytes unchanged')
    finally:
        w.close()
        QTest.qWait(100)


if __name__=='__main__':
    sys.excepthook=fail
    app=desktop.make_app()
    with tempfile.TemporaryDirectory() as temp, \
         patch.object(desktop.AccentIndex,'scan',return_value=None), \
         patch.object(cluster_tags,'analyze',side_effect=lambda rows,cancelled:cluster_tags.get_records(rows)):
        run(Path(temp))
