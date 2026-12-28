"""Persistent non-destructive track bounds, background recognition and previews."""
from pathlib import Path
from math import isfinite
from PyQt5.QtCore import QObject,QTimer,QProcess,pyqtSignal
from PyQt5.QtWidgets import QDialog
import json
from importlib.util import find_spec
import sys
from trim_editor import TrimDialog

HERE=Path(__file__).resolve().parent
FILE=HERE.parent/'data'/'markers.json'
HAS_DETECTOR=((HERE/'yamnet.h5').is_file() and all(find_spec(p) is not None for p in ('torch','h5py')))
DETECTOR_VERSION=3

def signature(track):
    try:
        st=track['path'].stat()
        return f'{st.st_size:x}-{st.st_mtime_ns:x}'
    except OSError: return ''

def _valid_bounds(track,record):
    if not isinstance(record,dict): return False
    a,b,d=record.get('start'),record.get('end'),track.get('duration')
    return (all(type(x) in (float,int) and isfinite(x) for x in (a,b,d))
            and 0 <= a < b <= d
            and all(type(record.get(k,True)) is bool for k in ('enabled','auto','analyzed')))

def _resolved(record):
    # Switching to full playback while detection is queued stores only a
    # preference. Manual bounds, including an explicit reset, take priority.
    return bool(record and (record.get('analyzed',True) or not record.get('auto',True)))

def _missing_end(track,record):
    # A legacy, hand-adjusted opening can coexist with an untouched EOF.
    # The original end stays stored; only the effective playback range uses
    # the supplementary estimate. An explicit edit in v3 always takes priority.
    return bool(record and record.get('auto') is False and track['duration']>=480.
                and record.get('enabled',True) and record.get('start',0)>0.
                and abs(record['end']-track['duration'])<.025
                and record.get('detector')!=DETECTOR_VERSION)

def _retry_opening(track,record):
    return bool(_missing_end(track,record) or
                (record and record.get('auto') is True and record.get('analyzed',True)
                 and track['duration']>192. and record.get('detector') in (None,1,2)))

def stamp(t):
    tenths=int(round(t*10))
    return f'{tenths//600}:{(tenths//10)%60:02}.{tenths%10}'

class MarkerStore(QObject):
    ready=pyqtSignal(str,object)
    opening=pyqtSignal(str)
    issue=pyqtSignal(str)

    def __init__(self,parent=None):
        super().__init__(parent)
        self.records={}
        self.file_ok=True
        if FILE.exists():
            try:
                stored=json.loads(FILE.read_text('utf-8'))
                if not isinstance(stored,dict): raise ValueError()
                self.records=stored
            except (OSError,ValueError): self.file_ok=False
        self.failed=set()
        self.todo={}
        self.busy=''
        self.for_dialog=False
        self.preview_start=None
        self.stopping=False
        self.proc=QProcess(self)
        self.proc.setProgram(str(Path(sys.executable).with_name('python.exe')))
        self.proc.setArguments(['-B','-s',str(HERE/'recognize.py')])
        self.proc.setWorkingDirectory(str(HERE))
        self.proc.readyReadStandardOutput.connect(self.answer)
        self.proc.finished.connect(self.exited)
        self.proc.errorOccurred.connect(self.on_error)
        self.timeout=QTimer(self,singleShot=True,interval=115000)
        self.timeout.timeout.connect(self.proc.kill)
        self.idle=QTimer(self,singleShot=True,interval=5000)
        self.idle.timeout.connect(self.release)

    def release(self):
        if not self.busy and self.proc.state()!=QProcess.NotRunning:
            self.stopping=True
            self.proc.closeWriteChannel()

    def schedule(self,tracks,preferred):
        if not HAS_DETECTOR:return
        self.todo={t['id']:(t,False) for t in tracks if not self.known(t) and t['id']!=self.busy
                   and t['id'] not in self.failed and t['duration']>0}
        self.prioritize(preferred)
        self.next()

    def prioritize(self,uid):
        if uid in self.todo: self.todo={uid:self.todo[uid],**self.todo}

    def request(self,t):
        key=t['id']
        if key==self.busy: return
        self.todo={key:(t,True),**{k:v for k,v in self.todo.items() if k!=key}}
        self.next()

    def next(self):
        if self.busy or self.stopping: return
        if not self.todo:
            self.idle.start()
            return
        self.idle.stop()
        self.busy=next(iter(self.todo))
        self.t,self.for_dialog=self.todo.pop(self.busy)
        self.sig=signature(self.t)
        self.preview_start=None
        if self.proc.state()==QProcess.NotRunning:
            self.proc.start()
        self.timeout.start(max(115000,round(self.t['duration']*35)))
        message={'path':str(self.t['path']),'duration':self.t['duration'],
                 'early':not self.for_dialog and not _resolved(self.record(self.t))}
        self.proc.write(json.dumps(message).encode('ascii')+b'\n')

    def answer(self):
        while self.busy and self.proc.canReadLine():
            try:
                info=json.loads(bytes(self.proc.readLine()))
                if not isinstance(info,dict):info=None
            except ValueError:info=None
            if info is not None and 'opening' in info:
                start=info['opening']
                if (not self.for_dialog and not _resolved(self.record(self.t))
                        and signature(self.t)==self.sig and type(start) in (int,float)
                        and 0.<=start<self.t['duration']):
                    self.preview_start=float(start)
                    self.opening.emit(self.busy)
                continue
            if not info or 'error' in info or signature(self.t)!=self.sig: info=None
            self.complete(info)

    def on_error(self,error):
        if error==QProcess.FailedToStart: self.complete(None)

    def exited(self,*args):
        self.stopping=False
        if self.busy: self.complete(None)
        else: self.next()

    def complete(self,info):
        if not self.busy: return
        self.timeout.stop()
        key,self.busy=self.busy,''
        self.preview_start=None
        record=self.record(self.t)
        # A late worker reply must not undo a manual drag or report an
        # irrelevant failure after the user has saved a range.
        if self.for_dialog or not _resolved(record) or _retry_opening(self.t,record):
            if not _valid_bounds(self.t,info):
                info=None
                if not self.known(self.t): self.failed.add(key)
            elif not self.for_dialog and _missing_end(self.t,record):
                update=dict(record,detector=DETECTOR_VERSION)
                if record['start']+8.<info['end']<record['end']-.1:
                    update['concertEnd']=info['end']
                self.save(self.t,update)
            elif not self.for_dialog:
                self.save(self.t,dict(info,auto=True,enabled=record.get('enabled',True),
                                      analyzed=True,detector=DETECTOR_VERSION))
            self.ready.emit(key,info)
        QTimer.singleShot(0,self.next)

    def record(self,t):
        record=self.records.get(t['id'],{})
        if (_valid_bounds(t,record) and record.get('file') and record['file']==signature(t)):
            return record
        return {}

    def known(self,t):
        record=self.record(t)
        return _resolved(record) and not _retry_opening(t,record)

    def state(self,t):
        key=t['id']
        result=dict(enabled=True,auto=True,analyzed=False,start=0.,end=float(t['duration']))
        record=self.record(t)
        result.update(record)
        limit=record.get('concertEnd')
        if type(limit) in (int,float) and result['start']<limit<result['end']:
            result['end']=limit
        usable=_resolved(record)
        if key==self.busy and not usable and self.preview_start is not None:
            result['start']=self.preview_start
            usable=True
        # Old usable results stay available during a background upgrade.
        result['busy']=((key==self.busy and (self.for_dialog or not usable)) or
                        (key in self.todo and (self.todo[key][1] or not usable)))
        return result

    def save(self,t,state):
        if not _valid_bounds(t,state):
            self.issue.emit('标记范围无效，请重新选择演奏起止时间。')
            return
        record=dict(state,file=signature(t))
        record.pop('busy',None)
        if record.get('auto') is False:
            record['detector']=DETECTOR_VERSION
            if 'concertEnd' in record:record['end']=float(t['duration'])
        if _resolved(record):
            self.todo.pop(t['id'],None)
            self.failed.discard(t['id'])
        self.records[t['id']]=record
        try:
            if not self.file_ok: raise OSError()
            tmp=FILE.with_suffix('.new')
            tmp.write_text(json.dumps(self.records,ensure_ascii=False,indent=2),encoding='utf-8')
            tmp.replace(FILE)
        except OSError:
            self.issue.emit('标记仅本次有效，请检查 data 目录中的 markers.json。')

    def shutdown(self):
        self.stopping=True
        self.todo.clear()
        self.busy=''
        self.idle.stop()
        self.timeout.stop()
        if self.proc.state()!=QProcess.NotRunning:
            self.proc.kill()
            self.proc.waitForFinished(1500)

class CueControls:
    def setup_cues(self):
        self.marks=MarkerStore(self)
        self.marks.ready.connect(self.recognized)
        self.marks.opening.connect(self.opening_ready)
        self.marks.issue.connect(self.notice)
        self.previewEnd=None
        self.trimDialog=None
        self.awaiting=''
        self.outside=False
        self.awaitTimer=QTimer(self,interval=9000,singleShot=True)
        self.awaitTimer.timeout.connect(self.bypass)
        self.seekbar.markersPreview.connect(self.cue_label)
        self.seekbar.markersMoved.connect(self.manual_marks)
        self.deferred_cue=None
        self.seekbar.interactionFinished.connect(self.finish_cue_interaction)
        self.cueButton.clicked.connect(self.edit_cues)
        self.scope.clicked.connect(self.scope_click)

    def cue_label(self,a,b):
        self.bounds.setText(stamp(a)+' – '+stamp(b))

    def draw_cues(self):
        t=self.byid.get(self.song)
        self.scope.setEnabled(bool(t))
        self.cueButton.setEnabled(bool(t and t['duration']))
        if not t:
            self.limits={'start':0,'end':0,'enabled':False}
            self.seekbar.setTrack(0,0,0,False)
            self.chapters.attach()
            self.bounds.setText('')
            return
        state=self.limits=self.marks.state(t)
        self.scope.setText('演奏段' if state['enabled'] else '播放整首')
        self.scope.setToolTip('点击切换到完整录音' if state['enabled'] else '点击只播放两个标记之间')
        a,b=state['start'],state['end']
        self.seekbar.setTrack(t['duration'],a,b,state['enabled'])
        self.chapters.attach()
        self.seekbar.setPosition(self.pos)
        if state['busy']: self.bounds.setText('正在识别首尾掌声…')
        elif self.song in self.marks.failed: self.bounds.setText('识别失败 · 可手动标记')
        else: self.cue_label(a,b)
        self.bounds.setToolTip('在进度条上方拖动两个黄色标记，松开后自动保存。下方可跳转到录音的任意位置。')

    def opening_ready(self,key):
        if key!=self.song or self.trimDialog or self.seekbar.interacting:return
        self.draw_cues()
        if self.awaiting==key:
            self.cancel_wait()
            self.start_audio()

    def recognized(self,key,info):
        if key!=self.song: return
        # setTrack resets the pointer grab. Wait for the release to commit
        # its manual edit (or seek) before refreshing the slider.
        if self.seekbar.interacting:
            self.deferred_cue=(key,info)
            return
        self.draw_cues()
        if self.trimDialog: self.trimDialog.setDetection(info)
        if key==self.awaiting:
            self.cancel_wait()
            if info is None: self.notice('暂时没有识别结果，播放完整录音。')
            self.start_audio()

    def finish_cue_interaction(self):
        pending,self.deferred_cue=self.deferred_cue,None
        if pending and not self.closing:
            self.recognized(*pending)

    def manual_marks(self,a,b):
        t=self.byid.get(self.song)
        if not t: return
        self.marks.save(t,dict(start=a,end=b,enabled=True,auto=False,analyzed=True))
        self.chapters.bounds_changed(t['id'],None)
        self.outside=False
        self.draw_cues()
        if self.awaiting:
            self.cancel_wait()
            self.start_audio()
        elif self.pos<a or self.pos>=b: self.seek(a,False)

    def scope_click(self):
        t=self.byid.get(self.song)
        if not t: return
        data=self.marks.state(t)
        data['enabled']=not data['enabled']
        self.marks.save(t,data)
        self.draw_cues()
        self.outside=False
        if self.awaiting:
            self.cancel_wait()
            self.start_audio()
        elif data['enabled'] and not data['start']<=self.pos<data['end']: self.seek(data['start'],False)

    def cancel_wait(self):
        self.awaiting=''
        self.awaitTimer.stop()
        self.set_playing(self.playing)

    def bypass(self):
        if self.awaiting:
            self.cancel_wait()
            self.notice('识别还在进行，本次先播放完整录音。')
            self.outside=True
            self.start_audio()

    def preview_segment(self,a,b):
        t=self.byid.get(self.song)
        if not t: return
        self.previewEnd=b
        self.sound.play(t['path'],a,t['rate'])

    def edit_cues(self):
        t=self.byid.get(self.song)
        if not t or not t['duration']: return
        restore=(self.playing or bool(self.awaiting),self.pos,self.outside)
        self.cancel_wait()
        self.attached=False
        self.sound.stop()
        self.marks.prioritize(self.song)
        dlg=self.trimDialog=TrimDialog(self,t,self.marks.state(t),self.cover)
        if HAS_DETECTOR:
            dlg.analyzeRequested.connect(lambda:self.marks.request(t))
        else:
            dlg.detectButton.hide()
        dlg.previewRequested.connect(self.preview_segment)
        accepted=dlg.exec_()==QDialog.Accepted
        self.sound.stop()
        self.previewEnd=None
        self.trimDialog=None
        play,self.pos,self.outside=restore
        if accepted and dlg.result_state:
            if dlg.result_state.get('auto'):
                dlg.result_state['detector']=DETECTOR_VERSION
            self.marks.save(t,dlg.result_state)
            self.chapters.bounds_changed(t['id'],None)
            self.outside=False
        self.draw_cues()
        if accepted and self.limits['enabled'] and not self.limits['start']<=self.pos<self.limits['end']:
            self.pos=self.limits['start']
        self.progress(self.pos)
        if play: self.start_audio()
