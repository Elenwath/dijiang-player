"""The four presentations of one live playback deck, plus the full library."""
from PyQt5.QtCore import Qt, QRect, QRectF, QPointF
from PyQt5.QtGui import QPainter, QColor, QPen
from PyQt5.QtWidgets import QWidget, QBoxLayout, QLayout, QSizePolicy, QStackedWidget

from desktop_ui import APP_NAME, brand_mark, Surface, box, font, tone, duration, glyph, svg, HERE


class NowBar(QWidget):
    """One compact scrub target with no second audio or animation clock."""
    def __init__(self, player):
        super().__init__()
        self.player=player
        self.drag=False
        self.preview=0.
        self.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Expanding)
        self.setMouseTracking(True)
        self.setAccessibleName('当前歌曲与播放进度')
        self.setToolTip('点击或拖动进度条跳转 · 双击曲名恢复窗口 · Ctrl+M 切换小窗')

    def line(self):
        total=self.player.byid.get(self.player.song,{}).get('duration',0.)
        top=max(0,(self.height()-82)//2)
        y=top+min(53,self.height()-25)
        return max(0.,total),10.,y,max(1.,self.width()-23.)

    def paintEvent(self,event):
        w,h=self.width(),self.height()
        if min(w,h)<5:return
        total,x,y,span=self.line()
        pos=self.preview if self.drag else self.player.pos
        text=self.player.trackTitle.text
        artist=self.player.trackArtist.text
        ink=tone('#171c22','#fafbfc')
        muted=tone('#515c66','#bac2cb')
        hot=tone('#9d6900','#ffe325')
        p=QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        y0=max(0,(h-82)//2)
        small=w<212
        p.setPen(QColor(ink))
        p.setFont(font(14 if small else 17,True))
        p.drawText(QRectF(x,y0,span,24),Qt.AlignVCenter|Qt.AlignLeft,
                   p.fontMetrics().elidedText(text,Qt.ElideRight,round(span)))
        p.setPen(QColor(muted))
        p.setFont(font(11 if small else 12))
        p.drawText(QRectF(x,y0+23,span,19),Qt.AlignVCenter|Qt.AlignLeft,
                   p.fontMetrics().elidedText(artist,Qt.ElideRight,round(span)))
        # Both ends of the timeline stay readable even at 252 x 88.
        clock=QRectF(x,y+6,span,19)
        pixels=13 if small else 14
        p.setFont(font(pixels,False,'Consolas'))
        p.drawText(clock,Qt.AlignVCenter|Qt.AlignRight,duration(total))
        p.setPen(QColor(tone('#805800','#ffe446')))
        p.setFont(font(pixels,True,'Consolas'))
        p.drawText(clock,Qt.AlignVCenter|Qt.AlignLeft,duration(pos))
        cx=x+span*min(1.,max(0.,pos/max(.01,total)))
        p.fillRect(QRectF(x,y-1,span,2.5),QColor(tone('#bec5cf','#5a616c')))
        p.fillRect(QRectF(x,y-1,cx-x,2.5),QColor(hot))
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(hot))
        p.drawEllipse(QPointF(cx,y),4.8 if self.drag else 3.5,4.8 if self.drag else 3.5)
        p.end()

    def move_to(self,pos):
        total,x,_,span=self.line()
        self.preview=total*min(1.,max(0.,(pos.x()-x)/span))
        self.update()

    def mousePressEvent(self,e):
        total,x,y,span=self.line()
        if e.button()==Qt.LeftButton and total and abs(e.y()-y)<15:
            self.drag=True
            self.move_to(e.pos())

    def mouseMoveEvent(self,e):
        if self.drag:self.move_to(e.pos())
        self.setCursor(Qt.PointingHandCursor if abs(e.y()-self.line()[2])<15 else Qt.ArrowCursor)

    def mouseReleaseEvent(self,e):
        if e.button()==Qt.LeftButton and self.drag:
            self.move_to(e.pos())
            self.drag=False
            self.player.seek(self.preview)
            self.update()

    def mouseDoubleClickEvent(self,e):
        if e.button()==Qt.LeftButton and abs(e.y()-self.line()[2])>=15:
            self.player.toggle_mini()


class FocusHead(QWidget):
    def __init__(self,player):
        super().__init__()
        self.player=player
        self.setFixedHeight(46)
        self.setToolTip('双击展开歌单')
        self.setCursor(Qt.PointingHandCursor)

    def mouseDoubleClickEvent(self,e):
        if e.button()==Qt.LeftButton:self.player.expand_window()

    def paintEvent(self,e):
        p=QPainter(self)
        ink=tone('#171b1e','#f0f1f2')
        p.fillRect(self.rect(),QColor(tone('#f7f8fa','#191b1e')))
        p.fillRect(0,0,self.width(),3,QColor('#ffdf15'))
        p.drawPixmap(14,10,brand_mark(26))
        p.setPen(QColor(ink))
        p.setFont(font(16,True))
        p.drawText(53,30,APP_NAME)
        p.setFont(font(12,False))
        p.setPen(QColor(tone('#56626d','#b6bdc7')))
        where='内化宇宙' if self.player.in_universe else self.player.names().get(self.player.view,'全部音乐')
        p.drawText(141,29,p.fontMetrics().elidedText(where,Qt.ElideRight,self.width()-302))
        p.setFont(font(12,True,'Consolas'))
        p.drawText(self.rect().adjusted(0,4,-20,0),Qt.AlignRight|Qt.AlignVCenter,
                   self.player.deckTitle.value)
        p.end()


class Adaptive:
    def make_sizes(self):
        self.layout().setSizeConstraint(QLayout.SetNoConstraint)
        self.pages.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Ignored)
        self.pages.layout().setSizeConstraint(QLayout.SetNoConstraint)
        self.focusPage=QWidget()
        self.focusBody=box(self.focusPage,True)
        self.focusHead=FocusHead(self)
        self.focusBody.addWidget(self.focusHead)
        self.pages.addWidget(self.focusPage)
        self.miniPage=Surface(dark=True)
        self.miniRow=box(self.miniPage,padding=(0,3,6,0))
        self.miniText=NowBar(self)
        self.miniRow.addWidget(self.miniText,1)
        self.pages.addWidget(self.miniPage)
        self.window_stage=None
        self._saved_window=None
        self._last_full_window=None
        self._deck_host=None
        self._adapting=False
        self.deckTitle.setToolTip('双击切换小窗 · Ctrl+M')
        self.deckTitle.mouseDoubleClickEvent=lambda e:self.toggle_mini()

    def toggle_mini(self):
        if self.window_stage==4:
            self.expand_window()
            return
        self._saved_window=(self.normalGeometry() if self.isMaximized() else self.geometry(),self.isMaximized())
        if self.isMaximized():self.showNormal()
        area=self.screen().availableGeometry()
        rect=self.geometry()
        self.resize(388,106)
        self.move(max(area.x(),min(area.right()-402,rect.right()-388)),
                  max(area.y(),min(area.bottom()-150,rect.top())))

    def expand_window(self,full=False):
        area=self.screen().availableGeometry()
        restore=self._saved_window
        self._saved_window=None
        if not restore or (full and self._size_stage(restore[0].width(),restore[0].height())>=2):
            restore=self._last_full_window
        if restore:
            r,maximized=restore
            r=QRect(r)
            if not area.intersects(r):r.moveCenter(area.center())
            self.setGeometry(r)
            if maximized:self.showMaximized()
        else:
            rect=QRect(0,0,min(1330,max(min(838,area.width()-4),area.width()-48)),min(860,area.height()-52))
            rect.moveCenter(area.center())
            self.setGeometry(rect)

    def _size_stage(self,w,h):
        if w>=1040 and h>=626:return 0
        if w>=(838 if self.in_universe else 796) and h>=508:return 1
        if w>=542 and h>=400:return 2
        if w>=302 and h>=303 or w>=555 and h>=254:return 3
        return 4

    def adapt(self):
        if not hasattr(self,'miniPage') or self._adapting:return
        self._adapting=True
        try:self._place_deck(self.width(),self.height())
        finally:self._adapting=False

    def _place_deck(self,w,h):
        stage=self._size_stage(w,h)
        old=self.window_stage
        self.window_stage=stage
        if stage==0 or (stage==1 and not self._last_full_window):
            self._last_full_window=(QRect(self.geometry()),self.isMaximized())
        # One original Resonance widget moves between layouts. Playback,
        # queue state, the 3-D camera and the particle system all remain live.
        if stage==4 and old!=4:
            self.platter.mini=True
            self.miniRow.insertWidget(0,self.platter)
            self.platter.show()
        elif stage!=4 and old==4:
            self.platter.mini=False
            self.platter.setMaximumSize(16777215,16777215)
            self.platter.setMinimumSize(0,0)
            self.deckLayout.insertWidget(1,self.platter,1)
            self.platter.show()
            self.miniText.drag=False
        self.sidebar.setVisible(stage==0)
        if stage==4:
            self.pages.setCurrentWidget(self.miniPage)
            tall=h>=202 and w<=h*1.62
            self.miniRow.setDirection(QBoxLayout.TopToBottom if tall else QBoxLayout.LeftToRight)
            self.platter.setMinimumSize(0,0)
            self.platter.setMaximumSize(16777215,16777215)
            if tall:
                self.miniText.setFixedHeight(83)
                self.miniRow.setStretch(0,1)
                self.miniRow.setStretch(1,0)
            else:
                self.miniText.setMinimumHeight(0)
                self.miniText.setMaximumHeight(16777215)
                r=min(max(64,round(w*.32)),round(h*1.1),198)
                self.platter.setFixedWidth(r)
                self.miniRow.setStretch(0,0)
                self.miniRow.setStretch(1,1)
            self.miniText.update()
            return
        focus=stage>=2
        host=self.focusBody if focus else self.mapBody if self.in_universe else self.body
        self.focusHead.setVisible(stage==2)
        if self._deck_host is not host:
            if host.indexOf(self.deck)<0:host.addWidget(self.deck)
            self._deck_host=host
            self.deck.show()
        page=self.focusPage if focus else self.mapPage if self.in_universe else self.libraryPage
        self.pages.setCurrentWidget(page)
        self.focusHead.update()
        g=max(14,min(25,(w-490)//50))
        y=max(12,min(24,(h-390)//19))
        self.sidebar.setFixedWidth(max(163,min(227,round(w*.15))))
        for b in self.railbuttons:b.setFixedHeight(43 if h<710 else 52 if h<825 else 57)
        self.crumb.setVisible(h>=660)
        self.body.setContentsMargins(g,y,g,y)
        self.body.setSpacing(g)
        self.center.setSpacing(6 if h<720 else 9)
        if focus:
            self.deck.setMinimumWidth(0)
            self.deck.setMaximumWidth(16777215)
            pad=max(13,min(36,w//20))
        else:
            self.deck.setFixedWidth(max(304,min(560,round(w*.31))))
            pad=max(15,min(40,(w-540)//26))
        avail=h-(46 if stage==2 else 0) if focus else h if self.in_universe else h-58-2*y
        landscape=focus and w>=542 and w>=avail*1.08
        self.deckLayout.setDirection(QBoxLayout.LeftToRight if landscape else QBoxLayout.TopToBottom)
        self.deckLayout.setStretch(1,10 if landscape else 1)
        self.deckLayout.setStretch(2,12 if landscape else 0)
        tight=avail<(332 if landscape else 453)
        self.deckTitle.setVisible(not landscape and stage!=2 and not tight)
        self.specGroup.setVisible(not tight)
        self.cueGroup.setVisible(not tight)
        self.volumeGroup.setVisible(not tight or avail>=355)
        self.deckLayout.setContentsMargins(0,7 if tight else 14 if focus else max(14,y),
                                           0,6 if tight else 12 if focus else max(12,y-3))
        self.deckLayout.setSpacing(0 if landscape else max(2,min(14,(avail-350)//28)))
        self.deckFooter.setSpacing(2 if tight else max(4,min(14,(avail-280)//22)))
        self.deckHeader.setContentsMargins(0 if landscape else pad,0,0 if landscape else pad,0)
        self.deckFooter.setContentsMargins(4 if landscape else pad,0,pad,0)
        if hasattr(self,'display'):self.stats_text()
