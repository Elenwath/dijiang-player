"""Local, CPU-only AudioSet sound event scoring using the official YAMNet weights.
https://github.com/tensorflow/models/tree/master/research/audioset/yamnet
Log mel transform with NumPy, MobileNet inference on CPU with PyTorch.
"""
import os
from pathlib import Path
from functools import lru_cache

for key in ('MKL_NUM_THREADS','OPENBLAS_NUM_THREADS','OMP_NUM_THREADS'):
    os.environ[key]='1'

import numpy as np
import h5py
import torch
import torch.nn.functional as F
torch.set_num_threads(2)

@lru_cache(maxsize=1)
def _layers():
    layers=[]
    with h5py.File(Path(__file__).with_name('yamnet.h5'),'r') as f:
        for i in range(1,15):
            for kind in (['conv'] if i==1 else ['depthwise_conv','pointwise_conv']):
                root=f'layer{i}/{kind}'
                depth=kind=='depthwise_conv'
                w=f[root+'/'+root+('/depthwise_kernel:0' if depth else '/kernel:0')][:]
                bn=f[root+'/bn/'+root+'/bn']
                factor=1/np.sqrt(bn['moving_variance:0'][:]+.0001)
                b=bn['beta:0'][:]-bn['moving_mean:0'][:]*factor
                if depth: w=w[:,:,:,0]
                elif kind=='pointwise_conv': w=w[0,0]
                step=2 if i in (1,3,5,7,13) and kind!='pointwise_conv' else 1
                w=w*factor
                if depth: w=w.transpose(2,0,1)[:,None,:,:]
                elif kind=='pointwise_conv': w=w.T[:,:,None,None]
                else: w=w.transpose(3,2,0,1)
                layers.append((kind,torch.from_numpy(w.copy()),torch.from_numpy(b),step))
        final=f['logits/logits/kernel:0'][:],f['logits/logits/bias:0'][:]
    return layers,final

def _features(samples):
    # 25 ms periodic Hann, 10 ms hop, FFT zero-padded to 512 samples.
    n=max(0,(len(samples)-15600+7679)//7680)
    samples=np.pad(samples,(0,15600+n*7680-len(samples)))
    frames=np.lib.stride_tricks.sliding_window_view(samples,400)[::160]
    window=np.hanning(401)[:-1].astype('f')
    fft=np.abs(np.fft.rfft(frames*window,n=512,axis=-1)).astype('f')
    freq=np.log1p(np.linspace(0,8000,257)/700)[:,None]
    mel=np.linspace(np.log1p(125/700),np.log1p(7500/700),66)
    triangles=np.maximum(0,1-np.abs((freq-mel[1:-1])/(mel[1]-mel[0])))
    logs=np.log((torch.from_numpy(fft)@torch.from_numpy(triangles.astype('f'))).numpy()+.001)
    return np.lib.stride_tricks.sliding_window_view(logs,96,axis=0)[::48].transpose(0,2,1)

@torch.inference_mode()
def _infer(patches):
    layers,(weight,bias)=_layers()
    x=torch.from_numpy(patches.copy())[:,None,:,:]
    for kind,kernel,b,stride in layers:
        if stride==2: x=F.pad(x,(x.size(3)%2,1,x.size(2)%2,1))
        padding=1 if stride==1 and kind!='pointwise_conv' else 0
        groups=x.size(1) if kind=='depthwise_conv' else 1
        x=F.relu_(F.conv2d(x,kernel,b,stride,padding,groups=groups))
    logits=x.mean((2,3))@torch.from_numpy(weight)+torch.from_numpy(bias)
    return logits.sigmoid().numpy()

def scores(wave):
    frames=_features(np.asarray(wave,dtype=np.float32).reshape(-1))
    return np.concatenate([_infer(frames[k:k+16]) for k in range(0,len(frames),16)])
