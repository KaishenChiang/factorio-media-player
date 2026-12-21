"""Frozen pure DSP helpers for the accepted K3 profile."""
import numpy as np
from .block_audio import RATE,PHASES,boundary

def source_limits(bank,ticks,depth):
    """Do not amplify exhausted/weak tails or very short percussion samples."""
    limit=np.full((ticks,depth,len(bank)),.85,np.float32)
    risks=[]
    for sample,atom in enumerate(bank):
        wave=atom['audio'];energy=np.mean(wave.astype(float)**2,axis=1)
        block_energy=[]
        for age in range(depth):
            highest=0
            for phase in PHASES:
                for ctx in range(3):
                    a=(boundary(ctx,phase)-boundary(ctx-age,phase))*441
                    length=(boundary(ctx+1,phase)-boundary(ctx,phase))*441
                    part=energy[max(0,a):max(0,a)+length]
                    highest=max(highest,float(np.mean(part))if len(part)else 0)
            block_energy.append(highest)
        e=np.asarray(block_energy);peak=max(e.max(),1e-12)
        caps=.85*np.minimum(1,np.sqrt(e/peak/.02))
        caps[e<peak*.002]=0
        if atom['instrument']==2 and atom['name']in ['perc-2','high-q']:
            caps[:]=0
            risks.append(dict(sample=sample,name=atom['name'],reason='short percussive source with weak-tail amplification risk; excluded pending a mechanism recording'))
        limit[:,:,sample]=caps[None,:]
    # Explicit gentle startup and terminal age bounds, no multiply-voiced gain.
    limit[:,0]=np.minimum(limit[:,0],.08)
    limit[:,-2]=np.minimum(limit[:,-2],.04)
    limit[:,-1]=np.minimum(limit[:,-1],.01)
    return limit.reshape(ticks,-1),risks

def high_shelf_target(x,max_db=2.):
    """Modest, zero-phase fitting target, bounded at +2 dB. Not an LPF inverse."""
    n=len(x);pad=4096
    a=np.pad(x,((pad,pad),(0,0)));f=np.fft.rfftfreq(len(a),1/RATE)
    shape=np.clip(np.log2(np.maximum(f,1)/3000)/2,0,1)
    gain=10**(max_db*shape/20)
    y=np.fft.irfft(np.fft.rfft(a,axis=0)*gain[:,None],n=len(a),axis=0)
    return y[pad:pad+n].astype(np.float32)

def statistics(tracks,ticks):
    active=np.zeros(ticks+1,np.int32);positive=np.zeros(ticks,np.int32);starts=np.zeros(ticks,np.int32)
    for t in tracks:
        a,b=t['start_tick'],t['end_tick'];active[a]+=1;active[b]-=1;starts[a]+=1
        positive[a:b]+=np.asarray(t['volume'])>0
    enabled=np.cumsum(active)[:-1]
    tails={}
    for extra in [0,1,2,4,8]:
        d=np.zeros(ticks+extra+1,np.int32)
        for t in tracks:d[t['start_tick']]+=1;d[t['end_tick']+extra]-=1
        tails[str(extra)]=int(np.cumsum(d).max())
    return dict(sample_starts=len(tracks),peak_starts_per_tick=int(starts.max()),peak_enabled=int(enabled.max()),
                peak_positive=int(positive.max()),mean_enabled=float(enabled.mean()),
                assumed_release_tail_peak=tails,release_tail_is_unmeasured=True,
                enabled_is_not_engine_instance_count=True)
