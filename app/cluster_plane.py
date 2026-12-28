"""Interactive perspective view of the music library. Qt units are logical pixels."""
from functools import lru_cache
from math import asin, exp, atan2, cos, degrees, floor, pi, sin, sqrt, hypot
from random import Random
from time import monotonic
from unicodedata import normalize

from PyQt5.QtCore import QEvent, Qt, QPointF, QRectF, QTimer, pyqtSignal
from PyQt5.QtGui import (QColor, QFontMetrics, QLinearGradient, QPainter, QPen,
                         QPixmap, QPolygonF, QRadialGradient)
from PyQt5.QtWidgets import QApplication, QWidget, QToolTip

from desktop_ui import dark, duration, font
from space_sky import DAYLIGHT,Sky,glow,starburst,cross_flare
from gem_palette import FOCUS, GemPalette, caption, tint as _tint
import prism

HOME_YAW, HOME_PITCH = 0., 0.
TAU = 2*pi


@lru_cache(maxsize=240)
def _distant_star(tint, radius, density):
    """Reuse the four-ray silhouette in large maps without per-frame gradients."""
    half=radius*6
    sprite=QPixmap(round(2*half*density),round(2*half*density))
    sprite.setDevicePixelRatio(density)
    sprite.fill(Qt.transparent)
    p=QPainter(sprite)
    p.setRenderHint(QPainter.Antialiasing)
    p.translate(half,half)
    cross_flare(p,radius*.39,tint)
    p.end()
    return sprite,QPointF(half,half)


def _color(tint, alpha=255):
    c = QColor(tint)
    c.setAlpha(max(0, min(255, int(alpha))))
    return c


def _mix(a, b, t):
    return a + (b - a) * t


def _ease(t):
    t = max(0., min(1., t))
    return t * t * (3. - 2. * t)


def _fold(text):
    return normalize('NFKC', str(text or '')).casefold()


@lru_cache(maxsize=1700)
def _label(title,px,bold,width):
    f=font(px,bold)
    fm=QFontMetrics(f)
    text=fm.elidedText(title,Qt.ElideRight,width)
    return f,text,fm.horizontalAdvance(text)+12,px+8


@lru_cache(maxsize=24)
def _haze(tint):
    img = QPixmap(320, 320)
    img.fill(Qt.transparent)
    p = QPainter(img)
    g = QRadialGradient(160, 160, 160)
    for x, a in ((0, 255), (.22, 167), (.47, 76), (.76, 15), (1, 0)):
        g.setColorAt(x, _color(tint, a))
    p.fillRect(img.rect(), g)
    p.end()
    return img


def _connections(groups, points, model=None):
    """Use musical distances for small groups, breaking ties geometrically."""
    model=model or {}
    matrix=model.get('distances')
    indices={k:i for i,k in enumerate(model.get('ids',()))}
    metric=matrix is not None and len(indices)<=320 and points.keys()<=indices.keys()
    edges = []
    centers = {}
    for gid, members in groups.items():
        centers[gid] = sum((points[k] for k in members), QPointF()) / len(members)
        if len(members) < 2:
            continue
        if len(members) > 52:
            # Bound graph construction even for one very large cluster.
            order = sorted(members, key=lambda key: points[key].x())
            for i in range(1, len(order)):
                a = order[i]
                b = min(order[max(0,i-14):i], key=lambda k: (points[k]-points[a]).manhattanLength())
                edges.append((a, b, False))
            continue
        # Prim's algorithm. The small clusters get a minimum spanning tree.
        inside = members[0]
        todo = dict.fromkeys(members[1:], ((float('inf'),float('inf')), None))
        while todo:
            for k, (cost, other) in todo.items():
                v = points[k] - points[inside]
                d = (matrix[indices[k],indices[inside]] if metric else 0.,QPointF.dotProduct(v,v))
                if d < cost:
                    todo[k] = d, inside
            inside = min(todo, key=lambda key: todo[key][0])
            edges.append((inside, todo.pop(inside)[1], False))
    connected = set()
    for g in list(groups)[:60]:
        if len(groups) == 1:
            break
        h = min((k for k in centers if k != g), key=lambda k: (centers[k]-centers[g]).manhattanLength())
        if (h,g) in connected:
            continue
        a = min(groups[g], key=lambda key: (points[key]-centers[h]).manhattanLength())
        b = min(groups[h], key=lambda key: (points[key]-points[a]).manhattanLength())
        edges.append((a,b,True))
        connected.add((g,h))
    return edges


class _Occupied:
    """Nearby captions and node discs only, independent of library size."""
    def __init__(self):
        self.cells={}

    @staticmethod
    def _keys(r):
        for x in range(floor(r.left()/96),floor(r.right()/96)+1):
            for y in range(floor(r.top()/48),floor(r.bottom()/48)+1):
                yield x,y

    def add(self,rect):
        for key in self._keys(rect):
            self.cells.setdefault(key,[]).append(rect)

    def overlaps(self,rect):
        return any(r.intersects(rect) for key in self._keys(rect)
                   for r in self.cells.get(key,()))


class PendingTray(QWidget):
    """A small screen-anchored inbox. Only its visible rows animate while idle."""
    def __init__(self,plane):
        super().__init__(plane)
        self.plane=plane
        self.ids=[]
        self.rows=[]
        self.index=0
        self.hover=''
        self.setToolTip('左键试听，右键编辑标签')
        self.timer=QTimer(self,interval=40)
        self.timer.timeout.connect(self.update)
        self.setMouseTracking(True)
        self.hide()

    def showEvent(self,e):
        super().showEvent(e)
        self.timer.start()

    def hideEvent(self,e):
        self.timer.stop()
        self.hover=''
        super().hideEvent(e)

    def arrange(self,ids):
        self.ids=ids
        if not ids:
            self.rows=[]
            self.hide()
            return
        cap=max(1,min(9,(self.plane.height()-92)//46))
        self.index=min(max(self.index,0),max(0,len(ids)-cap))
        self.rows=ids[self.index:self.index+cap]
        if self.hover not in self.rows:self.hover=''
        width=max(156,min(227,round(self.plane.width()*.24)))
        self.setGeometry(13,15,width,44+46*len(self.rows))
        self.show()
        self.update()

    def at(self,y):
        n=(y-37)//46
        return self.rows[n] if 0<=n<len(self.rows) else ''

    def origin(self,key):
        i=self.rows.index(key) if key in self.rows else 0
        return QPointF(self.x()+26,self.y()+60+i*46)

    def mouseMoveEvent(self,e):
        self.hover=self.at(e.y())
        self.setCursor(Qt.PointingHandCursor if self.hover else Qt.ArrowCursor)
        self.plane._hover_to(self.hover)

    def leaveEvent(self,e):
        self.hover=''
        self.plane._hover_to('')

    def mousePressEvent(self,e):
        key=self.at(e.y())
        if not key:return
        if e.button()==Qt.RightButton:
            self.plane.editRequested.emit(key)
        elif e.button()==Qt.LeftButton:
            self.plane.activated.emit(key)

    def wheelEvent(self,e):
        self.index+=1 if e.angleDelta().y()<0 else -1
        self.arrange(self.ids)
        self.hover=self.at(e.y())
        self.plane._hover_to(self.hover)
        e.accept()

    def paintEvent(self,e):
        p=QPainter(self)
        p.setRenderHints(QPainter.Antialiasing|QPainter.SmoothPixmapTransform)
        plane=self.plane
        night=dark() or not DAYLIGHT
        now=monotonic()
        w=self.width()
        main='#f0f3f6' if night else '#1d232a'
        sub='#b7bec7' if night else '#525d69'
        gold='#ffdb53' if night else '#a06900'
        p.fillRect(self.rect(),_color('#171a1f' if night else '#f8f9fb',232))
        p.fillRect(0,0,37,3,QColor('#ffda19'))
        p.setFont(font(14,True))
        p.setPen(QColor(main))
        p.drawText(13,23,'待分类')
        p.setPen(QColor(gold))
        p.setFont(font(12,True,'Consolas'))
        p.drawText(QRectF(61,5,w-75,24),Qt.AlignRight|Qt.AlignVCenter,
                   ('%02d–%02d / '%(self.index+1,self.index+len(self.rows)) if len(self.ids)>len(self.rows) else '')+'%02d'%len(self.ids))
        for i,key in enumerate(self.rows):
            y=37+46*i
            p.fillRect(12,y,w-24,1,_color(sub,48))
            lit=key==self.hover or plane._current==key
            if lit:p.fillRect(0,y,w,46,_color(gold,26))
            phase=now*3.8-i*.76
            bounce=5.5*max(0.,sin(phase))**2
            p.setPen(Qt.NoPen)
            p.setBrush(_color(gold,104-bounce*10))
            p.drawEllipse(QPointF(26,y+39),7.-bounce*.4,1.2)
            p.save()
            p.translate(26,y+23-bounce)
            prism.draw(p,(33.,21.,1.1),18,now*.26+i,.18*sin(phase*.2),10+11*sin(phase*.25),form=i%2)
            p.restore()
            r=plane._records[key]
            for s,px,bold,c,dy in ((r.get('title',''),13,True,gold if lit else main,19),
                                     (' · '.join(r.get('labels',[])[:3]) or '添加标签',11,False,sub,36)):
                p.setPen(QColor(c))
                p.setFont(font(px,bold))
                p.drawText(50,y+dy,p.fontMetrics().elidedText(s,Qt.ElideRight,w-60))
        # Redraw the departing gem over the tray until it clears the other rows.
        if plane._motion and plane._departures:
            p.translate(-self.x(),-self.y())
            for key in plane._departures:
                if key in plane._visible:
                    plane._node(p,key,plane._visible[key],night)
        p.end()


class ClusterPlane(QWidget):
    activated = pyqtSignal(str)
    editRequested = pyqtSignal(str)
    hovered = pyqtSignal(str)

    def __init__(self, parent=None, *, palette_file=None):
        super().__init__(parent)
        self.setAttribute(Qt.WA_OpaquePaintEvent)
        self.setMouseTracking(True)
        self.setCursor(Qt.OpenHandCursor)
        self.setFocusPolicy(Qt.ClickFocus)
        self._sky=Sky()
        self._moving_layer=None
        self._coast=self._dolly=None
        self._world=700.
        self._size=42.
        self._velocity=(0.,0.)
        self._last_input=0.
        self._records, self._target, self._points = {}, {}, {}
        self._group, self._groups = {}, {}
        self._palette = GemPalette(palette_file)
        self._group_tones, self._tones = {}, {}
        self._light_move=None
        self._star_room={}
        self._edges, self._titles, self._visible = [], {}, {}
        self._search, self._matches = {}, set()
        self._query = self._current = self._hover = ''
        self._playing = False
        self._press = self._motion = self._camera = self._jump = None
        self._drag = self._pending_entry = False
        self._fit = True
        self._center = QPointF()
        self.portal_focus=0.
        self._scale = self._fit_scale = 1.
        self._timer = QTimer(self, interval=20)
        self._timer.setTimerType(Qt.PreciseTimer)
        self._timer.timeout.connect(self._tick)
        self.tray=PendingTray(self)
        self._waiting=[]
        self._departures={}
        self._radius=17.
        self._radii,self._depth,self._z,self._origin_z={},{},{},{}
        self._turn,self._pitch=HOME_YAW,HOME_PITCH
        self._focal=1250.
        self._seed={}
        self._scene_time=monotonic()
        self._interacted=False
        self._hover_start=0.
        self._projection={}
        self._last_label_points={}
        self._shadow_ink={}

    def showEvent(self,e):
        super().showEvent(e)
        if self._points:
            self._timer.start(24)

    def hideEvent(self,e):
        self._timer.stop()
        self._press=None
        self._drag=False
        self._moving_layer=None
        super().hideEvent(e)

    def _arrange_tray(self):
        self.tray.arrange([k for k in self._waiting if k in self._matches])

    @staticmethod
    def _search_text(record):
        fields=[record.get(k,'') for k in ('title','artist','album','search')]
        fields.extend(record.get('labels',[]))
        return _fold(' '.join(str(s) for s in fields))

    def update_title(self,uid):
        # Refresh text in place. Preserve the current camera, nodes and walk.
        if uid not in self._records:return
        self._search[uid]=self._search_text(self._records[uid])
        if self._query in self._search[uid]:self._matches.add(uid)
        else:self._matches.discard(uid)
        self._arrange_tray()
        self.tray.update()
        self.update()

    def set_data(self, records, model):
        model = model or {}
        positions = model.get('positions', {})
        old_waiting=set(self._waiting)
        self._press=None
        self._drag=False
        self._records = {r['id']:r for r in records}
        self._waiting=[k for k in self._records if k not in positions]
        self._target = {k:QPointF(*positions[k]) for k in positions if k in self._records}
        self._group = {k:model.get('groups', {}).get(k, 0) for k in self._target}
        old_depth=self._depth
        self._depth = {k:float(model.get('depths',{}).get(k,0.)) for k in self._target}
        self._seed = {k:Random(k).uniform(0.,TAU) for k in self._target}
        self._world=max(240.,max((sqrt(p.x()**2+p.y()**2+self._depth[k]**2)
                                        for k,p in self._target.items()),default=0.))
        self._size=float(model.get('radius',42.))
        arrivals={k:self.tray.origin(k) for k in old_waiting.intersection(self._target)}
        self._groups = {}
        self._search = {}
        for k, r in self._records.items():
            if k in self._target:self._groups.setdefault(self._group[k], []).append(k)
            self._search[k] = self._search_text(r)
        self._group_tones, target_light = self._palette.assign(self._records, self._groups, model)
        now=monotonic()
        self._advance_light(now)
        origin={k:self._tones.get(k,178. if k in arrivals else tone) for k,tone in target_light.items()}
        if self.isVisible() and origin!=target_light:
            if self._light_move is None or self._light_move[3]!=target_light:
                self._light_move=now,(.92 if arrivals else .65),origin,target_light
            self._tones=origin
        else:
            self._light_move=None
            self._tones=target_light
        self._edges = _connections(self._groups, self._target, model)
        self._matches = {k for k,s in self._search.items() if self._query in s}
        self._arrange_tray()
        self._hover_to('')
        self._visible, self._titles = {}, {}
        if self._pending_entry and self._target:
            self.enter()
        elif (self._points or arrivals) and self._target and (self._points != self._target or old_depth!=self._depth) and self.isVisible():
            for k,point in arrivals.items():
                self._points[k]=self._center+(point-QPointF(self.width()/2,self.height()/2))/self._scale
            self._animate_positions(False)
            self._departures=arrivals
            if self._fit or arrivals:
                self.fit_view()
        else:
            self._motion = None
            self._points = self._target.copy()
            self._z = self._depth.copy()
            if old_waiting!=set(self._waiting) and self._target and self._fit and self.isVisible():
                self.fit_view()
            elif self._fit or not self._target:self._place_camera()
        if self.isVisible() and self._points:self._timer.start(24)
        self.update()

    def set_current(self, track_id, playing):
        old = self._current
        self._current = track_id or ''
        self._playing = bool(playing)
        if self._current != old and self._current in self._target:
            if old in self._target and self.isVisible():
                self._jump = (monotonic(), old, self._current)
                self._timer.start()
            self._follow(self._current)
        self.update()

    def set_query(self, text):
        self._query = _fold(text).strip()
        self._matches = {k for k,s in self._search.items() if self._query in s}
        self._arrange_tray()
        if len(self._matches)==1 and self._query:
            self._follow(next(iter(self._matches)))
        self.update()

    def enter(self):
        self._pending_entry = not self._records
        if self._fit or not self._target:
            self._place_camera()
        else:
            # Keep the session's manual camera. A new track may have become
            # current while the map was hidden. Reframe only an offscreen one.
            self._camera=self._coast=self._dolly=None
            left=self.tray.width()+30 if self.tray.ids else 0.
            w,h=self.width(),self.height()
            def visible(key):
                pt,size=self._project(self._target[key],self._depth[key])
                return (size>0 and left+22. < pt.x()+w/2 < w-22.
                        and 22. < pt.y()+h/2 < h-22.)
            if self._current in self._target:
                if not visible(self._current):
                    x,y,z=self._coords(self._current)
                    self._center=QPointF(x,y)
                    self._scale=self._zoom_at(max(self.eye_distance(),z+self._size*self._focal/120.))
            elif not any(visible(key) for key in self._target):
                self._place_camera()
        self._animate_positions(True)

    def _portal_center(self):
        window=self.window()
        return QPointF(self.mapFrom(window,window.rect().center()))

    def focus_portal(self,value):
        # A transient projection. Cancelling a departure leaves the user's
        # zoom, pan and graph layout exactly where they were.
        if self.portal_focus!=value:
            self.portal_focus=value
            self.update()

    def _animate_positions(self, entry):
        if not self._target:
            return
        self._departures={}
        self._resume_entry=entry and not self._fit
        if self._resume_entry:
            # At deep zoom z=0 may be behind the eye. Project the final cloud
            # and unfold it from the portal in screen space, as on departure.
            origin=self._target.copy()
            self._origin_z=self._depth.copy()
        else:
            start = QPointF(self._center)
            if entry:
                start+=(self._portal_center()-QPointF(self.width()/2,self.height()/2))/self._scale
            origin = {k:QPointF(start if entry else self._points.get(k, start)) for k in self._target}
            self._origin_z={k:0. if entry else self._z.get(k,0.) for k in self._target}
        self._z=self._origin_z.copy()
        self._motion = (monotonic(), origin, entry)
        self._points = origin.copy()
        self._timer.start()
        self.update()

    def _orient(self, x, y, z, home=False):
        yaw,pitch=(HOME_YAW,HOME_PITCH) if home else (self._turn,self._pitch)
        a,b,c,d=cos(yaw),sin(yaw),cos(pitch),sin(pitch)
        xx=a*x+b*z
        zz=-b*x+a*z
        return xx,c*y-d*zz,d*y+c*zz

    def _coords(self,key):
        pt=self._target[key]
        return self._orient(pt.x(),pt.y(),self._depth[key])

    def eye_distance(self):
        # The eye can travel beyond the centre of the cloud. The scale used
        # by the HUD stays positive on both sides of z=0. Match value and
        # slope with reciprocal zoom at the transition, so there is no jerk.
        radius=.35*self._world
        d=self._focal/self._scale
        return d if d>=radius else 2*radius-radius*radius/d

    def _zoom_at(self,distance):
        radius=.35*self._world
        if distance>=radius:return self._focal/distance
        return self._focal*(2*radius-distance)/(radius*radius)

    def _project(self, pos, z):
        x,y,z=self._orient(pos.x(),pos.y(),z)
        distance=self.eye_distance()-z
        if distance<self._world*.028:return QPointF(-1.e4,-1.e4),0.
        scale=self._focal/distance
        return QPointF((x-self._center.x())*scale,(y-self._center.y())*scale),scale

    def _flat(self,key):
        x,y,_=self._coords(key)
        return QPointF(x,y)

    def _fit_box(self):
        # Tangent frustum around the whole cloud, not a rectangle scaled in 2D.
        # With z towards the eye every object must satisfy
        # |x-cx|+radius <= (eye-z)*tan(fov_x/2), likewise in the vertical.
        w,h=self.width(),self.height()
        self._focal=max(160.,h*.74)
        if not self._target:
            self._fit_scale=1.
            return QPointF(),1.
        home=[self._orient(pt.x(),pt.y(),self._depth[k],True) for k,pt in self._target.items()]
        left=self.tray.width()+10 if self.tray.ids else 0.
        side=max(32.,(w-left)*.5-43.)/self._focal
        top=max(32.,h*.5-46.)/self._focal
        rad=self._size
        def bounds(index,tangent):
            a=min(q[index]-tangent*q[2]-rad for q in home)
            b=max(q[index]+tangent*q[2]+rad for q in home)
            return .5*(a+b),.5*(b-a)/tangent
        x,dx=bounds(0,side)
        y,dy=bounds(1,top)
        near=max(q[2] for q in home)
        distance=max(dx,dy,near+rad*self._focal/max(1.,min(86.,h*.117)),self._focal/1.85)
        self._fit_scale=self._zoom_at(distance)
        if left:
            # Offset the frustum so the left-hand pending tray cannot occlude
            # a newly assigned record.
            x-=.5*left/self._fit_scale
            distance=max(distance,max(q[2]+(q[0]-x+rad)/max(.08,(w/2.-30.)/self._focal) for q in home))
            self._fit_scale=self._zoom_at(distance)
        return QPointF(x,y),self._fit_scale

    def _place_camera(self):
        self._fit=True
        self._camera=self._coast=self._dolly=None
        self._turn,self._pitch=HOME_YAW,HOME_PITCH
        self._center,self._scale=self._fit_box()
        self.update()

    def fit_view(self):
        self._fit=True
        self._fly(*self._fit_box(),home=True)

    def _fly(self, center, scale, home=False):
        self._coast=self._dolly=None
        turn=self._turn+((HOME_YAW-self._turn+pi)%TAU-pi) if home else self._turn
        self._camera=(monotonic(),QPointF(self._center),self._scale,center,scale,
                      self._turn,self._pitch,turn,HOME_PITCH if home else self._pitch)
        if self.isVisible():self._timer.start(16)

    def _follow(self, key):
        if key not in self._target or self._fit or self._drag:return
        pt,size=self._project(self._target[key],self._depth[key])
        if not size or abs(pt.x())>self.width()*.33 or abs(pt.y())>self.height()*.31:
            x,y,z=self._coords(key)
            distance=max(self.eye_distance(),z+self._size*self._focal/57)
            self._fly(QPointF(x,y),self._zoom_at(distance))

    def zoom_by(self,factor):
        self._zoom(factor,QPointF(self.width()/2,self.height()/2),True)

    def _zoom(self, factor, anchor, animated=False):
        self._camera=self._coast=None
        self._fit=False
        self._interacted=True
        # Move the eye along the ray under the pointer. The picked star stays
        # under that pixel. Other depths move by different amounts (parallax).
        origin=QPointF(self.width()/2,self.height()/2)
        direction=(anchor-origin)/self._focal
        depth=0.
        picked=False
        if self._visible:
            nearest=min(self._visible,key=lambda k:(self._visible[k]-anchor).manhattanLength())
            if nearest in self._target and (self._visible[nearest]-anchor).manhattanLength()<max(48.,self._radii.get(nearest,12.)*1.3):
                depth=self._coords(nearest)[2]
                picked=True
        old=self.eye_distance()
        start=self._dolly[2] if self._dolly and animated else old
        far=self._focal/(self._fit_scale*.245)
        distance=min(far,start-max(self._world*.1,start-depth)*(1.-1./factor))
        if factor>1.:
            near=depth+max(self._size*self._focal/144.,self._world*.038) if picked else self._world*.035
            distance=max(min(old,near),distance)
        target=self._center+direction*(old-distance)
        if animated:
            self._dolly=(monotonic(),old,distance,QPointF(self._center),target)
            self._timer.start(16)
        else:
            self._dolly=None
            self._center=target
            self._scale=self._zoom_at(distance)
        self.update()

    def _rotate(self, yaw, pitch, pivot=None):
        if pivot in self._target:
            x,y,z=self._coords(pivot)
        self._turn=yaw
        self._pitch=max(-1.53,min(1.53,pitch))
        if pivot in self._target:
            u,v,r=self._coords(pivot)
            self._center+=QPointF(u-x,v-y)
            self._scale=self._zoom_at(self.eye_distance()+r-z)

    def _camera_step(self,now):
        if self._coast:
            start,turn,pitch,dx,dy,pivot=self._coast
            t=now-start
            q=.178*(1.-exp(-t/.178))
            self._rotate(turn+dx*q,pitch+dy*q,pivot)
            if t>.72:self._coast=None
        if self._dolly:
            start,old,distance,pos,dest=self._dolly
            u=1.-(1.-min(1.,(now-start)/.17))**3
            self._scale=self._zoom_at(_mix(old,distance,u))
            self._center=_mix(pos,dest,u)
            if u>=1.:self._dolly=None

    def _advance_light(self,now):
        if self._light_move is None:return
        start,duration,before,after=self._light_move
        t=_ease((now-start)/duration)
        if t>=1.:
            self._light_move=None
            self._tones=after
        else:
            # Interpolate on the spectral curve, including when the user
            # changes the weighting again midway through a transition.
            self._tones={k:_mix(before[k],v,t) for k,v in after.items()}

    def _tick(self):
        now = monotonic()
        self._advance_light(now)
        self._camera_step(now)
        if self._camera:
            start, origin, value, dest, zoom, yaw0, pitch0, yaw1, pitch1 = self._camera
            t = _ease((now-start)/.44)
            self._center, self._scale = _mix(origin,dest,t), _mix(value,zoom,t)
            self._turn, self._pitch = _mix(yaw0,yaw1,t), _mix(pitch0,pitch1,t)
            if t>=1.:
                self._camera = None
        if self._motion:
            start, origin, entry = self._motion
            t = (now-start)/(.92 if entry or self._departures else .65)
            if t>=1.:
                self._motion = None
                self._departures={}
                self._points = self._target.copy()
                self._z=self._depth.copy()
            else:
                for i,(key,end) in enumerate(self._target.items()):
                    a = origin[key]
                    self._z[key]=_mix(self._origin_z[key],self._depth[key],_ease(t))
                    if entry:
                        u = max(0., min(1., (t-.135*((i*11)%17)/16)/.865))
                        # A narrow outward spiral unwinds into the cluster.
                        d = end-a
                        angle = (1-u)**2*1.08
                        self._points[key] = a+QPointF(d.x()*cos(angle)-d.y()*sin(angle),
                                                       d.x()*sin(angle)+d.y()*cos(angle))*(1.-(1.-u)**3)
                    elif key in self._departures:
                        # The start belongs to a fixed row, the destination to a moving camera.
                        pos=self._departures[key]-QPointF(self.width()/2,self.height()/2)
                        a=self._center+pos/self._scale
                        self._points[key]=_mix(a,end,_ease(t))-QPointF(0,39*sin(t*3.14159)/self._scale)
                    else:
                        self._points[key] = _mix(a,end,_ease(t))
        if self._jump and now-self._jump[0]>=.89:
            self._jump = None
        if not self.isVisible() or not self._points:
            self._timer.stop()
        elif self.window().isMinimized():
            self._timer.setInterval(300)
            return
        else:
            hz=16 if self._motion or self._light_move or self._camera or self._jump or self._drag or self._dolly or self._coast else 33 if len(self._visible)<90 else 66
            if self._timer.interval()!=hz:self._timer.setInterval(hz)
        self.update()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        # A stacked page may momentarily have zero height during a mini-window
        # switch. Preserve the camera until the viewport is usable again.
        if self.width()<2 or self.height()<2:return
        self._arrange_tray()
        if self._fit:
            self._place_camera()
        else:
            oldf=self._focal
            self._fit_box()
            self._scale*=self._focal/oldf
            self._coast=self._dolly=None

    def _at(self, pos):
        best = (float('inf'), '')
        for k, v in self._visible.items():
            delta = v-pos
            d2 = QPointF.dotProduct(delta,delta)
            if d2<max(9.,self._radii.get(k,self._radius)*.94)**2 and d2<best[0]:
                best = d2, k
        if best[1]:
            return best[1]
        return next((k for k,rect in self._titles.items() if rect.contains(pos)), '')

    def _hover_to(self,key):
        if self._hover!=key:
            self._hover=key
            self._hover_start=monotonic()
            self.setCursor(Qt.PointingHandCursor if key else Qt.OpenHandCursor)
            self.hovered.emit(key)
            self.update()

    def leaveEvent(self,e):
        self._hover_to('')
        super().leaveEvent(e)

    def event(self,e):
        if e.type()==QEvent.ToolTip:
            key=self._at(QPointF(e.pos())) if self._scale>self._fit_scale*.40 else ""
            if key:
                r=self._records[key]
                text='  ·  '.join([s for s in (r.get('title'),r.get('artist'),duration(r.get('duration'))) if s])
                QToolTip.showText(e.globalPos(), text, self)
            else:
                QToolTip.hideText()
            return True
        return super().event(e)

    def mousePressEvent(self, e):
        key=self._at(e.localPos())
        if e.button()==Qt.RightButton:
            if key:self.editRequested.emit(key)
            e.accept()
        elif e.button() in (Qt.LeftButton,Qt.MiddleButton):
            # Keep the neighbourhood under the cursor in view when orbiting
            # at high magnification. Middle drag always translates in pixels.
            pivot=None
            if self._scale>self._fit_scale*1.65 and self._visible:
                pivot=key or min(self._visible,key=lambda k:(self._visible[k]-e.localPos()).manhattanLength())
            self._press=(e.button(),e.localPos(),QPointF(self._center),key,
                         self._turn,self._pitch,pivot,self._scale)
            self._drag=False
            self._camera=self._coast=self._dolly=None
            self._velocity=(0.,0.)
            self._last_input=monotonic()
            self._last_point=e.localPos()
            self._timer.start(16)
            e.accept()

    def _direct(self, point):
        button,pos,origin,key,turn,pitch,pivot,scale=self._press
        delta=point-pos
        if not self._drag and delta.manhattanLength()<QApplication.startDragDistance():return False
        self._drag=self._interacted=True
        self._fit=False
        self._hover_to('')
        if button==Qt.MiddleButton:
            self.setCursor(Qt.SizeAllCursor)
            pixels=self._projection.get(pivot,self._scale)
            self._center=origin-delta/(pixels if pixels>0 else self._scale)
        else:
            self.setCursor(Qt.ClosedHandCursor)
            speed=pi/max(445.,min(self.width(),self.height())*1.22)
            now=monotonic()
            dt=max(.008,now-self._last_input)
            step=point-self._last_point
            if step.manhattanLength()>.1:
                self._velocity=tuple(.37*old+.63*max(-2.7,min(2.7,v*speed/dt))
                                     for old,v in zip(self._velocity,(step.x(),-step.y())))
                self._last_input=now
                self._last_point=point
            self._center,self._scale=QPointF(origin),scale
            self._turn,self._pitch=turn,pitch
            self._rotate(turn+delta.x()*speed,pitch-delta.y()*speed,pivot)
        self.update()
        return True

    def mouseMoveEvent(self, e):
        if self._press and e.buttons() & self._press[0] and self._direct(e.localPos()):return
        self._hover_to(self._at(e.localPos()))

    def mouseReleaseEvent(self,e):
        if self._press and e.button()==self._press[0]:
            key=self._press[3]
            click=not self._direct(e.localPos()) and e.button()==Qt.LeftButton
            now=monotonic()
            if not click and e.button()==Qt.LeftButton and now-self._last_input<.085:
                dx,dy=self._velocity
                self._coast=now,self._turn,self._pitch,dx,dy,self._press[6]
            self._press=None
            self._drag=False
            self._hover_to(self._at(e.localPos()) if click else '')
            self.setCursor(Qt.PointingHandCursor if self._hover else Qt.OpenHandCursor)
            if click and key and key in self._records:
                self.activated.emit(key)
            e.accept()

    def mouseDoubleClickEvent(self,e):
        if e.button()==Qt.LeftButton and not self._at(e.localPos()):
            self.fit_view()

    def wheelEvent(self,e):
        step=e.angleDelta().y()/120. or e.pixelDelta().y()/100.
        self._zoom(1.15**min(6.,max(-6.,step)),e.posF(),True)
        e.accept()

    def _node(self,p,k,pt,night):
        focused=k==self._current
        hovered=k==self._hover
        hue=FOCUS if focused else self._tones[k]
        tint=_tint(hue,True)
        seed=self._seed[k]
        r=self._radii.get(k,0.)
        if r<.1:return
        now=self._scene_time
        u=seed*3.8+now*(.49+.08*sin(seed))
        direction=1. if seed>pi else -1.
        # Project the actual local axis and two tangents against the ray from
        # this specific object to the camera. Every eye angle has its own cut.
        az=seed+.16*sin(.47*u)
        inc=.19+.46*(.5+.5*sin(2.37*seed))+.067*cos(u)
        co,si=cos(inc),sin(inc)
        ca,sa=cos(az),sin(az)
        axis=self._orient(si*ca,-co,si*sa)
        tangent=self._orient(co*ca,si,co*sa)
        normal=self._orient(-sa,0.,ca)
        rx=(pt.x()-self.width()*.5)/self._focal
        ry=(pt.y()-self.height()*.5)/self._focal
        norm=sqrt(1.+rx*rx+ry*ry)
        def facing(v):return (v[2]-rx*v[0]-ry*v[1])/norm
        spin=seed+direction*now*(.112+.051*cos(2*seed))+atan2(facing(tangent),facing(normal))
        lean=degrees(atan2(axis[0]+rx*axis[2],-axis[1]-ry*axis[2]))
        tilt=asin(min(1.,max(-1.,facing(axis))))
        form=int(seed*21.7)%3
        p.save()
        p.translate(pt+QPointF(.6*sin(u),min(4.2,r*.076)*cos(u*1.68)))
        fade=(.81+.19*_ease((r-3.)/29.))
        if self._query and k not in self._matches and not hovered:fade*=.14
        if hovered or focused:fade=max(fade,.92)
        p.setOpacity(fade)
        pulse=.59+.41*sin(u*2.47)
        # Overview fades each recording to a four-point diffraction spike.
        ratio=self._scale/max(1.e-6,self._fit_scale)
        crystal=_ease((r-4.8)/7.4)*_ease((ratio-.405)/.26)
        room=1. if focused or hovered else self._star_room.get(k,1.)
        if not night:
            # Ambient occlusion behind the transparent quartz gives its pale
            # facets an edge against the morning sky, even at minimum zoom.
            glow(p,0,r*.10,2.42*r+8,'#302a38' if focused else '#272637',
                 (.39+.18*focused+.20*(1.-crystal))*(.42+.58*room))
        glow(p,0,0,r*3.05+12,tint,(.25+.20*pulse+.27*focused)*(.42+.58*room)*(1. if night else .53))
        if crystal<1.:
            core_radius=max(2.15,min(4.4,1.66+.195*r))*(.61+.39*room)
            if focused:core_radius*=1.15
            cross_flare(p,core_radius,tint if night else _tint(hue,False),(1.-crystal)*(.91+.09*pulse))
        if not crystal:
            p.restore()
            return
        p.setOpacity(fade*crystal)
        if focused or hovered:
            self._saturn(p,r,now,night,False,focused)
        if r>=19:
            # The small offcuts orbit the stone's own axis. They keep its
            # musical colour even while the selected core lights up.
            frame=tuple((v[0]+rx*v[2],v[1]+ry*v[2],facing(v)) for v in (tangent,normal,axis))
            prism.splinters(p,self._tones[k],r,u,False,night,frame,form)
        slender=.90+.13*sin(seed*6)
        core=(51.,42.,1.92) if focused else hue
        prism.draw(p,core,r*(1.+.016*sin(u*2.6)),spin,tilt,lean,slender,form)
        if r>=19:prism.splinters(p,self._tones[k],r,u,True,night,frame,form)
        if focused or hovered:
            self._saturn(p,r,now,night,True,focused)
        glint=(.34*focused+.80*max(0.,sin(2.33*u+seed*4))**10)
        if glint>.02:
            a=lean*pi/180.
            dx=(.39*sin(a)-.14*cos(a))*r
            dy=(-.39*cos(a)-.14*sin(a))*r
            starburst(p,dx,dy,max(2.,r*.145),tint,glint)
        p.restore()

    def _saturn(self,p,r,now,night,front,focus):
        # Tilted orbit with foreground/background occlusion and moving glints.
        p.save()
        p.rotate(-13.+11*sin(self._turn+.08*now))
        ink=_tint(FOCUS,night) if focus else ('#effdff' if night else '#334867')
        flatten=.285+.082*sin(self._pitch+.29*now)
        major=r*1.45
        def pos(a):
            d=1./(1.-.096*sin(a))
            return QPointF(major*cos(a)*d,major*flatten*sin(a)*d)
        start=0. if front else pi
        p.setBrush(Qt.NoBrush)
        for width,opacity in ((3.4,28),(.85,158 if front else 115)):
            p.setPen(QPen(_color(ink,opacity),width))
            p.drawPolyline(QPolygonF([pos(start+j*pi/34) for j in range(35)]))
        for j in range(4):
            a=(now*(.85 if self._playing else .26)+j*1.571)%TAU
            if (sin(a)>0)!=front:continue
            q=pos(a)
            p.setPen(QPen(_color(ink,243),1.45))
            p.drawLine(q,pos(a-.09))
            glow(p,q.x(),q.y(),max(6.,r*.29),ink,.92)
        p.restore()

    def _caption(self,p,k,pt,occupied,night,previous):
        hovered,focused=k==self._hover,k==self._current
        marked=hovered or focused or bool(self._query and k in self._matches)
        ratio=self._scale/self._fit_scale
        r=self._radii[k]
        if (ratio<=.40 or (self._query and k not in self._matches and not hovered)
                or (not marked and (r<8.5 or ratio<.61))):
            return
        opacity=_ease((ratio-(.4 if marked else .60))/.24)
        if not marked:opacity*=_ease((r-7.)/5.)*(.81+.19*_ease((r-10.)/26.))
        if opacity<.08:return
        margin=r+(12. if focused or hovered else 5.)
        side=(1.49*r+12.) if focused or hovered else margin
        px=round(max(10. if night else 11.,min(13.,9.4+.095*r)))+(1 if marked else 0)
        title=self._records[k].get('title') or '未命名'
        limit=min(int(self.width()*.37),224 if hovered else 184 if marked else int(min(164.,98.+r*2.6)))
        if (hovered or focused) and r>36:
            limit=max(limit,min(int(self.width()*.66),int(184.+(r-36.)*3.5),464))
        # When performer or venue credits would hide the distinguishing
        # movement number, give the work title priority. Hover keeps the full title.
        if not hovered and len(title)*px>limit:
            work=title.partition('《')[2].partition('》')
            if work[1] and work[0].strip():
                title=work[0].strip()
            elif title.startswith('【') and '】' in title:
                title=title.partition('】')[2].strip() or title
        for width in dict.fromkeys((limit,min(184,limit),min(108,limit),78,52)):
            f,text,w,h=_label(title,px,bool(marked),width)
            places=[(-w/2,margin),(-w/2,-margin-h),(side+4,-h/2),(-side-w-4,-h/2)]
            for y in (margin,-margin-h):
                places.extend([(-12.,y),(12.-w,y)])
            if len(self._visible)<=48:
                for x in (side+1,-side-1-w):
                    places.extend([(x,3.),(x,-h-3.)])
            if previous and not self._motion:
                # Prefer the previous side of a crystal so the label stays
                # stable during a slow orbit or when the pointer approaches.
                anchor=self._last_label_points.get(k,pt)
                dx,dy=previous.center().x()-anchor.x()-w/2,previous.center().y()-anchor.y()-h/2
                places.sort(key=lambda q:abs(q[0]-dx)+abs(q[1]-dy))
            for x,y in places:
                rect=QRectF(round(pt.x()+x),round(pt.y()+y),w,h)
                if not QRectF(self.rect()).adjusted(3,3,-3,-3).contains(rect) or occupied.overlaps(rect):
                    continue
                self._titles[k]=rect
                occupied.add(rect.adjusted(-2,-2,2,2))
                p.save()
                p.setOpacity(p.opacity()*(opacity if night else min(1.,1.17*opacity)))
                if night:
                    fg=caption(FOCUS,True) if focused else '#ffffff' if marked else caption(self._tones[k],True)
                    shadow=_color('#100d08',209)
                else:
                    light=self._sky.over_shadow(rect,self._shadow_ink.get(k))
                    self._shadow_ink[k]=light
                    if light:
                        fg='#fff6b9' if focused else '#fbfbff'
                        shadow=_color('#182338',136)
                    else:
                        fg='#482e04' if focused else '#121725'
                        shadow=_color('#fff4ea',59)
                p.setFont(f)
                p.setPen(shadow)
                p.drawText(rect.translated(0,1),Qt.AlignCenter|Qt.TextSingleLine,text)
                p.setPen(QColor(fg))
                p.drawText(rect,Qt.AlignCenter|Qt.TextSingleLine,text)
                p.restore()
                return

    def navigating(self):
        return bool(self._drag or self._coast or self._dolly or self._camera or self._motion)

    def paintEvent(self,e):
        # During a camera move the stars and the facets can share a logical
        # pixel buffer. Text and hit-testing always stay at screen resolution.
        moving=self.navigating()
        res=min(1.,sqrt(940000./max(1,self.width()*self.height())))
        layer=bool(self._points and moving and self.devicePixelRatioF()>res*1.10)
        # The sky follows the camera at native display resolution. Only the
        # overlaid crystals can reduce their drawing cost during a drag.
        night=dark() or not DAYLIGHT
        backdrop=QPainter(self)
        self._sky.draw(backdrop,self,night)
        if layer:
            w,h=max(1,round(self.width()*res)),max(1,round(self.height()*res))
            img=self._moving_layer
            if img is None or img.width()!=w or img.height()!=h:
                img=self._moving_layer=QPixmap(w,h)
                img.setDevicePixelRatio(res)
            img.fill(Qt.transparent)
            p=QPainter(img)
        else:
            p=backdrop
        p.setRenderHints(QPainter.Antialiasing|QPainter.SmoothPixmapTransform)
        previous=self._titles
        if night:self._shadow_ink.clear()
        elif len(self._shadow_ink)>224:
            self._shadow_ink={k:v for k,v in self._shadow_ink.items() if k in previous}
        self._titles={}
        self._visible={}
        now=self._scene_time=monotonic()
        if not self._points:
            p.setPen(QColor('#c3c7d0' if night else '#535862'))
            p.setFont(font(15))
            bounds=self.rect().adjusted(self.tray.width()+20 if self.tray.ids else 0,0,0,0)
            if not self.tray.ids:
                p.drawText(bounds,Qt.AlignCenter,'没有匹配的歌曲或标签' if self._query else '暂无可显示的曲目')
            p.end()
            return
        offset=QPointF(self.width()/2,self.height()/2)
        all_pts={}
        self._projection={}
        for k,q in self._points.items():
            xy,size=self._project(q,self._z.get(k,0.))
            screen=xy+offset
            if self._motion and not self._resume_entry and (self._motion[2] or k in self._departures):
                # During entry the initial point is in screen space.
                t=_ease((now-self._motion[0])/.92)
                screen=_mix((q-self._center)*self._scale+offset,screen,t)
            all_pts[k]=screen
            self._projection[k]=size
        focus=self.portal_focus
        if self._motion and self._resume_entry:
            focus=max(focus,1.-_ease((now-self._motion[0])/.92))
        if focus:
            hub=self._portal_center()
            angle=focus**2*1.08
            a,b=cos(angle)*(1.-focus),sin(angle)*(1.-focus)
            def converge(point):
                d=point-hub
                return hub+QPointF(a*d.x()-b*d.y(),b*d.x()+a*d.y())
            all_pts={k:converge(q) for k,q in all_pts.items()}
        self._visible={}
        width,height=self.width(),self.height()
        for k in sorted(all_pts,key=self._projection.get,reverse=True):
            if self._projection[k]<=0:continue
            pt=all_pts[k]
            pad=max(48.,min(275.,self._size*self._projection[k]*1.85))
            if -pad<pt.x()<width+pad and -pad<pt.y()<height+pad:
                self._visible[k]=pt
        self._radius=max(3.,min(115.,self._size*self._scale))
        self._radii={}
        for k in self._visible:
            r=self._size*self._projection[k]*(.96+.12*sin(4.6*self._seed[k]))
            if len(self._visible)<=96:
                r+=min(7.,.38*r)*_ease((self._scale/self._fit_scale-.32)/.45)*(1.-_ease((r-18.)/23.))
            if k==self._current:r=max(8.,r*1.20)
            if k==self._hover:r*=1.+.16*_ease((now-self._hover_start)/.18)
            self._radii[k]=min(174.,r)
        compact=len(self._visible)>96
        self._star_room={}
        if not compact and self._scale<self._fit_scale*.68:
            # Crosses a few pixels apart need narrower wings, not altered
            # positions. Fade this correction before the full crystal returns.
            blend=_ease((.68-self._scale/self._fit_scale)/.32)
            xy=[(k,q.x(),q.y()) for k,q in self._visible.items()]
            for k,x,y in xy:
                gap=min(((x-u)**2+(y-v)**2 for j,u,v in xy if j!=k),default=1.e6)
                self._star_room[k]=1.-blend*(1.-_ease((sqrt(gap)-6.)/29.))
        emphasized={self._hover,self._current}
        if self._query and len(self._matches)<=18:
            emphasized.update(self._matches)
        p.setOpacity(1.)
        p.setBrush(Qt.NoBrush)
        # One continuous dash pattern and the same neutral ink for every
        # connection. Only the physical vicinity of a stone catches light.
        pen=QPen(_color('#e0e3e6',100) if night else _color('#40465a',118),
                 .92,Qt.CustomDashLine,Qt.FlatCap)
        pen.setDashPattern([4.35,4.15])
        for a,b,bridge in self._edges:
            if a not in self._visible and b not in self._visible:continue
            if min(self._projection[a],self._projection[b])<=0:continue
            u,v=all_pts[a],all_pts[b]
            line=v-u
            length=hypot(line.x(),line.y())
            if length<1.:continue
            p.setPen(pen)
            p.drawLine(u,v)
            if compact or length<22.:continue
            # Repaint over exactly the same dashes, leaving the gaps unlit.
            g=QLinearGradient(u,v)
            for k,at,sgn in ((a,0.,1.),(b,1.,-1.)):
                extent=min(.48,(self._radii.get(k,14.)*1.62+10.)/length)
                tint=_tint(FOCUS if k==self._current else self._tones[k],True)
                g.setColorAt(at,_color(tint,142))
                g.setColorAt(at+sgn*extent*.45,_color(tint,75))
                g.setColorAt(at+sgn*extent,_color(tint,0))
            halo=QPen(pen)
            halo.setBrush(g)
            p.setPen(halo)
            p.drawLine(u,v)
        if compact:
            # Keep the nearest large stones in 3D. Fainter, more distant
            # songs share small cached crosses, even at minimum zoom.
            if self._scale>self._fit_scale*.60:
                nearest=(k for k in self._visible if self._radii[k]>=9.)
                for k in nearest:
                    if len(emphasized)>=58:break
                    emphasized.add(k)
            dpr=max(1.,min(2.,round(p.device().devicePixelRatioF()*2)/2))
            density=min(1.,sqrt(180./len(self._visible)))
            for key in reversed(self._visible):
                if key in emphasized:continue
                r=max(3,min(7,round((4.2+.33*self._radii[key])*density)))
                hue=_tint(max(1.,round(self._tones[key]/4)*4),night)
                sprite,offset_star=_distant_star(hue,r,dpr)
                p.setOpacity(.16 if self._query and key not in self._matches else .84)
                p.drawPixmap(self._visible[key]-offset_star,sprite)
            p.setOpacity(1.)
        keys=[k for k in self._visible if k in emphasized] if compact else self._visible
        order=sorted(keys,key=lambda k:(k==self._hover,self._projection[k]))
        for key in order:
            self._node(p,key,self._visible[key],night)
        if layer:
            p.end()
            p=backdrop
            p.setRenderHint(QPainter.SmoothPixmapTransform)
            p.drawPixmap(self.rect(),img)
            p.setRenderHint(QPainter.Antialiasing)
        if not self._motion or not self._motion[2] or now-self._motion[0]>.42:
            if self._motion and self._motion[2]:
                p.setOpacity(_ease((now-self._motion[0]-.42)/.21))
            if self.portal_focus:
                p.setOpacity(p.opacity()*max(0.,1.-self.portal_focus*2.6))
            occupied=_Occupied()
            if self.tray.ids:occupied.add(QRectF(self.tray.geometry()))
            for k in self._visible:
                pt=self._visible[k]
                r=self._radii[k]+(9 if k in (self._current,self._hover) else 2)
                if compact and k not in emphasized:r=min(9.,max(5.,r))
                halfwidth=(r-9)*1.49+9 if k in (self._current,self._hover) else r
                occupied.add(QRectF(pt.x()-halfwidth,pt.y()-r,2*halfwidth,2*r))
            labels=sorted(order,key=lambda k:(k==self._hover,k==self._current,self._projection[k]),reverse=True)
            if len(labels)<=36 and self._scale<.16:
                # Give crowded nodes the first choice of caption placement.
                def crowded(k):
                    pt=self._visible[k]
                    load=sum(1./(1.+(pt-q).manhattanLength()*.014)**3 for q in self._visible.values())
                    return k==self._current,k==self._hover,k in self._matches,load
                labels.sort(key=crowded,reverse=True)
            for k in labels:
                if len(self._titles)>=min(108,self.width()*self.height()//5900):
                    break
                self._caption(p,k,self._visible[k],occupied,night,previous.get(k))
            if self._query and not self._matches:
                p.setPen(QColor('#dde1e8' if night else '#293039'))
                p.setFont(font(15,True))
                p.drawText(self.rect(),Qt.AlignCenter,'没有匹配的歌曲或标签')
        self._last_label_points=self._visible.copy()
        p.setOpacity(1.)
        p.end()
