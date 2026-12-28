"""试听、调整当前曲目的播放范围。所有操作只修改内存中的时间点。"""
import math
import re

from PyQt5.QtCore import Qt, QPoint, QRect, QSize, pyqtSignal
from PyQt5.QtGui import QColor, QFontMetrics, QIcon, QPainter, QPixmap, QPolygon
from PyQt5.QtWidgets import QHBoxLayout, QLineEdit, QVBoxLayout, QWidget

from native_editor import _Dialog, _button, _colors, _font, _label

_CSS = """
QDialog#PlaylistWindow QPushButton#toggle { color:$sub; border:1px solid $edge; background:$control;
    padding:0 13px; height:32px; font-size:13px; }
QDialog#PlaylistWindow QPushButton#toggle:checked { border:1px solid $active; background:$active; color:$active_text; }
QDialog#PlaylistWindow QPushButton#preview { height:30px; padding:0 10px; font-size:13px; font-weight:normal; }
QDialog#PlaylistWindow QPushButton#nudge { padding:0; height:34px; font:18px "Segoe UI"; background:$control; }
QDialog#PlaylistWindow QPushButton#nudge:hover { background:$yellow; color:#141920; }
QDialog#PlaylistWindow QLineEdit#time { font:bold 17px "Consolas"; padding:0 3px; }
QDialog#PlaylistWindow QPushButton:disabled { color:$disabled; }
QDialog#PlaylistWindow QPushButton#primary:disabled { background:$control; color:$disabled; }
"""


def _stamp(t):
    whole, tenths = divmod(round(t * 10), 10)
    hours, remain = divmod(whole, 3600)
    minutes, seconds = divmod(remain, 60)
    hour = f'{hours}:' if hours else ''
    return f'{hour}{minutes:02d}:{seconds:02d}.{tenths}'


def _read_time(text):
    text = text.strip().replace('：', ':').replace('。', '.')
    if not re.fullmatch(r'(?:[0-9]+:){0,2}[0-9]+(?:\.[0-9]{1,3})?', text):
        return None
    parts = text.split(':')
    value = 0.0
    for i, part in enumerate(parts):
        if i and float(part) >= 60:
            return None
        value = value * 60 + float(part)
    return value


def _play_icon():
    icon = QPixmap(24, 24)
    icon.fill(Qt.transparent)
    p = QPainter(icon)
    p.setRenderHint(QPainter.Antialiasing)
    p.setBrush(QColor(_colors()['ink']))
    p.setPen(Qt.NoPen)
    p.drawPolygon(QPolygon([QPoint(4, 2), QPoint(4, 22), QPoint(21, 12)]))
    p.end()
    return QIcon(icon)


class _Timeline(QWidget):
    adjusted = pyqtSignal(int, float)

    def __init__(self, duration):
        super().__init__()
        self.duration = duration
        self.bounds = [0, duration]
        self.drag = None
        self.setCursor(Qt.SizeHorCursor)
        self.setToolTip('拖动两端的标记调整播放范围，黄色部分会保留。')
        self.setFixedHeight(51)

    def paintEvent(self, event):
        p = QPainter(self)
        width = self.width()
        span = width - 14
        a, b = [7 + round(span * x / self.duration) for x in self.bounds]
        c = _colors()
        p.fillRect(7, 6, span, 14, QColor(c['edge']))
        p.fillRect(a, 6, b-a, 14, QColor(c['yellow']))
        for x in (a, b):
            p.fillRect(x-5, 1, 10, 24, QColor(c['ink']))
            p.fillRect(x-1, 8, 2, 10, QColor(c['panel']))
        p.setFont(_font(12))
        p.setPen(QColor(c['sub']))
        p.drawText(self.rect().adjusted(0, 29, 0, 0), Qt.AlignLeft | Qt.AlignVCenter, _stamp(0))
        p.drawText(self.rect().adjusted(0, 29, 0, 0), Qt.AlignRight | Qt.AlignVCenter, _stamp(self.duration))
        p.drawText(QRect(0, 29, width, 22), Qt.AlignCenter, '保留 ' + _stamp(self.bounds[1]-self.bounds[0]))

    def _time(self, position):
        return self.duration * max(0, min(1, (position-7) / max(1, self.width()-14)))

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton and event.y() <= 27:
            time = self._time(event.x())
            self.drag = int(time > sum(self.bounds)/2)

    def mouseMoveEvent(self, event):
        if self.drag is not None and event.buttons() & Qt.LeftButton:
            self.adjusted.emit(self.drag, self._time(event.x()))

    def mouseReleaseEvent(self, event):
        self.drag = None


class TrimDialog(_Dialog):
    analyzeRequested = pyqtSignal()
    previewRequested = pyqtSignal(float, float)
    extra_css = _CSS

    def __init__(self, parent, track, state, cover):
        super().__init__(parent, '跳过首尾掌声', 532, 460)
        self.duration = max(0.0, float(track.get('duration') or 0))
        self.auto = bool(state.get('auto'))
        self.analyzed = bool(state.get('analyzed'))
        self.result_state = None
        self.busy = bool(state.get('busy'))
        self.failure = False
        self.bounds = [max(0., float(state.get('start') or 0)),
                       min(self.duration, float(state.get('end') or self.duration))]
        if self.bounds[1] <= self.bounds[0]:
            self.bounds = [0., self.duration]

        song = QHBoxLayout()
        song.setSpacing(12)
        image = _label('')
        image.setPixmap(cover(track['id'], 46))
        image.setFixedSize(46, 46)
        song.addWidget(image)
        detail = QVBoxLayout()
        detail.setSpacing(1)
        for text, key, size in [(track['title'], 'song', 15),
                                (track.get('artist') or track.get('filename', ''), 'sub', 12)]:
            label = _label(QFontMetrics(_font(size, key == 'song')).elidedText(text, Qt.ElideRight, 410), key)
            label.setToolTip(text)
            detail.addWidget(label)
        song.addLayout(detail, 1)
        self.body.addLayout(song)

        controls = QHBoxLayout()
        self.toggle = _button('', self._toggle, 'toggle')
        self.toggle.setCheckable(True)
        self.toggle.setChecked(bool(state.get('enabled')))
        self.toggle.setToolTip('此开关只影响当前歌曲。')
        self.detectButton = _button('自动检测', self._detect, 'preview')
        controls.addWidget(self.toggle)
        controls.addStretch()
        controls.addWidget(self.detectButton)
        self.body.addSpacing(5)
        self.body.addLayout(controls)
        self.hint = _label('', 'sub')
        self.body.addWidget(self.hint)
        self.rangeBar = _Timeline(self.duration or 1)
        self.rangeBar.adjusted.connect(self._set_time)
        self.body.addWidget(self.rangeBar)

        columns = QHBoxLayout()
        columns.setSpacing(22)
        self.edits, self.previews, self.steps = [], [], []
        for i, title in enumerate(('起点', '终点')):
            column = QVBoxLayout()
            column.setSpacing(7)
            column.addWidget(_label('播放' + title, 'heavy'))
            row = QHBoxLayout()
            row.setSpacing(4)
            edit = QLineEdit()
            edit.setObjectName('time')
            edit.setAccessibleName('播放' + title)
            edit.setToolTip('直接输入分钟、秒和十分之一秒，如 02:15.3。也可以输入总秒数。')
            edit.setMaxLength(16)
            edit.setAlignment(Qt.AlignCenter)
            edit.setFixedHeight(36)
            edit.textEdited.connect(self._typed)
            edit.editingFinished.connect(self._finish_input)
            self.edits.append(edit)
            for direction in (-1, 1):
                step = _button('−' if direction < 0 else '+',
                               lambda _, n=i, delta=direction: self._nudge(n, delta), 'nudge')
                tip = title + ('提前' if direction < 0 else '推后') + ' 0.1 秒'
                step.setToolTip(tip)
                step.setAccessibleName(tip)
                step.setFixedWidth(34)
                step.setAutoRepeat(True)
                self.steps.append(step)
                row.addWidget(step)
                if direction < 0:
                    row.addWidget(edit, 1)
            column.addLayout(row)
            preview = _button(' 试听' + title, lambda _, n=i: self._preview(n), 'preview')
            preview.setIcon(_play_icon())
            preview.setIconSize(QSize(12, 12))
            self.previews.append(preview)
            column.addWidget(preview)
            columns.addLayout(column, 1)
        self.body.addLayout(columns)
        self.body.addStretch()
        self.footer('保存设置', self._save)
        self.restoreButton = _button('恢复整首', self._restore, 'link')
        self.submitButton.parentWidget().layout().insertWidget(0, self.restoreButton)
        self._render()

    def update_theme_icons(self):
        play = _play_icon()
        for preview in self.previews:
            preview.setIcon(play)
        self.rangeBar.update()
        self._hint_color()

    def _hint_color(self):
        color = _colors()['action' if self.problem or self.failure else 'sub']
        self.hint.setStyleSheet(f'color:{color};')

    def _toggle(self):
        if not self.toggle.isChecked():
            self.auto = False
        self._status(self.problem)

    def _detect(self):
        if not self.busy:
            self.busy = True
            self.failure = False
            self._render()
            self.analyzeRequested.emit()

    def setDetection(self, info):
        """Called by the player in its GUI thread after the worker finishes."""
        self.busy = False
        self.failure = True
        if info:
            a, b = float(info['start']), float(info['end'])
            if math.isfinite(a) and math.isfinite(b) and 0 <= a < self.duration and a < b <= self.duration + .1:
                self.bounds = [a, min(b, self.duration)]
                self.failure = False
                self.auto = self.analyzed = True
                self.toggle.setChecked(True)
        self._render()

    def _restore(self):
        self.bounds = [0., self.duration]
        self.toggle.setChecked(False)
        self.auto = self.analyzed = self.failure = False
        self._render()

    def _manual(self):
        self.toggle.setChecked(True)
        self.auto = self.failure = False

    def _set_time(self, index, value):
        a, b = self.bounds
        if index == 0:
            self.bounds[0] = max(0., min(round(value, 1), b-.1))
        else:
            self.bounds[1] = min(self.duration, max(round(value, 1), a+.1))
        self._manual()
        self._render()

    def _nudge(self, index, direction):
        self._set_time(index, self.bounds[index] + direction*.1)

    def _typed(self):
        values = []
        for edit, old in zip(self.edits, self.bounds):
            values.append(old if edit.text() == _stamp(old) else _read_time(edit.text()))
        a, b = values
        if a is None or b is None or a >= b or b > self.duration + .05 or a >= self.duration:
            self._status('请输入有效时间，起点须早于终点，终点不能超过歌曲时长。')
            return
        self.bounds = [a, min(b, self.duration)]
        self._manual()
        self._status()

    def _finish_input(self):
        if self.submitButton.isEnabled():
            self._render()

    def _render(self):
        for edit, seconds in zip(self.edits, self.bounds):
            edit.setText(_stamp(seconds))
        self._status()

    def _status(self, problem=''):
        self.toggle.setText('本曲跳过首尾　' + ('已开启' if self.toggle.isChecked() else '已关闭'))
        self.detectButton.setText('检测中…' if self.busy else '重新检测' if self.analyzed else '自动检测')
        start, end = self.bounds
        tail = self.duration - end
        if self.duration <= 0:
            problem = '无法读取这首歌的时长，请先刷新曲库。'
        self.problem = problem
        if problem:
            message = problem
        elif self.busy:
            message = '正在分析歌曲开头和结尾的掌声…'
        elif self.failure:
            message = '自动检测失败，原时间点已保留。可以手动调整或重试。'
        elif self.auto and self.analyzed and start == 0 and tail == 0:
            message = '未检测到明显的首尾掌声，当前保留整首歌曲。'
        elif start or tail:
            prefix = '检测建议' if self.auto else '当前设置'
            message = f'{prefix}　跳过开头 {start:.1f} 秒，结尾 {tail:.1f} 秒。'
        else:
            message = ''
        self.hint.setText(message)
        self.hint.setVisible(bool(message))
        self._hint_color()
        self.rangeBar.bounds = self.bounds
        self.rangeBar.update()
        ready = not self.busy and self.duration > 0
        for control in [self.rangeBar, self.detectButton, self.toggle, self.restoreButton, *self.steps, *self.edits]:
            control.setEnabled(ready)
        for control in [self.submitButton, *self.previews]:
            control.setEnabled(ready and not problem)

    def _preview(self, index):
        a, b = self.bounds
        if index:
            a = max(a, b-8.)
        else:
            b = min(b, a+8.)
        self.previewRequested.emit(a, b)

    def _save(self):
        if self.submitButton.isEnabled():
            self.result_state = dict(enabled=self.toggle.isChecked(), start=self.bounds[0],
                                     end=self.bounds[1], auto=self.auto, analyzed=self.analyzed)
            self.accept()
