"""A rotating panorama and depth-dependent focus for the star field."""
from functools import lru_cache
from math import ceil, cos, sin, pi
from pathlib import Path
from threading import Thread
import numpy as np
from PyQt5.QtCore import Qt,QRectF,QPointF
from PyQt5.QtGui import QImage,QPixmap,QPainter,QColor,QPen,QPolygonF,QRadialGradient,QLinearGradient

DAYLIGHT=Path(__file__).with_name('daybreak.jpg').is_file()

@lru_cache(maxsize=1)
def field(night=True):
    pic=QImage()
    pic.load(str(Path(__file__).with_name('ember.jpg' if night else 'daybreak.jpg')))
    return pic


def preload(night):
    def load():
        _distant_plate(night or not DAYLIGHT)
        import prism
        prism.field()
    Thread(target=load,name='SpaceBackground',daemon=True).start()


@lru_cache(maxsize=16)
def flare(tint):
    layer=QPixmap(192,192)
    layer.fill(Qt.transparent)
    g=QRadialGradient(96,96,96)
    for a,alpha in ((0.,255),(.055,186),(.115,100),(.25,55),(.58,17),(1.,0)):
        color=QColor(tint)
        color.setAlpha(alpha)
        g.setColorAt(a,color)
    p=QPainter(layer)
    p.fillRect(layer.rect(),g)
    p.end()
    return layer


def glow(p,x,y,r,tint,opacity):
    old=p.opacity()
    p.setOpacity(old*min(1.,max(0.,opacity)))
    if r>68. and r*p.device().devicePixelRatioF()<300. and p.transform().type()<=p.transform().TxTranslate:
        # Very soft falloff: cached 1:1 alpha masks avoid resampling a
        # half-screen texture for every nearby crystal on every frame.
        ratio=p.device().devicePixelRatioF()
        radius=max(1,round(r*ratio/6))*6
        img=_soft(tint,radius,ratio)
        p.drawPixmap(QPointF(x-radius/ratio,y-radius/ratio),img)
    else:
        p.drawPixmap(QRectF(x-r,y-r,2*r,2*r),flare(tint),QRectF(0.,0.,192.,192.))
    p.setOpacity(old)


@lru_cache(maxsize=32)
def _soft(tint,radius,ratio):
    img=flare(tint).scaled(2*radius,2*radius,Qt.IgnoreAspectRatio,Qt.FastTransformation)
    img.setDevicePixelRatio(ratio)
    return img


@lru_cache(maxsize=1)
def _point_profile():
    """Round core, diffuse wings and two soft perpendicular diffraction spikes.
    Tabulate once with extra spatial samples so the thin arms survive fractional DPI.
    """
    n=384
    t=(np.arange(n,dtype=np.float32)+.5-n*.5)*(48./n)
    x,y=np.abs(t[None,:]),np.abs(t[:,None])
    d2=x*x+y*y
    # Separate a nearly white centre from coloured scatter. Arm thickness
    # grows very slightly in the faint outer wings, without a hard outline.
    core=1./(1.+(d2/.85)**3.5)
    halo=.60/(1.+d2*.52)**1.19+.23*np.exp(-d2/46.)+.060*np.exp(-d2/170.)
    def ray(a,b):
        profile=.80*np.exp(-(b/(.275+.008*a))**2)+.22*np.exp(-(b/.70)**2)
        return profile*(.70*np.exp(-a/7.9)+.48*np.exp(-a/2.4))*np.maximum(0.,1.-(a/23.5)**2)**2
    streak=ray(x,y)+.96*ray(y,x)
    white=1.-(1.-core*.99)*(1.-np.minimum(1.,streak)*.58)
    outer=1.-np.exp(-halo-1.15*streak)
    alpha=white+outer*(1.-white)
    return white*(255.*.76),alpha-.76*white,np.rint(255.*alpha).astype(np.uint8)


@lru_cache(maxsize=56)
def _optical_point(tint):
    core,wing,alpha=_point_profile()
    n=len(alpha)
    pix=np.empty((n,n,4),dtype=np.uint8)
    for channel,c in enumerate(QColor(tint).getRgb()[:3]):
        pix[:,:,channel]=np.rint(core+wing*c).clip(0,255)
    pix[:,:,3]=alpha
    im=QImage(pix.data,n,n,n*4,QImage.Format_RGBA8888_Premultiplied)
    return QPixmap.fromImage(im.copy())


def cross_flare(p,r,tint,gain=1.):
    p.save()
    p.setOpacity(p.opacity()*min(1.,max(0.,gain)))
    p.setRenderHint(QPainter.SmoothPixmapTransform,True)
    extent=r*24.
    sprite=_optical_point(tint)
    p.drawPixmap(QRectF(-extent,-extent,2*extent,2*extent),sprite,QRectF(sprite.rect()))
    p.restore()


def starburst(p,x,y,size,tint,gain):
    p.save()
    p.translate(x,y)
    p.setOpacity(p.opacity()*min(1.,gain))
    glow(p,0,0,size*9,tint,.53)
    glow(p,0,0,size*2.1,tint,.97)
    for axis in (0.,90.):
        p.rotate(axis)
        p.save()
        p.scale(1.,.073)
        glow(p,0,0,size*6.8,tint,.62)
        glow(p,0,0,size*4.8,'#fffced',.91)
        p.restore()
    p.restore()


@lru_cache(maxsize=2)
def _distant_plate(night=True):
    # Focus the day and night plates separately. Only one full-sized source
    # stays resident. Returning to a theme can reuse the smaller filtered copy.
    source=field(night)
    if source.isNull():return source
    span=1792 if night else 2880
    return source.scaled(span,span//2,Qt.IgnoreAspectRatio,Qt.SmoothTransformation)


def _defocus(depth,dist,unit):
    focus=max(.52*unit,abs(dist))
    u=np.clip((np.abs(focus/np.maximum(depth,.12*unit)-1.)-.04)*1.19,0.,1.)
    return u*u*(3.-2.*u)


@lru_cache(maxsize=60)
def _bokeh(tint,radius):
    img=QPixmap(radius*2,radius*2)
    img.fill(Qt.transparent)
    g=QRadialGradient(radius,radius,radius)
    for pos,strength in ((0.,156),(.22,140),(.46,89),(.66,34),(.84,9),(1.,0)):
        c=QColor(tint)
        c.setAlpha(strength)
        g.setColorAt(pos,c)
    q=QPainter(img)
    q.fillRect(img.rect(),g)
    q.end()
    return img


@lru_cache(maxsize=6)
def _scintilla(tint,beam):
    """Optical response of the brightest background stars, separate from songs."""
    # Oversample the pinprick for fractional scale factors. A broad low-energy
    # aureole and a very fine horizontal streak sit under a nearly white core.
    axis=(np.arange(192,dtype=np.float32)+.5-96.)/6.
    x,y=np.abs(axis[None,:]),np.abs(axis[:,None])
    r=x*x+y*y
    core=.99/(1.+(r/.265)**2.8)
    veil=.68*np.exp(-r/1.5)+.32*np.exp(-r/12.)+.087*np.exp(-r/54.)
    if beam:
        veil+=.36*np.exp(-x/5.2-(y/(.103+.007*x))**2)*(1.-(x/16.)**2)**2
        veil+=.14*np.exp(-y/2.9-(x/.128)**2)
    outer=(1.-np.exp(-veil))*(1.-core)
    pix=np.empty((192,192,4),dtype=np.uint8)
    for channel,c in enumerate(QColor(tint).getRgb()[:3]):
        pix[:,:,channel]=np.rint(core*255.+outer*c)
    pix[:,:,3]=np.rint((core+outer)*255.)
    img=QImage(pix.data,192,192,192*4,QImage.Format_RGBA8888_Premultiplied)
    return QPixmap.fromImage(img.copy())


class Sky:
    def __init__(self):
        rng=np.random.default_rng(256703)
        # Uniform directions plus a near dust shell. Nearby stars translate
        # more as we orbit, far stars retain the background's direction.
        v=rng.normal(size=(3,2350))
        v*=rng.uniform(.40,4.3,len(v[0]))/np.sqrt((v*v).sum(0))
        self.world=v
        self.size=rng.power(.68,len(v[0]))
        self.dye=rng.integers(0,3,len(v[0]))
        # Stable intrinsic luminosity. No frame-random flicker on motion.
        self.leading=(self.size>.924)&(rng.random(len(v[0]))<.54)
        # Only a few of the brighter field stars persist in the dawn sky.
        self.morning=(self.size>.66)&(rng.random(len(v[0]))<.092)
        self.plate_id=None
        self.cached=None
        self.cached_key=None
        self.sky_crop=None

    def over_shadow(self,rect,previous=None):
        """Measure the clean panorama behind a title without sampling sprites.
        A small deadband keeps lettering steady when the user drags slowly.
        """
        if self.sky_crop is None:return True
        image,x0,y0,sx,sy=self.sky_crop
        x=rect.center().x()
        y=min(image.height()-1,max(0,int(y0+sy*rect.center().y())))
        offset=min(rect.width()*.35,44.)
        total=0.
        for xx in (x-offset,x,x+offset):
            rgb=image.pixel(int(x0+sx*xx)%image.width(),y)
            total+=.213*((rgb>>16)&255)+.715*((rgb>>8)&255)+.072*(rgb&255)
        return total/3.<(127. if previous is None else 131. if previous else 123.)

    def draw(self,p,cam,night=True):
        night=night or not DAYLIGHT
        w,h=cam.width(),cam.height()
        if min(w,h)<1:return
        yaw,pitch=cam._turn,cam._pitch
        f,dist=cam._focal,cam.eye_distance()
        dx,dy=cam._center.x(),cam._center.y()
        pixel_ratio=cam.devicePixelRatioF()
        key=w,h,yaw,pitch,dx,dy,f,dist,night,pixel_ratio
        if self.cached_key==key and self.cached is not None:
            p.drawPixmap(0,0,self.cached)
            return
        # Pre-resample the panorama once per viewport; an orbit only moves
        # the crop window. Use a 1:1 blit rather than filtering a 4k texture.
        self.cached_key=None
        moving=cam.navigating()
        if moving:
            q=p
            q.save()
        else:
            pix=QPixmap(max(1,round(w*pixel_ratio)),max(1,round(h*pixel_ratio)))
            pix.setDevicePixelRatio(pixel_ratio)
            q=QPainter(pix)
        q.setRenderHint(QPainter.SmoothPixmapTransform,False)
        span=min(.94,max(.235,.455*h/w))
        width=min(.96,span*w/h*.5)
        top=max(0.,min(1.-span,.5-span*.5-.221*sin(pitch)))
        # Inverse view lookup: with positive yaw a point at negative Z
        # travels left. Advance the crop to the right, as in the original sky.
        left=(.5-width*.5+yaw/(2*pi)+.013*dx/cam._world)%1.
        self.sky_crop=None
        if not night:
            sample=_distant_plate(False)
            if not sample.isNull():
                self.sky_crop=(sample,left*sample.width(),top*sample.height(),
                               width*sample.width()/w,span*sample.height()/h)
        fmt=(w,h,pixel_ratio,night)
        if self.plate_id!=fmt:
            image=_distant_plate(night)
            nw,nh=round(w*pixel_ratio/width),round(h*pixel_ratio/span)
            # Cap the resident panorama on ultrawide displays.
            limit=min(1.,5248/nw,2840/nh)
            self.plate=QPixmap.fromImage(image.scaled(round(nw*limit),round(nh*limit),Qt.IgnoreAspectRatio,Qt.SmoothTransformation))
            self.plate_id=fmt
        if self.plate.isNull():
            q.fillRect(QRectF(0,0,w,h),QColor('#10151d' if night else '#abbad2'))
        else:
            x1=round(left*self.plate.width())%self.plate.width()
            y1=round(top*self.plate.height())
            sw=round(width*self.plate.width())
            sh=round(span*self.plate.height())
            dw=min(sw,self.plate.width()-x1)
            cut=round(w*dw/sw)
            q.drawPixmap(0,0,cut,h,self.plate,x1,y1,dw,sh)
            if dw<sw:q.drawPixmap(cut,0,w-cut,h,self.plate,0,y1,sw-dw,sh)
        unit=cam._world
        x,y,z=self.world
        a,b,c,d=cos(yaw),sin(yaw),cos(pitch),sin(pitch)
        tx,tz=a*x+b*z,-b*x+a*z
        ty,tz=c*y-d*tz,d*y+c*tz
        dep=dist-tz*unit
        size=f/np.maximum(dep,1.)
        X=(tx*unit-dx)*size+w*.5
        Y=(ty*unit-dy)*size+h*.5
        valid=(X>=-70)&(X<w+70)&(Y>=-70)&(Y<h+70)&(dep>unit*.12)
        if not night:valid&=self.morning
        pr=np.flatnonzero(valid)
        shade=('#ffefd2','#ffc581','#b7d8f2') if night else ('#fffdf9','#ffedcb','#e6f5ff')
        # Batch faint points. Bright stars use precomposited glow textures.
        q.setRenderHint(QPainter.Antialiasing,True)
        scale=np.minimum(3.,size[pr]**.72*2.)
        radius=np.minimum(4.,(.31+1.95*self.size[pr]**5)*scale)
        strength=np.minimum(1.,(.23+self.size[pr]*.86)*np.maximum(.10,scale**.41))*np.minimum(1.,(dep[pr]/unit-.12)*4.)
        if not night:
            radius=np.minimum(radius,2.42)
            strength*=.71
        # A circle of confusion grows with the inverse-depth gap. The
        # crystal/label layer is deliberately kept out of the optical blur.
        blur=_defocus(dep[pr],dist,unit)
        power=strength*(1.-.80*blur)
        blocks=np.minimum(4,np.int32(power*5))
        for group in range(5):
            ii=pr[blocks==group]
            if not len(ii):continue
            points=QPolygonF(len(ii))
            ptr=points.data()
            ptr.setsize(len(ii)*16)
            pairs=np.frombuffer(ptr,dtype=np.float64).reshape(-1,2)
            pairs[:,0]=X[ii]
            pairs[:,1]=Y[ii]
            col=QColor('#ffefd8' if night else '#fffffa')
            col.setAlpha((group+1)*31)
            q.setPen(QPen(col,.53+group*.25,Qt.SolidLine,Qt.RoundCap))
            q.drawPoints(points)
        q.setRenderHint(QPainter.Antialiasing,False)
        bright=radius>1.06
        for i,rad,lum,soft in zip(pr[bright].tolist(),radius[bright].tolist(),
                                  strength[bright].tolist(),blur[bright].tolist()):
            # A soft sprite replaces the pinprick as it drifts out of focus.
            # Fade in over a range of apparent sizes to avoid popping.
            gain=lum*.86*min(1.,(rad-1.06)/.44)
            tone=shade[self.dye[i]]
            if night and self.leading[i] and soft<.995:
                # Only a minority of bright stars gain a sharp centre. At
                # shallow focus, fall back to diffuse light, like their peers.
                dot=_scintilla(tone,i%3!=1)
                extent=rad*17.25
                q.setOpacity(min(1.,gain*1.59)*(1.-soft))
                q.setRenderHint(QPainter.SmoothPixmapTransform,True)
                q.drawPixmap(QRectF(X[i]-extent,Y[i]-extent,extent*2,extent*2),dot,QRectF(dot.rect()))
                q.setRenderHint(QPainter.SmoothPixmapTransform,False)
            elif soft<.995:
                dot=star(tone,round(rad*2),night and i%19==0)
                q.setOpacity(gain*(1.-soft))
                q.drawPixmap(round(X[i])-dot.width()//2,round(Y[i])-dot.height()//2,dot)
            if soft>.005:
                extent=round(3.+rad+soft*rad*1.5)
                dot=_bokeh(tone,extent)
                q.setOpacity(gain*soft*.61)
                q.drawPixmap(round(X[i])-extent,round(Y[i])-extent,dot)
        if moving:
            q.restore()
        else:
            q.end()
            p.drawPixmap(0,0,pix)
            self.cached_key=key
            self.cached=pix


@lru_cache(maxsize=64)
def star(tint,twice,beam):
    r=twice/2
    extent=round(r*(18 if beam else 5))
    dot=QPixmap(extent*2,extent*2)
    dot.fill(Qt.transparent)
    p=QPainter(dot)
    p.translate(extent,extent)
    p.setRenderHint(QPainter.SmoothPixmapTransform)
    glow(p,0,0,r*5.,tint,.52)
    glow(p,0,0,r*1.85,tint,.95)
    if beam:starburst(p,0,0,r,tint,.42)
    p.end()
    return dot
