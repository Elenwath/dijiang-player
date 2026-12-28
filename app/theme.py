"""Windows app-mode tracking and the local player's control palette."""
import ctypes
import random
from PyQt5.QtCore import Qt,QTimer
from PyQt5.QtGui import QColor,QPalette
from PyQt5.QtWidgets import QApplication,QMessageBox
from desktop_ui import APP_NAME,icon,tone,WHITE,INK,YELLOW
from native_editor import apply_dialog_theme

class Theme:
    @staticmethod
    def current_theme():
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER,r'Software\Microsoft\Windows\CurrentVersion\Themes\Personalize') as key:
                return int(winreg.QueryValueEx(key,'AppsUseLightTheme')[0])==0
        except (OSError,ImportError,ValueError):
            return False

    def start_theme(self):
        self.is_dark=None
        self.autoTheme=QTimer(self,interval=1600)
        self.autoTheme.timeout.connect(self.sync_theme)
        self.sync_theme()
        self.autoTheme.start()

    def sync_theme(self):
        dark=self.current_theme()
        if dark!=self.is_dark: self.apply_theme(dark)

    def list_theme(self,w):
        bg=('#181818' if w.nav else '#1e1f21') if self.is_dark else ('#f4f5f6' if w.nav else 'white')
        w.setStyleSheet('QListWidget{background:'+bg+';border:0}')
        w.viewport().update()

    def update_like_icon(self):
        selected=self.song in self.state['favorites']
        color=tone('#956900',YELLOW) if selected else tone('#343c46',WHITE)
        self.like.setIcon(icon('heart',color,22,selected))

    def update_volume_icon(self):
        key='speaker' if self.volume and not self.muted else 'muted'
        self.mute.setIcon(icon(key,tone('#38434e','#c4c7c9'),19))

    def apply_deck_theme(self):
        """Restyle the shared right panel without resetting playback or a drag."""
        ink=tone(INK,WHITE)
        sub=tone('#465260','#c7cbd0')
        hover=tone('#dfe5ea','#3a3c3e')
        self.trackTitle.color=QColor(ink)
        self.trackArtist.color=QColor(sub)
        self.chapterBtn.setLayoutDirection(Qt.RightToLeft)
        self.chapterBtn.setIcon(icon('down',tone('#5a4100','#ffea74'),14))
        self.chapterBtn.setStyleSheet('QPushButton{background:'+tone('#fff1b4','#363223')+
            ';color:'+tone('#5a4100','#ffea74')+';border:0} QPushButton:hover{background:'+tone('#ffe471','#554823')+'}')
        for label in (self.bounds,self.total,self.codec,self.volLabel):
            label.setStyleSheet(f'background:transparent;color:{sub}')
        self.elapsed.setStyleSheet('background:transparent;color:'+tone('#805800','#ffe446'))
        for button,key in ((self.back,'prev'),(self.next,'next'),(self.cueButton,'edit'),
                           (self.like,None),(self.mute,None)):
            if key: button.setIcon(icon(key,ink,button.iconSize().width()))
            button.setStyleSheet(f'QPushButton{{border:0;background:transparent;color:{ink};padding:0}}'
                                 f'QPushButton:hover{{background:{hover}}}'
                                 'QPushButton:disabled{color:#91969d}')
        self.update_like_icon()
        self.update_volume_icon()
        fg=tone('#594300','#ffed42')
        bg=tone('#fff5ba','#373830')
        border=tone('#ba941e','#797861')
        hot=tone('#ffe66d','#52533f')
        self.scope.setStyleSheet(f'QPushButton{{border:1px solid {border};color:{fg};'
                                 f'background:{bg};font-size:12px}}QPushButton:hover{{background:{hot}}}')
        for control in (self.deck,self.deckTitle,self.modeBtn,self.queueBtn,self.seekbar,
                        self.level,self.platter):
            control.update()

    def apply_theme(self,dark):
        app=QApplication.instance()
        self.is_dark=dark
        app.setProperty('dark',dark)
        bg='#181818' if dark else '#f4f5f6'
        base='#1e1f21' if dark else '#ffffff'
        grey='#aeb5c0' if dark else '#626c79'
        text='#eeeeee' if dark else '#111827'
        accent='#ffeb00' if dark else '#ffdb00'
        border='#313437' if dark else '#dce0e4'
        hover='#37383b' if dark else '#e0e4e9'
        button='#28292b' if dark else '#e9edf1'
        palette=app.style().standardPalette()
        for role,col in ((QPalette.Base,base),(QPalette.Text,text),(QPalette.Window,bg),
                         (QPalette.WindowText,text),(QPalette.Button,button),(QPalette.ButtonText,text),
                         (QPalette.Highlight,accent),(QPalette.HighlightedText,'#141414')):
            palette.setColor(role,QColor(col))
        app.setPalette(palette)
        if not hasattr(self,'startQss'): self.startQss=app.styleSheet()
        app.setStyleSheet(self.startQss+f'''
        QMenu{{background:{base};color:{text};border:1px solid {border}}}
        QMenu::item:checked{{background:#ffeb00;color:#111}}
        QMenu::item:selected{{background:{hover};color:{text}}}
        QScrollBar::handle:vertical{{background:{'#54575c' if dark else '#c5cbd0'};min-height:30px;border-radius:2px}}
        ''')
        self.header.apply_theme()
        self.universe.apply_theme()
        self.apply_deck_theme()
        self.header.themeButton.setToolTip('跟随 Windows 应用主题（'+('深色' if dark else '浅色')+'）')
        self.sidebar.setStyleSheet('QFrame#side{background:'+bg+';border-right:1px solid '+border+'}')
        self.sheet.setStyleSheet('QFrame#table{background:'+base+';border:1px solid '+border+'}')
        self.empty.setStyleSheet('color:'+grey+';background:'+base)
        self.trackStat.setStyleSheet('color:'+bg+';background:'+text)
        self.stats.color=QColor(grey)
        self.crumb.color=QColor(grey)
        self.list_theme(self.rows)
        self.list_theme(self.navlists)
        for b,k in [(self.rescan,'refresh'),(self.create,'plus'),(self.sorter,'sort'),
                    (self.editBtn,'edit'),(self.newlist,'plus'),(self.cancel,None)]:
            if k: b.setIcon(icon(k,grey,b.iconSize().width()))
            filled=b in (self.editBtn,self.newlist,self.cancel)
            color=text if filled else grey
            fill=button if filled else 'transparent'
            padding='0 11px' if filled else '0 2px'
            b.setStyleSheet(f'QPushButton{{background:{fill};color:{color};border:0;padding:{padding}}}QPushButton:hover{{background:{hover}}}')
        for child in self.findChildren(type(self.title)): child.update()
        for child in self.railbuttons: child.apply_theme()
        for window in app.topLevelWidgets():
            apply_dialog_theme(window)
        if app.platformName()=='windows':
            try:
                mode=ctypes.c_int(int(dark))
                ctypes.windll.dwmapi.DwmSetWindowAttribute(ctypes.c_void_p(int(self.winId())),20,ctypes.byref(mode),4)
            except (OSError,AttributeError): pass
        self.update()
        self.columns.update()
        self.navlists.viewport().update()
        self.rows.viewport().update()

    def theme_info(self):
        self.sync_theme()
        self.notice('已跟随 Windows 应用主题  /  '+('深色' if self.is_dark else '浅色'))

    def random_song(self):
        if not self.display or self.preorder: return
        choices=[t['id'] for t in self.display if t['id']!=self.song]
        self.switch_mode('shuffle')
        self.play_view(random.choice(choices) if choices else None,explicit=False)

    def shortcuts_help(self):
        QMessageBox.information(self,'使用帮助 · '+APP_NAME,
            '空格　播放或暂停     /　搜索歌曲\n'
            '← / →　后退或前进 5 秒\nShift + ← / →　上一首或下一首\n\n'
            'Ctrl + N　新建歌单\nCtrl + R　调整顺序，可上下拖动歌单或歌曲\n'
            'Ctrl + S　保存顺序     Esc　取消调整\n\n'
            'Ctrl + M　切换小窗。点击小源石播放或暂停，双击曲名恢复。\n'
            'Ctrl + G　切换内化宇宙。左键拖动旋转，中键拖动平移，滚轮缩放。\n'
            '点击源石播放，右键编辑标签。双击空白处恢复全景。\n'
            '游走时会偏向你上次主动点选的曲群。温度越高，越容易跨组，刚离开的曲群会暂时降权。\n'
            '自动选曲会避开最近播过的五首，曲目较少时先轮完一遍。\n\n'
            '小白点是乐章起点。点击跳转，拖动保存，Ctrl + 滚轮微调，右键恢复自动位置。\n'
            '进度条上方的两个黄色标记圈出演奏段。拖动后自动保存，'
            '按住 Ctrl 滚动鼠标滚轮可微调 0.1 秒。「微调」可以试听和重新检测。\n'
            '点击「演奏段」可切换到「播放整首」。标记只影响播放，不会改动原文件。\n\n'
            '播放器跟随 Windows 的应用主题。')
