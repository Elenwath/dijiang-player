"""Causal accent detector, operating on unboosted per-period PCM measurements."""
from math import exp, log10


def reference(features):
    """Adapt to mastering, but do not promote silence on an unusually quiet recording."""
    if 'level' not in features:return -18.
    median=36.*features['level']-45.
    return min(-10.8,max(-24.,median+max(3.1,min(7.,.55*20.*features.get('dynamics',.6)))))


class Accent:
    def __init__(self):
        self.reset()

    def reset(self):
        self.prev=None
        self.latched=False

    def update(self,frame,dt,threshold):
        rms=frame.get('rms',0.)
        flux=frame.get('flux',0.)
        db=20.*log10(max(1.e-6,rms))
        if self.prev is None:
            self.prev=self.fast=self.phrase=self.peak=db
            self.prev_flux=flux
            return 0.
        # An attack ends as soon as its energy falls. No refractory timer.
        jump=db-self.prev
        rapid=db-self.fast
        relative=db-self.phrase
        if jump<=-.7 or (flux<.16 and jump<=.4):self.latched=False
        # A new note may span two measurements. Keep the spectral evidence
        # of its leading edge while the physical amplitude is still rising.
        edge=max(flux,.79*self.prev_flux if jump>0. else 0.)
        self.prev_flux=flux
        self.prev=db
        self.fast+=(max(-62.,db)-self.fast)*(1.-exp(-dt/.146))
        self.phrase+=(max(-52.,db)-self.phrase)*(1.-exp(-dt/1.15))
        self.peak=max(db,self.peak-dt*.85)
        if self.latched or db<max(threshold,self.peak-5.7):return 0.
        # A steady forte, a slow crescendo and spectral changes alone are
        # insufficient. Require a new attack and a pronounced energy jump.
        strike=(jump>=4.5 and edge>=.30) or (jump>=2.8 and edge>=.49 and rapid>=6.5)
        if not strike or relative<2.8 or rapid<4.2:return 0.
        self.latched=True
        return min(1.,.56+.022*rapid+.275*edge+.013*(db-threshold))
