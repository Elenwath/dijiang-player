"""One silent continuous camera move between the live crystal and the song map."""
from math import ceil, pi, sin
from pathlib import Path
from threading import Condition, Thread
from zipfile import ZipFile

from PyQt5.QtCore import QBuffer, QIODevice, QPointF, QRectF, Qt, QTimer, QElapsedTimer, pyqtSignal
from PyQt5.QtGui import QImage, QPainter
from PyQt5.QtWidgets import QApplication, QWidget
from space_sky import preload
from visualizer import axis, crystal, rgba, smooth

HERE=Path(__file__).resolve().parent
FPS=60
END=180
REVEAL=158
FLIGHT=25


class FrameStream:
    """Decode a small forward or reverse window off the UI/audio threads."""
    def __init__(self,reverse=False):
        self.reverse=reverse
        self.condition=Condition()
        self.cache={}
        self.cursor=0
        self.stopped=False
        self.error=None
        self.worker=Thread(target=self.decode,name='PortalFrames',daemon=True)
        self.worker.start()

    def close(self):
        with self.condition:
            self.stopped=True
            self.cache.clear()
            self.condition.notify_all()

    def ready(self):
        with self.condition:
            return len(self.cache)>=3 or self.error is not None

    def take(self,index):
        with self.condition:
            self.cursor=index
            # Drop work whose display deadline passed, never block playback.
            result=self.cache.get(max((k for k in self.cache if k<=index),default=-1))
            for k in list(self.cache):
                if k<index: del self.cache[k]
            self.condition.notify_all()
            return result

    def decode(self):
        try:
            with ZipFile(HERE/'passage.bin') as film:
                i=0
                while i<END:
                    with self.condition:
                        self.condition.wait_for(lambda:self.stopped or i<=self.cursor+5)
                        if self.stopped:return
                        i=max(i,self.cursor)
                    if i>=END:break
                    pos=END-1-i if self.reverse else i
                    # PyQt5 releases the interpreter for QImage.load(device),
                    # but holds it throughout QImage.fromData. The latter
                    # stalls both the presentation clock and playback slots.
                    encoded=QBuffer()
                    encoded.setData(film.read(f'{pos:03d}.jpg'))
                    encoded.open(QIODevice.ReadOnly)
                    img=QImage()
                    if not img.load(encoded,'JPG'):raise ValueError(f'Unreadable frame {pos}')
                    encoded.close()
                    with self.condition:
                        if self.stopped:return
                        if i>=self.cursor:self.cache[i]=img
                        self.condition.notify_all()
                    i+=1
        except Exception as exc:
            with self.condition:
                self.error=str(exc)
                self.condition.notify_all()


class Portal(QWidget):
    entered=pyqtSignal()
    returned=pyqtSignal()

    def __init__(self,parent):
        super().__init__(parent)
        self.hide()
        self.clock=QElapsedTimer()
        self.timer=QTimer(self,singleShot=True)
        self.timer.setTimerType(Qt.PreciseTimer)
        self.timer.timeout.connect(self.advance)
        self.stream=self.stage=self.plane=self.image=None
        self.index=-1
        self.switched=self.reverse=False

    def start(self,stage,plane,reverse=False):
        if self.stream:self.cancel()
        self.stage,self.plane=stage,plane
        self.reverse=reverse
        self.stream=FrameStream(reverse)
        if not reverse:preload(bool(QApplication.instance().property('dark')))
        self.switched=False
        self.index=-1
        self.setGeometry(self.parentWidget().rect())
        self.show()
        self.raise_()
        self.clock.invalidate()
        self.timer.start(4)

    def advance(self):
        if not self.stream:return
        if not self.clock.isValid():
            if not self.stream.ready():
                self.timer.start(4)
                return
            self.clock.start()
        # Anchor every wakeup to the film clock. A fixed 8 or 16 ms period
        # alternately presents 60 fps frames too early and too late.
        self.frame(self.clock.nsecsElapsed()*FPS/(END*1.e9))
        if self.stream:
            target=(self.index+1)*1000./FPS
            self.timer.start(max(1,ceil(target-self.clock.nsecsElapsed()*1.e-6)))

    def _switch(self):
        if self.switched:return
        self.switched=True
        (self.returned if self.reverse else self.entered).emit()

    def frame(self,t):
        if not self.stream:return
        if self.stream.error is not None or t>=1.:
            self._switch()
            self.cancel()
            return
        index=max(0,min(END-1,int(t*END+1.e-7)))
        if index==self.index:return
        self.index=index
        img=self.stream.take(index)
        if img is not None:self.image=img
        self.tick=END-1-index if self.reverse else index
        # Change the parent of the *same* player while fully occluded. Keep
        # the audio clock, spectrum, current song and its play position intact.
        if self.reverse:
            if self.tick>=REVEAL:
                self.plane.focus_portal(smooth(0.,END-REVEAL,index))
            elif self.tick==REVEAL-1 or self.plane.portal_focus:
                self.plane.focus_portal(0.)
            if self.tick<=FLIGHT:self._switch()
        elif self.tick>=REVEAL:
            self._switch()
        self._detach(0<self.tick<18 and self.image is not None)
        opaque=self.image is not None and 13<=self.tick<=REVEAL
        if opaque!=self.testAttribute(Qt.WA_OpaquePaintEvent):
            self.setAttribute(Qt.WA_OpaquePaintEvent,opaque)
        self.update()

    def _detach(self,flag):
        if self.stage is not None and self.stage.detached!=flag:
            self.stage.detached=flag
            self.stage.update()

    def cancel(self):
        self.timer.stop()
        self._detach(False)
        if self.plane is not None:self.plane.focus_portal(0.)
        self.hide()
        if self.stream:self.stream.close()
        self.stream=self.image=self.stage=self.plane=None
        self.setAttribute(Qt.WA_OpaquePaintEvent,False)

    def mouseReleaseEvent(self,event):
        if event.button()==Qt.LeftButton:self.frame(1.)

    def _seed(self,p,center,progress,blend,h):
        # Sample the live projection on the way OUT as well as on the way in.
        # Paint into a tiny layer so additive highlights fade with the facets.
        stage=self.stage
        clock,phase,drive,v=stage.sample()
        seed=QImage(504,504,QImage.Format_ARGB32_Premultiplied)
        seed.fill(Qt.transparent)
        q=QPainter(seed)
        q.setRenderHint(QPainter.Antialiasing)
        q.translate(252,252)
        q.scale(2,2)
        crystal(q,phase,v['level'],v['mid'],v['high'],v['onset'],stage.motion.envelope(clock)[0])
        q.end()
        p.save()
        p.translate(center)
        p.rotate(-axis(phase)[0]*smooth(0,16,self.tick))
        size=min(stage.width()/416,stage.height()/385)
        z=size*(1-progress)+h*.226/170*progress
        p.scale(z,z)
        p.setOpacity(1.-blend)
        p.drawImage(QRectF(-126,-126,252,252),seed)
        p.restore()

    def paintEvent(self,event):
        if self.image is None or self.tick==0:return
        p=QPainter(self)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        w,h=self.width(),self.height()
        if min(w,h)<=0:
            p.end()
            return
        t=self.tick
        scale=max(w/self.image.width(),h/self.image.height())
        fw,fh=scale*self.image.width(),scale*self.image.height()
        center=QPointF(w*.5,h*.5)
        opacity=1.-smooth(REVEAL,END-1,t)
        if t<FLIGHT:
            # Carry the embedded bud along the very same arc as the live
            # crystal. Registration is independent of aspect ratio and DPI.
            origin=QPointF(self.stage.mapTo(self.parentWidget(),self.stage.rect().center()))
            u=smooth(0,FLIGHT,t)
            center=origin*(1.-u)+center*u
            center.setY(center.y()-sin(pi*u)*h*.052)
            opacity=smooth(4,17,t)
            p.fillRect(self.rect(),rgba('#060608',smooth(0,13,t)))
        p.setOpacity(opacity)
        p.drawImage(QRectF(center.x()-fw*.5,center.y()-fh*.5,fw,fh),self.image)
        if t<17:
            self._seed(p,center,u,opacity,fh)
        p.end()
