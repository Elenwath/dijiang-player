"""Cluster mode. The library and the map share the same audio transport."""
import threading
from PyQt5.QtCore import Qt, QPoint, pyqtSignal, QTimer
from PyQt5.QtGui import QColor, QPainter, QPen, QPolygon
from PyQt5.QtWidgets import QWidget,QDialog,QFrame,QLabel,QLineEdit,QScrollArea

import cluster_model
import cluster_tags
from cluster_plane import ClusterPlane
from desktop_ui import (APP_NAME,brand_line,brand_mark,ART,WHITE,YELLOW,Slider,Text,box,button,
                        duration,font,glyph,icon,label,tone)
from wiki_nav import WikiNav

ART['glyphs']['cluster']='M12 2 3 8l2 10 9 4 7-8-2-8ZM3 8l10 4 6-6M13 12l1 10M5 18l8-6-1-10M13 12l8 2'
WikiNav._captions['cluster']='CLUSTER'


class RecordInfo(QDialog):
    """Display only information actually found for this song."""
    def __init__(self,parent,record):
        super().__init__(parent)
        self.setWindowTitle('歌曲分析 · '+APP_NAME)
        self.setMinimumWidth(496)
        self.resize(558,min(684,parent.height()-34))
        base=tone('#f5f6f7','#191b1e')
        text=tone('#111827','#f5f5f6')
        grey=tone('#545b62','#b4bcc5')
        field=tone('#e6e9ec','#26292d')
        self.setStyleSheet('QDialog,QWidget#info,QScrollArea{background:'+base+';border:0}')
        layout=box(self,True,(24,20,24,19),12)
        head=box(None,gap=13)
        cover=QLabel()
        cover.setPixmap(parent.player.cover(record['id'],58))
        head.addWidget(cover)
        info=box(None,True,gap=1)
        info.addWidget(label('歌曲分析    /    AUDIO PROFILE',12,True,grey))
        info.addWidget(Text(record['title'],18,text,True))
        head.addLayout(info,1)
        head.addWidget(label(duration(record['duration']),15,True,text,True))
        layout.addLayout(head)
        scroll=QScrollArea()
        scroll.setWidgetResizable(True)
        listing=QWidget()
        listing.setObjectName('info')
        rows=box(listing,True,(0,4,8,5),4)
        near=cluster_model.neighbors(parent.model,parent.records,record['id'])
        if near:
            heading=box(None,padding=(0,0,8,3),gap=9)
            heading.addWidget(label('相近曲目',14,True,text))
            heading.addStretch()
            heading.addWidget(label('距离',12,False,grey))
            rows.addLayout(heading)
            for i,(other,distance,why) in enumerate(near,1):
                line=QFrame()
                line.setObjectName('neighbor')
                line.setStyleSheet('QFrame#neighbor{background:'+field+'}')
                item=box(line,padding=(12,6,12,6),gap=10)
                item.addWidget(label(f'{i:02}',13,True,grey,True))
                detail=box(None,True,gap=0)
                detail.addWidget(Text(parent.records[other]['title'],14,text,True))
                reason='  ·  '.join(why) or '没有共同标签或已知关联'
                detail.addWidget(Text(reason,12,grey))
                line.setToolTip(parent.records[other]['title']+'\n'+reason)
                item.addLayout(detail,1)
                item.addWidget(label(f'{distance:.3f}',16,True,tone('#975300','#ffdd36'),True))
                rows.addWidget(line)
            rows.addSpacing(9)
            rows.addWidget(label('标签与音频特征',14,True,text))
            rows.addSpacing(2)
        for k in ('标签','音色','强弱','动态','节奏','速度','声场','频段分布'):
            values=record['labels'] if k=='标签' else record['tags'].get(k,[])
            if not values: continue
            line=QFrame()
            line.setObjectName('infoRow')
            line.setStyleSheet('QFrame#infoRow{background:'+field+'}')
            item=box(line,padding=(12,8,12,8),gap=9)
            key=label(k,13,False,grey)
            key.setFixedWidth(76)
            item.addWidget(key)
            value=label('  ·  '.join(values),14,True,text)
            if k=='标签' and record.get('composer_source') and set(values).intersection(record['auto']['作者']):
                value.setToolTip('、'.join(record['auto']['作者'])+' · '+record['composer_source'])
            value.setWordWrap(True)
            value.setTextInteractionFlags(Qt.TextSelectableByMouse)
            item.addWidget(value,1)
            rows.addWidget(line)
        rows.addStretch()
        scroll.setWidget(listing)
        layout.addWidget(scroll,1)
        end=box(None,gap=10)
        end.addStretch()
        edit=button('编辑标签',kind='dark',height=34,width=90)
        edit.clicked.connect(lambda:self.done(2))
        end.addWidget(edit)
        done=button('关闭',kind='primary',height=34,width=78)
        done.clicked.connect(self.accept)
        end.addWidget(done)
        layout.addLayout(end)


class Temperature(Slider):
    def __init__(self):
        super().__init__(True)
        self.setMinimumWidth(149)
        self.setAccessibleName('随机游走温度')
        self.setToolTip('低温优先选择相似歌曲，高温更容易跨组。主动点选的歌曲会影响后续选曲。')

    def paintEvent(self,event):
        p=QPainter(self)
        w=self.width()-14
        x=round(w*self.value()/100)
        for n in range(41):
            h=10 if n%10==0 else 6 if n%2==0 else 4
            p.fillRect(7+round(w*n/40),11-h//2,2,h,
                       QColor(tone('#ae7700',YELLOW) if n*2.5<=self.value() else tone('#b5bdc5','#62676d')))
        p.setPen(QPen(QColor(tone('#795900','#191b20')),1))
        p.setBrush(QColor(YELLOW))
        p.drawPolygon(QPolygon([QPoint(x+7,1),QPoint(x+14,11),QPoint(x+7,21),QPoint(x,11)]))


class UniverseHeader(QFrame):
    def paintEvent(self,event):
        super().paintEvent(event)
        p=QPainter(self)
        brand_line(p,self.width())


class Universe(QWidget):
    built=pyqtSignal(int,object,object,str,bool)
    def __init__(self,player):
        super().__init__()
        self.player=player
        self.model=None
        self.records={}
        self.revision=0
        self.signature=None
        self.history=[]
        # Most recent plays in insertion order, separate from the Back stack.
        # Manual selection and rewinding can revisit an ID but never erase it.
        self.recent={}
        # Resolve the chosen track against the latest clustering on each step.
        # Group numbers can change after edits, rescans or weight changes.
        self.preferred=None
        self.pending=False
        self.analyzing=False
        layout=box(self,True)
        self.top=UniverseHeader()
        self.top.setObjectName('universeTop')
        self.top.setFixedHeight(70)
        layout.addWidget(self.top)
        top=box(self.top,padding=(18,3,20,0),gap=11)
        self.home=button(' 返回歌单','list','返回歌单模式  Esc',height=34,width=100)
        self.home.clicked.connect(player.leave_universe)
        top.addWidget(self.home)
        self.mark=QLabel()
        self.mark.setFixedSize(36,36)
        top.addWidget(self.mark)
        names=box(None,True,gap=0)
        self.name=label('内化宇宙',19,True)
        self.caption=label('CLUSTER  /  3D',11,True,mono=True)
        names.addWidget(self.name)
        names.addWidget(self.caption)
        top.addLayout(names)
        self.summary=label('',12)
        top.addSpacing(9)
        top.addWidget(self.summary)
        top.addStretch()
        self.find=QLineEdit()
        self.find.setClearButtonEnabled(True)
        self.find.setPlaceholderText('搜索歌曲、标签…')
        self.find.setFixedHeight(34)
        self.find.addAction(icon('search','#929aa5',17),QLineEdit.LeadingPosition)
        top.addWidget(self.find)
        self.less=button('−',tip='缩小',height=34,width=34)
        self.more=button('+',tip='放大',height=34,width=34)
        self.fit=button('全景',tip='恢复全景 · 左键旋转 / 中键平移 / 滚轮缩放',height=34,width=52)
        for b in (self.less,self.more,self.fit): top.addWidget(b)
        self.plane=ClusterPlane(palette_file=cluster_tags.FILE.with_name('cluster-colors.json'))
        layout.addWidget(self.plane,1)
        self.less.clicked.connect(lambda:self.plane.zoom_by(.8))
        self.more.clicked.connect(lambda:self.plane.zoom_by(1.25))
        self.fit.clicked.connect(lambda:self.plane.fit_view())
        self.find.textChanged.connect(self.plane.set_query)
        self.plane.activated.connect(self.pick)
        self.plane.editRequested.connect(self.classify)
        self.plane.hovered.connect(self.hint)

        bottom=self.bottom=QFrame()
        bottom.setObjectName('universeBottom')
        layout.addWidget(bottom)
        stack=box(bottom,True,(19,1,19,13),4)
        row=box(None,gap=10)
        stack.addLayout(row)
        stack.setContentsMargins(18,13,18,13)
        self.cover=QLabel()
        self.cover.setFixedSize(52,52)
        row.addWidget(self.cover)
        self.track=Text('',16,WHITE,True)
        self.tags=Text('',12,'#b6c1ce')
        song=box(None,True,gap=0)
        song.addWidget(self.track)
        song.addWidget(self.tags)
        row.addLayout(song,1)
        self.editTags=button(' 歌曲分析','cluster','查看当前歌曲的自动分析结果',kind='dark',height=34,width=94,sz=16)
        self.editTags.clicked.connect(lambda:self.inspect_record(player.song))
        row.addWidget(self.editTags)
        self.balance=QWidget()
        weighting=box(self.balance,True,gap=2)
        heading=box(None,gap=4)
        self.tagRatio=label('',12,True)
        self.audioRatio=label('',12,True)
        heading.addWidget(self.tagRatio)
        heading.addStretch()
        heading.addWidget(self.audioRatio)
        weighting.addLayout(heading)
        self.weight=Slider(True)
        self.weight.setAccessibleName('音频权重')
        self.weight.setToolTip('左侧按共同标签、曲库里的标签搭配和纽约爱乐节目单中的关联比较。\n'
                               '右侧按音频特征和时长比较。缺少一项时只比较可用的信息。')
        self.weight.setValue(int(player.conf.get('audio_weight',40)))
        self.weight.valueChanged.connect(self.show_ratio)
        self.show_ratio(self.weight.value())
        self.reweight=QTimer(self,singleShot=True,interval=110)
        self.reweight.timeout.connect(lambda:self.rebuild(True))
        self.weight.committed.connect(self.change_weight)
        weighting.addWidget(self.weight)
        row.addWidget(self.balance)
        row.addSpacing(5)
        self.heat=QWidget()
        controls=box(self.heat,True,gap=2)
        head=box(None,gap=8)
        self.temperatureTitle=label('游走温度',13,True,WHITE)
        head.addWidget(self.temperatureTitle)
        self.mode=label('',12,False,'#aeb6be')
        head.addWidget(self.mode)
        head.addStretch()
        self.value=label('',15,True,YELLOW,True)
        head.addWidget(self.value)
        controls.addLayout(head)
        self.temp=Temperature()
        self.temp.setValue(int(player.conf.get('temperature',50)))
        self.temp.valueChanged.connect(self.set_temperature)
        self.temp.committed.connect(lambda v:player.save_conf())
        self.set_temperature(self.temp.value())
        controls.addWidget(self.temp)
        row.addWidget(self.heat)
        self.built.connect(self.receive)
        self.apply_theme()

    def apply_theme(self):
        bg=tone('#f7f8fa','#191b1e')
        fg=tone('#13191f','#eef1f4')
        sub=tone('#525a63','#b5bdc8')
        line=tone('#d2d8df','#393d43')
        buttonbg=tone('#e5e9ed','#292c30')
        self.top.setStyleSheet('QFrame#universeTop{background:'+bg+';border-bottom:1px solid '+line+';border-top:3px solid transparent}')
        self.bottom.setStyleSheet('QFrame#universeBottom{background:'+bg+';border-top:1px solid '+line+'}')
        self.editTags.setStyleSheet('QPushButton{border:1px solid '+line+';background:'+buttonbg+';color:'+fg+'} QPushButton:hover{background:'+line+'}')
        self.editTags.setIcon(icon('cluster',fg,16))
        self.track.color=QColor(fg)
        self.tags.color=QColor(sub)
        self.track.update()
        self.tags.update()
        self.temperatureTitle.setStyleSheet('color:'+fg)
        self.tagRatio.setStyleSheet('color:'+fg)
        self.audioRatio.setStyleSheet('color:'+tone('#365c91','#b8ceff'))
        self.weight.update()
        self.mode.setStyleSheet('color:'+sub)
        self.value.setStyleSheet('color:'+tone('#886000',YELLOW))
        self.temp.update()
        self.mark.setPixmap(brand_mark(31))
        self.mark.setAlignment(Qt.AlignCenter)
        self.name.setStyleSheet('color:'+fg)
        for item in (self.caption,self.summary):item.setStyleSheet('color:'+sub)
        self.find.setStyleSheet('QLineEdit{color:'+fg+';background:'+buttonbg+';border:1px solid '+line+';padding:0 8px} QLineEdit:focus{border-color:#d6a900}')
        for b in (self.fit,self.more,self.less,self.home):
            b.setStyleSheet('QPushButton{color:'+fg+';background:'+buttonbg+';border:0} QPushButton:hover{background:'+line+'}')
        self.home.setIcon(icon('list',fg,17))
        for b in (self.more,self.less): b.setFont(font(19))
        self.plane.update()

    def resizeEvent(self,event):
        width=self.width()
        self.find.setFixedWidth(max(142,min(320,int(width*.224))))
        self.heat.setFixedWidth(max(153,min(260,int(width*.22))))
        self.balance.setFixedWidth(max(139,min(252,int(width*.20))))
        self.cover.setVisible(width>=820)
        self.summary.setVisible(width>=810)
        self.mark.setVisible(width>=740)
        self.fit.setVisible(width>=655)
        super().resizeEvent(event)

    def set_temperature(self,value):
        self.value.setText('%.2f'%(value/100.))
        self.mode.setText('最近邻' if not value else '相近' if value<30 else '探索' if value<70 else '跨组' if value<100 else '跨组随机')

    def show_ratio(self,value):
        self.tagRatio.setText(f'标签 {100-value}%')
        self.audioRatio.setText(f'音频 {value}%')

    def change_weight(self,value):
        self.player.save_conf()
        self.reweight.start()

    def hint(self,uid):
        if uid in self.records:
            self.track.setText(self.records[uid]['title'])
            self.cover.setPixmap(self.player.cover(uid,52))
            self.tags.setText(self.tagline(uid))
        else:
            current=self.player.byid.get(self.player.song,{})
            self.track.setText(current.get('title','音乐目录里还没有歌曲'))
            if current: self.cover.setPixmap(self.player.cover(self.player.song,52))
            self.tags.setText(self.tagline(self.player.song))

    def tagline(self,uid):
        record=self.records.get(uid)
        if not record: return ''
        return '   /   '.join(record['labels']) or duration(record['duration'])

    def playing(self):
        p=self.player
        if p.in_universe and self.model is not None:
            self.plane.set_current(p.song,p.playing)

    def refresh(self):
        p=self.player
        track=p.byid.get(p.song)
        self.track.setText(track['title'] if track else '音乐目录里还没有歌曲')
        self.tags.setText(self.tagline(p.song))
        if track: self.cover.setPixmap(p.cover(p.song,52))
        else: self.cover.clear()
        self.editTags.setEnabled(p.song in self.records)
        self.playing()

    def display_record(self,record):
        # The analysis worker still compares this result to its second pass.
        # Copy the row before applying the latest local display name.
        track=self.player.byid.get(record['id'],{})
        return dict(record,title=track.get('title',record['title']),search=track.get('search',''))

    def update_title(self,uid):
        if uid in self.records:
            row=self.records[uid]
            row.update(self.display_record(row))
            self.plane.update_title(uid)
        if uid==self.player.song:
            self.track.setText(self.player.byid[uid]['title'])

    def rebuild(self,force=False):
        p=self.player
        tracks=list(p.tracks)
        sig=tuple(t['src'] for t in tracks)
        if sig==self.signature and not force: return
        self.signature=sig
        self.analyzing=True
        self.revision+=1
        rev=self.revision
        weight=self.weight.value()/100.
        self.history=[k for k in self.history if k in p.byid]
        self.recent=dict.fromkeys(k for k in self.recent if k in p.byid)
        if self.preferred not in p.byid:self.preferred=None
        self.summary.setText('正在整理标签…')
        def cancelled():
            return self.revision!=rev or p.closing
        def group(items):
            # Pending files must never displace the existing map.
            confirmed=[r for r in items if r['confirmed']]
            model=cluster_model.build(confirmed,weight)
            if len(confirmed)<2 and len(items)>len(confirmed):
                model['fallback']=cluster_model.build(items,weight)
            return model
        def run():
            try:
                items=cluster_tags.get_records(tracks)
                if cancelled(): return
                model=group(items)
                if cancelled(): return
                self.built.emit(rev,items,model,'',False)
                refined=cluster_tags.analyze(tracks,cancelled=cancelled)
                if cancelled(): return
                if items!=refined:
                    self.built.emit(rev,refined,group(refined),'',True)
                else: self.built.emit(rev,None,None,'',True)
            except Exception as exc:
                if not cancelled(): self.built.emit(rev,None,None,str(exc) or '无法读取标签',True)
        threading.Thread(target=run,daemon=True).start()

    def receive(self,rev,records,model,error,finished):
        if rev!=self.revision or self.player.closing: return
        if finished:self.analyzing=False
        if error:
            self.signature=None
            self.player.notice('聚类分析未完成 · '+error[:100])
        if model is not None:
            self.model=model
            records=[self.display_record(r) for r in records]
            self.records={r['id']:r for r in records}
            self.player.calibrate_accent()
            self.plane.set_data(records,model)
            self.plane.set_query(self.find.text())
            self.refresh()
            if self.pending:
                self.pending=False
                self.plane.enter()
        n=len(set(self.model['groups'].values())) if self.model else 0
        status='  ·  分析音色中' if not finished else ''
        count=len(self.model['ids']) if self.model else 0
        self.summary.setText(f'{count} 首   /   {n} 组'+status)
        self.summary.setToolTip('拖动画布，滚轮缩放。点击歌曲开始播放，右键编辑标签。')

    def enter(self):
        # The walk's recent choices affect both Back and its recency penalty.
        # Leave them untouched across visits, including a step during the film.
        self.refresh()
        self.pending=self.model is None
        if not self.pending: self.plane.enter()

    def inspect_record(self,uid):
        if uid not in self.records: return
        dialog=RecordInfo(self,self.records[uid])
        result=dialog.exec_()
        dialog.deleteLater()
        if result==2:self.classify(uid)

    def classify(self,uid):
        from classify import ClassificationDialog
        if uid not in self.records or uid not in self.player.byid:return
        source=self.player.byid[uid]['src']
        dialog=ClassificationDialog(self,self.records[uid],self.records)
        try:
            while dialog.exec_()==QDialog.Accepted:
                if self.player.byid.get(uid,{}).get('src')!=source:
                    self.player.notice('文件已变更，请重新选择歌曲。')
                    return
                try:
                    cluster_tags.save_labels(uid,dialog.labels,dialog.confirmed)
                except ValueError as exc:
                    from PyQt5.QtWidgets import QMessageBox
                    QMessageBox.warning(self,'标签未保存',str(exc))
                    continue
                self.find.clear()
                self.rebuild(True)
                break
        finally:
            dialog.deleteLater()

    def remember(self,uid):
        if uid:
            self.recent.pop(uid,None)
            self.recent[uid]=None

    def walk_pool(self):
        # Preserve the existing map during a rebuild. Pending songs join the
        # fallback pool only when the live map itself cannot support a walk.
        live=self.player.byid
        pool=self.model or {}
        if sum(k in live for k in pool.get('ids',()))>=2:
            return pool
        fallback=pool.get('fallback')
        if fallback and live.keys()<=set(fallback['ids']):
            return fallback
        return {'ids':list(live)}

    def pick(self,uid):
        p=self.player
        if not p.walking or uid not in p.byid: return
        if uid!=p.song or not p.playing:self.preferred=uid
        if p.song==uid:
            p.toggle()
            return
        self.remember(p.song)
        if p.song in p.byid: self.history=(self.history+[p.song])[-500:]
        p.play_id(uid)

    def step(self,direction):
        p=self.player
        if not p.walking or not p.byid: return
        self.remember(p.song)
        if direction<0:
            while self.history:
                uid=self.history.pop()
                if uid in p.byid and uid!=p.song: return p.play_id(uid)
            p.seek(p.limits['start'] if p.limits['enabled'] else 0,False)
            return
        pool=self.walk_pool()
        uid=cluster_model.choose_next(pool,p.song,self.temp.value()/100.,
                                      self.recent,available=p.byid,
                                      preferred=self.preferred if pool is self.model else None)
        if uid and uid!=p.song: self.history=(self.history+[p.song])[-500:]
        if uid: p.play_id(uid)
