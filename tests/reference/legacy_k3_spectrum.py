"""Independent frozen objective copied from the pre-cache K3 implementation.

Source lineage is this project's earlier src/factorio_av/joint_audio.py.
This file deliberately does not import the optimized objective or its cache.
"""
import math
import numpy as np
RATE=44100

def spectrum_loss(signal,target,nfft=1024,hop=256,whitening=.5,anchor_low=.5,anchor_high=.02,log_weight=0.,excess_weight=0.):
    """Return an overlapping STFT loss and its exact waveform adjoint."""
    n=len(signal);pad=nfft//2
    total=n+2*pad
    frames=math.ceil((total-nfft)/hop)+1
    size=(frames-1)*hop+nfft
    a=np.pad(signal,((pad,size-n-pad),(0,0)))
    b=np.pad(target,((pad,size-n-pad),(0,0)))
    window=np.hanning(nfft).astype(np.float32)
    x=np.lib.stride_tricks.sliding_window_view(a,nfft,axis=0)[::hop]*window
    y=np.lib.stride_tricks.sliding_window_view(b,nfft,axis=0)[::hop]*window
    sx=np.fft.rfft(x,axis=-1);sy=np.fft.rfft(y,axis=-1)
    mag=np.sqrt(np.abs(sx)**2+1e-12);desired=np.sqrt(np.abs(sy)**2+1e-12)
    energy=np.mean(desired**2,axis=(0,1))
    floor=max(float(energy.max())*.001,1e-9)
    weight=(np.maximum(energy,floor)/max(float(energy.max()),1e-9))**(-whitening)
    weight/=max(float(np.mean(desired**2*weight)),1e-9)*desired.size
    f=np.fft.rfftfreq(nfft,1/RATE)
    anchor=np.where(f<=1500,anchor_low,anchor_high)
    diff=mag-desired;error=sx-sy
    loss=float(np.sum(weight*(diff**2+anchor*np.abs(error)**2)))
    adjoint=2*weight*(diff/mag*sx+anchor*error)
    if log_weight:
        # Log magnitude exposes false energy in otherwise quiet time-frequency bins.
        reference_level=np.sqrt(np.maximum(energy,floor))*.2
        logdiff=np.log1p(mag/reference_level)-np.log1p(desired/reference_level)
        loss+=log_weight*float(np.mean(logdiff**2))
        adjoint+=2*log_weight/desired.size*logdiff/(mag+reference_level)/mag*sx
    if excess_weight:
        reference_level=np.sqrt(np.maximum(energy,floor))
        quiet=np.minimum(5.,reference_level/(desired+reference_level*.2))
        quiet*=f>=1500
        excess=np.maximum(diff,0)
        loss+=excess_weight*float(np.sum(weight*quiet*excess**2))
        adjoint+=2*excess_weight*weight*quiet*excess/mag*sx
    # numpy rfft's real adjoint doubles interior bins in irfft, so halve them.
    adjoint[...,1:-1]*=.5
    wavegrad=np.fft.irfft(adjoint,n=nfft,axis=-1)*nfft*window
    gradient=np.zeros_like(a)
    for frame in range(frames):gradient[frame*hop:frame*hop+nfft]+=wavegrad[frame].T
    return loss,gradient[pad:pad+n]
