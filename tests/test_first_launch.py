"""Exercise a fresh profile with a silent WAV and no personal files."""
import hashlib
import sys
import tempfile
import wave
from pathlib import Path

from test_playback_policy import (
    cluster_tags, desktop, fail, markers, music, playlists, wait,
)
from PyQt5.QtCore import QTimer
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication


def profile(base):
    for name in ("ffmpeg", "ffprobe"):
        music._tool(name)
    desktop.DATA = data = base / "data"
    desktop.HOME = base / "Downloads"
    data.mkdir()
    desktop.HOME.mkdir()
    desktop.PREFS = data / "desktop.json"
    playlists.FILE = data / "playlists.json"
    markers.FILE = data / "markers.json"
    cluster_tags.DATA = data
    cluster_tags.FILE = data / "cluster-tags.json"
    cluster_tags.CACHE = data / "cluster-analysis.json"
    music.ROOT = base


def open_player():
    player = desktop.Player()
    player.scanner.stop()
    player.autoTheme.stop()
    player.show()
    wait(lambda: player.loaded and not player.universe.analyzing)
    return player


def confirm_tags():
    dialog = QApplication.activeModalWidget()
    dialog.edit.setText("弦乐, 现场")
    dialog.accept()


def check_editor():
    dialog = QApplication.activeModalWidget()
    assert dialog.detectButton.isVisible() == markers.HAS_DETECTOR
    dialog.reject()


def run(base):
    profile(base)
    w = open_player()
    try:
        assert not w.tracks and not w.song and not w.playing
        path = desktop.HOME / "新 专辑" / "测试 - 清晨.wav"
        path.parent.mkdir()
        with wave.open(str(path), "wb") as f:
            f.setparams((1, 2, 16000, 0, "NONE", "NONE"))
            f.writeframes(bytes(16000 * 2 * 12))
        before = hashlib.sha256(path.read_bytes()).digest()
        w.scan()
        wait(lambda: w.song and not w.scanning and not w.universe.analyzing)
        key = w.song
        row = w.byid[key]
        assert row["artist"] == "测试" and row["title"] == "清晨"
        assert row["duration"] == 12 and not w.universe.records[key]["confirmed"]
        assert key not in w.universe.model["ids"]
        if markers.HAS_DETECTOR:
            wait(lambda: not w.marks.busy and not w.marks.todo, 120)
            assert w.marks.known(row) and not w.marks.failed
            state = w.marks.state(row)
            assert (state["start"], state["end"]) == (0, 12), state
        else:
            assert not w.marks.busy and not w.marks.todo
        QTimer.singleShot(80, check_editor)
        w.edit_cues()
        w.manual_marks(1.2, 10.7)
        w.titles.save(key, "清晨（现场）", row["title"])
        w.enter_universe()
        QTimer.singleShot(80, confirm_tags)
        w.universe.classify(key)
        wait(lambda: not w.universe.analyzing and key in w.universe.model["ids"])
        assert set(w.universe.records[key]["labels"]) >= {"弦乐", "现场"}
        w.finish_return()
        w.toggle_mini()
        wait(lambda: w.window_stage == 4)
        w.toggle_mini()
        wait(lambda: w.window_stage != 4)
    finally:
        w.close()
        QTest.qWait(160)
    w = open_player()
    try:
        assert w.song == key and w.byid[key]["title"] == "清晨（现场）"
        assert w.universe.records[key]["confirmed"]
        assert (w.limits["start"], w.limits["end"]) == (1.2, 10.7)
        assert hashlib.sha256(path.read_bytes()).digest() == before
        print("PASS empty library, import, tags, title, manual bounds, mini, restart,"
              " audio unchanged, automatic detector:", markers.HAS_DETECTOR)
    finally:
        w.close()
        QTest.qWait(160)


if __name__ == "__main__":
    sys.excepthook = fail
    app = desktop.make_app()
    app.setQuitOnLastWindowClosed(False)
    with tempfile.TemporaryDirectory() as folder:
        run(Path(folder).resolve())
