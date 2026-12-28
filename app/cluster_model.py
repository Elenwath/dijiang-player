"""Deterministic music map and temperature-controlled walk."""
from collections import Counter
import math
import random
import affinity

import numpy as np


_LANDMARKS = 320


def _number(x):
    try:
        v = float(x)
        if math.isfinite(v): return v
    except (TypeError, ValueError):
        pass
    return math.nan


def _fields(rows, audio_weight):
    """All tag strings share a vocabulary. Keep a sparse inverted index."""
    index = {}
    numeric = []
    sizes = []
    sets = []
    for i,row in enumerate(rows):
        values = row.get('labels')
        if values is None:
            values = [v for group in (row.get('tags') or {}).values()
                      for v in ([group] if isinstance(group,str) else group or ())]
        terms = set(filter(None,map(affinity.canonical,values)))
        sets.append(terms)
        sizes.append(len(terms))
        for term in terms:
            index.setdefault(term,[]).append(i)

    duration = np.array([_number(r.get('duration')) for r in rows])
    duration[~(duration > 0.)] = np.nan
    numeric.append((1.3, np.log2(duration), 2.))
    features = [row.get('features') or {} for row in rows]
    keys = sorted(set().union(*features))
    for key in keys:
        values = np.array([_number(f.get(key)) for f in features])
        known = values[np.isfinite(values)]
        if len(known) < 2: continue
        # Keep rare outliers from flattening a useful tonal difference.
        q10, q90 = np.percentile(known, [10, 90])
        scale = max(.22, q90-q10)
        numeric.append((4.8/len(keys), values, scale))
    rules=list(affinity.learned(sets,index)) if audio_weight<1. else []
    slots=[{t:1<<i for i,t in enumerate(sorted(tags))} for tags in sets]
    return (np.array(sizes,dtype=np.int32),index,slots,rules), numeric, audio_weight


def _partial_matches(common,index,slots,rules,ai,bi):
    """Take the strongest still-unmatched pairs, never reuse a tag on either side."""
    # A bit represents a tag slot on a single *track*, not in the vocabulary.
    # Large hand-edited tag sets can exceed a machine word.
    dtype=object if any(len(row)>64 for row in slots) else np.uint64
    left=np.zeros(common.shape,dtype=dtype)
    right=np.zeros_like(left)
    for score,x,y,_,_ in rules:
        xx=set(index[x]).difference(index[y])
        yy=set(index[y]).difference(index[x])
        if not xx or not yy:continue
        for l,r,s,t in ((xx,yy,x,y),(yy,xx,y,x)):
            ix=[i for i in l if i in ai]
            iy=[j for j in r if j in bi]
            if not ix or not iy:continue
            area=np.ix_([ai[i] for i in ix],[bi[j] for j in iy])
            a=np.array([slots[i][s] for i in ix],dtype=dtype)[:,None]
            b=np.array([slots[j][t] for j in iy],dtype=dtype)[None,:]
            free=((left[area]&a)==0)&((right[area]&b)==0)
            common[area]+=score*free
            left[area]|=np.where(free,a,0)
            right[area]|=np.where(free,b,0)


def _distance(fields, a, b):
    """Gower for audio, Jaccard with learned partial matches for free tags."""
    (sizes, postings, slots, rules), numbers, weight = fields
    total = np.zeros((len(a),len(b)), dtype=np.float32)
    mass = np.zeros_like(total)
    for strength, values, scale in numbers:
        delta = np.abs(values[a,None] - values[None,b])
        known = np.isfinite(delta)
        total += strength * np.where(known, np.minimum(1.,delta/scale), 0.)
        mass += strength * known
    d = np.divide(total, mass, out=np.full_like(total, .5), where=mass>0)
    if postings and weight<1.:
        sa, sb = sizes[a, None], sizes[None, b]
        both = (sa>0) & (sb>0)
        common = np.zeros_like(total)
        ai = {v:i for i,v in enumerate(a)}
        bi = {v:i for i,v in enumerate(b)}
        for members in postings.values():
            if len(members)<2: continue
            x = [ai[j] for j in members if j in ai]
            y = [bi[j] for j in members if j in bi]
            if x and y: common[np.ix_(x,y)] += 1
        if rules:_partial_matches(common,postings,slots,rules,ai,bi)
        jaccard = common / np.maximum(1, sa+sb-common)
        # A missing source contributes no evidence. Use the available one alone.
        blend = np.where(both,np.where(mass>0,weight,0.),1.)
        d = (blend*d + (1.-blend)*(1.-jaccard)).astype(np.float32)
    d[a[:,None]==b[None,:]] = 0.
    return np.clip(d,0.,1.)


def _crossovers(fields,d,landmarks,groups):
    """Infer blends from independent shared tags. Never use the song itself as evidence."""
    if fields[2]>=1. or len(d)<5:return {}
    slots=fields[0][2]
    pools={g:np.flatnonzero(groups[landmarks]==g) for g in np.unique(groups[landmarks])}
    pools={g:c for g,c in pools.items() if len(c)>=2}
    if len(pools)<2:return {}
    by_tag={}
    for g,indices in pools.items():
        for j in indices:
            for tag in slots[landmarks[j]]:
                by_tag.setdefault(tag,{}).setdefault(g,set()).add(landmarks[j])
    results={}
    for i,own in enumerate(groups):
        tags=slots[i].keys()
        if len(tags)<2:continue
        shared={}
        for tag in tags:
            for g,members in by_tag.get(tag,{}).items():
                if len(members)>1 or i not in members:
                    shared.setdefault(g,set()).add(tag)
        if len(shared)<2:continue
        support={}
        for g in sorted(shared):
            ids=pools[g]
            ids=ids[landmarks[ids]!=i]
            nearest=ids[d[i,ids].argsort(kind='stable')[:4]]
            support[g]=(shared[g],nearest,float(d[i,nearest].mean()))
        a,b=sorted(support,key=lambda g:support[g][2])[:2]
        if own not in (a,b) and own in pools:continue
        left,l,x=support[a];right,r,y=support[b]
        if not left-right or not right-left or len(left|right)<len(tags)*.5:continue
        ratio=min(x,y)/max(.001,x,y)
        if ratio<=.38:continue
        w=.5*(x/max(.001,x+y)+len(right-left)/len(left^right))
        cols=np.r_[l,r]
        weights=np.r_[np.full(len(l),(1.-w)/len(l)),np.full(len(r),w/len(r))]
        strength=.83*min(1.,(ratio-.38)/.33)
        if any(np.isfinite(values[i]) for _,values,_ in fields[1][1:]):
            strength*=1.-fields[2]**4
        # The weighted mean of squared distances minus within-anchor
        # variance estimates distance to a mixture without fixing its XYZ.
        sq=d[np.ix_(landmarks[cols],cols)]**2
        variance=.5*np.sum(sq*weights[None,:]*weights[:,None])
        results[i]=(cols,weights,variance,strength,a,b,w)
    return results


def _blended(raw,base,mixes,rows,cols):
    """Use the same symmetric dissimilarities for 3D layout, neighbours, and walks."""
    if not mixes:return raw
    result=raw.copy()
    for direct,out,ii,jj in ((raw,result,rows,cols),(raw.T,result.T,cols,rows)):
        for index,i in enumerate(ii):
            if i not in mixes:continue
            anchors,weights,variance,amount,*_=mixes[i]
            d2=np.sum(base[np.ix_(jj,anchors)]**2*weights,axis=1)
            target=np.sqrt(np.maximum(0.,d2-variance))
            # Non-Euclidean input can undershoot. Preserve some of the
            # original separation and never push a genuine neighbour away.
            target=np.clip(target,.30*direct[index],direct[index])
            np.minimum(out[index],(1.-amount)*direct[index]+amount*target,out=out[index])
    return result


class _DistanceRows:
    """Avoid allocating a full square matrix for a large library."""
    def __init__(self, fields, size, base=None, mixes=None):
        self.fields = fields
        self.base,self.mixes=base,mixes
        self.shape = (size, size)
        self.indices = np.arange(size)

    def __getitem__(self, key):
        if isinstance(key, tuple):
            i,j = key
            a,b=self.indices[[i]],self.indices[[j]]
            return _blended(_distance(self.fields,a,b),self.base,self.mixes,a,b)[0,0]
        a=self.indices[[key]]
        return _blended(_distance(self.fields,a,self.indices),self.base,self.mixes,a,self.indices)[0]


def _partition(d):
    """Farthest-first k-medoids. Select k by a penalized mean silhouette."""
    n = len(d)
    medoids = [int(d.sum(1).argmin())]
    best = list(medoids)
    if n == 2 and d[0,1] > .48: return [0,1]
    score = .20
    isolated=set()
    while len(medoids) < min(n-1, 10, math.ceil(math.sqrt(n))):
        nearest = d[:,medoids].min(1)
        if nearest.max() < .075: break
        medoids.append(int(nearest.argmax()))
        for _ in range(12):
            groups = d[:,medoids].argmin(axis=1)
            members = [np.flatnonzero(groups==j) for j in range(len(medoids))]
            if any(not len(g) for g in members): return best
            refined = [int(g[d[np.ix_(g,g)].sum(1).argmin()]) for g in members]
            if refined == medoids: break
            medoids = refined
        # If the very first split isolated a distant song, still compare
        # partitions of the remaining library. Reject later splits that
        # manufacture extra singletons just to improve the silhouette.
        singles={int(g[0]) for g in members if len(g)==1}
        if len(medoids)==2:
            isolated=singles
        elif singles-isolated:
            continue
        means = np.stack([d[:,g].mean(1) for g in members],axis=1)
        count = np.bincount(groups)[groups]
        idx = np.arange(n), groups
        a = means[idx]*count / np.maximum(count-1,1)
        means[idx] = np.inf
        b = means.min(1)
        sil = np.where(count>1,(b-a)/np.maximum(np.maximum(a,b),1e-8),0.)
        quality = sil.mean() - .032*(len(medoids)-2)
        if quality>score:
            best,score = list(medoids),quality
    return best


def _groups(fields,distances,landmarks):
    """Keep heterogeneous families intact and let a new style start with one song."""
    medoids=_partition(distances[landmarks])
    groups=distances[:,medoids].argmin(1)
    if len(groups)<3:return groups

    # A global silhouette average often buries a single unfamiliar song in
    # a very tight group. Estimate each group's spread from its central majority.
    # A candidate must be unusually far from both a typical and a close member.
    outliers={}
    for g,center in enumerate(medoids):
        members=np.flatnonzero(groups[landmarks]==g)
        if len(members)<3:continue
        order=np.argsort(distances[landmarks[members],center],kind='stable')
        core=members[order[:math.ceil(.65*len(members))]]
        inside=distances[np.ix_(landmarks[core],core)]
        spread=np.median(inside[np.triu_indices(len(core),1)])
        ids=np.flatnonzero(groups==g)
        local=distances[np.ix_(ids,core)]
        closest=local.min(1)
        far=(closest>max(.22,1.65*spread)) & (np.median(local,axis=1)>max(.27,2.*spread))
        outliers.update(zip(ids[far],closest[far]))
    if not outliers:return groups

    # A hybrid with material shared across several established families can
    # stay with its nearest family. Its position is fitted independently.
    slots=fields[0][2]
    if fields[2]<1.:
        vocabulary=[set() for _ in medoids]
        for i,g in enumerate(groups):
            if i not in outliers:vocabulary[g].update(slots[i])
        for i in list(outliers):
            tags=slots[i].keys()
            shared=[terms&tags for terms in vocabulary if not terms.isdisjoint(tags)]
            if len(shared)>1 and len(set.union(*shared))>=max(2,.5*len(tags)):
                del outliers[i]

    # Group a new pair only when they are appreciably closer to each other
    # than to their original group. Limit each lookup to a single distance row.
    remaining=np.array(sorted(outliers,key=outliers.get,reverse=True),dtype=int)
    next_group=len(medoids)
    while len(remaining):
        leader=remaining[0]
        if len(landmarks)==len(groups):
            link=distances[leader,remaining]
        else:
            link=_distance(fields,np.array([leader]),remaining)[0]
        bound=np.array([outliers[i] for i in remaining])
        together=link<.80*np.minimum(bound,bound[0])
        groups[remaining[together]]=next_group
        next_group+=1
        remaining=remaining[~together]
    return groups


def _project(distance, landmarks, groups=None, dimensions=3):
    """Classical landmark MDS. All three axes use the same music distances."""
    squared = distance.astype(float)**2
    squared -= squared.mean(axis=1, keepdims=True)
    gram = -.5*(squared-squared[landmarks].mean(axis=0))
    core = gram[landmarks].copy()
    axes = []
    for _ in range(dimensions):
        v = core[core.diagonal().argmax()].copy()
        for _ in range(36):
            norm = math.sqrt(float((v*v).sum()))
            if norm<1e-10: break
            v /= norm
            v = np.einsum('ij,j->i',core,v)
        v /= max(1e-10,math.sqrt(float((v*v).sum())))
        projected = np.einsum('ij,j->i',gram,v)
        eigen = float((v*projected[landmarks]).sum())
        axes.append(projected/math.sqrt(eigen) if eigen>1e-8 else np.zeros(len(distance)))
        core -= eigen*np.outer(v,v)
    return np.stack(axes,axis=1)


def _geometry(q):
    """Pair vectors and lengths. Leading dimensions may index alternate views."""
    delta=q[..., :,None,:]-q[...,None,:,:]
    return delta,np.sqrt(np.maximum(1.e-14,np.einsum('...ijc,...ijc->...ij',delta,delta)))


def _fit(q,d,steps):
    """Joint 3-D weighted stress descent, with extra weight on close recordings."""
    n=len(q)
    ix=np.arange(n)
    near=(d+(d.max()+1.)*np.eye(n)).argmin(1)
    scale=np.median(d[ix,near])
    weight=1./np.maximum(d+scale*.18,.01)**1.35
    np.fill_diagonal(weight,0.)
    inv=1./np.maximum(weight.sum(1)[:,None],.001)
    diff=d-d[ix,near,None]
    margin=np.where(diff>1.e-5,np.minimum(.48*diff,scale*.095),-np.inf)
    velocity=np.zeros_like(q)
    for t in range(steps):
        trial=q+.5*velocity
        delta,r=_geometry(trial)
        error=weight*(d-r)
        if n<=48 and t>=steps//3:
            excess=np.maximum(0.,r[ix,near,None]+margin-r)
            extra=.95*excess*weight[ix,near,None]
            extra[ix,near]=-extra.sum(1)
            error+=extra+extra.T
        shift=np.einsum('ij,ijk->ik',error/r,delta)*inv
        if n<=48:shift=np.clip(shift,-.25,.25)
        updated=trial+shift*(.78 if t<steps//3 else .46)
        velocity=updated-q
        q=updated
    return q-q.mean(0)


def _correct(q,near,margin,minimum=None,ties=None):
    """Project violated nearest-neighbour inequalities along their gradients."""
    n=len(near)
    ix=np.arange(n)
    delta,r=_geometry(q)
    if ties is not None:
        # Large sets of identical tags have many equally good neighbours.
        # Keep the nearest acceptable one in the current projection.
        near=np.where(ties,r[0],np.inf).argmin(1)
    slack=np.where(margin>0,r[:,ix,near,None]+margin-r,0.)
    row,a,b=np.nonzero(slack>1.e-6)
    c=near[a]
    ab=delta[row,a,b]/r[row,a,b,None]
    ac=delta[row,a,c]/r[row,a,c,None]
    grad=ac-ab
    val=slack[row,a,b,None]/(2.+(grad*grad).sum(1)[:,None])
    step=np.zeros_like(q)
    np.add.at(step,(row,a),-val*grad)
    np.add.at(step,(row,b),-val*ab)
    np.add.at(step,(row,c),val*ac)
    count=np.bincount(np.concatenate((a+row*n,b+row*n,c+row*n)),
                      minlength=n*len(q)).reshape(len(q),n)
    if minimum is not None:
        push=np.maximum(0.,minimum-r)
        push[:,ix,ix]=0.
        step+=.48*np.einsum('bij,bijk->bik',push/r,delta)
        count+=(push>0).sum(-1)
    # A tied nearest neighbour can participate in many violated triplets at
    # once. Dampen dense corrections to avoid overshooting the whole cloud.
    load=np.maximum(1.,count[:,:,None])
    return step/np.maximum(load**.55,load*.53)


def _ranks(d,rank=1):
    ix=np.arange(len(d))
    ordered=(d+(d.max()+1.)*np.eye(len(d))).argsort(axis=1,kind='stable')
    near=ordered[:,rank-1]
    diff=d-d[ix,near,None]
    if rank==1:
        margin=np.minimum(.048*d[ix,near,None],.66*diff+.004*d[ix,near,None])
    else:
        margin=np.minimum(.015*d[ix,near,None]+.0007,.35*diff+.0004)
    margin[diff<=1.e-6]=0.
    return near,margin


def _rotations(count):
    """Fibonacci sphere of viewing directions, with five rolls per direction."""
    i=np.arange(count)+.5
    z=1.-2.*i/count
    x=np.cos(i*2.3999632)*np.sqrt(1.-z*z)
    y=np.sin(i*2.3999632)*np.sqrt(1.-z*z)
    front=np.stack((x,y,z),axis=1)
    side=np.stack((z,np.zeros_like(z),-x),axis=1)
    side/=np.sqrt((side*side).sum(1))[:,None]
    up=np.cross(front,side)
    views=[]
    for a in (0.,.6,1.2,1.8,2.4):
        across=side*math.cos(a)-up*math.sin(a)
        down=up*math.cos(a)+side*math.sin(a)
        views.append(np.stack([across,down,front],axis=1))
    return np.concatenate(views)


def _preview(q,radius,w=1030.,h=720.):
    """Home frustum in ClusterPlane, evaluated without creating Qt objects."""
    f=.74*h
    x,y,z=np.moveaxis(q,-1,0)
    def bound(p,t):
        low=np.min(p-t*z,axis=-1,keepdims=True)
        high=np.max(p+t*z,axis=-1,keepdims=True)
        return .5*(low+high),(.5*(high-low)+radius)/t
    a,u=bound(x,(w*.5-43)/f)
    b,v=bound(y,(h*.5-46)/f)
    eye=np.maximum(np.maximum(u,v),z.max(axis=-1,keepdims=True)+radius*f/min(86.,h*.117))
    scale=f/(eye-z)
    return np.stack([(x-a)*scale,(y-b)*scale],axis=-1),scale


def _view_cost(q,d,radius):
    """Prefer readable angles that retain nearby songs after perspective."""
    v,s=_preview(q,radius)
    delta,r=_geometry(v)
    n=len(d)
    ix=np.arange(n)
    lo,hi=np.triu_indices(n,1)
    r[:,ix,ix]=1.e5
    ordered=np.sort(d,axis=1)
    top=np.argpartition(r,2,axis=-1)[:,:,:3]
    missed=(d[ix[:,None],top]-ordered[:,3,None]>1.e-6).sum(axis=(1,2))
    wrong=d[ix,r.argmin(-1)]-ordered[:,1]
    loss=(wrong>1.e-6).sum(1)+np.sum(wrong/(ordered[:,1]+.04),axis=1)
    pair=r[:,lo,hi]
    gap=np.maximum(0.,1.24-pair/(radius*(s[:,lo]+s[:,hi])))
    area=np.maximum(0.,1.-np.abs(delta[:,lo,hi,0])/124.-np.abs(delta[:,lo,hi,1])/80.)
    shortage=np.maximum(0.,(76.-pair)/50.)
    dd=d[lo,hi]
    slope=(pair*dd).sum(-1)/np.maximum(1.e-8,(pair*pair).sum(-1))
    stress=np.sqrt(np.mean(((slope[:,None]*pair-dd)/(.08+dd))**2,-1))
    return (1.35*loss+.17*missed+4.*(gap*gap).sum(1)+1.2*(area*area).sum(1)
            +.52*(shortage*shortage).sum(1)+9.*stress)


def _home(candidates,d,radius):
    """Resolve close calls at several aspect ratios, rechecking true 3-D order."""
    n=len(d)
    q=np.array(candidates)
    start=q.copy()
    near,margin=_ranks(d)
    front=np.where(margin>0.,np.minimum(9.,1200.*margin+4.),0.)
    # Also protect the next two neighbours at lower priority. The final
    # steps use the primary world-space ordering alone.
    others=(_ranks(d,2),_ranks(d,3))
    for t in range(44):
        close,extra=others[t%2]
        if t<38:
            points,s=_preview(q,radius,(968.,1070.,1220.)[t%3])
            gap=1.18*radius*(s[:,:,None]+s[:,None,:])
            if t<28: gap=np.maximum(gap,min(62.,260./math.sqrt(n)))
            move=_correct(points,near,front,gap)
            if t<26:
                move+=.25*_correct(points,close,np.minimum(5.,extra*1200.))
            q[:,:,:2]+=.84*move/s[:,:,None]
            q+=.01*(start-q)
        if t<36:q+=.50*_correct(q,close,extra)
        q+=_correct(q,near,margin,2.05*radius)
    r=_geometry(q)[1]
    mismatch=np.sqrt(np.mean(((r-d)/(.08+d))**2,axis=(1,2)))
    ix=np.arange(n)
    r[:,ix,ix]=1.e5
    wrong=d[ix,r.argmin(-1)]-d[ix,near]
    cost=_view_cost(q,d,radius)+(wrong>1.e-6).sum(-1)*9.+22.*mismatch
    for width in (940.,1260.):
        angular=_geometry(_preview(q,radius,width)[0])[1]
        angular[:,ix,ix]=1.e5
        cost+=.48*(d[ix,angular.argmin(-1)]-d[ix,near]>1.e-6).sum(-1)
    return q[cost.argmin()]


def _small_cloud(target,d,radius):
    """Compare a few deterministic starting points before choosing a home view."""
    n=len(d)
    q=_project(target,np.arange(n))
    near,margin=_ranks(target)
    ix=np.arange(n)
    spread=np.median(target[ix,near])
    generator=np.random.default_rng(6738)
    rotations=_rotations(min(54,max(8,18000//(n*n))))
    candidates=[]
    for k in range(3 if n<=24 else 2):
        point=q.copy()
        if k:point+=generator.normal(size=q.shape)*spread*.68
        fit=_fit(point,target,110 if n<=24 else 70)[None,:,:]
        for _ in range(34):
            shift=_correct(fit,near,margin)
            if not np.any(shift):break
            fit+=shift
        views=np.einsum('ij,bkj->bik',fit[0],rotations)
        cost=_view_cost(views,d,radius)
        candidates.extend(views[cost.argsort()[:8 if n<=24 else 4]])
    return _home(candidates,d,radius)


def _large_cloud(target,landmarks,radius):
    """Fit at most _LANDMARKS points together, then locate the rest in batches."""
    n=len(target)
    q=_project(target,landmarks)
    core=target[landmarks]
    # Break coincident seeds deterministically when songs share all tags.
    generator=np.random.default_rng(6738)
    q+=generator.normal(size=q.shape)*radius*.04
    base=_fit(q[landmarks],core,52 if len(core)<=128 else 25)
    near,margin=_ranks(core)
    for _ in range(12):
        step=_correct(base[None,:,:],near,margin,2.15*radius)[0]
        if not np.any(step):break
        base+=step
    q[landmarks]=base
    remaining=np.setdiff1d(np.arange(n),landmarks)
    for offset in range(0,len(remaining),256):
        ix=remaining[offset:offset+256]
        d=target[ix]
        weights=1./np.maximum(.012,d)**1.6
        weights/=weights.sum(1)[:,None]
        point=q[ix]
        for _ in range(16):
            delta=point[:,None,:]-base[None,:,:]
            r=np.sqrt(np.maximum(1.e-14,np.einsum('ijc,ijc->ij',delta,delta)))
            point+=.95*np.einsum('ij,ijk->ik',weights*(d/r-1.),delta)
        q[ix]=point
    return q


def _separate(q,radius):
    """Open overlapping hit targets in the home view using local screen cells."""
    # Several recordings can have identical distances to every landmark.
    # Resolve only actual collisions and preserve each track's fitted depth.
    n=len(q)
    for _ in range(3):
        points,scale=_preview(q,radius)
        sizes=radius*scale
        # Compact views draw small dots. Keep a usable gap as the library grows.
        clearance=np.maximum(sizes*1.20,60./math.sqrt(n))
        cell=2.*float(clearance.max())
        grid={}
        offsets={}
        moves=0
        for i,(x,y) in enumerate(points.tolist()):
            size=float(clearance[i])
            key=round(x/size),round(y/size)
            # Hundreds of identical tag sets may share one origin. Remember
            # the last free slot near that cell so a duplicate resumes there.
            j=offsets.get(key,0)
            while True:
                spread=1.75*size*math.sqrt(j)
                u=x+spread*math.cos(2.39996323*j)
                v=y+spread*math.sin(2.39996323*j)
                a,b=math.floor(u/cell),math.floor(v/cell)
                if all((u-X)**2+(v-Y)**2>=(size+R)**2
                       for c in range(a-1,a+2) for h in range(b-1,b+2)
                       for X,Y,R in grid.get((c,h),())):
                    break
                j+=1
            offsets[key]=j+1
            grid.setdefault((a,b),[]).append((u,v,size))
            if j:
                q[i,0]+=(u-x)/scale[i]
                q[i,1]+=(v-y)/scale[i]
                moves+=1
        if not moves:break
    return q


def _restore_order(q,d,radius):
    """Recover local ordering after opening dense groups of overlapping icons."""
    n=len(d)
    near,margin=_ranks(d)
    ties=d<=d[np.arange(n),near,None]+1.e-6
    np.fill_diagonal(ties,False)
    if ties.sum()==n:ties=None
    front=np.where(margin>0.,np.minimum(6.,36./math.sqrt(n)+margin*800.),0.)
    q=q[None,:,:]
    for tick in range(20):
        if tick<18:
            points,s=_preview(q,radius)
            gap=1.34*radius*(s[:,:,None]+s[:,None,:])
            move=_correct(points,near,front,gap,ties)
            q[:,:,:2]+=.60*move/s[:,:,None]
        q+=_correct(q,near,margin,2.05*radius,ties)
    return q[0]


def _uniform(n):
    """No distance ordering is known. Give each recording its own hit target."""
    i=np.arange(n)+.5
    angle=2.39996323*i
    r=86.*np.sqrt(i)
    z=r[-1]*.33*np.sin(i*1.73)
    # Perspective-correct the disk so a nearer copy cannot hide a farther one.
    factor=r*(1.-z/(1.85*r[-1]))
    return np.stack((1.36*factor*np.cos(angle),factor*np.sin(angle),z),axis=1)


def _layout(distances,landmarks):
    """Return one Cartesian world in common units, plus the icon radius."""
    n=len(distances)
    if n==1:return np.zeros((1,3)),42.
    if n==2:return np.array([[-150.,0.,0.],[150.,0.,0.]]),42.
    if n==3:
        # Preserve the exact triangle whenever there is room for distinct icons.
        i,j=max(((0,1),(0,2),(1,2)),key=lambda pair:distances[pair])
        k=3-i-j
        base=max(float(distances[i,j]),1.e-9)
        a,b=float(distances[i,k])/base,float(distances[j,k])/base
        if base<=1.e-9:a=b=1.
        pad=max(0.,(.34-min(a,b))/.66,1.04-a-b)
        a,b=(a+pad)/(1.+pad),(b+pad)/(1.+pad)
        x=.5*(1.+a*a-b*b)
        y=math.sqrt(max(0.,a*a-x*x))
        coords=np.zeros((3,3))
        coords[i],coords[j],coords[k]=(0.,0.,0.),(1.,0.,0.),(x,y,0.)
        return 400.*(coords-(coords.min(0)+coords.max(0))*.5),42.
    core=distances[landmarks]
    if np.ptp(core[np.triu_indices(len(core),1)])<1.e-7:
        other=np.setdiff1d(np.arange(n),landmarks)
        if not len(other) or np.max(np.abs(distances[other]-core[0,1]))<1.e-7:
            q=_uniform(n)
            return q-(q.min(0)+q.max(0))*.5,42. if n<=48 else 31.
    scale=max(float(np.percentile(core,90)),.15*float(distances.max()),1.e-7)
    d=distances.astype(float)/scale
    radius=min(.028,.119/math.sqrt(n))
    # Only the drawing has a finite icon footprint. Preserve the exact distance
    # table for explanations, grouping, and the temperature-controlled walk.
    target=np.sqrt(d*d+(radius*2.1)**2)
    target[landmarks,np.arange(len(landmarks))]=0.
    if n<=48:
        q=_small_cloud(target,d,radius)
    else:
        q=_separate(_large_cloud(target,landmarks,radius),radius)
        if n<=_LANDMARKS:
            q=_restore_order(q,target,radius)
    q-=(q.min(0)+q.max(0))*.5
    units=(42. if n<=48 else 31.)/radius
    return q*units,radius*units


def _names(rows, groups):
    """Name each cluster by a prevalent tag that distinguishes it from others."""
    buckets = {}
    all_tags = Counter()
    for item,g in zip(rows,groups):
        tags = set(item.get('labels',()))
        buckets.setdefault(int(g), Counter()).update(tags)
        all_tags.update(tags)
    names = {}
    sizes = Counter(groups)
    for g,counts in buckets.items():
        def rank(value):
            cover = counts[value]/sizes[g]
            contrast = 1.-(all_tags[value]-counts[value])/max(1,len(rows)-sizes[g])
            return (cover*(.24+.76*contrast), -len(value), value)
        options = sorted(counts,key=rank,reverse=True)
        names[g] = next((v for v in options if v not in names.values()),
                        f'曲群 {g+1:02d}')
    return names


def _light_profiles(ids, groups, distances, landmarks):
    """Continuous coordinates in the original music metric, before 3D projection.

    Each column is the mean dissimilarity to a family's landmark recordings.
    With two families, map the difference of these distances so the two mean
    profiles sit at 0 and 1. With more families, blend the local axes smoothly
    by inverse squared distance to their centres (modified Shepard method).
    Only compact coefficients cross into the UI; there is no colour by screen X.
    """
    reference=groups[landmarks]
    keys,sizes=np.unique(reference,return_counts=True)
    profile=np.stack([distances[:,reference==g].mean(1,dtype=float) for g in keys],axis=1)
    centres=np.stack([profile[groups==g].mean(0) for g in keys])
    if len(keys)==1:
        return {k:(float(d),()) for k,d in zip(ids,profile[:,0]-centres[0,0])}
    # Keep memory bounded for large libraries. Each row uses at most the
    # existing 320 reference recordings, even for a highly fragmented map.
    axes=np.argsort(-sizes,kind='stable')[:12]
    basis=profile[:,axes]
    mass=np.stack([1./(.000001+np.mean((basis-c[axes])**2,axis=1)) for c in centres],axis=1)
    mass/=mass.sum(1,keepdims=True)
    coeff=mass.copy()
    for a,g in enumerate(keys):
        sep=centres[a]+centres[:,a]-centres[a,a]-np.diag(centres)
        near=sorted((b for b in range(len(keys)) if a!=b and sep[b]>.005),
                    key=lambda b:centres[a,b])[:4]
        if not near:continue
        weights=np.exp(-5.*centres[a,near])*np.minimum(1.,sizes[near]/3.)
        weights/=weights.sum()
        diff=profile[:,a,None]-profile[:,near]-(centres[a,a]-centres[a,near])
        t=diff/sep[near]
        # A strictly increasing curve makes subtle differences within a family
        # visible while exactly preserving both anchors and their midpoint.
        t+=.70/(2*math.pi)*np.sin(2*math.pi*t)
        base=np.clip(t,0.,1.)
        shift=mass[:,a,None]*weights*(base+.44*np.tanh((t-base)/.44))
        coeff[:,near]+=shift
        coeff[:,a]-=shift.sum(1)
    result={}
    for k,v in zip(ids,coeff):
        use=np.flatnonzero(abs(v)>1.e-6)
        result[k]=(0.,tuple((int(keys[b]),float(v[b])) for b in use))
    return result


def build(records, audio_weight=.40):
    rows = sorted({r['id']:r for r in records}.values(), key=lambda r:r['id'])
    ids = [r['id'] for r in rows]
    n = len(rows)
    if not n:
        return dict(ids=[],positions={},groups={},labels={},distances=np.zeros((0,0)))
    fields = _fields(rows, min(1.,max(0.,float(audio_weight))))
    indices = np.arange(n)
    landmarks = np.linspace(0,n-1,min(n,_LANDMARKS),dtype=int)
    base = _distance(fields,indices,landmarks)
    groups = _groups(fields,base,landmarks)
    mixes = _crossovers(fields,base,landmarks,groups)
    distances = _blended(base,base,mixes,indices,landmarks)
    points,radius = _layout(distances,landmarks)
    xy = [(float(x),float(y)) for x,y in points[:,:2]]
    return dict(ids=ids,groups=dict(zip(ids,groups.tolist())),labels=_names(rows,groups),
                light_profiles=_light_profiles(ids,groups,distances,landmarks),
                crossovers={ids[i]:(int(m[-3]),int(m[-2]),m[-1]) for i,m in mixes.items()},
                related=fields[0][3],audio_weight=fields[2],radius=radius,
                positions=dict(zip(ids,xy)),
                depths=dict(zip(ids,points[:,2].tolist())),
                distances=distances if n<=_LANDMARKS else _DistanceRows(fields,n,base if mixes else None,mixes))


def neighbors(model,records,uid,limit=3):
    """Show actual walk distances, unaffected by label or node collision avoidance."""
    if not model or uid not in model['ids']:return []
    ids=model['ids']
    row=model['distances'][ids.index(uid)]
    def tags(key):
        return {affinity.canonical(v):v for v in records[key]['labels']}
    a=tags(uid)
    result=[]
    for j in np.argsort(row,kind='stable'):
        other=ids[j]
        if other==uid or other not in records:continue
        b=tags(other)
        exact=a.keys()&b.keys()
        left,right=a.keys()-exact,b.keys()-exact
        evidence=[]
        for _,x,y,prior,local in model.get('related',()):
            if x in right and y in left:x,y=y,x
            if x in left and y in right:
                left.remove(x)
                right.remove(y)
                origin='曲库和节目单' if prior and local else '节目单' if prior else '曲库'
                evidence.append(f'{a[x]}与{b[y]}（{origin}）')
        weight=model.get('audio_weight',.4)
        if weight<1. and exact:evidence.append('共同标签  '+'、'.join(a[x] for x in sorted(exact)))
        known=records[uid].get('features',{}).keys() & records[other].get('features',{}).keys()
        if weight>0 or not (a and b):
            if known:evidence.append('音频特征')
            if records[uid].get('duration') and records[other].get('duration'):evidence.append('时长')
        result.append((other,float(row[j]),evidence))
        if len(result)>=limit:break
    return result


def _mix_families(weights, distances, recent, candidates, groups, t, preferred):
    """Blend the normal walk with exploration, without changing map distances.

    Multiplying inter-group edges by a constant leaves a dense cluster nearly
    absorbing when the local probability is orders of magnitude larger.
    Normalize the two distributions independently so the exploratory share
    does not disappear in that situation. Recent ids are newest first.
    """
    home=groups[recent[0]]
    target=[groups[k] for k in candidates]
    if len(set(target))==1:return weights
    x=max(0.,(t-.30)/.70)
    mix=x*x*(3.-2.*x)
    previous={}
    for uid,cost in zip(recent[1:], (2.9,2.1,1.15,.4)):
        key=groups.get(uid)
        if key!=home:previous.setdefault(key,cost)
    # Count the current run, not the total number of songs in the cluster.
    run=1
    for uid in recent[1:]:
        if groups.get(uid)!=home:break
        run+=1
    strength=min(1.,mix*2.4)
    revisit={k:math.exp(-strength*v) for k,v in previous.items()}
    local=[w*revisit.get(g,1.) for w,g in zip(weights,target)]
    # A longer run increases the chance to explore; never require a switch.
    mix=1.-(1.-mix)**(1.+.16*max(0,run-2)**2)
    # Preference follows the last explicit choice, never the last automatic
    # step. Release it during a long run and ease it back after a departure.
    favorite=groups.get(preferred)
    boost=(.70-.32*t)*revisit.get(favorite,1.)
    if favorite==home:boost/=1.+max(0,run-2)**2
    revisit[home]=math.exp(-(.12+.52*(run-1)))
    # Only reduce the excess votes of a majority group. A very small pool
    # should not keep drawing its only two outliers every six steps.
    for key,count in Counter(target).items():
        others=max(10,len(target)-count)
        if count>others:
            revisit[key]=revisit.get(key,1.)*math.sqrt(others/count)
    wide=[math.exp(-2.*(1.-t)*d)*revisit.get(g,1.) for d,g in zip(distances,target)]
    a,b=(1.-mix)/sum(local),mix/sum(wide)
    return [(a*l+b*w)*(1.+boost if g==favorite else 1.)
            for l,w,g in zip(local,wide,target)]


def choose_next(model, current, temperature, history=(), rng=None, *, available=None, preferred=None):
    """Keep six successive plays distinct, then sample by distance and group.

    History is chronological and may or may not end in the current track.
    Keep original row indices when tracks disappear during a library scan.
    """
    rng = rng or random
    indices={uid:i for i,uid in enumerate(model['ids']) if available is None or uid in available}
    if not indices: return None
    # Current plus four predecessors. Keep the next older ID for the
    # existing, softer recency bias. A small pool always leaves one choice.
    recent=[current] if current in indices else []
    for uid in reversed(history):
        if uid in indices and uid not in recent:
            recent.append(uid)
            if len(recent)==6:break
    blocked=set(recent[:min(5,len(indices)-1)])
    candidates=[uid for uid in indices if uid not in blocked]
    t = min(1.,max(0.,float(temperature)))
    if len(candidates)==1:return candidates[0]
    if current not in indices or model.get('distances') is None:
        return rng.choice(candidates)
    groups=model.get('groups') or {}
    if preferred not in indices:preferred=None
    explore=(t>.30 or (t>0. and preferred in groups)) and current in groups and all(k in groups for k in candidates)
    if t>=1. and not explore:return rng.choice(candidates)
    row=model['distances'][indices[current]]
    distances=[float(row[indices[uid]]) for uid in candidates]
    nearest = min(distances)
    penalty = {uid:1.95*(1.-t)*.6**i for i,uid in enumerate(recent[1:])}
    beta = 10.*(1.-t)/(t+.012)
    weights = [0. if t==0 and d>nearest else math.exp(-beta*(d-nearest)-penalty.get(uid,0.))
               for uid,d in zip(candidates,distances)]
    if explore:
        weights=_mix_families(weights,distances,recent,candidates,groups,t,preferred)
    return rng.choices(candidates,weights=weights,k=1)[0]
