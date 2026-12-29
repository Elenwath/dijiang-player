"""帝江声轨 Windows 桌面版。无需浏览器、HTTP 端口或下载服务。"""
import os
import re
import sys
import ctypes
import traceback
import json
import random
import secrets
import threading
import unicodedata
from copy import deepcopy
from pathlib import Path
from functools import partial

HERE=Path(__file__).resolve().parent
ROOT=HERE.parent
DATA=ROOT/'data'
PREFS=DATA/'desktop.json'
HOME=ROOT/'Downloads'
QT=Path(sys.executable).parent/'Library'
if (QT/'bin').exists():
    os.environ['PATH']=str(QT/'bin')+os.pathsep+os.environ.get('PATH','')
    os.environ['QT_PLUGIN_PATH']=str(QT/'plugins')
    if hasattr(os,'add_dll_directory'): _dll_handle=os.add_dll_directory(str(QT/'bin'))

def report(family,value,tb):
    message=''.join(traceback.format_exception(family,value,tb))
    if sys.stderr: sys.stderr.write(message)
    try: (DATA/'desktop-error.log').write_text(message,encoding='utf-8')
    except OSError: pass
    if sys.stderr is None:
        name=globals().get('APP_NAME','帝江声轨')
        ctypes.windll.user32.MessageBoxW(None,name+'出现错误。详细记录已写入 data 目录。\n'+str(value)[:180],name,16)

sys.excepthook=report
from PyQt5.QtCore import Qt,QSize,QPoint,QTimer,QByteArray,pyqtSignal,QLockFile,QObject,QEvent
from PyQt5.QtGui import QIcon,QKeySequence,QFontDatabase
from PyQt5.QtNetwork import QLocalServer,QLocalSocket
from PyQt5.QtWidgets import (QApplication,QWidget,QFrame,QLineEdit,QHBoxLayout,QVBoxLayout,
                             QDialog,QShortcut,QMenu,QMessageBox,QSizePolicy,QStackedWidget)
from desktop_ui import (APP_NAME,Surface,Text,ReorderList,Columns,DeckTitle,Tool,Slider,
                        duration,box,button,icon,font,label,svg,ART,INK,YELLOW,WHITE,MUTED)
from native_audio import NativeAudio
from strike_cache import Index as AccentIndex
from compact import Adaptive
from native_editor import PlaylistEditor,AddDialog,RenameDialog
from track_titles import TrackTitles
from visualizer import Resonance
from accents import reference
from wiki_nav import WikiHeader, WikiNav as Nav, GroupLabel
from theme import Theme
from markers import CueControls
from marker_slider import MarkerSlider, MARGIN as SEEK_MARGIN
from cosmos import Universe
from portal import Portal
from chapter_store import ChapterStore
import music, playlists

MODES={'repeat':'列表循环','single':'单曲循环','shuffle':'随机播放'}
SORT={'default':'最新添加','title':'歌曲名称','artist':'歌手名称','duration':'歌曲时长'}
MAIN={'all':'全部音乐','liked':'我喜欢'}
QSS='''
QToolTip{background:#242629;color:#fff;border:none;padding:5px}
QScrollBar:vertical{border:0;background:transparent;width:6px;margin:0}
QScrollBar::handle:vertical{background:#c3c6c8;min-height:30px;border-radius:2px}
QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical{height:0}
QScrollBar::add-page:vertical,QScrollBar::sub-page:vertical{background:none}
QMenu{border:1px solid #cfd1d3;background:#fff;color:#191a1b;padding:5px}
QMenu::item{padding:10px 26px 10px 19px}
QMenu::item:selected{background:#fff6a3;color:#111}
QMenu::item:checked{background:#ffeb00;color:#111}
'''

def clean(s):
    return unicodedata.normalize('NFKC',s).strip().casefold()

def display_metadata(t):
    # 完整文件名仍可搜索、悬停查看。
    if not re.search(r'\[BV[0-9a-zA-Z]{10}',t['filename']): return
    title=re.sub(r'^(?:\[(?:\d{3,4}p[^\]]*|[48]K)\]|【(?:钢琴|小提琴|交响乐|古典音乐)】)\s*','',t['title'],flags=re.I)
    artist=t['artist']
    if re.search('[\u4e00-\u9fff]',title):
        title=re.split(r'[｜|]\s*[A-Za-z]',title)[0].strip()
        artist=re.split(r'\s*⧸\s*[A-Za-z]',artist)[0].strip()
        m=re.fullmatch(r'(.+?)\s+&\s+([^-]+)-(.+(?:协奏曲|交响曲|奏鸣曲|变奏曲).*)',title)
        if m and not artist:
            artist=m[1].strip()
            title=m[2]+' · '+m[3]
        m=re.fullmatch(r'(.+?)\s*[(（]([^（）()]+?)演奏[)）]',title)
        if m and not artist: title,artist=m[1],m[2]
    t['title']=title or t['title']
    t['artist']=artist

def read_config():
    try:
        obj=json.loads(PREFS.read_text('utf-8'))
        if isinstance(obj,dict): return obj
    except (OSError,ValueError): pass
    return {}

def pick_menu(owner,values,current,handle):
    menu=QMenu(owner)
    for k,title in values.items():
        a=menu.addAction(title)
        a.setData(k)
        a.setCheckable(True)
        a.setChecked(current==k)
    at=owner.mapToGlobal(QPoint(0,owner.height()+3))
    if at.y()+menu.sizeHint().height()>owner.screen().availableGeometry().bottom():
        at=owner.mapToGlobal(QPoint(0,-menu.sizeHint().height()-3))
    selected=menu.exec_(at)
    if selected: handle(selected.data())
    menu.deleteLater()

def ordered(ids,previous):
    """Reorder visible tracks without dropping temporarily offline items."""
    shown=set(ids)
    it=iter(ids)
    result=[next(it) if k in shown else k for k in previous]
    result.extend(it)
    return result

class TrackMenu(QObject):
    """A right click targets the row under the pointer or the current deck."""
    def __init__(self,player,widget):
        super().__init__(widget)
        self.player=player
        self.listing=widget if isinstance(widget,ReorderList) else None
        target=widget.viewport() if self.listing is not None else widget
        target.setContextMenuPolicy(Qt.PreventContextMenu)
        target.installEventFilter(self)

    def eventFilter(self,target,event):
        if event.type()!=QEvent.MouseButtonRelease or event.button()!=Qt.RightButton:
            return False
        p=self.player
        uid=p.song
        if self.listing is not None:
            item=self.listing.itemAt(event.pos())
            if item is None:return False
            uid=item.data(Qt.UserRole)
        if p.preorder or uid not in p.byid:return False
        track=p.byid[uid]
        menu=QMenu(target)
        menu.setObjectName('TrackTitleMenu')
        rename=menu.addAction('重命名歌曲'+('\tF2' if uid==p.song else ''))
        rename.triggered.connect(lambda:p.rename_track(uid,target))
        if track['title']!=track['original_title']:
            restore=menu.addAction('恢复原名')
            restore.triggered.connect(lambda:p.rename_track(uid,target,restore=True))
        menu.aboutToHide.connect(menu.deleteLater)
        menu.popup(event.globalPos())
        return True


class Player(Surface,CueControls,Theme,Adaptive):
    indexed=pyqtSignal(object,object,str)
    def __init__(self):
        super().__init__()
        self.setWindowTitle(APP_NAME)
        self.setWindowIcon(QIcon(str(HERE/'desktop.ico')))
        self.setMinimumSize(252,88)
        self.conf=read_config()
        self.titles=TrackTitles(PREFS.with_name('track-titles.json'))
        self.loaded=False
        self.in_universe=False
        # The transport follows the click. The visible page changes later,
        # while the transition covers both pages.
        self.walking=False
        self._before_portal=None
        self.closing=False
        self.scanning=False
        self.silent=True
        self.playing=False
        self.attached=False
        self.manual_intro=False
        self.tracks=[]
        self.byid={}
        self.art=self.conf.get('art',{})
        self.state={'favorites':[],'playlists':[],'revision':''}
        self.view=self.conf.get('view','all')
        self.order=self.conf.get('order','default')
        self.library_order=self.conf.get('library_order',[])
        self.mode=self.conf.get('mode','repeat')
        if self.mode not in MODES: self.mode='repeat'
        self.source=self.conf.get('source','all')
        self.queueSort=self.conf.get('queueSort','default')
        self.queueQuery=self.conf.get('queueQuery','')
        self.queue=[]
        self.history=[]
        self.bag=[]
        self.song=self.conf.get('song','')
        self.pos=float(self.conf.get('pos',0))
        self.preorder=None
        self.muted=self.conf.get('muted',False)
        self.volume=int(self.conf.get('volume',70))
        self.sound=NativeAudio(self)
        self.sound.accents=AccentIndex(PREFS.parent)
        self.setup()
        self.setup_cues()
        self.chapters=ChapterStore(self,PREFS.with_name('movements.json'))
        self.sound.spectrum.connect(self.platter.feed)
        self.sound.position.connect(self.platter.position)
        self.start_theme()
        self.sound.position.connect(self.progress)
        self.sound.playingChanged.connect(self.set_playing)
        self.sound.finished.connect(self.ended)
        self.sound.failed.connect(self.failure)
        self.indexed.connect(self.scanned)
        self.scanner=QTimer(self,interval=7000)
        self.scanner.timeout.connect(self.scan)
        self.scanner.start()
        self.saver=QTimer(self,interval=6000)
        self.saver.timeout.connect(lambda:self.save_conf() if self.playing else None)
        self.saver.start()
        self.set_volume()
        self.set_playing(False)
        screen=self.screen().availableGeometry()
        self.resize(min(1400,screen.width()-92),min(884,screen.height()-94))
        if self.conf.get('geometry'):
            self.restoreGeometry(QByteArray.fromBase64(self.conf['geometry'].encode()))
        self.adapt()
        self.render()
        self.scan()

    def setup(self):
        self.pages=QStackedWidget()
        box(self,True).addWidget(self.pages)
        self.libraryPage=QWidget()
        self.pages.addWidget(self.libraryPage)
        page=box(self.libraryPage,True)
        self.header=WikiHeader()
        page.addWidget(self.header)
        self.search=self.header.search
        self.header.themeButton.clicked.connect(self.theme_info)
        self.header.helpButton.clicked.connect(self.shortcuts_help)
        self.header.randomButton.clicked.connect(self.random_song)
        self.header.queueButton.clicked.connect(self.show_queue)
        self.header.folderButton.clicked.connect(lambda:self.launch(HOME))
        self.header.scanButton.clicked.connect(lambda:self.scan(True))
        self.base=box(None)
        page.addLayout(self.base,1)
        self.sidebar=QFrame()
        self.sidebar.setObjectName('side')
        self.sidebar.setStyleSheet('QFrame#side{background:#fcfcfc;border-right:1px solid #dcdee0}')
        self.base.addWidget(self.sidebar)
        rail=box(self.sidebar,True,(0,6,0,6),1)
        rail.addWidget(GroupLabel('浏览'))
        self.nav={}
        for key,title in MAIN.items():
            nav=Nav('library' if key=='all' else 'heart',title,0)
            rail.addWidget(nav)
            nav.clicked.connect(partial(self.navigate,key))
            self.nav[key]=nav
        self.clusterButton=Nav('cluster','聚类模式')
        self.clusterButton.setToolTip('进入内化宇宙 · Ctrl+G')
        self.clusterButton.clicked.connect(self.open_universe)
        rail.addWidget(self.clusterButton)
        pbar=box(None,padding=(0,5,11,1))
        pbar.addWidget(GroupLabel('我的歌单'),1)
        self.create=button('','plus','新建歌单',height=30,width=30,sz=20)
        self.create.clicked.connect(lambda:self.edit())
        pbar.addWidget(self.create)
        rail.addLayout(pbar)
        self.navlists=ReorderList(True)
        self.navlists.activatedKey.connect(lambda uid,_:self.navigate(uid))
        self.navlists.reordered.connect(self.arrange_lists)
        self.newlist=button('新建歌单','plus',kind='border')
        self.newlist.clicked.connect(lambda:self.edit())
        dashed=box(None,padding=(16,0,16,0))
        dashed.addWidget(self.newlist)
        rail.addLayout(dashed)
        rail.addWidget(self.navlists,1)
        rail.addWidget(GroupLabel('工具'))
        self.sortNav=Nav('sort','调整顺序')
        self.sortNav.clicked.connect(self.reorder)
        rail.addWidget(self.sortNav)
        folder=Nav('folder','音乐目录')
        folder.clicked.connect(lambda:self.launch(HOME))
        rail.addWidget(folder)
        self.railbuttons=[*self.nav.values(),self.clusterButton,self.sortNav,folder]
        body=QWidget()
        self.base.addWidget(body,1)
        self.body=box(body)
        self.center=box(None,True,gap=14)
        self.body.addLayout(self.center,1)
        self.crumb=Text('音乐库    /    全部音乐',12,MUTED)
        self.crumb.setFixedHeight(19)
        self.center.addWidget(self.crumb)
        head=box(None,gap=9)
        self.title=Text('全部音乐',32,INK,True,True)
        head.addWidget(self.title,1)
        self.center.addLayout(head)
        self.search.textChanged.connect(self.filter_changed)
        bar=box(None,gap=8)
        self.playall=button(' 播放全部','play',kind='primary',height=38,sz=15)
        self.playall.clicked.connect(lambda:self.play_view())
        self.editBtn=button(' 编辑歌单','edit',kind='border',height=38,sz=15)
        self.editBtn.clicked.connect(lambda:self.edit(self.view))
        self.stats=Text('',13,MUTED)
        self.finish=button(' 完成','check',kind='primary',height=38)
        self.finish.clicked.connect(self.commit_order)
        self.cancel=button('取消',kind='border',height=38)
        self.cancel.clicked.connect(self.cancel_order)
        self.sorter=button(' 最新添加','sort',tip='歌曲排序')
        self.sorter.clicked.connect(self.sort_menu)
        self.rescan=button('','refresh','重新扫描音乐目录',width=30)
        self.rescan.clicked.connect(lambda:self.scan(True))
        for item in (self.playall,self.editBtn,self.finish,self.cancel): head.addWidget(item)
        self.trackStat=label('  LIBRARY  ',11,True,WHITE,True)
        self.trackStat.setFixedHeight(19)
        bar.addWidget(self.trackStat)
        bar.addWidget(self.stats,1)
        bar.addWidget(self.sorter)
        bar.addWidget(self.rescan)
        self.center.addLayout(bar)
        sheet=self.sheet=QFrame()
        sheet.setObjectName('table')
        sheet.setStyleSheet('QFrame#table{background:white;border:1px solid #d7d9da}')
        sheetLayout=box(sheet,True)
        self.columns=Columns()
        self.rows=ReorderList(cover=self.cover)
        self.rows.activatedKey.connect(self.row_action)
        self.rows.reordered.connect(self.arrange_songs)
        self.listArea=QStackedWidget()
        self.empty=label('正在扫描本地音乐…',14,False,MUTED)
        self.empty.setAlignment(Qt.AlignCenter)
        self.empty.setStyleSheet('background:white;color:#6c7072;')
        self.listArea.addWidget(self.rows)
        self.listArea.addWidget(self.empty)
        sheetLayout.addWidget(self.columns)
        sheetLayout.addWidget(self.listArea,1)
        self.center.addWidget(sheet,1)
        self.deck=Surface(dark=True)
        self.deck.setObjectName('deck')
        self.body.addWidget(self.deck)
        self.make_deck()
        self.universe=Universe(self)
        self.mapPage=QWidget()
        self.mapBody=box(self.mapPage)
        self.mapBody.addWidget(self.universe,1)
        self.pages.addWidget(self.mapPage)
        self.make_sizes()
        for widget in (self.rows,self.trackTitle,self.miniText,self.universe.track):
            TrackMenu(self,widget)
        self.portal=Portal(self)
        self.portal.entered.connect(self.enter_universe)
        self.portal.returned.connect(self.finish_return)
        self.toast=label('',13,False,WHITE)
        self.toast.setParent(self)
        self.toast.setStyleSheet('background:#232527;color:#fff;padding:10px 17px;border-left:4px solid #ffeb00')
        self.toast.hide()
        self.hideToast=QTimer(self,interval=2750,singleShot=True)
        self.hideToast.timeout.connect(self.toast.hide)
        for key,fn in [('Space',self.toggle),('Left',lambda:self.seek(self.pos-5)),('Right',lambda:self.seek(self.pos+5)),
                       ('Shift+Left',lambda:self.step(-1)),('Shift+Right',lambda:self.step(1)),
                       ('Esc',self.escape),('Ctrl+R',self.reorder),('Ctrl+F',self.focus_search),
                       ('Ctrl+G',self.toggle_universe),('Ctrl+M',self.toggle_mini),
                       ('Ctrl+N',lambda:self.edit()),('Ctrl+S',self.commit_order),
                       ('F2',lambda:self.rename_track(self.song))]:
            sc=QShortcut(QKeySequence(key),self)
            sc.activated.connect(fn)
        self.search.returnPressed.connect(lambda:self.play_view())

    def focus_search(self):
        if self.window_stage>=2:self.expand_window(full=True)
        field=self.universe.find if self.in_universe else self.search
        field.setFocus()
        field.selectAll()

    def toggle_universe(self):
        if self.window_stage>=2:
            self.expand_window(full=True)
            if self.in_universe:return
        if self.portal.isVisible(): self.portal.frame(1.)
        elif self.in_universe: self.leave_universe()
        else: self.open_universe()

    def open_universe(self):
        if self.in_universe or self.preorder or not self.loaded or self.portal.isVisible(): return
        self.universe.rebuild()
        self._start_portal(False)

    def _set_walk(self,enabled):
        if self.walking==enabled: return
        self.walking=enabled
        if not enabled:
            # The slider is stored in integer hundredths. At exactly 0.70
            # the first user playlist in sidebar order still wins.
            shuffle=self.universe.temp.value()>70
            self.source='all' if shuffle else next(
                (p['id'] for p in self.state['playlists'] if self.song in p['tracks']), 'all')
            self.mode='shuffle' if shuffle else 'repeat'
            self.queueSort='custom' if self.source=='all' and self.library_order else 'default'
            self.queueQuery=''
        self.reset_bag()
        self.sync_queue()

    def _start_portal(self,reverse):
        # Esc can cancel before the page flip. Keep the old shuffle bag in
        # that case, but never restore an old song or rewind the audio clock.
        self._before_portal=(self.source,self.queueSort,self.queueQuery,self.mode,
                             self.song,self.queue,self.history,self.bag)
        self._set_walk(not reverse)
        self.portal.start(self.platter,self.universe.plane,reverse=reverse)

    def _cancel_portal(self):
        self.portal.cancel()
        if self._before_portal is None:return
        (self.source,self.queueSort,self.queueQuery,self.mode,
         old_song,old_queue,old_history,old_bag)=self._before_portal
        self._before_portal=None
        self.walking=self.in_universe
        self.reset_bag()
        self.sync_queue()
        if old_song==self.song and old_queue==self.queue:
            self.history,self.bag=old_history,old_bag
        self.show_song()

    def enter_universe(self):
        if self.in_universe: return
        self._set_walk(True)
        self._before_portal=None
        self.in_universe=True
        self.deck.setProperty('universe',True)
        self.adapt()
        self.modeBtn.change('cluster','随机游走')
        self.queueBtn.change('list','歌曲列表')
        self.show_song()
        self.universe.enter()

    def leave_universe(self):
        if self.portal.isVisible():return
        if self.in_universe:self._start_portal(True)

    def finish_return(self):
        if not self.in_universe: return
        self._set_walk(False)
        self._before_portal=None
        self.in_universe=False
        self.universe.pending=False
        self.deck.setProperty('universe',False)
        self.adapt()
        self.modeBtn.change(self.mode,MODES[self.mode])
        self.queueBtn.change('queue','播放队列')
        self.navigate(self.source)
        self.save_conf()

    def make_deck(self):
        d=self.deckLayout=box(self.deck,True)
        self.deckTitle=DeckTitle()
        self.deckHeader=box(None)
        self.deckHeader.addWidget(self.deckTitle)
        d.addLayout(self.deckHeader)
        # Only the visualizer can span the entire deck. Keep all text and
        # controls in their original inset, outside the painting area.
        self.platter=Resonance()
        self.platter.clicked.connect(self.toggle)
        d.addWidget(self.platter,1)
        self.deckFooter=box(None,True)
        d.addLayout(self.deckFooter)
        d=self.deckFooter
        self.meta=box(None,True,gap=1)
        songInfo=box(None,gap=12)
        self.trackTitle=Text(APP_NAME,27,WHITE,True)
        self.trackArtist=Text('',14,'#cbcdce')
        self.meta.addWidget(self.trackTitle)
        self.meta.addWidget(self.trackArtist)
        songInfo.addLayout(self.meta,1)
        self.like=button('','heart','喜欢当前歌曲','dark',36,36,22)
        self.like.clicked.connect(lambda:self.favorite(self.song))
        songInfo.addWidget(self.like)
        d.addLayout(songInfo)
        self.codec=label('',12,False,'#b9bdc0',True)
        self.codec.setFixedHeight(24)
        self.codec.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Fixed)
        self.specGroup=QWidget()
        infobar=box(self.specGroup,gap=6)
        self.chapterBtn=button('乐章',kind='dark',height=24,width=86)
        self.chapterBtn.hide()
        infobar.addWidget(self.chapterBtn)
        infobar.addWidget(self.codec,1)
        d.addWidget(self.specGroup)
        self.seekbar=MarkerSlider()
        self.seekbar.preview.connect(lambda pos:self.elapsed.setText(duration(pos)))
        self.seekbar.committed.connect(self.seek)
        timing=box(None,True)
        self.cueGroup=QWidget()
        cues=box(self.cueGroup,gap=5)
        self.scope=button('演奏段',tip='切换播放范围',kind='dark',height=25,width=65)
        self.scope.setStyleSheet('QPushButton{border:1px solid #797861;color:#ffed42;background:#373830;font-size:12px}QPushButton:hover{background:#52533f}')
        self.bounds=label('',12,False,'#c7cace',True)
        self.bounds.setAlignment(Qt.AlignCenter)
        self.bounds.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Fixed)
        self.cueButton=button(' 微调','edit','微调标记、试听或重新检测掌声','dark',25,57,14)
        cues.addWidget(self.scope)
        cues.addWidget(self.bounds,1)
        cues.addWidget(self.cueButton)
        timing.addWidget(self.cueGroup)
        timing.addWidget(self.seekbar)
        tm=box(None,padding=(SEEK_MARGIN,0,SEEK_MARGIN,0),gap=8)
        self.elapsed=label('0:00',14,True,'#ffe446',True)
        self.total=label('0:00',14,False,'#c5c8ca',True)
        self.elapsed.setAccessibleName('当前播放时间')
        self.total.setAccessibleName('总时长')
        for clock in (self.elapsed,self.total):
            clock.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Fixed)
        self.elapsed.setAlignment(Qt.AlignLeft|Qt.AlignVCenter)
        self.total.setAlignment(Qt.AlignRight|Qt.AlignVCenter)
        tm.addWidget(self.elapsed,1)
        tm.addWidget(self.total,1)
        timing.addLayout(tm)
        d.addLayout(timing)
        controls=box(None)
        self.modeBtn=Tool(self.mode,MODES[self.mode])
        self.modeBtn.clicked.connect(self.mode_menu)
        self.back=button('','prev','上一首','dark',36,36,21)
        self.back.clicked.connect(lambda:self.step(-1))
        self.go=button('','play','播放 / 暂停（空格）','primary',58,58,26)
        self.go.setStyleSheet('QPushButton{border:none;background:#ffeb00;border-radius:29px}QPushButton:hover{background:#ffda00}')
        self.go.clicked.connect(self.toggle)
        self.next=button('','next','下一首','dark',36,36,21)
        self.next.clicked.connect(lambda:self.step(1))
        self.queueBtn=Tool('queue','播放队列')
        self.queueBtn.clicked.connect(self.show_queue)
        for i,b in enumerate((self.modeBtn,self.back,self.go,self.next,self.queueBtn)):
            if i: controls.addStretch()
            controls.addWidget(b)
        d.addLayout(controls)
        self.volumeGroup=QWidget()
        volume=box(self.volumeGroup,gap=9)
        self.mute=button('','speaker','静音 / 恢复音量','dark',29,28,19)
        self.mute.clicked.connect(self.mute_toggle)
        self.level=Slider(True)
        self.level.preview.connect(self.change_volume)
        self.level.committed.connect(self.change_volume)
        self.volLabel=label('',12,False,'#c3c5c7',True)
        self.volLabel.setFixedWidth(32)
        self.volLabel.setAlignment(Qt.AlignRight|Qt.AlignVCenter)
        volume.addWidget(self.mute)
        volume.addWidget(self.level,1)
        volume.addWidget(self.volLabel)
        d.addWidget(self.volumeGroup)

    def resizeEvent(self,e):
        super().resizeEvent(e)
        if hasattr(self,'deckLayout'): self.adapt()
        if hasattr(self,'portal') and self.portal.isVisible(): self.portal.setGeometry(self.rect())

    def notice(self,s):
        self.toast.setText(s)
        self.toast.adjustSize()
        self.toast.move((self.width()-self.toast.width())//2,self.height()-self.toast.height()-28)
        self.toast.show()
        self.toast.raise_()
        self.hideToast.start()

    def launch(self,path):
        try: os.startfile(str(path))
        except OSError: self.notice('找不到 '+str(path))

    def cover(self,uid,size):
        return svg(ART['covers'][self.art.get(uid,0)%len(ART['covers'])],size,size)

    def scan(self,manual=False):
        if self.scanning or self.preorder or self.closing or self.trimDialog: return
        self.scanning=True
        self.silent=not manual
        self.rescan.setEnabled(False)
        def work():
            try:
                songs=music.library()
                for t in songs:
                    raw_title=t['title']
                    display_metadata(t)
                    t['path']=music._sources[t['src']][0]
                    t['search']=clean(' '.join([t['title'],t['artist'],t['album'],t['filename'],raw_title]))
                state=playlists.read()
                if not self.closing: self.indexed.emit(songs,state,'')
            except Exception as exc:
                if not self.closing: self.indexed.emit([],None,str(exc))
        self.scanRevision=self.state['revision']
        threading.Thread(target=work,daemon=True).start()

    def scanned(self,tracks,state,error):
        self.scanning=False
        self.rescan.setEnabled(True)
        if self.preorder or self.closing or self.trimDialog: return
        if error:
            self.notice(error)
            if not self.loaded: self.empty.setText(error)
            return
        if self.state['revision']!=self.scanRevision: state=self.state
        if not self.silent: self.notice('已扫描到 %d 首歌曲'%len(tracks))
        if self.loaded and state==self.state and [t['src'] for t in tracks]==[t['src'] for t in self.tracks]:
            if not self.silent: self.universe.rebuild(True)
            return
        self.state=state
        initial=not self.loaded
        self.loaded=True
        self.tracks=tracks
        self.sound.accents.scan(tracks,self.song)
        # Only the UI sees display aliases. Background tag and movement
        # analysis continue to use the original tracks from the scanner.
        self.byid={t['id']:self.titles.display(t) for t in tracks}
        for key in self.byid:
            if key not in self.art: self.art[key]=len(self.art)%len(ART['covers'])
        if self.view not in self.names(): self.view='all'
        if self.order not in self.order_names(): self.order='default'
        resume_universe=initial and self.conf.get('universe',False)
        if resume_universe: self.walking=True
        self.sync_queue()
        self.marks.schedule(self.tracks,self.song)
        self.render()
        self.universe.rebuild()
        self.chapters.schedule()
        if resume_universe:self.enter_universe()

    def names(self):
        return dict(MAIN,**{p['id']:p['name'] for p in self.state['playlists']})

    def playlist(self,uid):
        return next((p for p in self.state['playlists'] if p['id']==uid),None)

    def order_names(self):
        choices=dict(SORT)
        if self.view!='all': choices['default']='收藏顺序' if self.view=='liked' else '歌单顺序'
        elif self.library_order: choices={'custom':'自定义顺序',**choices}
        return choices

    def items(self,uid,order='default',query=''):
        if uid=='all':
            ids=list(self.byid)
            if order=='custom':
                custom=set(self.library_order)
                ids=[key for key in ids if key not in custom]+self.library_order
        elif uid=='liked':
            ids=self.state['favorites']
        else:
            ids=(self.playlist(uid) or {}).get('tracks',[])
        rows=[self.byid[key] for key in ids if key in self.byid]
        if query: rows=[t for t in rows if query in t['search']]
        if order in ('title','artist'): rows.sort(key=lambda t:clean(t[order]))
        if order=='duration': rows.sort(key=lambda t:t[order],reverse=True)
        return rows

    def navigate(self,uid,checked=False):
        self.view=uid
        self.order='custom' if uid=='all' and self.library_order else 'default'
        self.search.blockSignals(True)
        self.search.clear()
        self.search.blockSignals(False)
        self.rows.verticalScrollBar().setValue(0)
        self.render()

    def sort_menu(self):
        def chosen(order):
            self.order=order
            self.render()
            self.rows.scrollToTop()
        pick_menu(self.sorter,self.order_names(),self.order,chosen)

    def filter_changed(self):
        self.render_rows()
        self.rows.scrollToTop()

    def stats_text(self):
        n=len(self.display)
        minutes=round(sum(t['duration'] for t in self.display)/60)
        self.stats.setText(f'{n} 首  /  {minutes} 分钟' if minutes else f'{n} 首')

    def render_rows(self):
        self.display=self.items(self.view,self.order,clean(self.search.text()))
        self.stats_text()
        self.rows.present(self.display,self.song,self.state['favorites'])
        self.playall.setEnabled(bool(self.display))
        if not self.display and self.loaded:
            msg='没有匹配的歌曲' if self.search.text() else '音乐目录里还没有音频' if not self.tracks else '暂无收藏' if self.view=='liked' else '歌单为空'
            self.empty.setText(msg)
        self.listArea.setCurrentWidget(self.rows if self.display else self.empty)

    def render(self):
        edit=bool(self.preorder)
        self.clusterButton.setEnabled(self.loaded and not edit)
        for key,b in self.nav.items():
            b.active=key==self.view
            b.count=len(self.items(key))
            b.update()
        self.navlists.present(self.state['playlists'],self.view)
        self.navlists.setOrdering(edit)
        self.rows.setOrdering(edit)
        self.columns.ordering=edit
        self.columns.update()
        self.title.setText(self.names().get(self.view,'全部音乐'))
        self.crumb.setText('HOME    /    音乐库    /    '+self.names().get(self.view,'全部音乐'))
        self.trackStat.setText('  '+('ORDER' if edit else 'LIBRARY' if self.view=='all' else 'FAVORITES' if self.view=='liked' else 'PLAYLIST')+'  ')
        self.sorter.setText(' '+self.order_names().get(self.order,'最新添加'))
        self.newlist.setVisible(not self.state['playlists'] and not edit)
        self.create.setEnabled(not edit and self.loaded)
        self.newlist.setEnabled(self.loaded)
        self.sortNav.title='完成排序' if edit else '调整顺序'
        self.sortNav.key='check' if edit else 'sort'
        self.sortNav.setToolTip('完成排序（Ctrl+S）' if edit else '拖动调整歌单或歌曲顺序（Ctrl+R）')
        self.sortNav.setAccessibleName(self.sortNav.title)
        self.sortNav.active=edit
        self.sortNav.setEnabled(self.loaded)
        self.sortNav.update()
        for item in (self.playall,self.sorter,self.rescan): item.setVisible(not edit)
        self.search.setEnabled(not edit)
        self.editBtn.setVisible(self.view not in MAIN and not edit)
        self.finish.setVisible(edit)
        self.cancel.setVisible(edit)
        self.render_rows()
        self.show_song()

    def row_action(self,uid,action):
        if self.preorder: return
        if action=='like': self.favorite(uid)
        elif action=='add': self.add_to(uid)
        else: self.play_view(uid)

    def rename_track(self,uid,target=None,restore=False):
        if self.preorder or self.closing or uid not in self.byid:return
        track=self.byid[uid]
        def save(title):
            current=self.byid.get(uid)
            if not current or current['src']!=track['src']:
                raise ValueError('这首歌的文件已变更，请重新选择。')
            if title==current['title']:return
            original=current['original_title']
            self.titles.save(uid,title,original)
            source=next(t for t in self.tracks if t['id']==uid)
            current.update(self.titles.display(source))
            self.render_rows()
            if uid==self.song:self.show_track_title()
            self.universe.update_title(uid)
            if target is not None:target.update()
            self.notice('已恢复原名' if title==original else '已更新曲名')
        if restore:
            try:save(track['original_title'])
            except ValueError as exc:self.notice(str(exc))
            return
        dialog=RenameDialog(target.window() if target is not None else self,track,save)
        dialog.exec_()
        dialog.deleteLater()

    def edit(self,uid='',initial=()):
        if not self.loaded or self.preorder or self.in_universe: return
        old=self.playlist(uid)
        rev=self.state['revision']
        entry=old or {'id':secrets.token_hex(12),'name':'','tracks':list(initial)}
        other=[p['name'] for p in self.state['playlists'] if p['id']!=uid]
        dlg=PlaylistEditor(self,self.byid.values(),entry,other,self.cover)
        if dlg.exec_()!=QDialog.Accepted: return
        data=deepcopy(self.state)
        data['revision']=rev
        if old:
            if dlg.deleted: data['playlists']=[p for p in data['playlists'] if p['id']!=uid]
            else: data['playlists']=[dlg.entry if p['id']==uid else p for p in data['playlists']]
        else: data['playlists'].append(dlg.entry)
        if self.persist(data):
            self.navigate('all' if dlg.deleted else dlg.entry['id'])
            self.notice('歌单已删除，音频已保留' if dlg.deleted else '歌单已保存')

    def add_to(self,uid):
        if self.preorder or uid not in self.byid: return
        if not self.state['playlists']: return self.edit(initial=[uid])
        rev=self.state['revision']
        dlg=AddDialog(self,self.byid[uid],self.state['playlists'],self.cover)
        if dlg.exec_()!=QDialog.Accepted: return
        if dlg.choice=='new': return self.edit(initial=[uid])
        data=deepcopy(self.state)
        data['revision']=rev
        for item in data['playlists']:
            if item['id']==dlg.choice:
                if uid not in item['tracks']: item['tracks'].append(uid)
                if self.persist(data):
                    self.render()
                    self.notice('已加入「'+item['name']+'」')
                return
        self.notice('歌单已改变，请重新选择。')

    def favorite(self,uid):
        if not uid or self.preorder: return
        data=deepcopy(self.state)
        if uid in data['favorites']: data['favorites'].remove(uid)
        else: data['favorites'].insert(0,uid)
        if self.persist(data): self.render()

    def persist(self,data):
        try: self.state=playlists.write(data)
        except (OSError,ValueError) as e:
            self.notice(str(e))
            self.scan()
            return False
        self.sync_queue()
        return True

    def reorder(self):
        if not self.loaded or self.in_universe or self.portal.isVisible(): return
        if self.preorder: return self.commit_order()
        self.preorder=(deepcopy(self.state),self.library_order[:],self.order,self.view,self.search.text())
        self.navigate(self.view)

    def arrange_lists(self,ids):
        if not self.preorder: return
        entries={p['id']:p for p in self.state['playlists']}
        if set(entries)==set(ids):
            self.state['playlists']=[entries[uid] for uid in ids]

    def arrange_songs(self,ids):
        if not self.preorder: return
        if self.view=='all':
            self.library_order=ids
            self.order='custom'
        elif self.view=='liked':
            self.state['favorites']=ordered(ids,self.state['favorites'])
        else:
            p=self.playlist(self.view)
            p['tracks']=ordered(ids,p['tracks'])
        self.display=[self.byid[uid] for uid in ids]

    def commit_order(self):
        if not self.preorder: return
        original=self.preorder[0]
        try:
            if self.state!=original: self.state=playlists.write(self.state)
        except (ValueError,OSError) as e:
            self.notice(str(e)+' 可按 Esc 撤销本次排序。')
            return
        if self.source=='all' and self.library_order!=self.preorder[1]: self.queueSort='custom'
        if self.source!='all' and self.state!=original: self.queueSort='default'
        self.preorder=None
        self.sync_queue()
        self.render()
        self.save_conf()
        self.notice('顺序已保存')

    def cancel_order(self):
        if not self.preorder: return
        self.state,self.library_order,self.order,self.view,query=self.preorder
        self.preorder=None
        self.search.setText(query)
        self.render()
        self.notice('已取消本次调整')

    def escape(self):
        if self.portal.isVisible(): self._cancel_portal()
        elif self.in_universe and self.universe.find.text():
            self.universe.find.clear()
        elif self.in_universe: self.leave_universe()
        elif self.preorder: self.cancel_order()
        else:
            self.search.clear()
            self.search.clearFocus()

    def sync_queue(self):
        if self.source not in self.names():
            self.source,self.queueSort,self.queueQuery='all','default',''
        ids=list(self.byid) if self.walking else [t['id'] for t in self.items(self.source,self.queueSort,self.queueQuery)]
        if not ids:
            self.source,self.queueSort,self.queueQuery='all','default',''
            ids=list(self.byid)
        self.retiring=None
        if self.song in self.byid and self.song not in ids and self.attached:
            index=self.queue.index(self.song) if self.song in self.queue else 0
            ids.insert(min(index,len(ids)),self.song)
            self.retiring=self.song
        if self.queue!=ids: self.reset_bag()
        self.queue=ids
        if self.song not in ids:
            self.cancel_wait()
            self.sound.stop()
            self.attached=False
            self.song=ids[0] if ids else ''
            self.pos=0.
            self.outside=False

    def reset_bag(self):
        self.history=[]
        self.bag=[]

    def set_playing(self,value):
        self.playing=value
        if value:self.universe.remember(self.song)
        self.platter.setPlaying(value)
        self.go.setIcon(icon('pause' if value or self.awaiting else 'play',INK,26))
        self.rows.playing=value
        self.rows.viewport().update()
        if self.in_universe: self.universe.playing()

    def calibrate_accent(self):
        record=self.universe.records.get(self.song,{})
        self.platter.motion.threshold=reference(record.get('features',{}))

    def show_track_title(self):
        t=self.byid.get(self.song)
        self.trackTitle.setText(t['title'] if t else APP_NAME)
        if t:self.trackTitle.setToolTip(t['title']+'\n右键或 F2 重命名歌曲')
        self.setWindowTitle((t['title']+' · ' if t else '')+APP_NAME)
        self.miniText.update()

    def show_song(self):
        self.calibrate_accent()
        t=self.byid.get(self.song)
        n=self.queue.index(self.song)+1 if self.song in self.queue else 0
        self.deckTitle.value=f'{n:02d} / {len(self.queue):02d}'
        self.deckTitle.update()
        self.focusHead.update()
        self.platter.setNumber(n)
        self.show_track_title()
        self.trackArtist.setText((t['artist'] or '本地音频') if t else '等待添加歌曲')
        likes=self.state['favorites']
        self.update_like_icon()
        self.like.setToolTip('取消喜欢' if self.song in likes else '喜欢当前歌曲')
        self.rows.active=self.song
        self.rows.viewport().update()
        for btn in (self.go,self.next,self.back,self.like,self.queueBtn):
            btn.setEnabled(bool(t))
        self.like.setEnabled(bool(t) and not self.preorder)
        self.seekbar.setEnabled(bool(t and t['duration']))
        spec=[]
        if t:
            spec.append(t['ext'].upper())
            if t['codec'] and t['codec']!=t['ext']: spec.append(t['codec'].upper())
            if t['rate']: spec.append('%g kHz'%(t['rate']/1000))
            if t['bitrate']: spec.append(str(t['bitrate'])+' kbps')
        self.codec.setText('  ·  '.join(spec))
        self.total.setText(duration(t['duration'] if t else 0))
        self.draw_cues()
        self.progress(self.pos,False)
        if self.in_universe: self.universe.refresh()

    def progress(self,pos,check=True):
        if self.previewEnd is not None:
            if pos>=self.previewEnd:
                self.sound.stop()
                self.previewEnd=None
            return
        self.pos=pos
        if self.window_stage==4:self.miniText.update()
        self.chapters.progress(pos)
        if not self.seekbar.drag:
            self.seekbar.setPosition(pos)
            self.elapsed.setText(duration(pos))
        m=self.limits
        if check and self.playing and m['enabled'] and not self.outside and m['end']>0 and pos>=m['end']:
            self.sound.stop()
            self.ended()

    def failure(self,message):
        self.attached=False
        self.notice(message)

    def start_audio(self):
        t=self.byid.get(self.song)
        if not t: return
        if not t['path'].is_file():
            self.notice('文件已经移动，请重新扫描。')
            self.scan()
            return
        m=self.limits
        if not self.outside and not self.manual_intro and m['enabled'] and (self.pos<m['start'] or self.pos>=m['end']-.03):
            self.pos=m['start']
        elif t['duration'] and self.pos>=t['duration']-.03: self.pos=0.
        self.attached=True
        self.sound.play(t['path'],self.pos,t['rate'])

    def play_view(self,key=None,*,explicit=True):
        if self.walking or not self.display or self.preorder: return
        query=clean(self.search.text())
        same=key and key==self.song and (self.source,self.queueSort,self.queueQuery)==(self.view,self.order,query)
        if explicit and key in self.byid and not (same and self.playing):
            self.universe.preferred=key
        if same:
            self.toggle()
            return
        self.source,self.queueSort,self.queueQuery=self.view,self.order,query
        self.queue=[t['id'] for t in self.display]
        self.reset_bag()
        self.retiring=None
        self.play_id(key or self.queue[0])

    def play_id(self,uid):
        if uid not in self.byid: return
        self.cancel_wait()
        if self.retiring and uid!=self.retiring:
            if self.retiring in self.queue: self.queue.remove(self.retiring)
            self.history=[k for k in self.history if k!=self.retiring]
            self.retiring=None
        self.sound.stop()
        self.song=uid
        self.pos=0.
        self.manual_intro=False
        self.outside=False
        self.attached=False
        self.show_song()
        self.toggle()

    def toggle(self):
        if not self.song: return
        if self.awaiting:
            self.cancel_wait()
        elif self.playing:
            self.sound.pause()
            self.save_conf()
        elif self.attached:
            self.sound.resume()
        elif self.limits.get('busy') and self.limits['enabled'] and not self.outside and not self.manual_intro and self.pos<.05:
            self.marks.prioritize(self.song)
            self.awaiting=self.song
            self.set_playing(False)
            self.awaitTimer.start()
        else:
            self.start_audio()

    def seek(self,seconds,manual=True):
        t=self.byid.get(self.song)
        if not t: return
        pos=max(0.,min(t['duration'],float(seconds)))
        self.manual_intro=manual and (pos<self.limits['start'] or self.limits.get('busy',False))
        if manual: self.outside=bool(pos>=self.limits['end'])
        if self.attached: self.sound.seek(pos)
        else:
            self.progress(pos,False)
            if self.awaiting:
                self.cancel_wait()
                self.start_audio()

    def ended(self):
        self.attached=False
        if self.trimDialog is not None:
            self.previewEnd=None
            return
        if self.walking: self.universe.step(1)
        elif self.mode=='single': self.play_id(self.song)
        else: self.step(1)

    def step(self,direction):
        if self.walking: return self.universe.step(direction)
        if not self.queue: return
        if self.mode=='shuffle' and len(self.queue)>1:
            if direction<0 and self.history:
                self.bag.append(self.song)
                target=self.history.pop()
            else:
                if not self.bag:
                    self.bag=[k for k in self.queue if k!=self.song]
                    random.shuffle(self.bag)
                self.history.append(self.song)
                self.history=self.history[-500:]
                target=self.bag.pop()
        else:
            target=self.queue[(self.queue.index(self.song)+direction)%len(self.queue)]
        self.play_id(target)

    def switch_mode(self,mode):
        if self.walking:return
        self.mode=mode
        self.modeBtn.change(mode,MODES[mode])
        self.reset_bag()
        self.save_conf()

    def mode_menu(self):
        if not self.in_universe:
            return pick_menu(self.modeBtn,MODES,self.mode,self.switch_mode)
        presets={0:'最近邻  ·  0.00',25:'相近  ·  0.25',50:'探索  ·  0.50',
                 80:'跨组  ·  0.80',100:'跨组随机  ·  1.00'}
        pick_menu(self.modeBtn,presets,self.universe.temp.value(),self.universe.temp.setValue)
        self.save_conf()

    def show_queue(self):
        dlg=QDialog(self)
        dlg.setWindowTitle('歌曲列表' if self.in_universe else '播放队列')
        dlg.resize(600,540)
        dlg.setStyleSheet('QDialog{background:'+('#171819' if self.is_dark else '#fff')+';}')
        layout=box(dlg,True,(16,14,16,14),12)
        layout.addWidget(label('播放队列  /  '+str(len(self.queue))+' 首',18,True,WHITE if self.is_dark else INK))
        listing=ReorderList(cover=self.cover)
        TrackMenu(self,listing)
        self.list_theme(listing)
        listing.present([self.byid[key] for key in self.queue],self.song,self.state['favorites'])
        listing.playing=self.playing
        layout.addWidget(listing,1)
        def choose(key,action):
            dlg.accept()
            if action=='play' and self.in_universe: self.universe.pick(key)
            elif action=='play' and key in self.byid:
                self.universe.preferred=key
                self.reset_bag()
                self.play_id(key)
            elif action=='like': self.favorite(key)
            else: self.add_to(key)
        listing.activatedKey.connect(choose)
        dlg.exec_()
        dlg.deleteLater()

    def set_volume(self):
        vol=0 if self.muted else self.volume
        self.level.setValue(vol)
        self.update_volume_icon()
        self.volLabel.setText(str(vol)+'%')
        self.sound.setVolume(vol/100)

    def change_volume(self,volume):
        self.muted=False
        self.volume=volume
        self.set_volume()

    def mute_toggle(self):
        if self.volume==0: self.volume=70; self.muted=False
        else: self.muted=not self.muted
        self.set_volume()

    def save_conf(self):
        if not self.loaded or self.preorder: return
        state=dict(geometry=bytes(self.saveGeometry().toBase64()).decode(),view=self.view,order=self.order,
                   library_order=self.library_order,source=self.source,queueSort=self.queueSort,queueQuery=self.queueQuery,
                   universe=self.walking,temperature=self.universe.temp.value(),
                   audio_weight=self.universe.weight.value(),
                   song=self.song,mode=self.mode,volume=self.volume,muted=self.muted,pos=self.pos,art=self.art)
        try:
            tmp=PREFS.with_suffix('.new')
            tmp.write_text(json.dumps(state,ensure_ascii=False),encoding='utf-8')
            tmp.replace(PREFS)
        except OSError: self.notice('无法保存播放进度，请检查 data 目录的写入权限。')

    def closeEvent(self,e):
        if self.preorder:
            ask=QMessageBox.question(self,'调整顺序','保存刚调整的顺序吗？',
                QMessageBox.Yes|QMessageBox.No|QMessageBox.Cancel,QMessageBox.Yes)
            if ask==QMessageBox.Yes: self.commit_order()
            elif ask==QMessageBox.No: self.cancel_order()
            if self.preorder:
                e.ignore()
                return
        self.closing=True
        self._cancel_portal()
        self.save_conf()
        self.scanner.stop()
        self.saver.stop()
        self.sound.close()
        self.sound.accents.close()
        self.marks.shutdown()
        e.accept()

def make_app():
    # Qt 5's bundled qt.conf can lose non-Latin characters in the PyQt5
    # prefix. Add the real Unicode directory before QApplication loads QPA.
    import PyQt5
    plugins = Path(PyQt5.__file__).parent / 'Qt5' / 'plugins'
    if plugins.is_dir():
        QApplication.addLibraryPath(str(plugins))
    if sys.platform=='win32':
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID('elenwath.DijiangPlayer')
    QApplication.setAttribute(Qt.AA_EnableHighDpiScaling)
    QApplication.setAttribute(Qt.AA_UseHighDpiPixmaps)
    QApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app=QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setApplicationDisplayName(APP_NAME)
    app.setWindowIcon(QIcon(str(HERE/'desktop.ico')))
    app.setStyle('Fusion')
    if app.platformName()=='offscreen':
        for fn in ['msyh.ttc','msyhbd.ttc','consola.ttf','consolab.ttf','segoeui.ttf','meiryo.ttc']:
            QFontDatabase.addApplicationFont(str(Path(os.environ.get('WINDIR',''))/'Fonts'/fn))
    app.setFont(font())
    app.setStyleSheet(QSS)
    app.setProperty("dark",Theme.current_theme())
    return app

def main():
    DATA.mkdir(exist_ok=True)
    HOME.mkdir(exist_ok=True)
    app=make_app()
    lock=QLockFile(str(DATA/'desktop.lock'))
    lock.setStaleLockTime(0)
    import hashlib
    channel='DijiangPlayer-'+hashlib.sha256(str(ROOT).casefold().encode('utf8')).hexdigest()[:16]
    if not lock.tryLock(100):
        for _ in range(15):
            client=QLocalSocket()
            client.connectToServer(channel)
            if client.waitForConnected(150):
                client.disconnectFromServer()
                return 0
            import time
            time.sleep(.1)
        raise RuntimeError('无法唤起正在运行的播放器。')
    server=QLocalServer(app)
    server.setSocketOptions(QLocalServer.UserAccessOption)
    server.listen(channel)
    w=Player()
    def activate():
        while server.hasPendingConnections():
            server.nextPendingConnection().deleteLater()
        if w.isMinimized(): w.showNormal()
        w.raise_()
        w.activateWindow()
    server.newConnection.connect(activate)
    w.show()
    code=app.exec_()
    server.close()
    lock.unlock()
    return code

if __name__=='__main__': sys.exit(main())
