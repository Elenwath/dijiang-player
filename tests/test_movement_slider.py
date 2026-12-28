"""Offscreen movement-dot interactions. No library reads, writes, or playback."""
import os
import sys
from pathlib import Path

os.environ['QT_QPA_PLATFORM'] = 'offscreen'
sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'app'))
import desktop
from marker_slider import MarkerSlider, CHAPTER_Y
from PyQt5.QtCore import Qt, QPoint, QPointF, QEvent
from PyQt5.QtGui import QImage, QMouseEvent, QPalette, QColor
from PyQt5.QtWidgets import QApplication, QToolTip
from PyQt5.QtTest import QTest


def test_chapters(app):
    bar = MarkerSlider()
    bar.resize(346,42)
    bar.show()
    QTest.qWait(30)
    log, seek, marks, menus, done = [], [], [], [], []
    bar.chapterClicked.connect(log.append)
    bar.chapterMenu.connect(menus.append)
    bar.committed.connect(seek.append)
    bar.markersMoved.connect(lambda a,b:marks.append((a,b)))
    bar.interactionFinished.connect(lambda:done.append(True))
    pieces = [dict(start=36.69,title='第一乐章 · Allegro moderato',estimated=False),
              dict(start=923.893,title='第二乐章 · Adagio',estimated=True),
              dict(start=1526.5,title='第三乐章 · Allegro',estimated=False)]
    bar.setTrack(2193.1,36.69,2176.1)
    bar.setPosition(36.69)
    bar.setChapters([pieces[2],{},dict(start=2300),dict(start=float('nan')),
                     pieces[0],pieces[1],dict(start=-2)])
    assert len(bar._chapters)==3
    def pt(i):
        return QPoint(round(bar._chapter_centers()[i]),CHAPTER_Y)
    def move(pos):
        ev=QMouseEvent(QEvent.MouseMove,QPointF(pos),Qt.NoButton,Qt.NoButton,Qt.NoModifier)
        QApplication.sendEvent(bar,ev)
        QTest.qWait(12)
    def click(pos,button=Qt.LeftButton):
        QTest.mouseClick(bar,button,pos=pos)
        QTest.qWait(12)
    for night in (True,False):
        app.setProperty('dark',night)
        pal=bar.palette()
        pal.setColor(QPalette.Window,QColor('#171819' if night else '#f4f5f6'))
        bar.setPalette(pal)
        im=QImage(bar.size(),QImage.Format_ARGB32)
        bar.render(im)
        for i in range(3):
            assert im.pixelColor(pt(i)).lightness()>245
            assert min(im.pixelColor(pt(i)+QPoint(dx,0)).lightness() for dx in (2,3,4))<145
    move(pt(1))
    tip=QToolTip.text()
    assert '15:23.9' in tip and '第二乐章' in tip and '估测' in tip,tip
    move(pt(0))
    assert '第一乐章' in QToolTip.text() and '估测' not in QToolTip.text()
    for i in range(3):
        click(pt(i))
    assert log==[c['start'] for c in pieces] and len(done)==3 and not seek and not marks
    click(pt(1),Qt.RightButton)
    blank=QPoint(80,32)
    click(blank,Qt.RightButton)
    assert menus==[pieces[1]['start'],bar._time(blank.x())] and not seek
    click(QPoint(pt(1).x(),31))
    assert len(seek)==1 and seek[-1]==bar._time(pt(1).x())
    # Dragging a dot edits that chapter only. A click below still scrubs.
    moves=[]
    bar.chapterMoved.connect(lambda i,t:moves.append((i,t)))
    QTest.mousePress(bar,Qt.LeftButton,pos=pt(1))
    move(blank)
    assert not bar.drag and bar.interacting
    QTest.mouseRelease(bar,Qt.LeftButton,pos=blank)
    assert len(log)==3 and len(seek)==1 and not marks and len(moves)==1
    assert moves[0][0]==1 and pieces[0]['start']<moves[0][1]<pieces[1]['start']
    QTest.mousePress(bar,Qt.LeftButton,pos=pt(1))
    move(QPoint(bar.width(),25))
    QTest.mouseRelease(bar,Qt.LeftButton,pos=QPoint(bar.width(),25))
    assert moves[-1][1]==pieces[2]['start']-.1
    # The yellow start grip is still reachable at the first movement.
    origin=QPoint(pt(0).x(),10)
    QTest.mousePress(bar,Qt.LeftButton,pos=origin)
    move(origin+QPoint(18,0))
    bar.setChapters(pieces[:2])
    assert bar.interacting and not bar.drag
    QTest.mouseRelease(bar,Qt.LeftButton,pos=origin+QPoint(18,0))
    assert len(marks)==1 and marks[0][0]>36.69 and marks[0][1]==2176.1
    bar.resize(226,42)
    bar.setChapters([dict(start=s,title='乐章') for s in (0.,1.,2.,2190.,2191.,2192.)])
    for i in range(6):
        click(pt(i))
    assert log[-6:]==[0.,1.,2.,2190.,2191.,2192.]
    QTest.mousePress(bar,Qt.LeftButton,pos=pt(0))
    bar.setChapters([])
    assert not bar.interacting
    QTest.mouseRelease(bar,Qt.LeftButton,pos=QPoint(10,25))
    assert len(log)==9
    bar.setChapters(pieces)
    bar.setTrack(2193.1,0.,2193.1,False)
    assert not bar._chapters
    click(blank)
    assert seek[-1]==bar._time(blank.x()) and len(log)==9
    bar.close()
    print('PASS: dots, title/time/estimate, exact jumps, context menu, scrubbing, '
          'grips, delayed analysis, short gaps, track switch, light/dark')


if __name__=='__main__':
    sys.excepthook=sys.__excepthook__
    app=desktop.make_app()
    test_chapters(app)
