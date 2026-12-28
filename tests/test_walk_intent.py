"""Group preference, history pressure, weak intent, and manual/automatic entry points."""
from test_walk_guard import *
from PyQt5.QtCore import QTimer
from PyQt5.QtWidgets import QApplication

class Draw:
    def choices(self,candidates,weights,k):
        assert all(np.isfinite(weights)) and min(weights)>=0. and sum(weights)>0.
        self.mass={c:w/sum(weights) for c,w in zip(candidates,weights)}
        return [candidates[0]]
    def choice(self,candidates):
        self.mass=dict.fromkeys(candidates,1/len(candidates))
        return candidates[0]

def tests():
    ids=[a+str(b) for a in 'ABC' for b in range(10)]
    g={k:k[0] for k in ids}
    model=dict(ids=ids,groups=g,distances=np.array([[0. if a==b else .035 if a[0]==b[0] else .94 for a in ids] for b in ids]))
    def probs(trail,level=.61,anchor=None,pool=None):
        r=Draw()
        key=cm.choose_next(model,trail[-1],level,trail,r,available=pool,preferred=anchor)
        assert not (set(trail[-5:])&r.mass.keys())
        assert abs(sum(r.mass.values())-1)<1.e-8
        return np.array([sum(p for u,p in r.mass.items() if u[0]==k) for k in 'ABC'])
    seq=ids[:6]
    cross=[1-probs(seq[:1],t,'A0')[0] for t in (0,.25,.4,.5,.61,.71,.85,1.)]
    runs=[1-probs(seq[:n],.61,'A0')[0] for n in range(1,7)]
    assert min(np.diff(cross))>=0 and min(np.diff(runs))>=0
    assert runs[-1]>runs[0]+.45
    assert probs(seq[:2],0.,'B8')[0]==1. and probs(seq[:2],.61,'B8')[1]>probs(seq[:2],.61)[1]
    assert probs(seq[:2],.61,'A0')[0]>probs(seq[:2],.61)[0]
    back=[]
    for n in range(1,6):
        trail=ids[10:14].copy()
        trail.insert(len(trail)-n,'A0')
        if n==5:trail=ids[10:15]
        shares=probs(trail,anchor='A0')
        back.append(shares[0]/shares[2])
    assert min(np.diff(back))>0 and back[0]<.1 and back[-1]>1.2,(back,)
    m=probs(seq[:3],anchor='B8')
    model['groups']={k:dict(A=2,B=0,C=1)[v] for k,v in g.items()}
    assert np.allclose(m,probs(seq[:3],anchor='B8'))
    model['groups']['B8']=1
    assert probs(seq[:3],anchor='B8')[2]>probs(seq[:3],anchor='B8')[1]
    pool=set(ids)-{'B8'}
    assert np.allclose(probs(seq[:3],anchor='B8',pool=pool),probs(seq[:3],pool=pool))
    print('PASS cross',np.round(cross,3),'run',np.round(runs,3),'return odds',np.round(back,3))
    print('PASS selected track regroups, renumbering, removal, nearest, six-guard')
def exercise(folder):
    a,b,c,d,e,one,two=qa.fixture(folder)
    append_silence()
    w=qa.launch()
    u=w.universe
    try:
        assert u.preferred is None
        w.navigate('all')
        w.row_action(b,'play')
        qa.wait(lambda:w.playing and w.song==b)
        assert u.preferred==b
        w.enter_universe()
        qa.wait(lambda:not u.analyzing)
        u.temp.setValue(61)
        with patch.object(cm,'choose_next',wraps=cm.choose_next) as picker:
            w.step(1)
            assert picker.call_args.kwargs['preferred']==b and u.preferred==b
            w.ended()
            assert picker.call_args.kwargs['preferred']==b and u.preferred==b
            w.step(-1)
            assert u.preferred==b
            manual=next(k for k in w.byid if k not in (b,w.song))
            u.plane.activated.emit(manual)
            qa.wait(lambda:w.playing and w.song==manual)
            assert u.preferred==manual
            w.step(1)
            assert picker.call_args.kwargs['preferred']==manual
            auto=w.song
            qa.wait(lambda:w.playing)
            u.pick(auto)
            qa.wait(lambda:not w.playing)
            assert u.preferred==manual
            u.pick(auto)
            qa.wait(lambda:w.playing)
            assert u.preferred==auto
            w.finish_return()
            w.navigate('all')
            w.random_song()
            assert u.preferred==auto
            w.enter_universe()
            assert u.temp.value()==61 and u.preferred==auto
            w.ended()
            assert picker.call_args.kwargs['preferred']==auto
            w.finish_return()
            w.navigate('all')
            key=next(k for k in w.byid if k!=w.song and k!=auto)
            def queue_pick():
                dialog=QApplication.activeModalWidget()
                listing=dialog.findChild(desktop.ReorderList)
                listing.activatedKey.emit(key,'play')
            QTimer.singleShot(80,queue_pick)
            w.show_queue()
            assert u.preferred==key
        print('PASS playlist, queue, map, automatic, manual next/back, pause, shuffle, re-entry')
    finally:
        w.close()
        QTest.qWait(100)
if __name__=='__main__':
    sys.excepthook=qa.fail
    tests()
    app=desktop.make_app()
    with tempfile.TemporaryDirectory() as folder, \
         patch.object(desktop.AccentIndex,'scan',return_value=None), \
         patch.object(cluster_tags,'analyze',side_effect=lambda rows,cancelled:cluster_tags.get_records(rows)):
        exercise(Path(folder))
