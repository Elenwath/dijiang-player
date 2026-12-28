"""Native, free-form song labels. The caller persists accepted changes."""
from collections import Counter
import re
from unicodedata import normalize

from PyQt5.QtCore import QEvent, QRect, QSize, Qt, QStringListModel, pyqtSignal
from PyQt5.QtGui import QColor, QKeySequence, QLinearGradient, QPainter, QPalette
from PyQt5.QtWidgets import (QCompleter, QDialog, QFrame, QLabel, QLineEdit, QPushButton,
                             QScrollArea, QShortcut, QSizePolicy, QWidget)

from desktop_ui import APP_NAME, box, contours, dark, duration, font, icon, stripe, tone


_SEPARATOR = re.compile(r'[,，;；、\n]')


def _key(s):
    return normalize('NFKC', s.strip()).casefold()


def _distinct(words):
    unique = {}
    for word in words:
        if isinstance(word,str) and word.strip():
            unique.setdefault(_key(word),word.strip())
    return list(unique.values())


def _history(records):
    counts = Counter()
    spelling = {}
    for item in records.values():
        for word in _distinct(item.get('labels') or []):
            key = _key(word)
            counts[key] += 1
            spelling.setdefault(key,word)
    return [spelling[k] for k,_ in counts.most_common()]


def _caption(text,size=13,bold=False,name='caption',mono=False):
    w=QLabel(text)
    w.setTextFormat(Qt.PlainText)
    w.setObjectName(name)
    w.setFont(font(size,bold,'Consolas' if mono else 'Microsoft YaHei UI'))
    return w


def _action(text,name,width,height=35):
    b=QPushButton(text)
    b.setObjectName(name)
    b.setAutoDefault(False)
    b.setCursor(Qt.PointingHandCursor)
    b.setFixedSize(width,height)
    b.setFont(font(13,name=='save'))
    return b


class _Head(QWidget):
    def __init__(self,parent,record,small):
        super().__init__()
        self.setFixedHeight(78 if small else 88)
        top=box(self,padding=(22,5,21,1),gap=14)
        cover=QLabel()
        cover.setFixedSize(58,58)
        cover.setPixmap(parent.player.cover(record['id'],58))
        top.addWidget(cover)
        words=box(None,True,gap=1)
        words.addStretch()
        eyebrow=box(None,gap=9)
        eyebrow.addWidget(_caption('曲目标签',13,True,'accentText'))
        eyebrow.addWidget(_caption('/   TRACK TAGS',12,True,'muted',True))
        eyebrow.addStretch()
        words.addLayout(eyebrow)
        self.name=_caption('',19,True,'trackName')
        self.full_title=record['title']
        self.name.setToolTip(self.full_title)
        self.name.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Fixed)
        words.addWidget(self.name)
        words.addStretch()
        top.addLayout(words,1)
        top.addWidget(_caption(duration(record['duration']),15,True,'muted',True))
        state=_caption('已确认' if record.get('confirmed') else '待确认',12,True,'status')
        state.setFixedSize(63,24)
        state.setAlignment(Qt.AlignCenter)
        top.addWidget(state)

    def resizeEvent(self,e):
        super().resizeEvent(e)
        self.name.setText(self.name.fontMetrics().elidedText(self.full_title,Qt.ElideRight,self.name.width()-2))

    def paintEvent(self,e):
        p=QPainter(self)
        w,h=self.width(),self.height()
        base=QColor(tone('#ecf0f1','#25282c'))
        p.fillRect(self.rect(),base)
        p.setOpacity(.25 if dark() else .16)
        p.drawPixmap(QRect(w-525,0,525,h),contours(),QRect(750,65,525,h))
        p.setOpacity(1)
        fade=QLinearGradient(w-525,0,w-120,0)
        fade.setColorAt(0,base)
        clear=QColor(base)
        clear.setAlpha(0)
        fade.setColorAt(1,clear)
        p.fillRect(w-525,0,525,h,fade)
        for x,length,color in ((0,int(w*.27),'#eb00b8'),(int(w*.27),int(w*.55),'#ffe000'),
                               (int(w*.27)+int(w*.55),w,'#00c1af')):
            p.fillRect(x,0,length,3,QColor(color))
        p.fillRect(0,h-1,w,1,QColor(tone('#d0d6dc','#393d41')))
        stripe(p,w-72,h-10,tone('#adb6bd','#4f555d'),51,5)


class _Chips(QScrollArea):
    """A wrapping list of native buttons with the original text in each tooltip."""
    picked=pyqtSignal(str)

    def __init__(self,selected):
        super().__init__()
        self.selected=selected
        self.setObjectName('selected' if selected else 'choices')
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.NoFrame)
        self.viewport().setObjectName('chipViewport')
        self.body=QWidget()
        self.body.setObjectName('chipBody')
        self.buttons={}
        self.empty=_caption('还没有标签' if selected else '暂无其他常用标签',13,False,'muted')
        self.empty.setParent(self.body)
        self.setWidget(self.body)
        self.setMinimumHeight(84)
        self.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Expanding)

    def present(self,labels):
        for b in self.buttons.values():
            b.hide()
            b.deleteLater()
        self.buttons={}
        self.empty.setVisible(not labels)
        for word in labels:
            b=QPushButton(self.body)
            b.setAutoDefault(False)
            b.setFont(font(13,self.selected))
            b.setObjectName('selectedTag' if self.selected else 'candidateTag')
            b.setToolTip(('移除 ' if self.selected else '添加 ')+word)
            b.setAccessibleName(b.toolTip())
            b.setCursor(Qt.PointingHandCursor)
            b.clicked.connect(lambda _,s=word:self.picked.emit(s))
            self.buttons[word]=b
            b.show()
        self._arrange()

    def resizeEvent(self,e):
        super().resizeEvent(e)
        if hasattr(self,'body'):
            self._arrange()

    def _arrange(self):
        pad=10 if self.selected else 1
        col=pad
        row=pad
        edge=max(32,self.viewport().width()-pad)
        self.empty.setGeometry(pad+4,pad,edge-pad,30)
        for word,b in self.buttons.items():
            fm=b.fontMetrics()
            suffix='   ×' if self.selected else ''
            prefix='' if self.selected else '＋ '
            width=min(edge-pad, fm.horizontalAdvance(prefix+word+suffix)+25)
            if col>pad and col+width>edge:
                row+=37
                col=pad
            elided=fm.elidedText(word,Qt.ElideRight,max(0,width-fm.horizontalAdvance(prefix+suffix)-20))
            b.setText((prefix+elided+suffix).replace('&','&&'))
            b.setGeometry(col,row,width,30)
            col+=width+8
        self.body.setMinimumHeight(row+30+pad)


class ClassificationDialog(QDialog):
    def __init__(self,parent,record,records):
        super().__init__(parent)
        self.setWindowTitle('编辑标签 · '+APP_NAME)
        self.setWindowFlag(Qt.WindowContextHelpButtonHint,False)
        self.setObjectName('classification')
        self.confirmed=bool(record.get('confirmed'))
        self.suggestions=_distinct(record.get('suggestions') or [])
        self.labels=_distinct(record.get('labels',self.suggestions) or [])
        self.history=_distinct(_history(records)+self.suggestions+self.labels)
        self._dark=None
        small=parent.height()<660 or self.screen().availableGeometry().height()<690
        self.setMinimumSize(566,444)
        self.resize(min(756,max(590,parent.width()-132)),473 if small else 526)
        layout=box(self,True)
        self.head=_Head(parent,record,small)
        layout.addWidget(self.head)
        area=box(None,True,(22,10 if small else 17,22,12 if small else 18),9 if small else 11)
        layout.addLayout(area,1)
        title=box(None,gap=9)
        title.addWidget(_caption('当前标签',15,True))
        self.count=_caption('',13,True,'accentText',True)
        title.addWidget(self.count)
        title.addStretch()
        self.reset_btn=_action(' 还原自动建议','reset',122,28)
        self.reset_btn.clicked.connect(self.restore)
        title.addWidget(self.reset_btn)
        area.addLayout(title)
        self.selected=_Chips(True)
        self.selected.picked.connect(self.remove)
        area.addWidget(self.selected,10)
        line=box(None,gap=8)
        self.edit=QLineEdit()
        self.edit.setAccessibleName('输入标签')
        self.edit.setFont(font(14))
        self.edit.setFixedHeight(38)
        self.edit.setPlaceholderText('搜索或新建标签…')
        self.edit.setToolTip('回车或逗号添加标签')
        self.search_action=self.edit.addAction(icon('search'),QLineEdit.LeadingPosition)
        self.history_action=self.edit.addAction(icon('down'),QLineEdit.TrailingPosition)
        self.history_action.setToolTip('展开已有标签')
        self.history_action.triggered.connect(self.show_history)
        self.search_action.triggered.connect(self.show_history)
        self.words=QStringListModel(self)
        self.completion=QCompleter(self.words,self.edit)
        self.completion.setFilterMode(Qt.MatchContains)
        self.completion.setCaseSensitivity(Qt.CaseInsensitive)
        self.completion.setMaxVisibleItems(6)
        self.completion.popup().setFont(font(13))
        self.edit.setCompleter(self.completion)
        # QLineEdit installs its own completion slot when it first gains focus.
        # Consume the resulting text after that slot, regardless of connection order.
        self.completion.activated[str].connect(self._complete,Qt.QueuedConnection)
        self.edit.textChanged.connect(self._typed)
        self.edit.returnPressed.connect(self.add_text)
        self.edit.installEventFilter(self)
        line.addWidget(self.edit,1)
        self.add_btn=_action(' 添加','addTag',88,38)
        self.add_btn.clicked.connect(self.add_text)
        line.addWidget(self.add_btn)
        area.addLayout(line)
        area.addSpacing(3)
        sub=box(None,gap=9)
        sub.addWidget(_caption('常用标签',15,True))
        sub.addWidget(_caption(' /  QUICK ADD',11,True,'muted',True))
        sub.addStretch()
        area.addLayout(sub)
        self.options=_Chips(False)
        self.options.picked.connect(self.add_word)
        area.addWidget(self.options,9)
        self.footer=QFrame()
        self.footer.setObjectName('footer')
        footer=box(self.footer,padding=(18,10 if small else 13,22,11 if small else 14),gap=10)
        self.return_btn=_action('退回待分类区','return',111)
        self.return_btn.setVisible(self.confirmed)
        self.return_btn.setToolTip('保留当前标签，移回待分类区')
        self.return_btn.clicked.connect(self.return_pending)
        footer.addWidget(self.return_btn)
        footer.addStretch()
        self.cancel_btn=_action('取消','cancel',82)
        self.cancel_btn.clicked.connect(self.reject)
        footer.addWidget(self.cancel_btn)
        self.save_btn=_action(' 保存标签' if self.confirmed else ' 确认标签','save',126)
        self.save_btn.setToolTip('保存标签  Ctrl+Enter')
        self.save_btn.clicked.connect(self.accept)
        footer.addWidget(self.save_btn)
        layout.addWidget(self.footer)
        QShortcut(QKeySequence('Ctrl+Return'),self).activated.connect(self.accept)
        self._apply_theme()
        self._refresh()
        self.edit.setFocus()

    def _refresh(self):
        self.count.setText(f'{len(self.labels):02d}')
        self.selected.present(self.labels)
        used={_key(s) for s in self.labels}
        available=[s for s in self.history if _key(s) not in used]
        self.options.present(available[:24])
        self.words.setStringList(available)
        self.history_action.setVisible(bool(available))
        self.reset_btn.setEnabled(self.labels!=self.suggestions or bool(self.edit.text().strip()))
        self.add_btn.setEnabled(bool(self.edit.text().strip()))
        self.save_btn.setEnabled(bool(self.labels or self.edit.text().strip()))

    def eventFilter(self,watched,event):
        if watched is self.edit and event.type()==QEvent.KeyPress:
            if event.key()==Qt.Key_Backspace and not self.edit.text() and self.labels:
                self.remove(self.labels[-1])
                return True
        return super().eventFilter(watched,event)

    def show_history(self):
        self.edit.setFocus()
        if self.words.rowCount():
            self.completion.setCompletionPrefix('')
            self.completion.complete()

    def _typed(self,text):
        parts=_SEPARATOR.split(text)
        if len(parts)>1:
            self.edit.setText(parts[-1].lstrip())
            self._extend(parts[:-1])
        else:
            self.add_btn.setEnabled(bool(text.strip()))
            self.save_btn.setEnabled(bool(self.labels or text.strip()))
            self.reset_btn.setEnabled(self.labels!=self.suggestions or bool(text.strip()))

    def _extend(self,parts):
        updated=_distinct(self.labels+parts)
        if updated!=self.labels:
            self.labels=updated
            self._refresh()
            if updated:
                self.selected.ensureWidgetVisible(self.selected.buttons[updated[-1]],4,4)

    def _complete(self,word):
        if self.edit.text()==word:
            self.edit.clear()
        self._extend([word])

    def add_word(self,word):
        self._extend([word])
        self.edit.setFocus()

    def add_text(self):
        text=self.edit.text()
        self.edit.clear()
        self._extend(_SEPARATOR.split(text))
        self.edit.setFocus()

    def remove(self,word):
        if word in self.labels:
            self.labels.remove(word)
            self._refresh()
            self.edit.setFocus()

    def restore(self):
        self.edit.clear()
        self.labels=list(self.suggestions)
        self._refresh()
        self.edit.setFocus()

    def accept(self):
        self.add_text()
        if not self.labels:
            self.edit.setFocus()
            return
        self.confirmed=True
        super().accept()

    def return_pending(self):
        self.add_text()
        self.confirmed=False
        super().accept()

    def changeEvent(self,event):
        super().changeEvent(event)
        if event.type()==QEvent.PaletteChange and hasattr(self,'save_btn') and self._dark!=dark():
            self._apply_theme()

    def _apply_theme(self):
        self._dark=dark()
        bg=tone('#f6f7f8','#191b1d')
        fg=tone('#171e28','#f2f3f4')
        muted=tone('#505b69','#b1b7c2')
        faint=tone('#69747e','#959ca5')
        border=tone('#cbd1d7','#393d43')
        input_bg=tone('#ffffff','#24272b')
        accent=tone('#825600','#ffea00')
        focus=tone('#aa7f00','#ffdf00')
        active=tone('#fff6bc','#38341d')
        edge=tone('#e1c94c','#796e26')
        choice=tone('#e8edf0','#292c30')
        hover=tone('#e0e5ea','#34383e')
        footer=tone('#edf0f2','#1f2124')
        self.setStyleSheet(f'''
            QDialog#classification {{background:{bg}}}
            QLabel {{color:{fg}; background:transparent}}
            QLabel#muted {{color:{muted}}}
            QLabel#accentText {{color:{accent}}}
            QLabel#status {{color:#17191b;background:#ffe400}}
            QFrame#footer {{background:{footer};border-top:1px solid {border}}}
            QScrollArea#selected {{background:{input_bg};border:1px solid {border}}}
            QScrollArea#choices {{background:{bg};border:none}}
            QWidget#chipViewport,QWidget#chipBody {{background:transparent}}
            QLineEdit {{color:{fg};background:{input_bg};border:1px solid {border};
                        padding:1px 5px;selection-color:#17191b;selection-background-color:#ffe100}}
            QLineEdit:focus {{border:1px solid {focus};border-left:3px solid {focus};padding-left:3px}}
            QPushButton {{color:{muted};background:transparent;border:none}}
            QPushButton:hover,QPushButton:focus {{color:{fg};background:{hover}}}
            QPushButton:disabled {{color:{faint}}}
            QPushButton#selectedTag {{background:{active};color:{fg};border:1px solid {edge}}}
            QPushButton#selectedTag:hover,QPushButton#selectedTag:focus {{border-color:{accent};color:{accent}}}
            QPushButton#candidateTag {{background:{choice};color:{muted};border:1px solid {border}}}
            QPushButton#candidateTag:hover,QPushButton#candidateTag:focus {{color:{fg};border-color:{focus}}}
            QPushButton#cancel,QPushButton#addTag {{border:1px solid {border};color:{fg}}}
            QPushButton#addTag:enabled {{background:{choice};color:{fg}}}
            QPushButton#addTag:hover:enabled {{border-color:{focus}}}
            QPushButton#addTag:disabled {{color:{faint}}}
            QPushButton#save {{color:#17191b;background:#ffea00}}
            QPushButton#save:hover,QPushButton#save:focus {{background:#ffda00}}
        ''')
        self.save_btn.setIcon(icon('check','#17191b',17))
        self.reset_btn.setIcon(icon('refresh',muted,15))
        self.add_btn.setIcon(icon('plus',fg,16))
        self.search_action.setIcon(icon('search',muted,16))
        self.history_action.setIcon(icon('down',muted,16))
        palette=self.edit.palette()
        palette.setColor(QPalette.PlaceholderText,QColor(faint))
        self.edit.setPalette(palette)
        self.completion.popup().setStyleSheet(f'''
            QListView {{background:{input_bg};color:{fg};border:1px solid {border}}}
            QListView::item {{padding:6px 9px}}
            QListView::item:selected {{background:#ffe400;color:#18191d}}
        ''')
        self.head.update()
