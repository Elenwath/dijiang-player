"""Playback-driven rotating crystal, spectral ring, transients and spectral trails."""
from math import pi,cos,sin,exp,atan2,degrees,sqrt
from functools import lru_cache
from random import Random
from PyQt5.QtCore import Qt,QPointF,QRectF,pyqtSignal,QTimer,QElapsedTimer
from PyQt5.QtWidgets import QWidget,QSizePolicy,QApplication
from PyQt5.QtGui import QPainter,QColor,QPolygonF,QPixmap,QPen,QRadialGradient,QLinearGradient
from spectrum import silence
from accents import Accent
from pulse import LivePulse

TAU=2*pi
ZERO=QPointF(0.,0.)
def at(theta,r):
    return QPointF(cos(theta)*r,sin(theta)*r)

def circle(r):
    return QRectF(-r,-r,r*2,r*2)

def smooth(low,high,value):
    x=max(0.,min(1.,(value-low)/(high-low)))
    return x*x*(3.-2.*x)

@lru_cache(maxsize=4096)
def _tint(color,value):
    c=QColor(color)
    c.setAlpha(value)
    return c

def rgba(color,alpha):
    return _tint(color,max(0,min(255,round(alpha*255))))

def face(p,points,a,b=None,edge=None):
    p.setPen(QPen(edge,.66) if edge else Qt.NoPen)
    if b:
        gradient=QLinearGradient(points[0],points[-1])
        gradient.setColorAt(0,QColor(a))
        gradient.setColorAt(1,QColor(b))
        p.setBrush(gradient)
    else: p.setBrush(QColor(a))
    p.drawPolygon(QPolygonF(points))

@lru_cache(maxsize=16)
def bloom(color):
    pix=QPixmap(128,128)
    pix.fill(Qt.transparent)
    p=QPainter(pix)
    g=QRadialGradient(64,64,64)
    for d,a in ((0,1),(.085,.72),(.19,.38),(.36,.17),(.64,.056),(1,0)):
        g.setColorAt(d,rgba(color,a))
    p.fillRect(pix.rect(),g)
    p.end()
    return pix

def glow(p,where,radius,color,alpha):
    p.setOpacity(min(1.,alpha))
    p.drawPixmap(QRectF(where.x()-radius,where.y()-radius,2*radius,2*radius),bloom(color),QRectF(0,0,128,128))
    p.setOpacity(1)

@lru_cache(maxsize=2)
def scale_marks(light):
    layer=QPixmap(768,768)
    layer.fill(Qt.transparent)
    p=QPainter(layer)
    p.setRenderHint(QPainter.Antialiasing)
    p.translate(384,384)
    p.scale(2,2)
    for i in range(4):
        p.rotate(90)
        p.setPen(QPen(rgba('#b8c1ca',.55),1))
        p.drawLine(QPointF(140,-142),QPointF(150,-142))
        p.drawLine(QPointF(145,-147),QPointF(145,-137))
        p.setPen(QPen(rgba('#bec5c6',.22),.7,Qt.DashLine))
        p.drawLine(QPointF(34,0),QPointF(177,0))
    for i in range(180):
        t=TAU*i/180
        p.setPen(QPen(rgba('#765415' if light else '#efdbc3',.70 if i%15==0 else .40 if i%3==0 else .23),1 if i%3==0 else .6))
        p.drawLine(at(t,161),at(t,151 if i%15==0 else 154 if i%3==0 else 158))
    rng=Random(1211)
    for i in range(360):
        p.setPen(QPen(rgba('#9b6d11' if light else '#ffda7c',rng.uniform(.10,.54)),rng.uniform(.36,1.16)))
        p.drawPoint(at(rng.random()*TAU,rng.uniform(45,176)))
    p.end()
    return layer

def lightning(p,points,strength):
    p.setBrush(Qt.NoBrush)
    poly=QPolygonF(points)
    for w,c,a in [(9,'#fd7b08',.064),(4,'#ffb225',.18),(1.7,'#ffe485',.68),(.68,'#fffff3',.98)]:
        p.setPen(QPen(rgba(c,a*strength),w))
        p.drawPolyline(poly)

def axis(phase):
    """Project a 29 degree cone around the vertical through the crystal centre."""
    turn=.66*phase+1.03
    side,depth=.485*sin(turn),.485*cos(turn)
    return degrees(atan2(side,.8745)),depth,sqrt(1.-depth*depth)


def crystal(p,phase,amp,mid,high,hit,split):
    p.save()
    tilt,depth,length=axis(phase)
    # The tips in the original artwork lean five degrees to the right.
    p.rotate(tilt-5.)
    p.scale(.93+amp*.07+mid*.08, length*(.95+.05*mid+.06*hit))
    p.translate(1.5,1.)
    tip=QPointF(6,-86)
    bottom=QPointF(-9,84)
    waist=QPointF(4+sin(phase)*13,-6+mid*5+depth*18)
    seam=QPointF(-7+sin(phase+.7)*9,28+depth*9)
    left=QPointF(-36,-12)
    right=QPointF(34,1)
    a=QPointF(-18,-47)
    b=QPointF(23,-31)
    c=QPointF(-26,36)
    d=QPointF(21,44)
    edge=rgba('#ffd470',.66+.29*amp)
    # Slender dark facets and crossing illuminated fracture lines.
    mesh=[(tip,a,waist,'#0b1017','#665129'),(tip,waist,b,'#f8e898','#92651d'),
          (a,left,waist,'#a47d38','#13151b'),(b,waist,right,'#12151e','#191e25'),
          (right,waist,seam,'#342e28','#08090c'),(waist,left,seam,'#14161b','#5b4223'),
          (left,c,seam,'#33383f','#0b0b0d'),(right,seam,d,'#946b26','#1a1b1e'),
          (c,bottom,seam,'#cca748','#181818'),(seam,bottom,d,'#0a0e12','#715332')]
    for i,(u,v,w,x,y) in enumerate(mesh):
        # On a sharp attack the two sides of the seam pull apart for an instant.
        if split:
            shift=(u+v+w)*(split*.044)+QPointF((-1 if i%2==0 else 1)*5.*split,0)
            u,v,w=u+shift,v+shift,w+shift
        face(p,[u,v,w],x,y,edge)
    a1=QPointF(waist.x()+9,-31)
    face(p,[tip,waist,a1],'#fff8be','#ffc02a')
    face(p,[bottom,seam,QPointF(-21,46)],'#fff7a8','#ffae19')
    p.setPen(QPen(rgba('#fcdaa3',.51),.55))
    for u,v in [(a,seam),(c,waist),(tip,seam),(bottom,b),(c,right),(b,left),(tip,c)]:
        p.drawLine(u,v)
    p.setCompositionMode(QPainter.CompositionMode_Plus)
    lightning(p,[tip,waist,QPointF(8,9),seam,bottom],.85+mid*.4)
    lightning(p,[left,QPointF(-14,2),waist,QPointF(18,-1),right],.54+high*.46)
    glow(p,waist,36+hit*43+split*38,'#ffae21',.65+hit*.35)
    if split:
        glow(p,waist,36+split*20,'#fff1a2',.87*split)
    glow(p,seam,21+mid*19,'#ffd860',.43+mid*.54)
    for u in (tip,bottom,waist): glow(p,u,11+high*12,'#fff4ba',.9)
    p.restore()

def burst(p,phase,hi,curve,spread,light):
    # Each shard has a stable angular index, driven by its own frequency band.
    p.setCompositionMode(QPainter.CompositionMode_Multiply if light else QPainter.CompositionMode_Plus)
    for i in range(74):
        band=curve[(i*17)%40]
        ang=i*2.39996323+phase*(.18 if i%2 else -.13)
        k=band*(.6+.4*hi)
        r=51+(i*29)%76+23*k+spread*(18+37*band+17*sin(ang*3+phase))
        u=at(ang,r)
        end=at(ang+.46*sin(.5*i+phase),5+i%12+band*(21+18*spread))
        wing=at(ang+1.38,1+((i*7)%10)*.23+hi*2)
        color=('#bc491e' if i%9==0 else '#955100') if light else ('#ff5d38' if i%9==0 else '#ffdb78')
        if i%3==0:
            p.setPen(QPen(rgba(color,.42+.52*k),.83+.46*band))
            p.setBrush(rgba(color,.07+.21*k))
            p.drawPolygon(QPolygonF([u+wing,u+end,u-end*.37]))
        else:
            p.setPen(QPen(rgba(color,.23+.64*k),.55+band*.8))
            p.drawLine(u,u+end)
        if i%2:
            glow(p,u,4+hi*10+band*6,'#ffb02a',.32+.64*band)
            p.setPen(QPen(rgba('#9c5e09' if light else '#fffbd2',.48+.49*hi),.95+hi*1.35))
            p.drawPoint(u)
    p.setCompositionMode(QPainter.CompositionMode_SourceOver)

def orbit(p,phase,high,mid,light,front):
    """Two depth passes of one tilted, perspective-projected particle ring."""
    p.save()
    tilt,depth,_=axis(phase)
    p.rotate(tilt-8.)
    radius=81.+mid*6.
    flatten=.305+.265*depth
    def vertex(a,shift=0.):
        z=sin(a)
        scale=1./(1.-.146*z)
        return QPointF(cos(a)*(radius+shift)*scale,z*(radius+shift)*flatten*scale)
    start=0. if front else pi
    line=QPolygonF([vertex(start+j*pi/60) for j in range(61)])
    p.setBrush(Qt.NoBrush)
    # Rim shadow gives the hot foreground a readable edge even over the core.
    if front:
        p.setPen(QPen(rgba('#482709',.47 if light else .56),2.6))
        p.drawPolyline(line)
    p.setPen(QPen(rgba('#ad6807' if light else '#ffc952',.71 if front else .41),.84))
    p.drawPolyline(line)
    if not light:p.setCompositionMode(QPainter.CompositionMode_Plus)
    for i in range(65):
        a=(phase*.97+TAU*i/65)%TAU
        z=sin(a)
        if (z>=0.)!=front: continue
        shift=sin(i*23.4)*2.3+.6*cos(5*a+phase)
        v=vertex(a,shift)
        glowiness=.57+.26*sin(i*13.8+phase)+.16*high
        power=glowiness*(.78+.22*z)
        if i%5==0:
            glow(p,v,9+high*6+3*z,'#ffba22',power*.79)
        shade=('#8d4b02' if light else '#ffe69c') if i%5 else ('#ba6200' if light else '#fffadd')
        p.setPen(QPen(rgba(shade,.31+.72*power),.71+.72*power+.25*z))
        p.drawLine(v,vertex(a+.017+.044*power,shift))
    for i in range(3):
        a=(phase*1.36+TAU*i/3+.6)%TAU
        if (sin(a)>=0.)!=front:continue
        pos=vertex(a)
        glow(p,pos,13+4*high,'#ffae23',.85)
        p.setPen(QPen(rgba('#b7750a' if light else '#fff2a8',.82),1.6))
        p.drawPolyline(QPolygonF([vertex(a-j*.023) for j in range(9)]))
        p.setPen(QPen(QColor('#fff8c9'),2.7))
        p.drawPoint(pos)
    p.restore()

# Cross-section of a thin, irregular bicone. Coordinates are measured along
# the width, depth and long axis. The two tips stay fixed as the facets turn.
_GIRDLE=((1.,0.,.08),(.21,.45,.21),(-.97,.09,.04),(-.48,-.34,.24),(.50,-.38,.10))

@lru_cache(maxsize=64)
def _facet(shade,heel):
    stops=((14,14,21),(77,54,28),(226,145,37)) if heel else (
           (18,20,27),(160,111,39),(255,246,185))
    j=int(shade>=16)
    a,b=stops[j:j+2]
    u=(shade-16*j)/(15 if j else 16)
    return QColor(*(round(x+(y-x)*u) for x,y in zip(a,b)))

def shard(p,i,ang,rate,opening,hi,beats,lift,mini):
    # Only the radial hop and the roll about the long axis follow the beat.
    # The azimuth and the direction of the two tips retain their old timing.
    r=52+13*(i%4)+rate*23+opening*(36+85*rate+32*sin(3*ang))
    r+=lift*(7.+(i*3)%5)*(1.-.54*opening)*(1.24 if mini else 1.)
    org=at(ang,r)
    direction=ang+.44-.31*opening
    length=(8+(i%5)*5+rate*14)*(1.+.59*opening)
    spine=at(direction,length)
    tip,heel=org+spine,org-spine*.65
    width=(3+(i%6)*.95)*(1.+.36*opening)*(1.46 if mini else 1.15)
    side=at(direction+pi*.5,min(width,.48*length))
    # Three beats per revolution. A different starting face on each shard
    # prevents all ten reflecting the light at once.
    roll=beats*(TAU/3.)+i*2.39996
    c,s=cos(roll),sin(roll)
    waist=[]
    for u,v,y in _GIRDLE:
        x,z=c*u-s*v,s*u+c*v
        waist.append((x,z,org+(side*x+spine*(y+.05*z))*(1./(1.-.13*z))))
    light=.57*sin(direction-.8)
    rim=rgba('#ffce63',.53+.30*rate+.15*lift)
    p.setPen(QPen(rim,.94 if mini else .61))
    x,z,a=waist[-1]
    glint=0.
    for X,Z,b in waist:
        # The normal rotates with the facet. Cull its rear-facing side.
        nx,nz=Z-z,x-X
        if nz>0.:
            n=(nx*light+.82*nz)/sqrt(nx*nx+nz*nz)
            shine=smooth(.78,1.,n)
            glint=max(glint,shine)
            shade=round(31.*min(1.,.10+.36*max(0.,n)+.54*shine+.10*lift))
            p.setBrush(_facet(shade,False))
            p.drawPolygon(QPolygonF([tip,a,b]))
            p.setBrush(_facet(shade,True))
            p.drawPolygon(QPolygonF([heel,a,b]))
        x,z,a=X,Z,b
    p.setPen(QPen(rgba('#fff4ba',.38+.55*glint+.13*lift),1.38 if mini else .86))
    p.drawLine(tip,max(waist,key=lambda v:v[1])[2])
    glow(p,tip,11+12*rate,'#ffb425',.14+hi*.48+.29*glint+.13*lift)

@lru_cache(maxsize=1)
def splinters():
    # An irregular fan of long blades, with lighter sparks travelling faster.
    rng=Random(733)
    return tuple((i*2.39996323+rng.uniform(-.09,.09), rng.uniform(.72,1.27),
                  rng.uniform(.55,1.32), rng.uniform(-1.,1.), rng.uniform(0.,.09))
                 for i in range(47))

def shock_front(p,phase,radius,alpha,force,light):
    """A broken wave of adjoining plates. Their outer edge catches the light."""
    if alpha<.016: return
    p.setCompositionMode(QPainter.CompositionMode_Multiply if light else QPainter.CompositionMode_Plus)
    p.setPen(Qt.NoPen)
    triangles=[]
    for k in range(19):
        t=TAU*k/19+phase
        r=radius*(1.+.058*sin(3*t)+.036*sin(k*15.31))
        u=at(t,r)
        v=at(t+.185+.115*sin(k*2.81)**2,r*(1.+.064*cos(k*8.3)))
        triangles.append((u,v))
        p.setBrush(rgba('#ffa21e',alpha*(.08+.17*(k%4==0))))
        p.drawPolygon(QPolygonF([u,v,at(t+.06,r-6.-force*(5+(k*13)%14))]))
    p.setBrush(Qt.NoBrush)
    for color,width,gain in (('#ff981b',4.6,.17),('#a85400' if light else '#ffdd6b',1.2,.85)):
        p.setPen(QPen(rgba(color,alpha*gain),width))
        for u,v in triangles: p.drawLine(u,v)
    for i in (0,4,8,12,16):
        glow(p,triangles[i][0],22,'#ffca4e',alpha*.79)

def eject(p,shock,clock,field,light):
    """Ballistic fragments, timed from an actual audio accent."""
    start,power,phase,bass,mid,high,count=shock[:7]
    age=(clock-start)/1.04
    if not 0.<age<1.:return
    # The front outruns the debris, leaving a slower echo behind it.
    travel=1.-(1.-age)**2.6
    strength=power*(.45+.77*bass)*smooth(0.,.056,age)*(.57+.43*count/47)
    shock_front(p,phase+.10*age,46+travel*field*(.81+.31*bass),
                strength*(1.-smooth(.18,.74,age)),power,light)
    if age>.088 and count>=25:
        shock_front(p,phase-.14,31+field*(1.-(1.088-age)**2.2)*.79,
                    .46*strength*smooth(.088,.14,age)*(1.-smooth(.25,.94,age)),power*.56,light)
    p.setCompositionMode(QPainter.CompositionMode_SourceOver)
    for i,(angle,speed,size,skew,delay) in enumerate(splinters()):
        if (i*29)%47>=count:continue
        life=(age-delay)*speed
        if not 0.<life<1.: continue
        blade=i<13
        alpha=power*(1.-smooth(.34,1.,life))*smooth(0.,.055,life)*(1.-smooth(.76,1.,age))
        if alpha<.035: continue
        t=angle+phase*1.37+skew*.17*life
        unit=at(t,1)
        side=QPointF(-unit.y(),unit.x())
        f=1.-(1.-life)**2.15
        r=39+f*field*(.54+.28*speed+.13*power+(.04 if blade else .15))
        tip=unit*r
        length=size*(1.-.67*f)*(42+48*mid if blade else 17+45*high)
        heel=tip-unit*length
        # Taper each streak into a transparent tail, with an ember at its tip.
        hot='#d46931' if i%7==2 else ('#b26c09' if light else '#ffce51')
        p.setPen(Qt.NoPen)
        p.setBrush(rgba(hot,alpha*(.17 if blade else .51)))
        p.drawPolygon(QPolygonF([tip+side*(1.3 if blade else .74),tip-side*.63,
                                 heel-unit*(length*.78)]))
        if blade:
            heel+=side*(skew*length*(.10+.37*f))
            ridge=tip*.42+heel*.58+side*(skew*length*.14)
            shoulder=ridge+side*(3.+size*4.5)*(.7+.6*mid)
            face(p,[tip,shoulder,heel],rgba('#15141b',alpha),rgba('#59402b',alpha),
                 rgba(hot,alpha))
            face(p,[tip,ridge,heel],rgba('#fff6b5',alpha),rgba('#ff9714',alpha*.55),
                 rgba('#ffe296',alpha*.95))
            p.setPen(QPen(rgba('#fffbd4',alpha),1.2))
            p.drawLine(tip,ridge)
        else:
            p.setPen(QPen(rgba(hot,alpha*(.52+high*.51)),size))
            p.drawLine(tip,heel)
            p.setPen(QPen(rgba('#fffac9',alpha),size*(1.4+high)))
            p.drawPoint(tip)
        if blade or i%4==0:
            glow(p,tip,(10+high*15)*size,'#ffb022',alpha*(.54+.53*high))

class Motion:
    """All time constants are in seconds of consumed PCM, never wall time."""
    def __init__(self):
        self.rot=.22
        self.threshold=-18.
        self.accent=Accent()
        self.reset()

    def reset(self):
        self.values=silence()
        self.spin=0.
        self.index_phase=None
        self.live_pulse=LivePulse()
        self.waves=[]
        self.shocks=[]
        self.clock=0.
        self.last=None
        self.beat=-1.
        self.drive=0.
        self.flash=0.
        self.accent.reset()

    def envelope(self,clock):
        # Independent wavefronts share a soft-saturating light source. Starting
        # a second attack never truncates a shard that is already in flight.
        glow_left=open_left=1.
        for event in self.shocks:
            age=clock-event[0]
            if age<=0:continue
            # Let the centre recover faster in a run of close strokes. Each
            # burst retains its own envelope and its full particle lifetime.
            if len(event)>7:
                pace=event[7]
                peak=.026+.013*pace
                glow_left*=1.-event[1]*smooth(0.,peak,age)*exp(-max(0.,age-peak)/(.132*pace))
                open_left*=1.-event[1]*smooth(0.,.115*pace,age)*(1.-smooth(.13*pace,.48*pace,age))
            else:
                glow_left*=1.-event[1]*smooth(0.,.048,age)*exp(-max(0.,age-.048)/.146)
                open_left*=1.-event[1]*smooth(0.,.136,age)*(1.-smooth(.16,.58,age))
        return 1.-glow_left,1.-open_left

    def advance(self,now,frame):
        if self.last is not None and (now<self.last or now-self.last>.24):
            self.reset()
        level=frame['level']
        if level<.0001 and max(frame['bands'])<.0001 and (self.last is None or now<=self.last):
            self.reset()
            return
        bass,mid,high,hit=(frame[k] for k in ('bass','mid','high','onset'))
        energy=.44*level+.20*bass+.18*mid+.18*high
        if self.last is None:
            # A seek into a loud chord is not an attack.
            self.mean=self.peak=energy
            self.bass_floor=bass
            dt=.04
        else:
            dt=min(.12,now-self.last)
        if dt<=0: return
        pulse=frame.get('pulse')
        if pulse is not None:
            phase,lift=pulse
            if self.last is None:
                self.spin=phase
            elif self.index_phase is not None and level>0.:
                self.spin+=phase-self.index_phase
            self.index_phase=phase
        else:
            speed,lift=self.live_pulse.sample(now,frame)
            if level>0.: self.spin+=speed*dt
            self.index_phase=None
        self.last=now
        self.values=dict(frame,spin=self.spin,lift=lift if level>0. else 0.)
        self.clock+=dt
        # Retain fading tails until even the last interpolated view is past
        # them. A later note never deletes a still-visible ripple.
        self.waves=[w for w in self.waves if self.clock-w[0]<1.28+.06]
        self.shocks=[s for s in self.shocks if self.clock-s[0]<1.04+.06]

        # Compare the current spectrum both to the last note and to the
        # surrounding phrase. A loud master should still have quiet passages.
        self.peak=max(energy,self.peak-dt*.007)
        pivot=max(.435,self.mean,self.peak-.135)
        kick=max(0.,bass-self.bass_floor)
        self.bass_floor+=(bass-self.bass_floor)*(1.-exp(-dt/.29))
        self.mean+=(energy-self.mean)*(1.-exp(-dt/6.))
        contrast=smooth(-.018,.119,energy-pivot)
        loud=smooth(.405,.618,energy)
        target=loud*(.28+.72*contrast)
        self.drive+=(target-self.drive)*(1.-exp(-dt/(.087 if target>self.drive else .43)))
        self.rot+=dt*(.53*level+.42*mid+.55*hit+.44*self.drive)

        strikes=frame.get('strikes')
        if strikes is None:
            # Keep immediate playback for new files while their index builds.
            power=self.accent.update(frame,dt,self.threshold)
            if power:
                count=max(6,round(47/(1.+.8*len(self.shocks))))
                self.shocks.append((self.clock,power,self.rot,bass,mid,high,count))
        else:
            for stamp,power,pace in strikes:
                lag=now-stamp
                if not 0.<=lag<1.04:continue
                count=max(8,round((15.+32.*power)/(1.+.53*len(self.shocks))))
                self.shocks.append((self.clock-lag,power,self.rot,bass,mid,high,count,pace))
        self.flash=self.envelope(self.clock)[0]

        impact=hit*(.34+bass*.58)+kick*1.55
        if impact>.20 and self.clock-self.beat>.16:
            self.waves.append((self.clock,min(1.,impact),self.rot,.22*self.drive))
            self.beat=self.clock


class Resonance(QWidget):
    clicked=pyqtSignal()
    def __init__(self,parent=None):
        super().__init__(parent)
        self.setCursor(Qt.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Expanding)
        self.setToolTip('实时频谱 · 点击播放或暂停')
        self.n=0
        self.playing=False
        self.now=0.
        self.motion=Motion()
        self.detached=False
        self.mini=False
        self._motion_layer=None
        self.before=None
        self.frozen=None
        self.timer=QTimer(self,interval=16)
        self.timer.setTimerType(Qt.PreciseTimer)
        self.timer.timeout.connect(self.repaint_frames)
        self.since=QElapsedTimer()

    @property
    def values(self):
        return self.motion.values

    def setNumber(self,n):
        self.n=n

    def setPlaying(self,state):
        if state==self.playing:return
        if not state:
            self.frozen=self.sample()
            self.timer.stop()
        else:
            self.before=self.frozen
            self.frozen=None
            self.since.start()
            self.timer.start()
        self.playing=state

    def position(self,seconds):
        self.now=seconds

    def feed(self,frame):
        previous=self.sample() if self.playing else None
        last=self.motion.last
        self.motion.advance(self.now,frame)
        self.frozen=None
        self.before=previous if last is not None and 0.<self.now-last<=.12 and self.motion.last is not None else None
        self.since.start()
        if not self.timer.isActive() or self.before is None:self.repaint_frames()

    def repaint_frames(self):
        if self.isVisible(): self.update()

    def sample(self,fraction=None):
        if self.frozen is not None:return self.frozen
        m=self.motion
        if not self.before:return m.clock,m.rot,m.drive,m.values
        # Only interpolate between consumed frames. A pause or a stalled
        # decoder cannot generate new events or start free-running motion.
        a,r,d,v=self.before
        span=min(.048,max(.012,m.clock-a))
        u=min(1.,self.since.elapsed()*.001/span) if fraction is None else fraction
        if u>=1:return m.clock,m.rot,m.drive,m.values
        values={k:v[k]+(m.values[k]-v[k])*u for k in ('level','bass','mid','high','onset')}
        for key in ('spin','lift'):
            x=v.get(key,0.)
            values[key]=x+(m.values.get(key,0.)-x)*u
        values['bands']=[x+(y-x)*u for x,y in zip(v['bands'],m.values['bands'])]
        return a+(m.clock-a)*u,r+(m.rot-r)*u,d+(m.drive-d)*u,values

    def mouseReleaseEvent(self,event):
        if event.button()==Qt.LeftButton: self.clicked.emit()

    def paintEvent(self,event):
        world=getattr(self.window(),'universe',None)
        plane=getattr(world,'plane',None)
        if plane is not None and plane.isVisible() and plane.navigating() and self.devicePixelRatioF()>1.11:
            parent=self.parentWidget()
            cached=getattr(parent,'_backdrop',None)
            if cached is not None:
                if self._motion_layer is None or self._motion_layer.size()!=self.size():
                    self._motion_layer=QPixmap(self.size())
                painter=QPainter(self._motion_layer)
                painter.drawPixmap(-self.x(),-self.y(),cached)
                self._paint(painter)
                output=QPainter(self)
                output.setRenderHint(QPainter.SmoothPixmapTransform)
                output.drawPixmap(self.rect(),self._motion_layer)
                output.end()
                return
        self._paint(QPainter(self))

    def _paint(self,p):
        p.setRenderHint(QPainter.Antialiasing)
        scale=min(self.width()/416,self.height()/385)
        if scale<=0: return
        p.translate(self.rect().center())
        p.scale(scale,scale)
        field=min(365.,(self.width()**2+self.height()**2)**.5/(2.*scale))
        motion=self.motion
        clock,phase,drive,v=self.sample()
        flash,impact=motion.envelope(clock)
        if self.mini:
            # Bounce only on real audio. The same frozen sample is reused
            # when paused, including the current instant of the bounce.
            p.translate(0,6.-13.*v['onset']-12.*flash)
            k=.92+.08*v['bass']+.07*flash
            p.scale(k,k)
        spread=.18*smooth(.22,.91,drive)
        opening=spread+(1.-spread)*impact
        amp,lo,mid,hi,hit=[v[x] for x in ('level','bass','mid','high','onset')]
        curve=v['bands']
        beats,lift=v.get('spin',0.),v.get('lift',0.)
        light=not QApplication.instance().property('dark')
        accent='#a66803' if light else '#ffc643'
        gleam='#47351e' if light else '#ffffda'
        teal='#b5522a' if light else '#ff7957'
        ink='#606770' if light else '#b7c3cc'
        reach=168+spread*65+flash*46
        halo=QRadialGradient(ZERO,reach)
        for s,c,a in [(0,accent,.19+amp*.15+flash*.23),(.24,accent,.13+lo*.23),(.57,'#ffae12',.05+mid*.07+opening*.052),(.95,'#11171d',0)]:
            halo.setColorAt(s,rgba('#e4a630' if light else c,a))
        p.setPen(Qt.NoPen)
        p.setBrush(halo)
        p.drawEllipse(circle(reach))
        p.setBrush(Qt.NoBrush)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        p.save()
        p.setOpacity(1.-opening*.87)
        p.drawPixmap(QRectF(-192,-192,384,384),scale_marks(light),QRectF(0,0,768,768))
        # Fine secondary radii rotate only as the music advances.
        for r,start,length,width,color,opacity in [
            (158,0,360,.7,ink,.29),(163,18,60,2,accent,.91),(163,199,74,1.5,accent,.88),
            (163,80,8,2,ink,.58),(163,276,29,2,ink,.48),(115,16,148,1.2,ink,.48),
            (115,179,105,1.6,accent,.74),(115,290,67,.8,ink,.67),
            (94,22,63,.9,accent,.50),(94,111,158,.7,ink,.39)]:
            sign=1 if r>130 else -1.6
            p.setPen(QPen(rgba(color,opacity),width))
            offset=opening*(17+12*sin(start*.1))*(1 if r>130 else -.45)
            p.drawArc(circle(r+offset),int((start+phase*22*sign)*16),int(length*16*(1.-.64*opening)))
        for i in range(3):
            t=phase*.38+TAU*i/3+.7
            p.setBrush(QColor(accent))
            p.setPen(Qt.NoPen)
            p.drawPolygon(QPolygonF([at(t,153+22*opening),at(t-.024,165+22*opening),at(t+.024,165+22*opening)]))
        p.restore()
        p.setBrush(Qt.NoBrush)
        # The 40 buckets on each half-circle have fixed frequency assignments.
        for i in range(80):
            index=i if i<40 else 79-i
            a=curve[index]
            t=i*TAU/80+.5*TAU/80-pi*.5
            r=122+3*lo+opening*(26*sin(3*t+phase)+20*cos(i*8.3)+14)
            end=r+3+24*a+opening*(a*39+6)
            c=teal if index>=32 else accent if index<17 else gleam
            p.setPen(QPen(rgba(c,(.18+a*.87)*(1.-opening*.42)),1.32))
            p.drawLine(at(t,r),at(t,end))
            if a>.26:
                p.setPen(QPen(rgba(c,a*.8),2))
                p.drawPoint(at(t,end+4))
        p.setCompositionMode(QPainter.CompositionMode_Multiply if light else QPainter.CompositionMode_Plus)
        for start,impact,angle,swell in motion.waves:
            age=(clock-start)/1.28
            if not 0.<age<1.:continue
            f=1-(1-age)**1.48
            radius=39+f*(139+swell*(field-154))
            alpha=(1-age)*impact*(1.+swell*.65)*smooth(0.,.048,age)
            p.setPen(QPen(rgba(accent,alpha*.57),.83+alpha*.78))
            for k in range(16):
                theta=k*TAU/16+angle*.7+f*.21
                r=radius+sin(k*15.11)*f*(6+16*swell)
                u=at(theta,r)
                v=at(theta+.29+lo*.07,r+sin(k*9.1)*f*6)
                p.setBrush(rgba('#ffb629',alpha*.13))
                p.drawPolygon(QPolygonF([u,v,at(theta+.08,r-2-3.5*lo)]))
                if k%4==0: glow(p,u,16+15*lo,'#ffad25',.8*alpha)
        p.setCompositionMode(QPainter.CompositionMode_SourceOver)
        # Gold and ember line fragments orbit the central fault.
        burst(p,phase,hi,curve,opening,light)
        for shock in motion.shocks:
            eject(p,shock,clock,field,light)
        for i in range(10):
            ang=i*2.39996+phase*.45
            rate=curve[(i*9+5)%40]
            shard(p,i,ang,rate,opening,hi,beats,lift,self.mini)
        orbit(p,phase,hi,mid,light,False)
        if not self.detached:crystal(p,phase,amp,mid,hi,hit,flash)
        orbit(p,phase,hi,mid,light,True)
        # Fade the last few pixels into the panel, above and below the stage.
        p.resetTransform()
        inset=self.height()*.074
        for y,direction in ((0,1),(self.height(),-1)):
            fade=QLinearGradient(0,y,0,y+inset*direction)
            tone=('#f6f8f9' if direction==1 else '#eef1f4') if light else ('#232528' if direction==1 else '#1b1c1e')
            fade.setColorAt(0,rgba(tone,.88))
            fade.setColorAt(1,rgba(tone,0))
            p.fillRect(QRectF(0,y if direction>0 else y-inset,self.width(),inset),fade)
        p.end()
