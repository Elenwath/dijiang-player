"""帝江声轨的桌面控件，全程由 Qt 绘制。"""
from functools import lru_cache
import json
from pathlib import Path
from PyQt5.QtCore import Qt, QRect, QSize, QPoint, QRectF, QByteArray, pyqtSignal
from PyQt5.QtGui import (QColor, QPainter, QPixmap, QIcon, QPolygon, QLinearGradient,
                         QFont, QFontMetrics, QPen, QStandardItem, QStandardItemModel)
from PyQt5.QtWidgets import (QWidget, QApplication, QLabel, QPushButton, QHBoxLayout, QVBoxLayout, QAbstractItemView,
                             QStyledItemDelegate, QListView, QStyle, QSlider, QSizePolicy, QToolTip)
from PyQt5.QtSvg import QSvgRenderer

HERE=Path(__file__).resolve().parent
APP_NAME='帝江声轨'
_MARK=(HERE/'triad.svg').read_text(encoding='utf-8')
ART=json.loads((HERE/'desktop_art.json').read_text('utf-8'))
ART['glyphs']['wave']='M2 10v4m4-9v14m4-17v20m4-14v8m4-11v14m4-9v4'
YELLOW='#ffeb00'
INK='#1b1d20'
MUTED='#65696d'
WHITE='#f6f7f8'

def dark():
    return bool(QApplication.instance().property('dark'))
def tone(a,b):
    return b if dark() else a

def brand_line(p,w):
    p.fillRect(0,0,w,3,QColor('#00c7bd'))
    p.fillRect(0,0,round(w*.82),3,QColor(tone('#f2cc00','#d8bf00')))
    p.fillRect(0,0,round(w*.35),3,QColor('#ff00f0'))

ALIGN=Qt.AlignVCenter|Qt.AlignLeft|Qt.TextSingleLine

@lru_cache(maxsize=90)
def font(pixels=14, bold=False, family='Microsoft YaHei UI'):
    f=QFont(family)
    f.setPixelSize(pixels)
    f.setWeight(QFont.Bold if bold else QFont.Normal)
    f.setHintingPreference(QFont.PreferNoHinting)
    return f

def duration(seconds):
    s=max(0,int(seconds or 0))
    h,r=divmod(s,3600)
    m,s=divmod(r,60)
    return f'{h}:{m:02}:{s:02}' if h else f'{m}:{s:02}'

@lru_cache(maxsize=240)
def svg(text,w,h,scale=2):
    pic=QPixmap(int(w*scale),int(h*scale))
    pic.fill(Qt.transparent)
    p=QPainter(pic)
    QSvgRenderer(QByteArray(text.encode())).render(p,QRectF(pic.rect()))
    p.end()
    pic.setDevicePixelRatio(scale)
    return pic

def brand_mark(h=34):
    ink=tone('#151516','#eeeeee')
    return svg(_MARK.replace('#151516',ink),round(h*39/34),h,3)

@lru_cache(maxsize=200)
def glyph(which,color=INK,size=18,fill=False):
    solid=which in ('prev','play','pause','next')
    path=ART['glyphs'][which]
    xml=(f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">'
         f'<path d="{path}" stroke="{color}" stroke-width="{.8 if solid else 1.85}" '
         f'stroke-linecap="round" stroke-linejoin="round" fill="{color if fill or solid else "none"}"/></svg>')
    return svg(xml,size,size)

def icon(*args):
    return QIcon(glyph(*args))

def box(parent,vertical=False,padding=(0,0,0,0),gap=0):
    layout=QVBoxLayout(parent) if vertical else QHBoxLayout(parent)
    layout.setContentsMargins(*padding)
    layout.setSpacing(gap)
    return layout

def label(text='',size=14,bold=False,color=INK,mono=False):
    w=QLabel(text)
    w.setTextFormat(Qt.PlainText)
    w.setFont(font(size,bold,'Consolas' if mono else 'Microsoft YaHei UI'))
    w.setStyleSheet(f'background:transparent;color:{color};')
    return w

def button(text='',key='',tip='',kind='plain',height=36,width=0,sz=18):
    w=QPushButton(text)
    w.setFocusPolicy(Qt.NoFocus)
    w.setCursor(Qt.PointingHandCursor)
    w.setFixedHeight(height)
    if width: w.setFixedWidth(width)
    fg='#53575b' if kind=='plain' else WHITE if kind=='dark' else INK
    if key:
        w.setIcon(icon(key,fg,sz))
        w.setIconSize(QSize(sz,sz))
    w.setToolTip(tip or text)
    bg={'primary':YELLOW,'border':'white'}.get(kind,'transparent')
    hot={'primary':'#ffdb00','border':'#f5f5f5','dark':'#3a3c3e'}.get(kind,'#e4e6e7')
    border='1px solid #ced1d2' if kind=='border' else 'none'
    pad=11 if text and kind in ('border','primary') else 0
    w.setFont(font(13 if kind=='plain' else 14,kind in ('primary','border')))
    w.setStyleSheet(f'''QPushButton{{background:{bg};color:{fg};border:{border};padding:0 {pad}px}}
                      QPushButton:hover{{background:{hot}}}QPushButton:disabled{{color:#9a9da0}}''')
    return w

def stripe(p,x,y,color=INK,w=36,h=10):
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(color))
    for i in range(0,w-3,7):
        p.drawPolygon(QPolygon([QPoint(x+i,y+h),QPoint(x+i+3,y+h),QPoint(x+i+8,y),QPoint(x+i+5,y)]))

def bars(p,x,y,color=INK):
    for i,h in enumerate((8,17,12,6)):
        p.fillRect(x+i*5,y-h//2,3,h,QColor(color))

class Surface(QWidget):
    def __init__(self,parent=None,dark=False):
        super().__init__(parent)
        # The legacy flag selects the playing deck, not the application theme.
        self.deck_surface=dark
        self._backdrop_key=None
        self.setAttribute(Qt.WA_OpaquePaintEvent)

    def paintEvent(self,event):
        # Reuse the static terrain when the audio visualizer repaints.
        scale=self.devicePixelRatioF()
        key=(self.width(),self.height(),scale,dark(),self.property('universe'))
        if self._backdrop_key!=key:
            self._backdrop=QPixmap(round(self.width()*scale),round(self.height()*scale))
            self._backdrop.setDevicePixelRatio(scale)
            self._paint_backdrop(QPainter(self._backdrop))
            self._backdrop_key=key
        QPainter(self).drawPixmap(0,0,self._backdrop)

    def _paint_backdrop(self,p):
        if self.deck_surface:
            grad=QLinearGradient(0,0,self.width()*.3,self.height())
            grad.setColorAt(0,QColor(tone('#fbfcfd','#25272a')))
            grad.setColorAt(.55,QColor(tone('#eef1f4','#1b1c1e')))
            grad.setColorAt(1,QColor(tone('#fafbfc','#202124')))
            p.fillRect(self.rect(),grad)
        else:
            p.fillRect(self.rect(),QColor(tone('#f4f5f6','#181818')))

        terrain=contours()
        zoom=max(self.width()/terrain.width(),self.height()/terrain.height())
        if self.deck_surface: zoom*=1.25
        w,h=self.width()/zoom,self.height()/zoom
        x=(terrain.width()-w)*(.35 if self.deck_surface else .5)
        y=(terrain.height()-h)*(.30 if self.deck_surface else .5)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        if not self.property('universe'):
            p.setOpacity(tone(.115,.18) if self.deck_surface else tone(.18,.26))
            p.drawPixmap(QRectF(self.rect()),terrain,QRectF(x,y,w,h))
        if self.deck_surface:
            p.setOpacity(1)
            p.setPen(QColor(tone('#d5dbe0','#2f3236')))
            p.drawRect(self.rect().adjusted(0,0,-1,-1))
            p.fillRect(0,0,int(self.width()*.28),4,QColor('#ffab04'))
            p.fillRect(int(self.width()*.28)+18,0,6,4,QColor('#92979b'))
        p.end()

@lru_cache(maxsize=1)
def contours():
    return svg((HERE/'topo.svg').read_text('utf-8'),1800,1100,1)

class Text(QWidget):
    def __init__(self,text='',pixels=14,color=INK,bold=False,mark=False):
        super().__init__()
        self.mark=mark
        self.color=QColor(color)
        self.setFont(font(pixels,bold))
        self.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Fixed)
        self.setFixedHeight(QFontMetrics(self.font()).height()+8)
        self.setText(text)

    def setText(self,text):
        self.text=text
        self.setToolTip(text)
        self.update()

    def paintEvent(self,event):
        p=QPainter(self)
        fm=QFontMetrics(self.font())
        if self.font().pixelSize()==27 and fm.horizontalAdvance(self.text)>self.width()-6:
            size=max(16,int(27*(self.width()-6)/max(1,fm.horizontalAdvance(self.text))))
            p.setFont(font(size,True))
            fm=p.fontMetrics()
        s=fm.elidedText(self.text,Qt.ElideRight,max(0,self.width()-8))
        if self.mark:
            p.setPen(QColor(tone('#111827','#f6f6f5')))
        else:
            p.setPen(QColor('#afb5bc') if self.color.name()==MUTED and dark() else self.color)
        p.drawText(self.rect(),ALIGN,s)

class DeckTitle(QWidget):
    def __init__(self):
        super().__init__()
        self.setFixedHeight(25)
        self.value='00 / 00'
    def paintEvent(self,e):
        p=QPainter(self)
        p.fillRect(0,2,108,21,QColor(tone('#171a20','#f3f4f6')))
        p.setPen(QColor(tone('#f3f4f6','#171a20')))
        p.setFont(font(12,True,'Consolas'))
        p.drawText(0,2,108,21,Qt.AlignCenter,'NOW PLAYING')
        bars(p,119,13,tone('#b48800',YELLOW))
        p.setPen(QColor(tone('#3a444f','#cbd0d6')))
        p.setFont(font(13,False,'Consolas'))
        p.drawText(self.rect().adjusted(0,0,-48,0),Qt.AlignVCenter|Qt.AlignRight,self.value)
        stripe(p,self.width()-33,7,tone('#b48800',YELLOW),32)

class Tool(QPushButton):
    def __init__(self,key,caption=''):
        super().__init__()
        self.setFixedSize(60,58)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.NoFocus)
        self.change(key,caption)
    def change(self,key,caption):
        self.key=key
        self.caption=caption
        self.setAccessibleName(caption)
        self.setToolTip(caption)
        self.update()
    def paintEvent(self,event):
        p=QPainter(self)
        color=tone('#795800',YELLOW) if self.underMouse() else tone('#353d45','#d5d7d9')
        if not self.isEnabled(): p.setOpacity(.5)
        p.drawPixmap(19,6,glyph(self.key,color,22))
        p.setPen(QColor(color))
        p.setFont(font(11))
        p.drawText(0,32,60,20,Qt.AlignCenter,self.caption)

class Slider(QSlider):
    preview=pyqtSignal(int)
    committed=pyqtSignal(int)
    def __init__(self,volume=False):
        super().__init__(Qt.Horizontal)
        self.volume=volume
        self.setRange(0,100 if volume else 1000)
        self.setFixedHeight(22)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.NoFocus)
        self.drag=False

    def paintEvent(self,event):
        p=QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        fg=QColor(tone('#38434e','#cacccf') if self.volume else tone('#a17600',YELLOW))
        w=self.width()-12
        x=round(w*self.value()/max(1,self.maximum()))
        h=2 if self.volume else 3
        p.fillRect(6,10,w,h,QColor(tone('#bec6ce','#56585c')))
        p.fillRect(6,10,x,h,fg)
        p.setPen(Qt.NoPen)
        p.setBrush(fg)
        radius=4 if self.volume else 5
        if self.underMouse(): radius+=1
        p.drawEllipse(QPoint(6+x,11),radius,radius)

    def apply(self,e):
        self.setValue(round((e.x()-6)*self.maximum()/max(1,self.width()-12)))
        self.preview.emit(self.value())
    def mousePressEvent(self,e):
        if e.button()==Qt.LeftButton:
            self.drag=True
            self.apply(e)
    def mouseMoveEvent(self,e):
        if self.drag: self.apply(e)
    def mouseReleaseEvent(self,e):
        if self.drag:
            self.apply(e)
            self.drag=False
            self.committed.emit(self.value())
    def wheelEvent(self,e):
        self.setValue(self.value()+(1 if e.angleDelta().y()>0 else -1)*(3 if self.volume else 5000))
        self.committed.emit(self.value())


from PyQt5.QtWidgets import QListWidget, QListWidgetItem
from PyQt5.QtCore import QTimer

def grip(p,x,y):
    for dx in (0,5):
        for dy in (-6,-1,4):
            p.fillRect(x+dx,y+dy,3,3,QColor('#777b7e'))

def grid(width):
    start=53 if width>=560 else 42
    artist=round(width*.48) if width>=511 else -1
    return start,artist,width-137,width-72,width-34

class Columns(QWidget):
    def __init__(self):
        super().__init__()
        self.setFixedHeight(38)
        self.ordering=False

    def paintEvent(self,e):
        p=QPainter(self)
        p.fillRect(self.rect(),QColor(tone('#e8edf1','#292b2e')))
        p.fillRect(0,37,self.width(),1,QColor(tone('#e3e5e6','#35383a')))
        p.setFont(font(12))
        p.setPen(QColor(tone('#525e6b','#c3c7cd')))
        start,artist,t,_,_=grid(self.width())
        p.drawText(QRect(0,0,start,38),Qt.AlignCenter,'#')
        p.drawText(start,0,200,38,ALIGN,'拖动调整顺序' if self.ordering else '歌曲   /   TITLE')
        if artist>0: p.drawText(artist,0,125,38,ALIGN,'歌手   /   ARTIST' if self.width()>572 else '歌手')
        p.drawText(t,0,48,38,ALIGN,'时长')

class RowPaint(QStyledItemDelegate):
    def __init__(self,view):
        super().__init__(view)
        self.view=view

    def sizeHint(self,opt,index):
        if self.view.nav: return QSize(50,51)
        h=self.view.viewport().height()
        return QSize(50,max(54,min(82,h//9)))

    def paint(self,p,opt,index):
        v=self.view
        key=index.data(Qt.UserRole)
        if key not in v.records: return
        t=v.records[key]
        p.save()
        r=opt.rect
        p.translate(r.x(),r.y())
        p.setClipRect(0,0,r.width(),r.height())
        w,h=r.width(),r.height()
        selected=key==v.active
        hover=bool(opt.state & QStyle.State_MouseOver)
        dragging=index.row()==v.grabRow
        fg=tone('#161d29','#eceef1')
        sub=tone('#69717c','#b3b8bd')
        if v.nav:
            from wiki_nav import paint_nav
            paint_nav(p,w,h,selected or dragging,hover)
            x=max(14,int(w*.092))
            if v.ordering: grip(p,x+5,h//2)
            else: p.drawPixmap(x,h//2-10,glyph('list',fg if selected else sub,20))
            p.setPen(QColor(tone(INK,YELLOW) if selected else fg))
            p.setFont(font(13,selected))
            title=p.fontMetrics().elidedText(t['name'],Qt.ElideRight,max(1,w-x-40))
            p.drawText(x+30,2,w-x-40,h-18,ALIGN,title)
            p.setFont(font(11,False,'Consolas'))
            p.setPen(QColor(sub))
            p.drawText(x+30,h-21,w-x-40,18,ALIGN,f'LIST  {index.row()+1:02}   /   {len(t["tracks"]):02} TRACKS')
        else:
            bg=tone('#ffef89','#634e12') if dragging else tone('#fffbe0','#353222') if selected else tone('#eef0f4','#292c2f') if hover else tone('#ffffff','#1e1f21')
            p.fillRect(0,0,w,h,QColor(bg))
            if selected: p.fillRect(0,0,4,h,QColor(YELLOW))
            p.fillRect(0,h-1,w,1,QColor(tone('#e9ebec','#303235')))
            start,artist,clock,like,add=grid(w)
            if v.ordering: grip(p,start//2-4,h//2)
            elif hover: p.drawPixmap(start//2-8,h//2-8,glyph('pause' if selected and v.playing else 'play',fg,16))
            elif selected: bars(p,start//2-9,h//2,tone(INK,YELLOW))
            else:
                p.setPen(QColor(tone('#777f8a','#9b9ea5')))
                p.setFont(font(13,False,'Consolas'))
                p.drawText(0,0,start,h,Qt.AlignCenter,f'{index.row()+1:02d}')
            size=min(52,max(36,h-22))
            p.setRenderHint(QPainter.SmoothPixmapTransform)
            p.drawPixmap(start,(h-size)//2,v.cover(key,size))
            textX=start+size+12
            p.setPen(QColor(fg))
            p.setFont(font(14,True))
            nameW=max(10,(artist if artist>0 else clock)-textX-10)
            text=p.fontMetrics().elidedText(t['title'],Qt.ElideRight,nameW)
            detail=artist<0 or h>=53
            p.drawText(textX,-9 if detail else 0,nameW,h,ALIGN,text)
            p.setPen(QColor(sub))
            if artist>0:
                p.setFont(font(13))
                aw=clock-artist-10
                name=p.fontMetrics().elidedText(t['artist'] or '本地音频',Qt.ElideRight,aw)
                p.drawText(artist,0,aw,h,ALIGN,name)
            if detail:
                if artist<0 and t['artist']:
                    p.setFont(font(12))
                    line=t['artist']
                else:
                    p.setFont(font(11,False,'Consolas'))
                    line='  /  '.join([t['ext'].upper()]+([str(t['bitrate'])+' kbps'] if t['bitrate'] else []))
                p.drawText(textX,11,nameW,h,ALIGN,p.fontMetrics().elidedText(line,Qt.ElideRight,nameW))
            p.setFont(font(13,False,'Consolas'))
            p.drawText(clock,0,62,h,ALIGN,duration(t['duration']) if t['duration'] else '--:--')
            if v.ordering:
                grip(p,add-2,h//2)
            else:
                fav=key in v.favorites
                p.drawPixmap(like-9,h//2-9,glyph('heart',tone(INK,YELLOW) if fav else sub,18,fav))
                p.drawPixmap(add-9,h//2-9,glyph('add',sub,18))
        p.restore()

class ReorderList(QListWidget):
    activatedKey=pyqtSignal(str,str)
    reordered=pyqtSignal(list)

    def __init__(self,nav=False,cover=None):
        super().__init__()
        self.nav=nav
        self.cover=cover
        self.records={}
        self.favorites=set()
        self.active=None
        self.playing=False
        self.grabRow=-1
        self.ordering=False
        self.posY=0
        self.setSelectionMode(QAbstractItemView.NoSelection)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.NoFocus)
        self.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setUniformItemSizes(True)
        self.setFrameShape(QListWidget.NoFrame)
        self.setItemDelegate(RowPaint(self))
        self.setSpacing(0)
        self.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Expanding)
        self.setStyleSheet('QListWidget{border:0;background:'+('#fcfcfc' if nav else '#fff')+';}')
        self.scrollTimer=QTimer(self,interval=32)
        self.scrollTimer.timeout.connect(self.autoscroll)
        self.setOrdering(False)

    def setOrdering(self,value):
        self.ordering=value
        self.grabRow=-1
        self.scrollTimer.stop()
        self.viewport().setCursor(Qt.OpenHandCursor if value else Qt.PointingHandCursor)
        self.viewport().update()

    def present(self,items,active,likes=()):
        self.records={t['id']:t for t in items}
        self.active=active
        self.favorites=set(likes)
        if self.ids()!=list(self.records):
            y=self.verticalScrollBar().value()
            self.clear()
            for key in self.records:
                item=QListWidgetItem()
                item.setData(Qt.UserRole,key)
                item.setToolTip(self.records[key]['name' if self.nav else 'filename'])
                self.addItem(item)
            self.verticalScrollBar().setValue(y)
        self.viewport().update()

    def ids(self):
        return [self.item(i).data(Qt.UserRole) for i in range(self.count())]

    def resizeEvent(self,e):
        super().resizeEvent(e)
        self.scheduleDelayedItemsLayout()

    def mousePressEvent(self,e):
        if e.button()!=Qt.LeftButton: return
        item=self.itemAt(e.pos())
        if item is None: return
        self.pressPos=e.pos()
        if self.ordering:
            self.grabRow=self.row(item)
            self.posY=e.y()
            self.viewport().setCursor(Qt.ClosedHandCursor)
            self.scrollTimer.start()
            self.viewport().update()
        else:
            self.pressedKey=item.data(Qt.UserRole)

    def mouseMoveEvent(self,e):
        if self.grabRow<0:
            return super().mouseMoveEvent(e)
        self.posY=e.y()
        self.relocate()

    def relocate(self):
        if self.grabRow<0 or not self.count(): return
        item=self.itemAt(3,min(max(0,self.posY),self.viewport().height()-1))
        target=self.row(item) if item else self.count()-1
        if target==self.grabRow: return
        self.insertItem(target,self.takeItem(self.grabRow))
        self.grabRow=target
        self.viewport().update()

    def autoscroll(self):
        v=self.verticalScrollBar()
        if self.posY<16: v.setValue(v.value()-13)
        elif self.posY>self.viewport().height()-16: v.setValue(v.value()+13)
        else: return
        self.relocate()

    def mouseReleaseEvent(self,e):
        if e.button()!=Qt.LeftButton: return
        if self.grabRow>=0:
            click=self.nav and (self.pressPos-e.pos()).manhattanLength()<5
            item=self.itemAt(e.pos())
            self.posY=e.y()
            self.relocate()
            self.setOrdering(True)
            self.reordered.emit(self.ids())
            if click and item: self.activatedKey.emit(item.data(Qt.UserRole),'view')
            return
        item=self.itemAt(e.pos())
        if not item or self.ordering or item.data(Qt.UserRole)!=getattr(self,'pressedKey',None): return
        self.pressedKey=None
        _,_,_,heart,add=grid(self.viewport().width())
        action='view' if self.nav else 'like' if abs(e.x()-heart)<=17 else 'add' if abs(e.x()-add)<=18 else 'play'
        self.activatedKey.emit(item.data(Qt.UserRole),action)
