"""Native playlist dialogs. Changes stay in memory until accepted by the caller."""
from string import Template
from unicodedata import normalize

from PyQt5.QtCore import QAbstractListModel, QModelIndex, QPoint, QRect, QSize, Qt
from PyQt5.QtGui import QColor, QFont, QFontMetrics, QPainter, QPalette, QPen, QPolygon
from PyQt5.QtWidgets import (
    QAbstractItemView, QApplication, QDialog, QFrame, QHBoxLayout, QLabel,
    QLineEdit, QListView, QListWidget, QListWidgetItem, QPushButton, QStyle,
    QStyledItemDelegate, QVBoxLayout, QWidget,
)


def _key(value):
    return normalize('NFKC', value.strip()).casefold()


def _font(size, bold=False):
    f = QFont('Microsoft YaHei UI')
    f.setPixelSize(size)
    f.setBold(bold)
    return f


def _button(text, handler, role='plain'):
    b = QPushButton(text)
    b.setObjectName(role)
    b.setAutoDefault(False)
    b.setCursor(Qt.PointingHandCursor)
    b.clicked.connect(handler)
    return b


def _label(text, name=''):
    l = QLabel(text)
    l.setTextFormat(Qt.PlainText)
    l.setObjectName(name)
    return l


_LIGHT = dict(
    canvas='#f4f5f6', panel='#ffffff', control='#e8ecf0', ink='#121a2a', sub='#576476',
    edge='#cbd1da', line='#dee3e8', frame='#939dab', disabled='#778395',
    hover='#e1e6eb', selected='#fff6c9', yellow='#f5d000', action='#a03827',
    arrow='#182339', quiet='#9a9e9d', active='#222934', accent='#151920',
    magenta='#ed00bc', aqua='#00bdb8', warm='#ffdf21', active_text='#f3d30a',
)
_DARK = dict(
    canvas='#191919', panel='#202020', control='#282a2c', ink='#eeeeef', sub='#b5bbc3',
    edge='#3e4248', line='#303338', frame='#55575a', disabled='#959a9f',
    hover='#323439', selected='#37341d', yellow='#d9c000', action='#ff9682',
    arrow='#eeeff2', quiet='#858477', active='#3b3617', accent='#eed609',
    magenta='#d906b3', aqua='#009e9c', warm='#f4d900', active_text='#f5dc00',
)


def _colors():
    return _DARK if QApplication.instance().property('dark') else _LIGHT


_STYLE = """
QDialog#PlaylistWindow { background:$canvas; border:1px solid $frame; }
QDialog#PlaylistWindow QWidget { font-family:"Microsoft YaHei UI"; font-size:13px; color:$ink; }
QDialog#PlaylistWindow QLabel { background:transparent; border:none; }
QDialog#PlaylistWindow QFrame#top { background:$canvas; border:none; border-bottom:1px solid $edge; }
QDialog#PlaylistWindow QLabel#title { font-size:19px; font-weight:bold; }
QDialog#PlaylistWindow QLabel#tag { background:$control; color:$sub; font:bold 11px "Consolas"; padding:2px 6px; }
QDialog#PlaylistWindow QLabel#heavy { font-weight:bold; }
QDialog#PlaylistWindow QLabel#song { font-size:15px; font-weight:bold; }
QDialog#PlaylistWindow QLabel#sub { font-size:12px; color:$sub; }
QDialog#PlaylistWindow QLabel#error { color:$action; }
QDialog#PlaylistWindow QLineEdit { padding:0 11px; height:36px; border:1px solid $edge;
   background:$panel; selection-color:#101213; selection-background-color:$yellow; }
QDialog#PlaylistWindow QLineEdit#name { font-size:14px; }
QDialog#PlaylistWindow QLineEdit:focus { border:1px solid $sub; }
QDialog#PlaylistWindow QFrame#bottom { background:$canvas; border:none; border-top:1px solid $edge; }
QDialog#PlaylistWindow QPushButton { background:$control; font-size:14px; font-weight:bold;
   border:1px solid $edge; padding:0 16px; height:36px; }
QDialog#PlaylistWindow QPushButton:focus, QDialog#PlaylistWindow QPushButton:hover {
   border:1px solid $sub; background:$hover; }
QDialog#PlaylistWindow QPushButton#primary { background:$yellow; border:none; color:#111621; }
QDialog#PlaylistWindow QPushButton#primary:hover, QDialog#PlaylistWindow QPushButton#primary:focus { background:$warm; }
QDialog#PlaylistWindow QPushButton#danger, QDialog#PlaylistWindow QPushButton#link {
   background:transparent; color:$sub; font-size:13px; font-weight:normal; border:none; height:25px; padding:0 3px; }
QDialog#PlaylistWindow QPushButton#danger { color:$action; }
QDialog#PlaylistWindow QPushButton#danger:hover, QDialog#PlaylistWindow QPushButton#link:hover { background:$hover; }
QDialog#PlaylistWindow QPushButton#close { font:22px "Segoe UI"; border:none; background:transparent; color:$sub; padding:0; }
QDialog#PlaylistWindow QPushButton#close:hover { background:$hover; color:$ink; }
QDialog#PlaylistWindow QListView { background:$panel; border:0; outline:0; }
QDialog#PlaylistWindow QListWidget::item { height:44px; padding:0 10px; border-bottom:1px solid $line; }
QDialog#PlaylistWindow QListWidget::item:hover, QDialog#PlaylistWindow QListWidget::item:selected { color:$accent; background:$selected; }
QDialog#PlaylistWindow QListWidget::item:disabled { color:$disabled; background:$panel; }
QDialog#PlaylistWindow QScrollBar:vertical { width:6px; background:$control; margin:0; }
QDialog#PlaylistWindow QScrollBar::handle:vertical { background:$frame; min-height:30px; }
QDialog#PlaylistWindow QScrollBar::add-line:vertical, QDialog#PlaylistWindow QScrollBar::sub-line:vertical { height:0; }
"""


def apply_dialog_theme(dialog):
    """Refresh the visible dialog in place, including its custom-painted rows."""
    if not isinstance(dialog, _Dialog):
        return
    colors = _colors()
    dialog.setStyleSheet(Template(_STYLE + dialog.extra_css).substitute(colors))
    for edit in dialog.findChildren(QLineEdit):
        palette = edit.palette()
        palette.setColor(QPalette.PlaceholderText, QColor(colors['sub']))
        edit.setPalette(palette)
    for view in dialog.findChildren(QListView):
        view.viewport().update()
    if hasattr(dialog, 'update_theme_icons'):
        dialog.update_theme_icons()
    dialog.update()


class _Header(QFrame):
    anchor = None

    def paintEvent(self, event):
        super().paintEvent(event)
        p = QPainter(self)
        c = _colors()
        w = self.width()
        first, second = round(w * .35), round(w * .82)
        p.fillRect(0, 0, first, 3, QColor(c['magenta']))
        p.fillRect(first, 0, second-first, 3, QColor(c['yellow']))
        p.fillRect(second, 0, w-second, 3, QColor(c['aqua']))
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(c['yellow']))
        p.drawPolygon(QPolygon([QPoint(21,29),QPoint(26,24),QPoint(31,29),QPoint(26,34)]))

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.anchor = event.globalPos() - self.window().pos()

    def mouseMoveEvent(self, event):
        if self.anchor is not None and event.buttons() & Qt.LeftButton:
            self.window().move(event.globalPos() - self.anchor)

    def mouseReleaseEvent(self, event):
        self.anchor = None


class _Dialog(QDialog):
    extra_css = ''

    def __init__(self, parent, title, width, height):
        super().__init__(parent, Qt.Dialog | Qt.FramelessWindowHint)
        self.setObjectName('PlaylistWindow')
        self.setWindowTitle(title)
        self.setStyleSheet(Template(_STYLE + self.extra_css).substitute(_colors()))
        self.setModal(True)
        screen = (parent.screen() if parent else QApplication.primaryScreen()).availableGeometry()
        self.resize(min(width, screen.width() - 24), min(height, screen.height() - 24))
        box = QVBoxLayout(self)
        box.setContentsMargins(1, 1, 1, 1)
        box.setSpacing(0)
        head = _Header()
        head.setObjectName('top')
        head.setFixedHeight(56)
        bar = QHBoxLayout(head)
        bar.setContentsMargins(39, 3, 14, 0)
        bar.setSpacing(10)
        bar.addWidget(_label(title, 'title'))
        tag = getattr(self, 'badge', 'PLAYBACK' if self.extra_css else 'PLAYLIST')
        bar.addWidget(_label(tag, 'tag'), 0, Qt.AlignVCenter)
        bar.addStretch()
        close = _button('×', self.reject, 'close')
        close.setAccessibleName('关闭')
        close.setFixedSize(32, 32)
        bar.addWidget(close)
        box.addWidget(head)
        self.body = QVBoxLayout()
        self.body.setSpacing(9)
        self.body.setContentsMargins(22, 16, 22, 12)
        box.addLayout(self.body, 1)

    def showEvent(self, event):
        apply_dialog_theme(self)
        super().showEvent(event)

    def footer(self, action, handler, delete=None):
        bottom = QFrame()
        bottom.setObjectName('bottom')
        row = QHBoxLayout(bottom)
        row.setContentsMargins(22, 13, 22, 16)
        row.setSpacing(12)
        if delete:
            self.deleteButton = _button('删除歌单', delete, 'danger')
            row.addWidget(self.deleteButton)
        row.addStretch()
        cancel = _button('取消', self.reject)
        row.addWidget(cancel)
        self.submitButton = _button(action, handler, 'primary')
        row.addWidget(self.submitButton)
        self.layout().addWidget(bottom)
        return cancel


class RenameDialog(_Dialog):
    """One editable display title. The original stays available for comparison."""
    badge = 'TRACK'

    def __init__(self, parent, track, save):
        super().__init__(parent, '重命名歌曲', 488, 246)
        self.save = save
        self.original = track['original_title']
        line = QHBoxLayout()
        text = _label('原名  ' + QFontMetrics(_font(12)).elidedText(
            self.original, Qt.ElideMiddle, 302), 'sub')
        text.setToolTip(self.original)
        line.addWidget(text, 1)
        self.restore = _button('恢复原名', self._restore, 'link')
        line.addWidget(self.restore)
        self.body.addLayout(line)
        self.name = QLineEdit(track['title'])
        self.name.setObjectName('name')
        self.name.setAccessibleName('歌曲名称')
        self.name.setFixedHeight(40)
        self.name.setClearButtonEnabled(True)
        self.body.addWidget(self.name)
        self.hint = _label('', 'sub')
        self.body.addWidget(self.hint)
        self.footer('保存', self._save)
        self.name.textChanged.connect(self._changed)
        self.name.returnPressed.connect(self._save)
        self._changed()
        self.name.setFocus()
        self.name.selectAll()

    def _changed(self):
        value = self.name.text().strip()
        self.restore.setVisible(value != self.original)
        self.submitButton.setEnabled(bool(value))
        self.hint.setText('' if value else '请输入歌曲名称。')
        self.hint.setVisible(not value)

    def _restore(self):
        self.name.setText(self.original)
        self.name.setFocus()
        self.name.selectAll()

    def _save(self):
        if not self.name.text().strip():
            self.name.setFocus()
            return
        try:
            self.save(self.name.text().strip())
        except ValueError as exc:
            self.hint.setText(str(exc))
            self.hint.show()
            self.name.setFocus()
            return
        self.accept()


class _Rows(QAbstractListModel):
    def __init__(self, editor):
        super().__init__(editor)
        self.editor = editor
        self.ids = []
        self.order = {}

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.ids)

    def data(self, index, role):
        if not index.isValid() or not 0 <= index.row() < len(self.ids):
            return None
        uid = self.ids[index.row()]
        t = self.editor.tracks.get(uid)
        if role == Qt.ToolTipRole:
            return t['filename'] if t else '文件暂时不可用，保留勾选即可保留它在歌单中的位置。'
        if role in (Qt.DisplayRole, Qt.AccessibleTextRole):
            return t['title'] if t else '文件暂时不可用'
        if role == Qt.CheckStateRole:
            return Qt.Checked if uid in self.order else Qt.Unchecked

    def refresh(self, filter_text):
        self.beginResetModel()
        self.order = {uid: n for n, uid in enumerate(self.editor.selected)}
        ids = self.editor.selected + [k for k in self.editor.tracks if k not in self.order]
        self.ids = [k for k in ids if filter_text in self.editor.keys.get(k, '')]
        self.endResetModel()


class _SongDelegate(QStyledItemDelegate):
    def sizeHint(self, option, index):
        return QSize(0, 57)

    def paint(self, painter, option, index):
        model = index.model()
        editor = model.editor
        uid = model.ids[index.row()]
        song = editor.tracks.get(uid)
        n = model.order.get(uid)
        hover = option.state & (QStyle.State_MouseOver | QStyle.State_HasFocus)
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing)
        painter.translate(option.rect.topLeft())
        w, h = option.rect.width(), option.rect.height()
        c = _colors()
        painter.fillRect(0, 0, w, h, QColor(c['hover' if hover else 'selected' if n is not None else 'panel']))
        painter.fillRect(0, h-1, w, 1, QColor(c['line']))
        painter.fillRect(8, 20, 17, 17, QColor(c['yellow' if n is not None else 'disabled']))
        if n is not None:
            painter.setPen(QPen(QColor('#151617'), 1.7))
            painter.drawPolyline(QPolygon([QPoint(11, 28), QPoint(15, 32), QPoint(22, 24)]))
        else:
            painter.fillRect(9, 21, 15, 15, QColor(c['panel']))
        if song:
            painter.drawPixmap(QRect(36, 10, 36, 36), editor.cover(uid, 36))
        else:
            painter.fillRect(36, 10, 36, 36, QColor(c['edge']))
        end = w - (106 if n is not None else 10)
        for y, value, size, color in [
            (7, song['title'] if song else '文件暂时不可用', 14, c['ink']),
            (29, (song.get('artist') or song['filename']) if song else '保留勾选可保留原位置', 12, c['sub']),
        ]:
            painter.setFont(_font(size, size == 14))
            painter.setPen(QColor(color))
            text = painter.fontMetrics().elidedText(value, Qt.ElideRight, end-82)
            painter.drawText(QRect(82, y, end-82, 21), Qt.AlignLeft | Qt.AlignVCenter, text)
        if n is not None:
            painter.setPen(QColor(c['sub']))
            painter.setFont(_font(12))
            painter.drawText(QRect(w-105, 0, 36, h), Qt.AlignCenter, f'{n+1:02d}')
            for x, delta in ((w-50, -1), (w-18, 1)):
                enabled = 0 <= n+delta < len(model.order)
                painter.setPen(QPen(QColor(c['arrow' if enabled else 'quiet']), 1.65))
                y = h//2
                painter.drawPolyline(QPolygon([QPoint(x-5, y-2*delta), QPoint(x, y+3*delta),
                                               QPoint(x+5, y-2*delta)]))
        painter.restore()


class _Picker(QListView):
    def __init__(self, editor):
        super().__init__(editor)
        self.setAccessibleName('勾选歌曲，使用 Ctrl 加上、下方向键调整播放顺序')
        self.setMouseTracking(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setUniformItemSizes(True)
        self.setSelectionMode(QAbstractItemView.NoSelection)
        self.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setModel(_Rows(editor))
        self.setItemDelegate(_SongDelegate(self))
        self.clicked.connect(self._click)

    def _click(self, index):
        if not index.isValid():
            return
        model = self.model()
        uid = model.ids[index.row()]
        x = self.visualRect(index).right() - self.click_pos
        direction = (1 if x < 34 else -1) if uid in model.order and x < 66 else 0
        model.editor.change(uid, direction)

    def mouseReleaseEvent(self, event):
        self.click_pos = event.x()
        super().mouseReleaseEvent(event)

    def keyPressEvent(self, event):
        index = self.currentIndex()
        key = event.key()
        if index.isValid() and (key in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space) or
                                (event.modifiers() & Qt.ControlModifier and key in (Qt.Key_Up, Qt.Key_Down))):
            model = self.model()
            model.editor.change(model.ids[index.row()], {Qt.Key_Up: -1, Qt.Key_Down: 1}.get(key, 0), True)
        else:
            super().keyPressEvent(event)


class PlaylistEditor(_Dialog):
    """Return a new entry without touching the original or editing on disk."""

    def __init__(self, parent, tracks, entry, other_names, cover):
        editing = bool(entry.get('name'))
        super().__init__(parent, '编辑歌单' if editing else '新建歌单', 526, 666)
        self.cover = cover
        self.deleted = False
        self.entry = dict(entry, tracks=list(entry['tracks']))
        self.selected = list(dict.fromkeys(entry['tracks']))
        self.tracks = {t['id']: t for t in tracks}
        self.keys = {k: t.get('search') or _key(' '.join(t.get(s) or '' for s in ('title', 'artist', 'filename', 'album')))
                     for k, t in self.tracks.items()}
        self.other_names = {s.strip().casefold() for s in other_names}
        self.body.addWidget(_label('歌单名称', 'heavy'))
        self.name = QLineEdit(entry.get('name', ''))
        self.name.setAccessibleName('歌单名称')
        self.name.setObjectName('name')
        self.name.setPlaceholderText('输入歌单名称')
        self.name.setMaxLength(60)
        self.name.setFixedHeight(39)
        self.body.addWidget(self.name)
        self.error = _label('', 'error')
        self.error.hide()
        self.body.addWidget(self.error)
        bar = QHBoxLayout()
        self.count = _label('', 'heavy')
        bar.addWidget(self.count)
        bar.addStretch()
        self.selectAll = _button('全选', self._select_all, 'link')
        bar.addWidget(self.selectAll)
        bar.addWidget(_button('清空', self._clear, 'link'))
        self.body.addLayout(bar)
        self.search = QLineEdit()
        self.search.setPlaceholderText('搜索歌曲、歌手')
        self.search.setAccessibleName('搜索歌曲、歌手')
        self.search.setClearButtonEnabled(True)
        self.search.setFixedHeight(36)
        self.body.addWidget(self.search)
        self.picker = _Picker(self)
        self.body.addWidget(self.picker, 1)
        self.blank = _label('', 'sub')
        self.blank.setAlignment(Qt.AlignCenter)
        self.body.addWidget(self.blank, 1)
        self.footer('保存更改' if editing else '创建歌单', self._save, self._delete if editing else None)
        self.name.textEdited.connect(self.error.hide)
        self.search.textChanged.connect(self._refresh)
        self.name.returnPressed.connect(self._save)
        self._refresh()
        self.name.setFocus()
        self.name.selectAll()

    def _refresh(self):
        query = _key(self.search.text())
        self.count.setText(f'已选 {len(self.selected)} 首')
        self.selectAll.setText('全选搜索结果' if query else '全选')
        self.picker.model().refresh(query)
        empty = not self.picker.model().ids
        self.blank.setText('没有匹配的歌曲' if query else '音乐目录里还没有音频')
        self.blank.setVisible(empty)
        self.picker.setVisible(not empty)

    def _select_all(self):
        self.selected = list(dict.fromkeys(self.selected + self.picker.model().ids))
        self._refresh()

    def _clear(self):
        self.selected.clear()
        self._refresh()

    def change(self, uid, direction, keyboard=False):
        order = self.picker.model().order
        scroll = self.picker.verticalScrollBar().value()
        if direction:
            if uid not in order or not 0 <= order[uid]+direction < len(self.selected):
                return
            i, j = order[uid], order[uid]+direction
            self.selected[i], self.selected[j] = self.selected[j], self.selected[i]
        elif uid in order:
            self.selected.remove(uid)
        else:
            self.selected.append(uid)
        self._refresh()
        self.picker.verticalScrollBar().setValue(scroll)
        model = self.picker.model()
        if (direction or keyboard) and uid in model.ids:
            idx = model.index(model.ids.index(uid))
            self.picker.setCurrentIndex(idx)
            self.picker.scrollTo(idx)

    def _save(self):
        title = self.name.text().strip()
        if not title or not title.isprintable():
            self.error.setText('请填写有效的歌单名称。')
        elif title.casefold() in self.other_names:
            self.error.setText('已有同名歌单，请换个名称。')
        else:
            self.entry.update(name=title, tracks=list(self.selected))
            self.accept()
            return
        self.error.show()
        self.name.setFocus()

    def _delete(self):
        prompt = _Dialog(self, '删除歌单', 410, 183)
        question = _label('仅删除歌单「' + self.entry['name'] + '」？')
        question.setWordWrap(True)
        prompt.body.addWidget(question)
        cancel = prompt.footer('删除歌单', prompt.accept)
        cancel.setFocus()
        if prompt.exec_() == QDialog.Accepted:
            self.deleted = True
            self.accept()
        prompt.deleteLater()


class AddDialog(_Dialog):
    """Pick an existing playlist, or return 'new' to open the editor."""

    def __init__(self, parent, track, playlists, cover):
        super().__init__(parent, '添加到歌单', 426, min(530, 214 + max(1, len(playlists))*46))
        self.choice = None
        song = QHBoxLayout()
        song.setSpacing(12)
        image = _label('')
        image.setPixmap(cover(track['id'], 47))
        image.setFixedSize(47, 47)
        song.addWidget(image)
        detail = QVBoxLayout()
        detail.setSpacing(2)
        for value, key, size in [(track['title'], 'song', 15), (track.get('artist') or track['filename'], 'sub', 12)]:
            label = _label(QFontMetrics(_font(size, key == 'song')).elidedText(value, Qt.ElideRight, 300), key)
            label.setToolTip(value)
            detail.addWidget(label)
        song.addLayout(detail, 1)
        self.body.addLayout(song)
        self.createButton = _button('＋  新建歌单', lambda: self._choose('new'), 'primary')
        self.body.addWidget(self.createButton)
        self.options = QListWidget()
        self.options.setAccessibleName('已有歌单')
        self.options.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.options.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.options.setCursor(Qt.PointingHandCursor)
        self.options.setTextElideMode(Qt.ElideRight)
        for entry in playlists:
            present = track['id'] in entry['tracks']
            suffix = '已添加' if present else f"{len(entry['tracks'])} 首"
            name = QFontMetrics(_font(13)).elidedText(entry['name'], Qt.ElideRight, 265)
            item = QListWidgetItem(name + '　·　' + suffix)
            item.setData(Qt.UserRole, entry['id'])
            item.setToolTip(entry['name'])
            if present:
                item.setFlags(Qt.NoItemFlags)
            self.options.addItem(item)
        self.body.addWidget(self.options, 1)
        self.options.itemClicked.connect(self._select)
        self.options.itemActivated.connect(self._select)
        self.createButton.setFocus()

    def _select(self, item):
        if item.flags() & Qt.ItemIsEnabled:
            self._choose(item.data(Qt.UserRole))

    def _choose(self, key):
        self.choice = key
        self.accept()
