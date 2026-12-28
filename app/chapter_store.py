"""One background movement scan at a time. Corrections are local to the recording."""
from pathlib import Path
from math import isfinite
import json
import threading
from PyQt5.QtCore import QObject, QTimer, QPoint, pyqtSignal
from PyQt5.QtWidgets import QMenu
from PyQt5.QtGui import QCursor
from markers import signature,stamp
import movements

VERSION=3

def fingerprint(track):
    result=signature(track)
    for suffix in ('.cue',Path(track['path']).suffix+'.cue'):
        try:
            result+='-'+str(Path(track['path']).with_suffix(suffix).stat().st_mtime_ns)
        except OSError: pass
    return result

def validate(chapters,total):
    valid=[]
    for c in chapters if isinstance(chapters,list) else []:
        if not isinstance(c,dict): continue
        start=c.get('start')
        if type(start) not in (int,float) or not isfinite(start) or not 0<=start<total:continue
        valid.append(dict(start=float(start),title=str(c.get('title','乐章'))[:180],
                          estimated=bool(c.get('estimated'))))
    return sorted(valid,key=lambda c:c['start'])

class ChapterStore(QObject):
    ready=pyqtSignal(str,object)
    def __init__(self,player,path):
        super().__init__(player)
        self.p=player
        self.path=path
        self.busy=''
        self.pending={}
        self.failed=set()
        self.current=[]
        self.index=None
        self.cache={}
        self.writable=True
        if path.is_file():
            try:
                data=json.loads(path.read_text('utf-8'))
                if not isinstance(data,dict): raise ValueError()
                self.cache=data
            except (ValueError,OSError):
                self.writable=False
        self.timer=QTimer(self,singleShot=True)
        self.timer.timeout.connect(self.run)
        self.ready.connect(self.received)
        player.marks.ready.connect(self.bounds_changed)
        player.seekbar.chapterClicked.connect(self.jump)
        player.seekbar.chapterMoved.connect(self.adjust)
        player.seekbar.chapterMenu.connect(self.menu)
        player.chapterBtn.clicked.connect(lambda:self.menu(None))

    def bounds(self,track):
        s=self.p.marks.state(track)
        return [round(s['start'],3),round(s['end'],3)]

    def matching(self,track):
        rec=self.cache.get(track['id'])
        if isinstance(rec,dict) and rec.get('file')==fingerprint(track):
            return rec
        return {}

    def fresh(self,track,rec):
        return rec.get('v')==VERSION and rec.get('bounds')==self.bounds(track)

    def lookup(self,track):
        rec=self.matching(track)
        # Absolute user edits survive scanner upgrades and changes to the
        # yellow bounds. Refresh only the automatic values underneath them.
        return rec if 'adjusted' in rec or self.fresh(track,rec) else {}

    def schedule(self):
        self.pending={t['id']:t for t in self.p.tracks if t['id']!=self.busy and t['id'] not in self.failed
                      and movements.eligible(t) and not self.fresh(t,self.matching(t))}
        if self.pending and not self.busy:self.timer.start(200)

    def bounds_changed(self,uid,_):
        t=self.p.byid.get(uid)
        if t and uid!=self.busy and movements.eligible(t) and not self.fresh(t,self.matching(t)):
            self.failed.discard(uid)
            self.pending[uid]=t
        if uid in self.pending and not self.busy:self.timer.start(200)

    def run(self):
        p=self.p
        if p.closing or self.busy or not self.pending:return
        # Avoid a CPU/IO spike when recognition and spectral analysis run at import.
        if p.marks.busy or p.marks.todo or p.universe.analyzing:
            self.timer.start(500)
            return
        uid=p.song if p.song in self.pending else next(iter(self.pending))
        track=self.pending.pop(uid)
        if uid not in p.byid: return self.run()
        self.busy=uid
        bounds=self.bounds(track)
        file=fingerprint(track)
        def analyze():
            try:
                points=movements.analyze(track,*bounds,cancelled=lambda:p.closing)
                result=dict(v=VERSION,file=file,bounds=bounds,auto=validate(points,track['duration']))
            except Exception:
                result=None
            if not p.closing:self.ready.emit(uid,result)
        threading.Thread(target=analyze,name='MovementScan',daemon=True).start()

    def received(self,key,rec):
        self.busy=''
        p=self.p
        if p.closing:return
        t=p.byid.get(key)
        if t and rec and fingerprint(t)==rec['file'] and self.fresh(t,rec):
            previous=self.matching(t)
            if 'adjusted' in previous:
                rec['adjusted']=previous['adjusted']
            self.cache[key]=rec
            self.write()
            if key==p.song:self.attach()
        elif t and rec:self.pending[key]=t
        elif t:
            self.failed.add(key)
            if key==p.song:p.notice('乐章分析暂时未完成。')
        self.timer.start(80)

    def write(self):
        try:
            if not self.writable: raise OSError()
            tmp=self.path.with_suffix('.new')
            tmp.write_text(json.dumps(self.cache,ensure_ascii=False,indent=2),encoding='utf-8')
            tmp.replace(self.path)
        except OSError:self.p.notice('乐章位置仅本次有效，无法写入本地缓存。')

    def attach(self):
        p=self.p
        track=p.byid.get(p.song)
        rec=self.lookup(track) if track else {}
        self.current=validate(rec.get('adjusted',rec.get('auto')),track['duration']) if track else []
        p.seekbar.setChapters(self.current)
        p.chapterBtn.setVisible(bool(self.current))
        self.index=None
        self.progress(p.pos)

    def progress(self,pos):
        if not self.current:return
        index=sum(c['start']<=pos+.03 for c in self.current)-1
        if self.index==index:return
        self.index=index
        b=self.p.chapterBtn
        item=self.current[max(index,0)]
        title=item['title'] if index>=0 else '乐章'
        if b.fontMetrics().horizontalAdvance(title)>62:title=f'乐章 {index+1}'
        b.setText(title)
        b.setToolTip('点击选择乐章' if index<0 else item['title']+'  ·  '+stamp(item['start'])+
                     ('  ·  估测位置' if item['estimated'] else ''))

    def jump(self,pos):
        p=self.p
        if not p.song:return
        p.seek(pos)
        if not p.playing and not p.awaiting:p.toggle()

    def adjust(self,index,seconds):
        p=self.p
        t=p.byid.get(p.song)
        if not t or not 0<=index<len(self.current):return
        rec=self.lookup(t)
        if not rec:return
        edited=[dict(item) for item in self.current]
        edited[index].update(start=round(seconds,3),estimated=False)
        rec['adjusted']=edited
        self.write()
        self.attach()

    def menu(self,seconds):
        p=self.p
        uid=p.song
        t=p.byid.get(uid)
        if not t or not self.current:return
        rec=self.lookup(t)
        menu=QMenu(p)
        actions={}
        idx=None
        for i,c in enumerate(self.current):
            name=c['title'].replace('&','&&')[:52]
            a=menu.addAction(f"{stamp(c['start'])}    {name}"+('  ·  估测' if c['estimated'] else ''))
            actions[a]=c['start']
            if seconds is not None and abs(c['start']-seconds)<.01:idx=i
        move=reset=None
        new=p.pos
        if idx is not None:
            menu.addSeparator()
            move=menu.addAction(f'将这个起点移到 {stamp(new)}')
            low=self.current[idx-1]['start']+.1 if idx>0 else 0.
            high=self.current[idx+1]['start']-.1 if idx+1<len(self.current) else t['duration']-.1
            move.setEnabled(low<=new<=high)
        if 'adjusted' in rec:
            reset=menu.addAction('恢复本曲自动乐章标记')
        spot=QCursor.pos() if seconds is not None else p.chapterBtn.mapToGlobal(QPoint(0,p.chapterBtn.height()))
        selected=menu.exec_(spot)
        menu.deleteLater()
        if selected is None or uid!=p.song:return
        if selected in actions:return self.jump(actions[selected])
        if selected==move:
            return self.adjust(idx,new)
        elif selected==reset:rec.pop('adjusted',None)
        self.write()
        self.attach()
