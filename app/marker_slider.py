"""带演奏起止标记的整曲进度条。所有位置均为相对录音开头的秒数。"""
from math import isfinite

from PyQt5.QtCore import Qt, QPoint, QPointF, QRectF, pyqtSignal
from PyQt5.QtGui import QColor, QPainter, QPen, QPolygonF
from PyQt5.QtWidgets import QWidget, QSizePolicy, QToolTip
from desktop_ui import dark, tone


YELLOW = QColor('#ffeb00')
INK = QColor('#1c1d1f')
LEFT, RIGHT, SEEK = 0, 1, 2
CHAPTER = 3  # Hit codes above SEEK are CHAPTER + the movement index.
CHAPTER_Y = 25
MARGIN = 10


def _stamp(seconds):
    whole, tenth = divmod(round(seconds * 10), 10)
    minutes, sec = divmod(whole, 60)
    prefix = f'{minutes // 60}:' if minutes >= 60 else ''
    return f'{prefix}{minutes % 60:02d}:{sec:02d}.{tenth}'


class MarkerSlider(QWidget):
    preview = pyqtSignal(float)
    committed = pyqtSignal(float)
    markersMoved = pyqtSignal(float, float)
    markersPreview = pyqtSignal(float, float)
    interactionFinished = pyqtSignal()
    chapterClicked = pyqtSignal(float)
    chapterMoved = pyqtSignal(int,float)
    chapterMenu = pyqtSignal(float)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(42)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setMouseTracking(True)
        self.setAccessibleName('播放进度与演奏起止时间')
        self._duration = self._position = 0.
        self._bounds = [0., 0.]
        self._chapters = []
        self._active = False
        self._pressed = self._hover = None
        self._wheel = 0

    @property
    def drag(self):
        return self._pressed == SEEK

    @property
    def interacting(self):
        return self._pressed is not None

    def setTrack(self, durationSeconds, start, end, enabled=True):
        duration = float(durationSeconds or 0.)
        d = max(0., duration) if isfinite(duration) else 0.
        start, end = max(0., float(start or 0.)), min(d, float(d if end is None else end))
        if end <= start:
            start, end = 0., d
        if self._duration != d:
            self._position = 0.
        self._duration = d
        self._bounds = [start, end]
        self._chapters = []
        self._active = bool(enabled)
        self._pressed = self._hover = None
        self._wheel = 0
        self.unsetCursor()
        self.update()

    def setChapters(self, chapters):
        """Attach movements to the current recording without changing playback."""
        items = []
        for item in chapters or ():
            if not isinstance(item, dict):
                continue
            try:
                start = float(item['start'])
            except (KeyError, TypeError, ValueError, OverflowError):
                continue
            if not 0. <= start < self._duration:
                continue
            items.append(dict(start=start, title=str(item.get('title') or '乐章'),
                              estimated=bool(item.get('estimated'))))
        items.sort(key=lambda c:c['start'])
        if items == self._chapters:
            return
        self._chapters = items
        # A late analysis result must not interrupt a marker or seek drag.
        if self._pressed is not None and self._pressed >= CHAPTER:
            self._pressed = None
            self._resetHover()
            self.interactionFinished.emit()
        elif self._hover is not None and self._hover >= CHAPTER:
            self._resetHover()
        self.update()

    def _chapter_centers(self):
        xs = [self._x(c['start']) for c in self._chapters]
        if len(xs) > 1:
            # Fan apart very close movements on a compact timeline. Each dot
            # still seeks to the exact timestamp, never the rounded pixel time.
            gap = min(10., self._span()/(len(xs)-1))
            for i in range(1,len(xs)):
                xs[i] = max(xs[i], xs[i-1]+gap)
            xs[-1] = min(xs[-1], self.width()-MARGIN)
            for i in range(len(xs)-2,-1,-1):
                xs[i] = min(xs[i], xs[i+1]-gap)
        return xs

    def setPosition(self, seconds):
        if not self.drag:
            self._position = min(self._duration, max(0., float(seconds or 0.)))
            self.update()

    def _span(self):
        return max(1, self.width() - MARGIN * 2)

    def _x(self, value):
        return MARGIN + self._span() * value / self._duration if self._duration else MARGIN

    def _time(self, x):
        return min(1., max(0., (x-MARGIN) / self._span())) * self._duration

    def _centers(self):
        # Keep both grips accessible even for a fraction of a second of music.
        a, b = map(self._x, self._bounds)
        if b-a >= 20:
            return a, b
        mid = min(self.width()-MARGIN-10, max(MARGIN+10, (a+b)/2))
        return mid-10, mid+10

    def _hit(self, pos):
        if not self.isEnabled() or not self._duration:
            return None
        if self._chapters and 21 <= pos.y() <= 29:
            xs = self._chapter_centers()
            i = min(range(len(xs)), key=lambda i:abs(xs[i]-pos.x()))
            if abs(xs[i]-pos.x())<=5.5:
                return CHAPTER+i
        if pos.y() >= 23:
            return SEEK
        centers = self._centers()
        nearest = min((LEFT, RIGHT), key=lambda i: abs(centers[i]-pos.x()))
        if abs(centers[nearest]-pos.x()) <= 13:
            return nearest
        return None

    def _highlight(self, pos):
        hit = self._pressed if self._pressed is not None else self._hit(pos)
        if hit != self._hover:
            self._wheel = 0
            self._hover = hit
            self.update()
        if hit is None:
            self.unsetCursor()
            QToolTip.hideText()
            return
        if hit >= CHAPTER:
            self.setCursor(Qt.SizeHorCursor)
            chapter = self._chapters[hit-CHAPTER]
            estimated = '　估测位置' if chapter['estimated'] else ''
            text = (f"{_stamp(chapter['start'])}　{chapter['title']}{estimated}"
                    '\n点击跳转　拖动保存　Ctrl + 滚轮微调')
        elif hit == SEEK:
            self.setCursor(Qt.PointingHandCursor)
            time = self._time(pos.x())
            a, b = self._bounds
            text = _stamp(time)
            if self._active and (a > 0 or b < self._duration):
                text += '　' + ('开场掌声' if time < a else '结尾掌声' if time > b else '演奏')
        else:
            self.setCursor(Qt.SizeHorCursor)
            title = '演奏起点' if hit == LEFT else '演奏终点'
            text = f'{title}　{_stamp(self._bounds[hit])}　拖动调整，Ctrl + 滚轮微调'
        QToolTip.showText(self.mapToGlobal(QPoint(pos.x(), -55)), text, self)

    def _change(self, handle, time):
        a, b = self._bounds
        value = round(time, 1)
        if handle == LEFT:
            a = max(0., min(b-.1, value))
        else:
            if time >= self._duration:
                value = self._duration
            b = min(self._duration, max(a+.1, value))
        if [a, b] == self._bounds:
            return False
        self._bounds = [a, b]
        self.update()
        self.markersPreview.emit(a, b)
        return True

    def _adjust_chapter(self,i,seconds):
        lo=self._chapters[i-1]['start']+.1 if i else 0.
        hi=self._chapters[i+1]['start']-.1 if i+1<len(self._chapters) else self._duration-.1
        if hi<lo:return
        new=round(min(hi,max(lo,round(seconds,1))),3)
        if new==self._chapters[i]['start']:return
        self._chapters[i].update(start=new,estimated=False)
        self.update()
        return new

    def _move(self, x):
        if self._pressed is not None and self._pressed >= CHAPTER:
            if not self._moving_chapter and abs(x-self._anchor)<3:
                return
            self._moving_chapter=True
            dx=x-self._anchor
            self._adjust_chapter(self._pressed-CHAPTER,self._chapter_origin['start']+dx*self._duration/self._span())
            return
        if self.drag:
            self._position = self._time(x)
            self.preview.emit(self._position)
            self.update()
        elif self._pressed is not None:
            # Preserve the grab offset, particularly when the grips are separated.
            dx = x-self._anchor
            orig = self._original[self._pressed]
            value = orig + dx * self._duration / self._span()
            if dx < 0 and x <= MARGIN:
                value = 0.
            elif dx > 0 and x >= self.width()-MARGIN:
                value = self._duration
            if dx or self._bounds != self._original:
                self._change(self._pressed, value)

    def mousePressEvent(self, event):
        if event.button() == Qt.RightButton:
            event.accept()
            return
        if event.button() != Qt.LeftButton:
            return super().mousePressEvent(event)
        self._pressed = self._hit(event.pos())
        self._original = self._bounds[:]
        self._anchor = event.x()
        self._moving_chapter=False
        if self._pressed is not None and self._pressed>=CHAPTER:
            self._chapter_origin=dict(self._chapters[self._pressed-CHAPTER])
        if self.drag:
            self._move(event.x())
        self._highlight(event.pos())
        self.update()

    def mouseMoveEvent(self, event):
        self._move(event.x())
        self._highlight(event.pos())

    def mouseReleaseEvent(self, event):
        if event.button()==Qt.RightButton and not self.interacting:
            hit = self._hit(event.pos())
            if hit is not None and hit>=SEEK and self.rect().contains(event.pos()):
                self._resetHover()
                start = (self._chapters[hit-CHAPTER]['start'] if hit>=CHAPTER
                         else self._time(event.x()))
                self.chapterMenu.emit(start)
            return
        if event.button() != Qt.LeftButton or self._pressed is None:
            return super().mouseReleaseEvent(event)
        self._move(event.x())
        handle = self._pressed
        self._pressed = None
        if handle == SEEK:
            self.committed.emit(self._position)
        elif handle is not None and handle>=CHAPTER:
            if self._moving_chapter:
                chapter=self._chapters[handle-CHAPTER]
                if chapter['start']!=self._chapter_origin['start']:
                    self.chapterMoved.emit(handle-CHAPTER,chapter['start'])
                else: self._chapters[handle-CHAPTER]=self._chapter_origin
            elif self._hit(event.pos())==handle:
                self.chapterClicked.emit(self._chapters[handle-CHAPTER]['start'])
        elif self._bounds != self._original:
            self.markersMoved.emit(*self._bounds)
        self.interactionFinished.emit()
        if self.rect().contains(event.pos()):
            self._highlight(event.pos())
        else:
            self._resetHover()
        self.update()

    def wheelEvent(self, event):
        handle = self._hit(event.pos())
        if (self._pressed is not None or handle in (None,SEEK)
                or not (event.modifiers() & Qt.ControlModifier)):
            event.ignore()
            return
        self._highlight(event.pos())
        self._wheel += event.angleDelta().y()
        ticks = int(self._wheel / 120)
        self._wheel -= ticks * 120
        if ticks and handle>=CHAPTER:
            i=handle-CHAPTER
            moved=self._adjust_chapter(i,self._chapters[i]['start']+ticks*.1)
            if moved is not None:self.chapterMoved.emit(i,moved)
            self._highlight(event.pos())
        elif ticks and self._change(handle, self._bounds[handle] + ticks*.1):
            self.markersMoved.emit(*self._bounds)
            self._highlight(event.pos())
        event.accept()

    def _resetHover(self):
        self._hover = None
        self._wheel = 0
        self.unsetCursor()
        QToolTip.hideText()
        self.update()

    def leaveEvent(self, event):
        if self._pressed is None:
            self._resetHover()
        super().leaveEvent(event)

    def hideEvent(self, event):
        active = self.interacting
        if self._pressed in (LEFT, RIGHT):
            self._bounds = self._original
        elif self._pressed is not None and self._pressed>=CHAPTER:
            self._chapters[self._pressed-CHAPTER]=self._chapter_origin
        self._pressed = None
        self._resetHover()
        if active:
            self.interactionFinished.emit()
        super().hideEvent(event)

    def _applause(self, p, start, end):
        if end <= start:
            return
        p.save()
        p.setClipRect(QRectF(start, 26, end-start, 11))
        p.fillRect(QRectF(start, 26, end-start, 11), QColor(tone('#dfe4e9','#303135')))
        p.setPen(QPen(QColor(tone('#88939f','#77797d')), 1.3))
        for i in range(int(start)-9, int(end)+1, 5):
            p.drawLine(i, 37, i+8, 26)
        p.restore()

    def _marker(self, p, handle, center):
        x = self._x(self._bounds[handle])
        hot = handle == self._hover or handle == self._pressed
        filled = self._active or hot or self._pressed in (LEFT, RIGHT)
        p.save()
        p.translate(center, 0.)
        shape = QPolygonF([QPointF(-8, 3), QPointF(8, 3), QPointF(8, 15),
                           QPointF(x-center, 19 if self._chapters else 22), QPointF(-8, 15)])
        if dark():
            outline = YELLOW if hot or not filled else INK
            body = QColor('#fff8b9') if hot else YELLOW if filled else INK
            arrow = INK if filled else YELLOW
        else:
            outline = INK if filled else QColor('#66727e')
            body = QColor('#ffb600') if hot else QColor('#ffdf00') if filled else QColor('#fafbfc')
            arrow = INK if filled else outline
        p.setPen(QPen(outline, 1.4))
        p.setBrush(body)
        p.drawPolygon(shape)
        p.setPen(Qt.NoPen)
        p.setBrush(arrow)
        if handle == RIGHT:
            p.scale(-1., 1.)
        p.drawPolygon(QPolygonF([QPointF(-2.5, 6), QPointF(3.5, 9.5), QPointF(-2.5, 13)]))
        p.restore()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        if not self.isEnabled():
            p.setOpacity(.6)
        p.fillRect(MARGIN, 30, self._span(), 3, QColor(tone('#a9b3bc','#74777a')))
        if not self._duration:
            return
        a, b = map(self._x, self._bounds)
        if self._active or self._pressed in (LEFT, RIGHT):
            self._applause(p, MARGIN, a)
            self._applause(p, b, self.width()-MARGIN)
        x = self._x(self._position)
        p.fillRect(QRectF(MARGIN, 30, x-MARGIN, 3), QColor(tone('#9e7400','#ffeb00')))
        for handle, center in enumerate(self._centers()):
            self._marker(p, handle, center)
        p.setPen(QPen(INK, 1.5))
        p.setBrush(QColor(tone('#ffdf00','#ffffff')))
        radius = 6.8 if self.drag or self._hover == SEEK else 5.8
        p.drawEllipse(QPointF(x, 31.5), radius, radius)
        for i, center in enumerate(self._chapter_centers()):
            point = QPointF(center, CHAPTER_Y)
            hot = CHAPTER+i in (self._hover,self._pressed)
            p.setPen(QPen(QColor(tone('#4a5662','#afb6bf')),1.))
            p.drawLine(point, QPointF(self._x(self._chapters[i]['start']),30.))
            p.setPen(QPen(INK,1.4))
            p.setBrush(QColor('#ffffff'))
            radius = 4.25 if hot else 3.25
            p.drawEllipse(point,radius,radius)
