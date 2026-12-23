"""Optional CUDA backend for the K3 waveform and spectral optimizer.

Importing this module works without CuPy or an NVIDIA device. CUDA dependencies
are loaded only by ``cuda_status`` or actual GPU execution. The CPU optimizer
remains responsible for compatibility and explicit device-selection policy.
"""
import importlib
import math
import time

import numpy as np
from scipy.optimize import minimize
from threadpoolctl import threadpool_limits

from .block_audio import (TICK, PHASES, boundary, model_dictionary,
                          materialize_tracks, render_tracks, waveform_scores)
from .joint_audio import envelopes, from_envelopes, prepare_spectrum_target


def _require_cupy():
    try:
        return importlib.import_module('cupy')
    except (ImportError, OSError) as exc:
        raise RuntimeError('NVIDIA CUDA audio acceleration requires a compatible '
                           'optional CuPy installation. Import detail: ' + str(exc)) from exc


def cuda_status():
    """Return a non-throwing probe for the current CUDA device.

    Importing the package does not invoke this probe. The caller decides whether
    an unavailable device means CPU fallback or an explicit-selection error.
    """
    try:
        cp = _require_cupy()
        if cp.cuda.runtime.getDeviceCount() < 1:
            return {'available': False, 'name': None, 'reason': 'No NVIDIA CUDA device found.'}
        index = cp.cuda.runtime.getDevice()
        properties = cp.cuda.runtime.getDeviceProperties(index)
        name = properties['name']
        if isinstance(name, bytes):
            name = name.decode('utf-8', errors='replace')
        # Allocate and synchronize a tiny array so a reported device also has a
        # functioning runtime, rather than relying on the driver count alone.
        probe = cp.zeros(1, dtype=cp.float32)
        cp.cuda.get_current_stream().synchronize()
        del probe
        smoke = cp.zeros(1, dtype=cp.float32)
        kernel = cp.RawKernel(r'''
        extern "C" __global__ void factorio_av_cuda_probe(float* value) {
            if (blockIdx.x == 0 && threadIdx.x == 0) value[0] = 1.0f;
        }
        ''', 'factorio_av_cuda_probe')
        kernel((1,), (1,), (smoke,))
        cp.cuda.get_current_stream().synchronize()
        if float(smoke.get()[0]) != 1.0:
            return {'available': False, 'name': str(name),
                    'reason': 'CUDA smoke kernel returned an unexpected result.'}
        del smoke, kernel
        return {'available': True, 'name': str(name), 'reason': ''}
    except Exception as exc:
        return {'available': False, 'name': None,
                'reason': f'{type(exc).__name__}: {exc}'}


class CudaSpectrum:
    def __init__(self,target,nfft,hop,prepared=None):
        cp = _require_cupy()
        self.cp=cp;self.nfft=nfft;self.hop=hop
        p=prepared if prepared is not None else prepare_spectrum_target(target,nfft,hop,.7,.65,.02,.85,1.1)
        self.n=p['n'];self.pad=p['pad'];self.size=p['size'];self.frames=p['frames']
        self.log_weight=float(p.get('log_weight',0.));self.excess_weight=float(p.get('excess_weight',0.))
        self.p={k:cp.asarray(p[k]) for k in ['window','sy','desired','weight','anchor','reference_level','quiet']}
        self.dtype=target.dtype
        # Gather four overlapping windows per output sample. No atomic addition,
        # so each output has a deterministic summation order and exact adjoint.
        scalar='double' if target.dtype==np.float64 else 'float'
        self.overlap=cp.RawKernel(r'''
        extern "C" __global__ void overlap(const double* wg, SCALAR* dst,
            int n, int pad, int frames, int nfft, int hop, int phases){
            long idx=(long)blockDim.x*blockIdx.x+threadIdx.x;
            long total=(long)phases*n*2;
            if(idx>=total)return;
            int channel=idx%2; int t=(idx/2)%n; int phase=idx/(2*n);
            int s=t+pad; int lo=max(0,(s-nfft+hop)/hop); int hi=min(frames-1,s/hop);
            SCALAR sum=0;
            for(int f=lo;f<=hi;f++){
                int age=s-f*hop;
                if(age>=0 && age<nfft)sum+=wg[(((long)phase*frames+f)*2+channel)*nfft+age];
            }
            dst[idx]=sum;
        }
        '''.replace('SCALAR',scalar),'overlap')

    def device(self,signals):
        cp=self.cp;p=self.p; nf=self.nfft;hop=self.hop
        a=cp.pad(signals,((0,0),(self.pad,self.size-self.n-self.pad),(0,0)))
        shape=(len(a),self.frames,2,nf)
        strides=(a.strides[0],hop*a.strides[1],a.strides[2],a.strides[1])
        x=cp.lib.stride_tricks.as_strided(a,shape=shape,strides=strides)*p['window']
        sx=cp.fft.rfft(x,axis=-1);sy=p['sy'][None];desired=p['desired'][None]
        weight=p['weight'];anchor=p['anchor'];mag=cp.sqrt(cp.abs(sx)**2+1e-12)
        diff=mag-desired;error=sx-sy
        loss=cp.sum(weight*(diff**2+anchor*cp.abs(error)**2))
        adj=2*weight*(diff/mag*sx+anchor*error)
        if self.log_weight:
            reference=p['reference_level']; logdiff=cp.log1p(mag/reference)-cp.log1p(desired/reference)
            loss+=self.log_weight*cp.sum(logdiff**2)/desired.size
            adj+=2*self.log_weight/desired.size*logdiff/(mag+reference)/mag*sx
        if self.excess_weight:
            excess=cp.maximum(diff,0);quiet=p['quiet'][None]
            loss+=self.excess_weight*cp.sum(weight*quiet*excess**2)
            adj+=2*self.excess_weight*weight*quiet*excess/mag*sx
        adj[...,1:-1]*=.5
        wg=cp.ascontiguousarray(cp.fft.irfft(adj,n=nf,axis=-1)*nf*p['window'],dtype=cp.float64)
        grad=cp.empty(signals.shape,dtype=signals.dtype)
        total=grad.size
        self.overlap(((total+255)//256,),(256,),(wg,grad,np.int32(self.n),np.int32(self.pad),np.int32(self.frames),np.int32(nf),np.int32(hop),np.int32(len(a))))
        return loss,grad

    def host(self,signals):
        cp=self.cp
        loss,grad=self.device(cp.asarray(signals))
        return float(loss.get()),grad.get()


class ResidentWaveformOperator:
    """Keep all three waveform dictionaries and phase assembly on the GPU."""
    def __init__(self,bank,ticks,depth):
        cp = self.cp = _require_cupy()
        self.ticks=ticks;self.depth=depth
        mats,self.keys,self.layouts=model_dictionary(bank,depth,preemphasis=0.)
        self.host_matrix_bytes=sum(m.nbytes for m in mats)
        self.matrices=[cp.asarray(m) for m in mats]
        self.feature_shapes=[(m.shape[0],math.ceil((ticks-c)/3)) for c,m in enumerate(self.matrices)]
        n=ticks*TICK; self.length=n
        cm=np.full((len(PHASES),n),-1,np.int8)
        rm=np.zeros((len(PHASES),n),np.int32)
        km=np.zeros((len(PHASES),n),np.int32)
        for tick in range(ticks):
            context=tick%3;column=tick//3;offset=0
            for phase,length in self.layouts[context]:
                # ``layouts`` stores sample counts, not 441-sample blocks.
                start=boundary(tick,phase)*441-phase;lo=max(0,start);hi=min(n,start+length)
                if hi>lo:
                    pi=PHASES.index(phase);ts=np.arange(lo,hi)
                    cm[pi,lo:hi]=context;rm[pi,lo:hi]=offset+(ts-start)*2;km[pi,lo:hi]=column
                offset+=length*2
        self.routes={}
        for pi,phase in enumerate(PHASES):
            for context in range(3):
                dest=np.flatnonzero(cm[pi]==context)
                row=rm[pi,dest];col=km[pi,dest]
                channels=np.tile(np.array([0,1],np.int32),len(dest))
                self.routes[phase,context]=(cp.asarray(np.repeat(dest*2,2)+channels),cp.asarray(np.repeat(row,2)+channels),cp.asarray(np.repeat(col,2)))
        self.coverage={int(p):int(np.count_nonzero(cm[pi]>=0)) for pi,p in enumerate(PHASES)}
        self.uncovered={int(p):int(np.count_nonzero(cm[pi]<0)) for pi,p in enumerate(PHASES)}
        self.max_overlap=0

    def forward_device(self,coefficients):
        cp = self.cp
        coef=cp.asarray(coefficients,dtype=cp.float32)
        features=[m@coef[c::3].T for c,m in enumerate(self.matrices)]
        out={int(p):cp.zeros(self.length*2,dtype=cp.float32) for p in PHASES}
        for phase in PHASES:
            for context in range(3):
                dest,row,col=self.routes[phase,context]
                if dest.size:out[int(phase)][dest]=features[context][row,col]
        return {p:x.reshape(self.length,2) for p,x in out.items()}

    def backward_device(self,gradients):
        cp = self.cp
        features=[cp.zeros(shape,dtype=cp.float32) for shape in self.feature_shapes]
        for phase in PHASES:
            flat=gradients[int(phase)].reshape(-1)
            for context in range(3):
                dest,row,col=self.routes[phase,context]
                if dest.size:features[context][row,col]=flat[dest]
        result=cp.zeros((self.ticks,len(self.keys)),dtype=cp.float32)
        for context,m in enumerate(self.matrices):result[context::3]=(m.T@features[context]).T
        return result

    def forward(self,coefficients):
        return {p:x.get() for p,x in self.forward_device(coefficients).items()}

    def backward(self,gradients):
        cp = self.cp
        return self.backward_device({int(p):cp.asarray(g) for p,g in gradients.items()}).get()


def joint_refine_cuda(bank, audio, seed, depth=8, iterations=24, smooth=.002,
                      group_penalty=.002, whitening=.5, anchor_low=.7,
                      max_groups_per_tick=None, fill_envelope=False,
                      log_weight=0., excess_weight=0., maximum_gain=None,
                      gain_limits=None, edge_weight=0., residual_flux_weight=0.):
    """Numerically match current joint_refine while keeping operator+STFT resident."""
    ticks=math.ceil(len(audio)/TICK);audio=np.pad(audio,((0,ticks*TICK-len(audio)),(0,0)))
    if seed.shape!=(ticks,len(bank)*depth):raise ValueError('Seed shape mismatch')
    if maximum_gain is not None and maximum_gain<.01:raise ValueError('Maximum gain must allow startup')
    if gain_limits is not None:
        gain_limits=np.asarray(gain_limits,dtype=np.float32)
        if gain_limits.shape!=seed.shape or not np.all(np.isfinite(gain_limits)) or np.any(gain_limits<0):raise ValueError('Invalid gain limits')
    if edge_weight < 0:
        raise ValueError('Edge weight must be nonnegative')
    if max_groups_per_tick is not None and max_groups_per_tick < 1:
        raise ValueError('Positive sample group budget required')
    cp = _require_cupy()
    started=time.perf_counter();samples=len(bank);history=[];calls=0
    with threadpool_limits(limits=2):
        operator=ResidentWaveformOperator(bank,ticks,depth)
        prepared={
            (1024,256):prepare_spectrum_target(audio,1024,256,whitening,anchor_low,.02,log_weight,excess_weight),
            (4096,1024):prepare_spectrum_target(audio,4096,1024,whitening,anchor_low*.4,.01,log_weight,excess_weight)}
        stfts={key:CudaSpectrum(audio,key[0],key[1],prepared=value) for key,value in prepared.items()}
        env=envelopes(seed,samples,depth)
        if max_groups_per_tick is not None:
            energies=np.array([max(float(np.mean(atom['audio'][:8*TICK]**2)),1e-7) for atom in bank])
            for start in range(ticks):
                scores=np.sum(env[start]**2,axis=0)*energies
                retain=np.argsort(scores)[-max_groups_per_tick:]
                keep=np.zeros(samples,dtype=bool);keep[retain]=True;env[start,:,~keep]=0
            seed=from_envelopes(env)
        support=env>.003;support[:,1:]|=support[:,:-1];support[:,:-1]|=support[:,1:]
        group=np.any(support,axis=1);support[:,0]|=group
        if fill_envelope:support[:]=group[:,None,:]
        mask=from_envelopes(support).astype(bool)
        for age in range(depth):mask[:age,age*samples:(age+1)*samples]=False
        for context,matrix in enumerate(operator.matrices):
            # Uploading matrix is necessary for resident execution. A compact
            # norm test over it is identical to the CPU exclusion condition.
            mask[context::3,cp.asnumpy(cp.sum(matrix*matrix,axis=0))<1e-12]=False
        if gain_limits is not None:mask&=gain_limits>=.01;seed=np.minimum(seed,gain_limits)
        energies=np.array([max(float(np.mean(atom['audio'][:8*TICK]**2)),1e-5) for atom in bank],dtype=np.float32)
        weights=np.sqrt(energies/max(float(np.mean(energies)),1e-8))
        positions=np.flatnonzero(mask);initial=seed.copy();initial[mask&(initial==0)]=.001
        device_positions=cp.asarray(positions,dtype=cp.int64)
        coefficient_device=cp.zeros(seed.shape,dtype=cp.float32)
        weights_device=cp.asarray(weights,dtype=cp.float32)
        envelope_scale=max(float(np.sum(np.sqrt(np.sum(env**2,axis=1)+1e-8)*weights)),1e-6)
        qenv=envelopes(initial,samples,depth);copies=np.ceil(np.max(qenv,axis=1)).astype(int)
        qenv[:,0]=np.maximum(qenv[:,0],np.maximum(copies,group)*.01)
        initial=from_envelopes(qenv)
        e=np.zeros_like(qenv);e[:,0]=np.maximum(copies,group)*.01;lower=from_envelopes(e)
        if gain_limits is not None:lower=np.minimum(lower,gain_limits)
        norm=max(float(np.sum(seed**2*np.tile(weights**2,depth))),1e-6)
        def objective(values):
            nonlocal calls
            coefficient_device.fill(0)
            coefficient_device.ravel()[device_positions]=cp.asarray(values,dtype=cp.float32)
            outputs=operator.forward_device(coefficient_device)
            waves=cp.stack([outputs[int(p)] for p in PHASES])
            l1,g1=stfts[(1024,256)].device(waves)
            l2,g2=stfts[(4096,1024)].device(waves)
            loss_device=(l1+l2*.5)/3
            extra_loss=0.
            grads={int(p):(g1[i]+g2[i]*.5)/3 for i,p in enumerate(PHASES)}
            gradient=operator.backward_device(grads)
            if residual_flux_weight:
                # Match the CPU residual-flux objective exactly. The accepted
                # K3 profile leaves this optional term disabled.
                host_outputs = {p: wave.get() for p, wave in outputs.items()}
                for phase, wave in host_outputs.items():
                    residual = wave - audio
                    delta_r = residual[1:] - residual[:-1]
                    scale_r = max(float(np.mean(audio ** 2)), 1e-8)
                    extra_loss += residual_flux_weight * float(np.mean(delta_r ** 2)) / scale_r
                    rg = np.zeros_like(residual)
                    rg[:-1] -= 2 * residual_flux_weight * delta_r / (len(delta_r) * scale_r)
                    rg[1:] += 2 * residual_flux_weight * delta_r / (len(delta_r) * scale_r)
                    flux_grads = {p: np.zeros_like(w) for p, w in host_outputs.items()}
                    flux_grads[phase] = rg
                    gradient += cp.asarray(operator.backward(flux_grads),dtype=cp.float32)
            coefficient_ages=coefficient_device.reshape(ticks,depth,samples)
            ev=cp.empty((ticks,depth,samples),dtype=cp.float32)
            for age in range(depth):ev[:ticks-age,age]=coefficient_ages[age:,age]
            eg=cp.zeros_like(ev)
            delta=ev[:,1:]-ev[:,:-1];loss_device+=smooth*cp.sum(delta**2*weights_device**2)/norm
            d=2*smooth*delta*weights_device**2/norm;eg[:,1:]+=d;eg[:,:-1]-=d
            if edge_weight:
                loss_device+=edge_weight*cp.sum((ev[:,0]**2+ev[:,-1]**2)*weights_device**2)/norm
                eg[:,0]+=2*edge_weight*ev[:,0]*weights_device**2/norm;eg[:,-1]+=2*edge_weight*ev[:,-1]*weights_device**2/norm
            lengths=cp.sqrt(cp.sum(ev**2,axis=1)+1e-8)
            loss_device+=group_penalty*cp.sum(lengths*weights_device)/envelope_scale
            eg+=group_penalty*ev/lengths[:,None,:]*weights_device/envelope_scale
            regularization_gradient=cp.zeros_like(coefficient_ages)
            for age in range(depth):regularization_gradient[age:,age]=eg[:ticks-age,age]
            gradient+=regularization_gradient.reshape(seed.shape)
            # L-BFGS-B only consumes active support entries. Return its loss
            # and compact gradient together to avoid separate CUDA syncs.
            packed=cp.concatenate(((loss_device+extra_loss).reshape(1).astype(cp.float32),
                                   gradient.ravel()[device_positions]))
            host=packed.get()
            loss=float(host[0]);calls+=1;history.append(loss)
            return loss,host[1:].astype(float)
        values=initial.flat[positions].astype(float);upper=np.inf if maximum_gain is None else maximum_gain
        if gain_limits is not None:upper=np.minimum(gain_limits.flat[positions],upper)
        values=np.minimum(values,upper)
        result=minimize(objective,values,jac=True,method='L-BFGS-B',bounds=list(zip(lower.flat[positions],np.broadcast_to(upper,(len(positions),)))),options={'maxiter':iterations,'maxcor':5,'maxls':12,'ftol':1e-7,'gtol':1e-7})
        coefficients=np.zeros_like(seed);coefficients.flat[positions]=result.x
    tracks,detail=materialize_tracks(coefficients,operator.keys,bank,depth,.01,balanced_start=True)
    outputs=[(phase,render_tracks(bank,tracks,ticks,phase,.01)) for phase in PHASES]
    report={'method':'resident CUDA waveform+STFT operator', 'backend':'cuda', 'actual_game_tested':False,'fit_seconds':round(time.perf_counter()-started,2),'iterations':int(result.nit),'calls':calls,'optimizer_status':str(result.message),'objective_history':history,'scores':waveform_scores(audio,outputs),'matrix_shapes':[list(m.shape) for m in operator.matrices],'resident_matrix_host_bytes':operator.host_matrix_bytes,'coverage':operator.coverage,'uncovered':operator.uncovered,**detail}
    return coefficients,operator.keys,tracks,outputs,report
