"""Header and bilingual navigation for the desktop music library."""
from functools import lru_cache

from PyQt5.QtCore import Qt, QRect, QPoint, QEvent
from PyQt5.QtGui import (QColor, QFont, QKeySequence, QLinearGradient,
                         QPainter, QPalette, QPolygon)
from PyQt5.QtWidgets import (QApplication, QLineEdit, QPushButton,
                             QShortcut, QSizePolicy, QWidget)

from desktop_ui import APP_NAME, HERE, brand_line, brand_mark, contours, font, glyph, svg


def _dark():
    return bool(QApplication.instance().property('dark'))


def _color(light, dark):
    return dark if _dark() else light


def _surface():
    return _color('#f4f5f6', '#181818')


def _panel():
    return _color('#e9edf1', '#1f1f1f')


def _edge():
    return _color('#e5e7eb', '#2b3136')


def _ink():
    return _color('#111827', '#eeeeee')


def _sub():
    return _color('#6b7280', '#a8b0b7')


def _yellow():
    return _color('#f2cc00', '#d8bf00')


def _latin(size, spacing):
    f = QFont(font(size, True, 'Segoe UI'))
    f.setLetterSpacing(QFont.AbsoluteSpacing, spacing)
    return f


@lru_cache(maxsize=2)
def _texture(dark):
    # Mask the map to keep the area directly behind the text clear.
    topo = contours().copy(760, 35, 310, 82)
    p = QPainter(topo)
    grad = QLinearGradient(0, 0, topo.width(), 0)
    color = QColor('#d8bf00' if dark else '#f2cc00')
    for stop, density in ((0, .13), (.34, .06), (.68, .95), (.86, .63), (1, 0)):
        color.setAlphaF(density * (.47 if dark else .85))
        grad.setColorAt(stop, color)
    p.setCompositionMode(QPainter.CompositionMode_SourceIn)
    p.fillRect(topo.rect(), grad)
    p.end()
    return topo


def paint_nav(p, w, h, active, hover):
    """Draw a sidebar row at the painter's current origin."""
    if not active:
        if hover:
            p.fillRect(0, 0, w, h, QColor(_panel()))
        return
    p.save()
    grad = QLinearGradient(0, 0, w, 0)
    accent = QColor(_yellow())
    accent.setAlphaF(.18 if _dark() else .46)
    grad.setColorAt(0, accent)
    accent.setAlpha(0)
    grad.setColorAt(1, accent)
    p.fillRect(0, 0, w, h, grad)
    p.setRenderHint(QPainter.SmoothPixmapTransform)
    p.drawPixmap(QRect(0, 0, w, h), _texture(_dark()))
    p.fillRect(0, h//2-11, 2, 22, QColor(_yellow()))
    p.restore()


class GroupLabel(QWidget):
    def __init__(self, text, parent=None):
        super().__init__(parent)
        self.text = text
        self.setFixedHeight(35)
        self.setAccessibleName(text)

    def paintEvent(self, event):
        p = QPainter(self)
        cy = self.height()//2
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(_yellow()))
        p.drawPolygon(QPolygon([QPoint(11, cy), QPoint(15, cy-4),
                                QPoint(19, cy), QPoint(15, cy+4)]))
        p.setPen(QColor(_ink()))
        p.setFont(font(12, True))
        p.drawText(self.rect().adjusted(26, 0, -5, 0),
                   Qt.AlignVCenter | Qt.AlignLeft, self.text)

    def apply_theme(self):
        self.update()


class WikiNav(QPushButton):
    _captions = {'library': 'LIBRARY', 'heart': 'FAVORITES', 'folder': 'FOLDER',
                 'sort': 'REORDER', 'check': 'DONE',
                 'queue': 'QUEUE', 'list': 'PLAYLIST', 'shuffle': 'SHUFFLE','wave':'VISUALIZER'}

    def __init__(self, key, title, count=None, active=False):
        super().__init__()
        self.key, self.title, self.count, self.active = key, title, count, active
        self.setToolTip(title)
        self.setAccessibleName(title)
        self.setFixedHeight(53)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.NoFocus)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)

    def apply_theme(self):
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        w, h = self.width(), self.height()
        y = h//2
        if not self.isEnabled():
            p.setOpacity(.47)
        paint_nav(p, w, h, self.active, self.underMouse())
        fg = (_color('#111827', '#d8bf00') if self.active else
              _color('#6b7280', '#c7c8c9'))
        sub = (_color('#525761', '#b29d16') if self.active else
               _color('#79808b', '#85888a'))
        left = 17 if w >= 174 else 13
        start = left+34
        end = w-15
        p.drawPixmap(left, y-11, glyph(self.key, fg, 22))
        if self.count is not None:
            p.setFont(font(13, self.active, 'Consolas'))
            p.setPen(QColor(fg if self.active else _sub()))
            count = str(self.count)
            cw = p.fontMetrics().horizontalAdvance(count)+4
            p.drawText(QRect(end-cw, 0, cw, h), Qt.AlignVCenter | Qt.AlignRight, count)
            end -= cw+5
        p.setPen(QColor(fg))
        p.setFont(font(14, self.active))
        title = p.fontMetrics().elidedText(self.title, Qt.ElideRight, max(1, end-start))
        p.drawText(QRect(start, y-20, w-start, 21), Qt.AlignLeft | Qt.AlignVCenter, title)
        p.setPen(QColor(sub))
        p.setFont(_latin(12 if w >= 182 and h >= 46 else 11, 1.6))
        p.drawText(QRect(start, y+1, w-start, 18), Qt.AlignLeft | Qt.AlignVCenter,
                   self._captions.get(self.key, ''))


_EXTRA = {
    'help': '<circle cx="12" cy="12" r="9.5"/><path d="M9 9a3 3 0 0 1 6 0c0 2.7-3 2.2-3 5m0 3v.1"/>',
    'sun': '<circle cx="12" cy="12" r="4"/><path d="M12 1v2m0 18v2M1 12h2m18 0h2M4 4l1.5 1.5m13 13L20 20M4 20l1.5-1.5m13-13L20 4"/>',
    'moon': '<path d="M20.7 14.2A9.1 9.1 0 0 1 9.8 3.3a9 9 0 1 0 10.9 10.9Z"/>',
}


class _Action(QPushButton):
    def __init__(self, parent, key, tip):
        super().__init__(parent)
        self.key = key
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.NoFocus)
        self.setToolTip(tip)
        self.setAccessibleName(tip)

    def paintEvent(self, event):
        p = QPainter(self)
        r = self.rect()
        w, h = r.width(), r.height()
        hot = self.isEnabled() and self.underMouse()
        fg = _ink() if hot else _sub()
        if not self.isEnabled():
            p.setOpacity(.42)
        if self.key == 'queue':
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(_yellow() if hot else _panel()))
            p.drawPolygon(QPolygon([QPoint(0, 0), QPoint(w-7, 0), QPoint(w, 7),
                                    QPoint(w, h), QPoint(7, h), QPoint(0, h-7)]))
            fg = '#151515' if hot else _color('#876800', '#d8bf00')
            p.drawPixmap(11, h//2-8, glyph(self.key, fg, 17))
            p.setPen(QColor(fg))
            p.setFont(font(13, True))
            p.drawText(r.adjusted(34, 0, 0, 0), Qt.AlignLeft | Qt.AlignVCenter, '播放队列')
            return
        if hot or self.key == 'search':
            p.fillRect(r, QColor(_panel()))
        if self.key == 'search':
            p.fillRect(0, 0, 1, h, QColor(_edge()))
        key = ('sun' if _dark() else 'moon') if self.key == 'theme' else self.key
        if key in _EXTRA:
            image = svg(f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" '
                        f'fill="none" stroke="{fg}" stroke-width="1.8" stroke-linecap="round">'
                        f'{_EXTRA[key]}</svg>', 17, 17)
        else:
            image = glyph(key, fg, 17)
        p.drawPixmap((w-17)//2, (h-17)//2 + int(self.isDown()), image)


class _Search(QLineEdit):
    def paintEvent(self, event):
        super().paintEvent(event)
        if self.hasFocus() or self.text() or self.width() < 210:
            return
        p = QPainter(self)
        rect = QRect(self.width()-27, (self.height()-20)//2, 20, 20)
        p.setPen(QColor(_color('#d1d5db', '#41484f')))
        p.setBrush(QColor(_panel()))
        p.drawRect(rect)
        p.setPen(QColor(_sub()))
        p.setFont(font(13, True, 'Consolas'))
        p.drawText(rect, Qt.AlignCenter, '/')


class WikiHeader(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(58)
        self.setFocusPolicy(Qt.StrongFocus)
        self.search = _Search(self)
        self.search.setFont(font(13))
        self.search.setPlaceholderText('搜索歌曲、歌手…')
        self.search.setAccessibleName('搜索歌曲、歌手')
        self.search.setClearButtonEnabled(True)
        self.search.setMaxLength(250)
        self.searchButton = _Action(self, 'search', '搜索歌曲、歌手（/）')
        self.search.installEventFilter(self)
        self.searchButton.clicked.connect(self._focusSearch)
        self.searchShortcut = QShortcut(QKeySequence('/'), self)
        self.searchShortcut.activated.connect(self._focusSearch)
        self.themeButton = _Action(self, 'theme', '切换明暗主题')
        self.folderButton = _Action(self, 'folder', '打开音乐目录')
        self.scanButton = _Action(self, 'refresh', '重新扫描音乐目录')
        self.randomButton = _Action(self, 'shuffle', '随机播放')
        self.helpButton = _Action(self, 'help', '使用帮助')
        self.queueButton = _Action(self, 'queue', '播放队列')
        self.apply_theme()

    def _focusSearch(self):
        if not self.search.isEnabled() or not self.search.isVisible():
            return
        self.search.setFocus(Qt.ShortcutFocusReason)
        self.search.selectAll()

    def eventFilter(self, obj, event):
        if obj is self.search and event.type() == QEvent.EnabledChange:
            self.searchButton.setEnabled(self.search.isEnabled())
        return super().eventFilter(obj, event)

    def apply_theme(self):
        tip = '切换到浅色主题' if _dark() else '切换到深色主题'
        self.themeButton.setToolTip(tip)
        self.themeButton.setAccessibleName(tip)
        self.search.setStyleSheet(
            f'QLineEdit{{border:0;background:{_surface()};color:{_ink()};padding:0 10px;'
            f'selection-background-color:{_yellow()};selection-color:#111827;}}'
            f'QLineEdit:focus{{border-bottom:2px solid {_yellow()};padding-top:2px;}}')
        palette = self.search.palette()
        palette.setColor(QPalette.PlaceholderText, QColor(_color('#555a64', '#bababa')))
        self.search.setPalette(palette)
        for btn in self.findChildren(_Action):
            btn.update()
        self.update()

    def resizeEvent(self, event):
        w = self.width()
        margin = 21 if w >= 1050 else 12
        x = w-margin-99
        self.queueButton.setGeometry(x, 13, 99, 34)
        x -= 6
        for action in [self.helpButton, self.randomButton]:
            x -= 39
            action.setGeometry(x, 12, 39, 36)
        x -= 11
        for action in [self.scanButton, self.folderButton, self.themeButton]:
            x -= 39
            action.setGeometry(x, 12, 39, 36)
        # Keep the four-character name visible at the narrowest library size.
        # Drop only the secondary badge if the search field would touch it.
        mark_end = (22 if w >= 1050 else 15) + 209
        self._badge = x-mark_end >= 214
        if not self._badge: mark_end -= 64
        span = max(125, min(int(w*.365), 660, x-mark_end-32))
        left = (mark_end+x-span)//2
        self.search.setGeometry(left+1, 13, span-41, 34)
        self.searchButton.setGeometry(left+span-40, 13, 39, 34)
        super().resizeEvent(event)

    def paintEvent(self, event):
        p = QPainter(self)
        w, h = self.width(), self.height()
        p.fillRect(self.rect(), QColor(_surface()))
        brand_line(p,w)
        p.fillRect(0, h-1, w, 1, QColor(_edge()))
        x = 22 if w >= 1050 else 15
        p.drawPixmap(x, 13, brand_mark())
        p.setPen(QColor(_ink()))
        p.setFont(font(23, True))
        p.drawText(x+50, 38, APP_NAME)
        if getattr(self,'_badge',True):
            tag = QRect(x+155, 21, 53, 21)
            p.fillRect(tag, QColor(_panel()))
            p.setFont(_latin(11, 1.3))
            p.setPen(QColor(_sub()))
            p.drawText(tag, Qt.AlignCenter, 'LOCAL')
        p.setPen(QColor(_edge()))
        p.drawRect(self.search.geometry().adjusted(-1, -1, 39, 0))
        x = self.themeButton.x()
        for y in range(14, 48, 4):
            p.fillRect(x, y, 117, 1, QColor(_color('#e5e7eb', '#242424')))
        p.fillRect(x+122, 16, 1, 28, QColor(_edge()))
