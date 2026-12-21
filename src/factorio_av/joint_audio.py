"""Joint native-speaker fitting over complete waveforms and overlapping spectra.

This solver is independently implemented. It optimizes actual sample-age paths
across game ticks and does not use a third-party generator or solver.
"""
from __future__ import annotations
import math,time
from concurrent.futures import ThreadPoolExecutor
import numpy as np
from scipy.optimize import minimize
from threadpoolctl import threadpool_limits
from .block_audio import RATE,TICK,PHASES,boundary,model_dictionary,materialize_tracks,render_tracks,waveform_scores


def prepare_spectrum_target(target,nfft=1024,hop=256,whitening=.5,anchor_low=.5,anchor_high=.02,log_weight=0.,excess_weight=0.):
    n=len(target);pad=nfft//2;total=n+2*pad;frames=math.ceil((total-nfft)/hop)+1;size=(frames-1)*hop+nfft
    b=np.pad(target,((pad,size-n-pad),(0,0)));window=np.hanning(nfft).astype(np.float32)
    y=np.lib.stride_tricks.sliding_window_view(b,nfft,axis=0)[::hop]*window;sy=np.fft.rfft(y,axis=-1)
    desired=np.sqrt(np.abs(sy)**2+1e-12);energy=np.mean(desired**2,axis=(0,1));floor=max(float(energy.max())*.001,1e-9)
    weight=(np.maximum(energy,floor)/max(float(energy.max()),1e-9))**(-whitening);weight/=max(float(np.mean(desired**2*weight)),1e-9)*desired.size
    f=np.fft.rfftfreq(nfft,1/RATE);anchor=np.where(f<=1500,anchor_low,anchor_high)
    reference_level=np.sqrt(np.maximum(energy,floor))*.2
    # Preserve the accepted K3 objective in every time/ear/frequency bin.
    # A time-averaged denominator weakens the penalty in quiet high-frequency
    # regions and changes the optimization problem, even with cached targets.
    excess_reference=np.sqrt(np.maximum(energy,floor));quiet=np.minimum(5.,excess_reference/(desired+excess_reference*.2));quiet*=f>=1500
    return dict(n=n,pad=pad,size=size,frames=frames,window=window,sy=sy,desired=desired,weight=weight,anchor=anchor,reference_level=reference_level,quiet=quiet,log_weight=log_weight,excess_weight=excess_weight)

def spectrum_loss(signal,target,nfft=1024,hop=256,whitening=.5,anchor_low=.5,anchor_high=.02,log_weight=0.,excess_weight=0.,prepared=None):
    """Return an overlapping STFT loss and its exact waveform adjoint."""
    if prepared is None: prepared=prepare_spectrum_target(target,nfft,hop,whitening,anchor_low,anchor_high,log_weight,excess_weight)
    n=prepared['n'];pad=prepared['pad'];frames=prepared['frames'];size=prepared['size'];window=prepared['window']
    a=np.pad(signal,((pad,size-n-pad),(0,0)))
    x=np.lib.stride_tricks.sliding_window_view(a,nfft,axis=0)[::hop]*window
    sx=np.fft.rfft(x,axis=-1);sy=prepared['sy'];desired=prepared['desired'];weight=prepared['weight'];anchor=prepared['anchor'];mag=np.sqrt(np.abs(sx)**2+1e-12)
    diff=mag-desired;error=sx-sy
    loss=float(np.sum(weight*(diff**2+anchor*np.abs(error)**2)))
    adjoint=2*weight*(diff/mag*sx+anchor*error)
    log_weight=prepared['log_weight'];excess_weight=prepared['excess_weight']
    if log_weight:
        # Log magnitude exposes false energy in otherwise quiet time-frequency bins.
        reference_level=prepared['reference_level']
        logdiff=np.log1p(mag/reference_level)-np.log1p(desired/reference_level)
        loss+=log_weight*float(np.mean(logdiff**2))
        adjoint+=2*log_weight/desired.size*logdiff/(mag+reference_level)/mag*sx
    if excess_weight:
        quiet=prepared['quiet']
        excess=np.maximum(diff,0)
        loss+=excess_weight*float(np.sum(weight*quiet*excess**2))
        adjoint+=2*excess_weight*weight*quiet*excess/mag*sx
    # numpy rfft's real adjoint doubles interior bins in irfft, so halve them.
    adjoint[...,1:-1]*=.5
    wavegrad=np.fft.irfft(adjoint,n=nfft,axis=-1)*nfft*window
    gradient=np.zeros_like(a)
    for frame in range(frames):gradient[frame*hop:frame*hop+nfft]+=wavegrad[frame].T
    return loss,gradient[pad:pad+n]

def spectrum_loss_batch(signals,target,nfft=1024,hop=256,whitening=.5,anchor_low=.5,anchor_high=.02,log_weight=0.,excess_weight=0.,prepared=None):
    """Evaluate identical STFT targets for several phase signals in one FFT batch."""
    if prepared is None: prepared=prepare_spectrum_target(target,nfft,hop,whitening,anchor_low,anchor_high,log_weight,excess_weight)
    signals=np.asarray(signals)
    pcount,n,_=signals.shape;pad=prepared['pad'];frames=prepared['frames'];size=prepared['size'];window=prepared['window']
    a=np.pad(signals,((0,0),(pad,size-n-pad),(0,0)))
    x=np.lib.stride_tricks.sliding_window_view(a,nfft,axis=1)[:,::hop]
    x=np.moveaxis(x,-1,-2)*window[None,None,:,None]
    sx=np.fft.rfft(x,axis=2);sy=prepared['sy'].transpose(0,2,1)[None,...];desired=prepared['desired'].transpose(0,2,1)[None,...];weight=prepared['weight'];anchor=prepared['anchor']
    mag=np.sqrt(np.abs(sx)**2+1e-12);diff=mag-desired;error=sx-sy
    loss=float(np.sum(weight[None,None,:,None]*(diff**2+anchor[None,None,:,None]*np.abs(error)**2)))
    adjoint=2*weight[None,None,:,None]*(diff/mag*sx+anchor[None,None,:,None]*error)
    log_weight=prepared['log_weight'];excess_weight=prepared['excess_weight']
    if log_weight:
        reference_level=prepared['reference_level'][None,None,:,None]
        logdiff=np.log1p(mag/reference_level)-np.log1p(desired/reference_level)
        loss+=log_weight*float(np.sum(logdiff**2))/desired.size
        adjoint+=2*log_weight/desired.size*logdiff/(mag+reference_level)/mag*sx
    if excess_weight:
        quiet=prepared['quiet'].transpose(0,2,1)[None,...]
        excess=np.maximum(diff,0)
        loss+=excess_weight*float(np.sum(weight[None,None,:,None]*quiet*excess**2))
        adjoint+=2*excess_weight*weight[None,None,:,None]*quiet*excess/mag*sx
    adjoint[...,1:-1,:]*=.5
    wavegrad=np.fft.irfft(adjoint,n=nfft,axis=2)*nfft*window[None,None,:,None]
    gradients=np.zeros_like(a)
    for p in range(pcount):
        for frame in range(frames):gradients[p,frame*hop:frame*hop+nfft]+=wavegrad[p,frame]
    return loss,gradients[:,pad:pad+n]


class WaveformOperator:
    def __init__(self,bank,ticks,depth):
        self.ticks=ticks;self.depth=depth
        self.matrices,self.keys,self.layouts=model_dictionary(bank,depth,preemphasis=0.)
        self.slices=[]
        for tick in range(ticks):
            for phase,length in self.layouts[tick%3]:
                start=boundary(tick,phase)*441-phase
                self.slices.append((tick,phase,length,start))

    def forward(self,coefficients):
        features=[m@coefficients[c::3].T for c,m in enumerate(self.matrices)]
        outputs={phase:np.zeros((self.ticks*TICK,2),np.float32)for phase in PHASES}
        for tick in range(self.ticks):
            offset=0
            for phase,length in self.layouts[tick%3]:
                start=boundary(tick,phase)*441-phase;lo=max(0,start);hi=min(self.ticks*TICK,start+length)
                if hi>lo:outputs[phase][lo:hi]=features[tick%3][offset:offset+length*2,tick//3].reshape(length,2)[lo-start:hi-start]
                offset+=length*2
        return outputs

    def backward(self,gradients):
        features=[np.zeros((matrix.shape[0],math.ceil((self.ticks-c)/3)),np.float32)for c,matrix in enumerate(self.matrices)]
        for tick in range(self.ticks):
            offset=0
            for phase,length in self.layouts[tick%3]:
                start=boundary(tick,phase)*441-phase;lo=max(0,start);hi=min(self.ticks*TICK,start+length)
                if hi>lo:features[tick%3][offset:offset+length*2,tick//3].reshape(length,2)[lo-start:hi-start]=gradients[phase][lo:hi]
                offset+=length*2
        result=np.zeros((self.ticks,len(self.keys)),np.float32)
        for c,matrix in enumerate(self.matrices):result[c::3]=(matrix.T@features[c]).T
        return result


def envelopes(coefficients,samples,depth):
    ticks=len(coefficients);a=coefficients.reshape(ticks,depth,samples);out=np.zeros_like(a)
    for age in range(depth):out[:ticks-age,age]=a[age:,age]
    return out


def from_envelopes(values):
    ticks,depth,samples=values.shape;out=np.zeros_like(values)
    for age in range(depth):out[age:,age]=values[:ticks-age,age]
    return out.reshape(ticks,depth*samples)


def suppress_exhausted_sources(coefficients,keys,bank):
    """Remove volume controls whose source segment is zero in every modeled phase."""
    result=coefficients.copy();energy=[np.pad(np.cumsum(np.sum(atom['audio'].astype(float)**2,axis=1)),(1,0))for atom in bank]
    removed=0
    for context in range(3):
        valid=np.zeros(len(keys),dtype=bool)
        for column,(sample,age)in enumerate(keys):
            e=energy[int(sample)]
            for phase in PHASES:
                start=(boundary(context,phase)-boundary(context-int(age),phase))*441
                length=(boundary(context+1,phase)-boundary(context,phase))*441
                lo=min(max(start,0),len(e)-1);hi=min(max(start+length,0),len(e)-1)
                if e[hi]-e[lo]>1e-12:
                    valid[column]=True
                    break
        removed+=int(np.count_nonzero(result[context::3,~valid]>.005))
        result[context::3,~valid]=0
    return result,removed


def joint_refine(bank,audio,seed,depth=8,iterations=24,smooth=.002,group_penalty=.002,whitening=.5,anchor_low=.7,max_groups_per_tick=None,fill_envelope=False,log_weight=0.,excess_weight=0.,maximum_gain=None,gain_limits=None,edge_weight=0.,residual_flux_weight=0.):
    ticks=math.ceil(len(audio)/TICK);audio=np.pad(audio,((0,ticks*TICK-len(audio)),(0,0)))
    if seed.shape!=(ticks,len(bank)*depth):raise ValueError('Seed shape mismatch')
    if maximum_gain is not None and maximum_gain < .01:raise ValueError('Maximum gain must allow one percent startup')
    if edge_weight<0:raise ValueError('Edge weight must be nonnegative')
    if gain_limits is not None:
        gain_limits=np.asarray(gain_limits,dtype=np.float32)
        if gain_limits.shape!=seed.shape or not np.all(np.isfinite(gain_limits)) or np.any(gain_limits<0):
            raise ValueError('Gain limits must match the seed and be finite and nonnegative')
    started=time.time();samples=len(bank)
    with threadpool_limits(limits=2):
        operator=WaveformOperator(bank,ticks,depth)
        spectrum_pool=ThreadPoolExecutor(max_workers=2)
        prepared_spectra={
            (1024,256):prepare_spectrum_target(audio,1024,256,whitening,anchor_low,.02,log_weight,excess_weight),
            (4096,1024):prepare_spectrum_target(audio,4096,1024,whitening,anchor_low*.4,.01,log_weight,excess_weight)}
        # Dilate along playback-age diagonals, preserving the same sample instance.
        env=envelopes(seed,samples,depth)
        if max_groups_per_tick is not None:
            if max_groups_per_tick<1:raise ValueError('Positive sample group budget required')
            energies=np.array([max(float(np.mean(atom['audio'][:8*TICK]**2)),1e-7)for atom in bank])
            for start in range(ticks):
                scores=np.sum(env[start]**2,axis=0)*energies
                retain=np.argsort(scores)[-max_groups_per_tick:]
                keep=np.zeros(samples,dtype=bool);keep[retain]=True
                env[start,:,~keep]=0
            seed=from_envelopes(env)
        support=env>.003
        support[:,1:]|=support[:,:-1];support[:,:-1]|=support[:,1:]
        group=np.any(support,axis=1)
        support[:,0]|=group
        if fill_envelope:support[:]=group[:,None,:]
        mask=from_envelopes(support).astype(bool)
        for age in range(depth):mask[:age,age*samples:(age+1)*samples]=False
        for context,matrix in enumerate(operator.matrices):
            mask[context::3,np.sum(matrix*matrix,axis=0)<1e-12]=False
        if gain_limits is not None:
            mask&=gain_limits>=.01
            seed=np.minimum(seed,gain_limits)
        positions=np.flatnonzero(mask)
        initial=seed.copy();initial[mask&(initial==0)]=.001
        # Account for the minimum positive startup needed by the current model.
        qenv=envelopes(initial,samples,depth)
        copies=np.ceil(np.max(qenv,axis=1)).astype(int)
        qenv[:,0]=np.maximum(qenv[:,0],np.maximum(copies,group)*.01)
        initial=from_envelopes(qenv)
        lower=np.zeros_like(initial);e=np.zeros_like(qenv);e[:,0]=np.maximum(copies,group)*.01;lower=from_envelopes(e)
        if gain_limits is not None:lower=np.minimum(lower,gain_limits)
        energies=np.array([max(float(np.mean(atom['audio'][:8*TICK]**2)),1e-5)for atom in bank],dtype=np.float32)
        weights=np.sqrt(energies/max(float(np.mean(energies)),1e-8))
        norm=max(float(np.sum(seed**2* np.tile(weights**2,depth))),1e-6)
        calls=0;history=[]
        def objective(values):
            nonlocal calls
            coefficients=np.zeros_like(seed);coefficients.flat[positions]=values
            outputs=operator.forward(coefficients)
            phases=list(outputs);waves=np.stack([outputs[p] for p in phases])
            f1=spectrum_pool.submit(spectrum_loss_batch,waves,audio,1024,256,prepared=prepared_spectra[(1024,256)])
            f2=spectrum_pool.submit(spectrum_loss_batch,waves,audio,4096,1024,prepared=prepared_spectra[(4096,1024)])
            l,g=f1.result();l2,g2=f2.result()
            loss=(l+l2*.5)/3
            wavegrads={phase:(g[i]+g2[i]*.5)/3 for i,phase in enumerate(phases)}
            gradient=operator.backward(wavegrads)
            if residual_flux_weight:
                # Penalize rapid changes in the model residual. This targets
                # hiss and electrical flutter while leaving the source waveform
                # itself available to the spectral objective.
                for phase,wave in outputs.items():
                    residual=wave-audio
                    delta_r=residual[1:]-residual[:-1]
                    scale_r=max(float(np.mean(audio**2)),1e-8)
                    loss+=residual_flux_weight*float(np.mean(delta_r**2))/scale_r
                    rg=np.zeros_like(residual)
                    rg[:-1]-=2*residual_flux_weight*delta_r/(len(delta_r)*scale_r)
                    rg[1:]+=2*residual_flux_weight*delta_r/(len(delta_r)*scale_r)
                    flux_grads={p:np.zeros_like(w) for p,w in outputs.items()}
                    flux_grads[phase]=rg
                    gradient+=operator.backward(flux_grads)
            e=envelopes(coefficients,samples,depth);eg=np.zeros_like(e)
            delta=e[:,1:]-e[:,:-1]
            loss+=smooth*float(np.sum(delta**2*weights**2))/norm
            d=2*smooth*delta*weights**2/norm;eg[:,1:]+=d;eg[:,:-1]-=d
            if edge_weight:
                # Penalize envelope jumps to/from zero at instance boundaries.
                loss+=edge_weight*float(np.sum((e[:,0]**2+e[:,-1]**2)*weights**2))/norm
                eg[:,0]+=2*edge_weight*e[:,0]*weights**2/norm
                eg[:,-1]+=2*edge_weight*e[:,-1]*weights**2/norm
            lengths=np.sqrt(np.sum(e**2,axis=1)+1e-8)
            scale=max(float(np.sum(np.sqrt(np.sum(env**2,axis=1)+1e-8)*weights)),1e-6)
            loss+=group_penalty*float(np.sum(lengths*weights))/scale
            eg+=group_penalty*e/lengths[:,None,:]*weights/scale
            gradient+=from_envelopes(eg)
            calls+=1
            if calls%10==0:print(f'Joint objective call {calls}, loss {loss:.6f}, {time.time()-started:.1f}s',flush=True)
            history.append(float(loss))
            return loss,gradient.flat[positions].astype(float)
        values=initial.flat[positions].astype(float)
        upper=np.inf if maximum_gain is None else maximum_gain
        if gain_limits is not None:upper=np.minimum(gain_limits.flat[positions],upper)
        values=np.minimum(values,upper)
        result=minimize(objective,values,jac=True,method='L-BFGS-B',bounds=list(zip(lower.flat[positions],np.broadcast_to(upper,(len(positions),)))) ,
            options={'maxiter':iterations,'maxcor':5,'maxls':12,'ftol':1e-7,'gtol':1e-7})
        spectrum_pool.shutdown()
        coefficients=np.zeros_like(seed);coefficients.flat[positions]=result.x
    tracks,detail=materialize_tracks(coefficients,operator.keys,bank,depth,.01,balanced_start=True)
    outputs=[(phase,render_tracks(bank,tracks,ticks,phase,.01))for phase in PHASES]
    report={'method':'independent joint overlapping multi-resolution spectral fitting with sample-envelope continuity and group cost',
        'fit_seconds':round(time.time()-started,2),'iterations':int(result.nit),'calls':calls,'optimizer_status':str(result.message),
        'smooth':smooth,'group_penalty':group_penalty,'whitening':whitening,'anchor_low':anchor_low,'max_groups_per_tick':max_groups_per_tick,'fill_envelope':fill_envelope,'log_weight':log_weight,'excess_weight':excess_weight,'maximum_gain':maximum_gain,'per_coefficient_gain_limits':gain_limits is not None,'edge_weight':edge_weight,'objective_history':history,
        'continuous_objective_decreased':bool(history[-1]<history[0]),'actual_game_tested':False,
        'scores':waveform_scores(audio,outputs),**detail}
    return coefficients,operator.keys,tracks,outputs,report
