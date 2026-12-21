"""Independent spectral fitting experiment for the native speaker bank.

The objective combines magnitude spectra with a low-frequency complex anchor.
No third-party solver or generator is used.
"""
from __future__ import annotations

import math
import time
import numpy as np
from scipy.ndimage import gaussian_filter1d
from scipy.optimize import nnls, minimize
from threadpoolctl import threadpool_limits

from .block_audio import RATE,TICK,PHASES,boundary,materialize_tracks,render_tracks,waveform_scores


def spectral_models(bank,audio,depth=4,nfft=1024,whitening=.65):
    if depth<1 or len(bank)==0 or len(audio)==0:
        raise ValueError('Nonempty audio/bank and positive depth are required')
    if audio.ndim!=2 or audio.shape[1]!=2:
        raise ValueError('Stereo input with shape (samples, 2) is required')
    if nfft<882 or whitening<0:
        raise ValueError('FFT length must cover two blocks, and whitening must be nonnegative')
    ticks=math.ceil(len(audio)/TICK)
    audio=np.pad(audio,((0,ticks*TICK-len(audio)),(0,0)))
    keys=np.array([(sample,age) for age in range(depth) for sample in range(len(bank))],dtype=np.int32)
    freq=np.fft.rfftfreq(nfft,1/RATE)
    keep=(freq>=43)&(freq<=16000)
    f=freq[keep]
    matrices=[];targets=[]
    for context in range(3):
        parts=[];goals=[]
        for phase in PHASES:
            length=(boundary(context+1,phase)-boundary(context,phase))*441
            window=np.hanning(length).astype(np.float32)
            weights=window/max(np.linalg.norm(window),1e-9)
            piece=np.zeros((length,2,len(keys)),np.float32)
            for j,(sample,age) in enumerate(keys):
                offset=(boundary(context,phase)-boundary(context-int(age),phase))*441
                wave=bank[int(sample)]['audio']
                count=max(0,min(length,len(wave)-offset))
                if count:piece[:count,:,j]=wave[offset:offset+count]
            fft=np.fft.rfft(piece*weights[:,None,None],n=nfft,axis=0)[keep]
            parts.append(fft.reshape(-1,len(keys)).astype(np.complex64))
            for tick in range(context,ticks,3):
                # The target and atoms are sampled on the same hypothesized block grid.
                start=boundary(tick,phase)*441-phase
                indices=start+np.arange(length)
                frame=np.zeros((length,2),np.float32)
                valid=(indices>=0)&(indices<len(audio))
                frame[valid]=audio[indices[valid]]
                ft=np.fft.rfft(frame*weights[:,None],n=nfft,axis=0)[keep]
                goals.append((tick,phase,ft.reshape(-1)))
        matrices.append(np.concatenate(parts,axis=0))
        targets.append({(tick,phase):ft for tick,phase,ft in goals})
    target=np.zeros((ticks,matrices[0].shape[0]),np.complex64)
    for tick in range(ticks):
        target[tick]=np.concatenate([targets[tick%3][tick,phase] for phase in PHASES])
    spectrum=np.mean(np.abs(target.reshape(ticks,3,len(f),2))**2,axis=(0,1,3))
    spectrum=gaussian_filter1d(spectrum,2)
    floor=max(float(spectrum.max())*.0005,1e-9)
    scale=(np.maximum(spectrum,floor)/max(float(spectrum.max()),1e-9))**(-whitening/2)
    # Smoothly suppress the recording's least constrained extreme high end.
    scale*=np.where(f<=14000,1.,np.maximum(.15,(17000-f)/3000))
    weight=np.tile(np.repeat(scale,2),3).astype(np.float32)
    frequencies=np.tile(np.repeat(f,2),3)
    return matrices,target,keys,weight,frequencies


def magnitude_objective(gains,matrix,target,anchor):
    prediction=matrix@gains
    mag=np.sqrt(prediction.real**2+prediction.imag**2+1e-12)
    desired=np.abs(target)
    residual=mag-desired
    complex_error=(prediction-target)*anchor
    loss=float(residual@residual+np.real(np.vdot(complex_error,complex_error)))
    adjoint=residual/mag*prediction+(prediction-target)*(anchor*anchor)
    gradient=2*np.real(matrix.conj().T@adjoint)
    return loss,gradient


def fit_spectral(bank,audio,*,voices=100,depth=4,whitening=.65,high_anchor=.05,low_anchor=1.,iterations=18,step=.01):
    if voices<1 or depth<1 or len(audio)==0 or low_anchor<0 or high_anchor<0:
        raise ValueError('Invalid fitting dimensions or objective weights')
    ticks=math.ceil(len(audio)/TICK)
    audio=np.pad(audio,((0,ticks*TICK-len(audio)),(0,0)))
    started=time.time()
    with threadpool_limits(limits=2):
        models,targets,keys,weight,frequencies=spectral_models(bank,audio,depth,whitening=whitening)
        anchor=np.where(frequencies<=1500,low_anchor,high_anchor).astype(np.float32)
        # Normalization only conditions the solve. It does not renormalize the exported audio.
        norm_weight=max(float(np.linalg.norm(targets*weight)/math.sqrt(ticks)),1e-5)
        weight=weight/norm_weight
        models=[m*weight[:,None] for m in models];targets=targets*weight
        features=[np.concatenate([np.abs(m),m.real*anchor[:,None],m.imag*anchor[:,None]]) for m in models]
        goal_features=np.concatenate([np.abs(targets),targets.real*anchor,targets.imag*anchor],axis=1)
        norms=[np.maximum(np.linalg.norm(m,axis=0),1e-8) for m in features]
        units=[m/n for m,n in zip(features,norms)]
        grams=[u.T@u for u in units]
        corrs=[u.T@goal_features[c::3].T for c,u in enumerate(units)]
        coefficients=np.zeros((ticks,len(keys)),np.float32)
        for tick in range(ticks):
            ctx=tick%3;original=corrs[ctx][:,tick//3];corr=original.copy();chosen=[]
            valid=(keys[:,1]<=tick)&(norms[ctx]>.005)
            for k in range(voices):
                score=np.where(valid,corr,-np.inf)
                if chosen:score[chosen]=-np.inf
                j=int(np.argmax(score))
                if score[j]<=1e-6:break
                chosen.append(j);corr-=grams[ctx][:,j]*max(float(corr[j]),0)
                if k%16==15:
                    gain,_=nnls(units[ctx][:,chosen].astype(float),goal_features[tick].astype(float),maxiter=1500)
                    corr=original-grams[ctx][:,chosen]@gain.astype(np.float32)
            if chosen:
                gain,_=nnls(units[ctx][:,chosen].astype(float),goal_features[tick].astype(float),maxiter=1800)
                gain=gain/norms[ctx][chosen]
                matrix=np.ascontiguousarray(models[ctx][:,chosen],dtype=np.complex128)
                target=targets[tick].astype(np.complex128)
                result=minimize(magnitude_objective,gain.astype(float),args=(matrix,target,anchor),method='L-BFGS-B',jac=True,
                                bounds=[(0,None)]*len(chosen),options={'maxiter':iterations,'ftol':2e-7,'gtol':1e-5,'maxls':12})
                coefficients[tick,chosen]=result.x
            if tick%60==0:print(f'Spectral fit {tick}/{ticks}, {time.time()-started:.1f}s',flush=True)
        tracks,detail=materialize_tracks(coefficients,keys,bank,depth,step,balanced_start=True)
    outputs=[(phase,render_tracks(bank,tracks,ticks,phase,step))for phase in PHASES]
    report={'method':'independent nonnegative magnitude spectrum fit with low-frequency complex anchor',
            'voices':voices,'depth':depth,'whitening':whitening,'high_anchor':high_anchor,'low_anchor':low_anchor,
            'optimizer_max_iterations':iterations,'fit_seconds':round(time.time()-started,2),
            'actual_game_tested':False,'scores':waveform_scores(audio,outputs),**detail}
    return coefficients,keys,tracks,outputs,report

def refine_spectral(bank,audio,seed,*,depth=8,whitening=.6,high_anchor=.15,low_anchor=4.,extra_candidates=12,iterations=24,step=.01):
    """Preserve a good waveform solution while improving its spectral detail."""
    if depth<1 or len(audio)==0 or low_anchor<0 or high_anchor<0 or extra_candidates<0:
        raise ValueError('Invalid refinement dimensions or objective weights')
    ticks=math.ceil(len(audio)/TICK)
    audio=np.pad(audio,((0,ticks*TICK-len(audio)),(0,0)))
    if seed.shape!=(ticks,len(bank)*depth):raise ValueError('Seed shape does not match bank/depth/ticks')
    started=time.time()
    with threadpool_limits(limits=2):
        models,targets,keys,weight,frequencies=spectral_models(bank,audio,depth,whitening=whitening)
        anchor=np.where(frequencies<=1500,low_anchor,high_anchor).astype(np.float32)
        norm_weight=max(float(np.linalg.norm(targets*weight)/math.sqrt(ticks)),1e-5)
        weight=weight/norm_weight
        models=[m*weight[:,None] for m in models];targets=targets*weight
        magnitudes=[np.abs(m) for m in models]
        norms=[np.maximum(np.linalg.norm(m,axis=0),1e-8)for m in magnitudes]
        coefficients=np.zeros_like(seed)
        for tick,row in enumerate(seed):
            ctx=tick%3;matrix=models[ctx];target=targets[tick]
            chosen=np.flatnonzero(row>.0001).tolist()
            if not chosen:continue
            prediction=matrix@row
            residual=np.abs(target)-np.abs(prediction)
            corr=magnitudes[ctx].T@residual/norms[ctx]
            corr[keys[:,1]>tick]=-np.inf;corr[chosen]=-np.inf
            extras=np.argsort(corr)[-extra_candidates:] if extra_candidates else []
            chosen.extend(int(j)for j in extras if corr[j]>1e-5)
            chosen=np.array(chosen,dtype=int)
            start=row[chosen].astype(float)
            a=np.ascontiguousarray(matrix[:,chosen],dtype=np.complex128);b=target.astype(np.complex128)
            result=minimize(magnitude_objective,start,args=(a,b,anchor),method='L-BFGS-B',jac=True,
                bounds=[(0,None)]*len(chosen),options={'maxiter':iterations,'ftol':1e-7,'gtol':1e-5,'maxls':14})
            coefficients[tick,chosen]=result.x
            if tick%60==0:print(f'Seeded spectral refinement {tick}/{ticks}, {time.time()-started:.1f}s',flush=True)
        tracks,detail=materialize_tracks(coefficients,keys,bank,depth,step,balanced_start=True)
    outputs=[(phase,render_tracks(bank,tracks,ticks,phase,step))for phase in PHASES]
    report={'method':'independent seeded spectral refinement with low-frequency complex anchor',
        'depth':depth,'whitening':whitening,'high_anchor':high_anchor,'low_anchor':low_anchor,
        'extra_candidates':extra_candidates,'optimizer_max_iterations':iterations,'fit_seconds':round(time.time()-started,2),
        'actual_game_tested':False,'scores':waveform_scores(audio,outputs),**detail}
    return coefficients,keys,tracks,outputs,report
