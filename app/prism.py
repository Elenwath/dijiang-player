"""Traced stone views and small, independently tumbling mineral offcuts."""
from colorsys import rgb_to_hsv, hsv_to_rgb
from functools import lru_cache
from math import expm1, floor, pi, sin, cos, sqrt
from pathlib import Path
from struct import unpack
from mmap import mmap, ACCESS_READ
import zlib

from PyQt5.QtCore import Qt, QRectF, QPointF
from PyQt5.QtGui import QImage, QPixmap, QColor, QPen, QPolygonF, QLinearGradient, qRgba

from gem_palette import FOCUS, photons

MW,MH,ROWS,VIEWS,FORMS = 176,352,17,144,2
_mineral_path = Path(__file__).with_name('minerals.bin')
_SILHOUETTE = b'\1'*240 + b'\0'*8 + b'\1'*8


def _load(path, version, shape, frames):
    header_size=4+len(shape)*4
    with path.open('rb') as data:
        head=unpack('<4s%dI'%len(shape),data.read(header_size))
        if head!=(version,*shape):
            raise ValueError('源石材质版本不匹配')
        table=data.read(1024)
        n=3*frames+1
        header=header_size+1024+n*4
        offsets=tuple(x+header for x in unpack('<%dI'%n,data.read(n*4)))
        pixels=mmap(data.fileno(),0,access=ACCESS_READ)
        if len(pixels)!=offsets[-1]:
            raise ValueError('源石材质数据不完整')
        return table,pixels,offsets


@lru_cache(maxsize=1)
def field():
    return _load(_mineral_path,b'MQZ1',(MW,MH,ROWS,VIEWS,FORMS),ROWS*VIEWS*FORMS)


_SHARD_TABLE=Path(__file__).with_name('shards.lut').read_bytes()


@lru_cache(maxsize=128)
def _smoke_palette(tone, detail):
    # The light field stores separate energy for transmission through smoky
    # quartz, tinted reflections of the surroundings, and internal glints.
    if isinstance(tone,tuple):  # pale playback highlight or pending stone
        surface,core,exposure=tone
        ink=hsv_to_rgb(surface/360.,.59 if detail==1 else .49,.93)
    else:
        core,exposure=21.,1.
        # Only surface reflection carries stellar light. Keep the same warm
        # inclusions, transmitted amber and white glints on all family stones.
        mix=1. if detail==1 else .90
        ink=tuple(.97*(1.+mix*(v-1.)) for v in photons(tone))
    ember=hsv_to_rgb(core/360.,.82,1.)
    lamp=(1.,.94,.84)
    table=field()[0]
    def film(light):
        x=.61*exposure*light
        return round(255.*sqrt(min(1.,x*(2.51*x+.03)/(x*(2.43*x+.59)+.14))))
    colors=[]
    for n in range(0,1024,4):
        gold,env,white,alpha=table[n:n+4]
        g,e,w=(expm1(c*4.12/255.)/14. for c in (gold,env,white))
        if detail==1:
            e*=1.32
        rgb=(film(g*x+e*y+w*z) for x,y,z in zip(ember,ink,lamp))
        colors.append(qRgba(*rgb,alpha))
    return colors


@lru_cache(maxsize=96)
def palette(group):
    src=_SHARD_TABLE
    colors=[]
    for n in range(0,1024,4):
        r,g,b,a=src[n:n+4]
        h,s,v=rgb_to_hsv(r/255.,g/255.,b/255.)
        if group == FOCUS:
            # A lighter, less saturated yellow unique to the active recording.
            # Keep the dark facets, and preserve the ray-traced white glints.
            h = 53./360. + (h-.097)*.36
            r,g,b=(round(x*255) for x in hsv_to_rgb(h,s*.47,1.-(1.-v)**1.52))
        elif group:
            # Neutral chip facets pick up the same observed light as their
            # parent. Keep tiny white specular highlights on the cut edges.
            sheen=max(0.,min(1.,(v-.74)*4.))
            light=v**1.39*(.89+.12*sheen)
            weight=min(1.,s*.78+.16)
            r,g,b=(round(255*min(1.,light*sqrt(1.+weight*(c-1.))))
                   for c in photons(group))
            a=round(a*(.76+.24*sheen))
        colors.append(qRgba(r,g,b,a))
    return colors


@lru_cache(maxsize=88)
def _near(group,elevation,angle):
    return _read(group,elevation,angle,3)


@lru_cache(maxsize=380)
def tile(group,elevation,angle,detail):
    return _read(group,elevation,angle,detail)


def _read(group,elevation,angle,detail):
    j=(elevation*VIEWS+(angle%VIEWS))*3+detail-1
    w,h=MW>>(3-detail),MH>>(3-detail)
    _,data,offsets=field()
    buf=zlib.decompress(data[offsets[j]:offsets[j+1]])
    if len(buf)!=w*h:raise ValueError('源石切片长度不正确')
    im=QImage(buf,w,h,w,QImage.Format_Indexed8)
    im.setColorTable(_smoke_palette(group,detail))
    im=im.convertToFormat(QImage.Format_ARGB32_Premultiplied)
    # Align the tips before blending adjacent angular views.
    mask=buf.translate(_SILHOUETTE)
    top=(mask.find(b'\1')//w)/h
    bottom=(1+mask.rfind(b'\1')//w)/h
    return QPixmap.fromImage(im),top,bottom


def draw(p,group,r,turn,tilt,lean,slender=1.,form=0):
    """Interpolate the actual azimuth and elevation of the local crystal."""
    levels,steps,aspect=ROWS,VIEWS,MW/MH
    form%=FORMS
    fi=(turn*steps/(pi*2))%steps
    fj=max(0.,min(levels-1.,(levels-1)*(.5+tilt/pi)))
    if r<9.:
        fi,fj=round(fi/3)*3,round(fj)
    i,j=floor(fi),floor(fj)
    a,b=fi-i,fj-j
    device_r=r*p.device().devicePixelRatioF()
    detail=1 if device_r<33 else 2 if device_r<71 else 3
    p.save()
    p.rotate(lean)
    p.scale(slender,1.)
    box=QRectF(-r*aspect,-r,2*r*aspect,2*r)
    opacity=p.opacity()
    # An opaque base followed by successive weighted overlays. The hard
    # silhouette stays intact instead of disappearing at half-frame blends.
    layers=[((1.-a)*(1.-b),j,i),(a*(1.-b),j,i+1),
            ((1.-a)*b,j+1,i),(a*b,j+1,i+1)]
    frames=[]
    for weight,el,az in sorted(layers,reverse=True):
        if weight < .025:continue
        key=(group,el+form*levels,az%steps)
        image=_near(*key) if detail==3 else tile(*key,detail)
        frames.append((weight,*image))
    total=sum(item[0] for item in frames)
    start=sum(w*y for w,_,y,_ in frames)/total
    span=sum(w*(z-y) for w,_,y,z in frames)/total
    mass=0.
    for weight,img,top,bottom in frames:
        if bottom>top:
            length=2.*r*span/(bottom-top)
            box.setRect(-r*aspect,2.*r*(start-.5)-top*length,2*r*aspect,length)
        mass+=weight
        p.setOpacity(opacity*weight/mass)
        p.drawPixmap(box,img,QRectF(img.rect()))
    p.restore()


def gleam(p,pt,rad,strength,night):
    p.save()
    p.translate(pt)
    p.setOpacity(p.opacity()*min(1.,max(0.,strength)))
    p.setPen(QPen(QColor('#fffad7' if night else '#ffffff'),.8))
    p.drawLine(QPointF(-rad,0.),QPointF(rad,0.))
    p.drawLine(QPointF(0.,-rad*.54),QPointF(0.,rad*.54))
    p.restore()


def _fracture(rim, crown, base):
    """Join a chipped rim to two offset ridges. Precompute the face normals."""
    points = (*rim, crown, base)
    faces = []
    for i in range(len(rim)):
        for a, b, c in ((i-1 if i else len(rim)-1, i, -2),
                        (i, i-1 if i else len(rim)-1, -1)):
            x, y, z = (u-v for u, v in zip(points[b], points[a]))
            X, Y, Z = (u-v for u, v in zip(points[c], points[a]))
            nx, ny, nz = y*Z-z*Y, z*X-x*Z, x*Y-y*X
            length = sqrt(nx*nx+ny*ny+nz*nz)
            faces.append((a, b, c, nx/length, ny/length, nz/length))
    return points, faces


# Uneven flakes, a notched wedge and a broken plate. The cuts are unrelated
# to the main crystal's three-fold symmetry or precomputed viewing angles.
_CHIPS = (
    _fracture(((-1.,.40,-.04), (-.56,-.26,.10), (.01,-.30,-.08),
               (.92,-.64,.02), (.59,-.09,-.11), (.22,.18,.09), (-.47,.52,-.07)),
              (-.14,-.08,.31), (.06,.04,-.22)),
    _fracture(((-.65,-.75,-.08), (.51,-.52,.05), (.77,-.17,-.12),
               (.41,-.09,.04), (.25,.96,-.06), (-.62,.31,.05)),
              (-.22,-.13,.39), (.07,.17,-.31)),
    _fracture(((-.94,-.28,.02), (-.51,-.74,-.09), (-.18,-.62,.07),
               (.92,.36,-.01), (.23,.66,.06), (-.61,.41,-.15)),
              (.17,.13,.36), (-.36,-.17,-.28)),
    _fracture(((-.98,.27,-.05), (-.59,-.43,.07), (-.06,-.36,.11),
               (.96,.06,-.05), (.71,.34,-.12), (-.27,.12,.03), (-.71,.49,-.08)),
              (-.38,-.17,.23), (-.17,.01,-.24)),
)


@lru_cache(maxsize=96)
def _glass(tone, night):
    # Sample the same absorption colours as the large crystal. Translucent
    # faces reveal the darker, differently cut reverse facets on close views.
    lut = palette(tone)
    shades = [QColor.fromRgba(lut[j]) for j in
              (235, 225, 208, 186, 161, 134, 106, 82, 63, 45, 32, 21, 11, 6, 2, 0)]
    bevel = QColor(shades[15] if night else shades[1])
    bevel.setAlpha(115 if night else 93)
    return shades, QPen(bevel, .55)


def _chip(p, mesh, size, frame, spin, tilt, glass, detail):
    points, faces = mesh
    shades, bevel = glass
    ct, st, ca, sa = cos(tilt), sin(tilt), cos(spin), sin(spin)
    # Rotate in three dimensions before projecting through the parent frame.
    def basis(x, y, z):
        v = ca*y-sa*x
        return ca*x+sa*y, ct*v+st*z, ct*z-st*v
    (xx,xy,xz), (yx,yy,yz), (zx,zy,zz) = (basis(*row) for row in zip(*frame))
    pts = [QPointF(size*(xx*x+xy*y+xz*z), size*(yx*x+yy*y+yz*z)) for x,y,z in points]
    p.setPen(Qt.NoPen)
    alpha = p.opacity()
    for front in ((False, True) if detail else (True,)):
        if front and detail:
            p.setOpacity(alpha*.84)
            p.setPen(bevel)
        for a,b,c,x,y,z in faces:
            nz = zx*x+zy*y+zz*z
            if (nz >= 0.) != front:
                continue
            nx, ny = xx*x+xy*y+xz*z, yx*x+yy*y+yz*z
            # A cool key light, a low return and a narrow specular reflection.
            light = max(0., -.62*nx-.67*ny+.4*abs(nz))
            flash = max(0., -.35*nx-.43*ny+.83*abs(nz))**14
            value = 2.6+6.5*light+3.2*(1.-abs(nz))+5.7*flash+1.7*sin(6.*nx-3.*ny)
            index = max(0, min(15, round(value)))
            if front and detail:
                gradient = QLinearGradient(pts[c], pts[a])
                gradient.setColorAt(0., shades[max(0, index-3)])
                gradient.setColorAt(.79, shades[index])
                gradient.setColorAt(1., shades[min(15, index+4)])
                p.setBrush(gradient)
            else:
                p.setBrush(shades[index])
            p.drawPolygon(QPolygonF((pts[a],pts[b],pts[c])))


def splinters(p, group, r, phase, front, night,
              frame=((1.,0.,0.), (0.,0.,1.), (0.,-1.,0.)), form=0):
    """Orbit in the local tangent plane and hide the far side behind the stone."""
    t, n, axis = frame
    for j, radius in enumerate((.132,.161,.117)):
        a = phase + j*2.*pi/3. + .24*sin(.59*phase+j*1.7)
        x, y = (.87+.047*j)*cos(a), (.87+.047*j)*sin(a)
        h = .39*(j-1)+.13*sin(.74*phase+j)
        z = x*t[2]+y*n[2]+h*axis[2]
        if (z>=0.) != front:
            continue
        reach = r*(1.+.082*z)
        size = radius*r*(1.+.21*z)
        p.save()
        p.translate(reach*(x*t[0]+y*n[0]+h*axis[0]), reach*(x*t[1]+y*n[1]+h*axis[1]))
        p.setOpacity(p.opacity()*(.8+.17*z)*min(1., (r-18.)/6.))
        _chip(p, _CHIPS[(form+j)%len(_CHIPS)], size, frame,
              a*1.45+j, phase*(.77+.13*j)+j*2., _glass(group,night),
              size*p.device().devicePixelRatioF() >= 6.)
        p.restore()
