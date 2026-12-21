"""Stereo audio reconstruction over several audio-thread block alignments.

Written for this project. The 441-sample block is an explicit external measured
hypothesis from Nablanaut, not a local acoustic measurement. Game scheduling is
modeled by quantizing both volume changes and sample starts to block boundaries.
"""
from __future__ import annotations
import argparse,json,math,os,re,time
from pathlib import Path
import numpy as np
import soundfile as sf
from scipy.signal import resample_poly
from scipy.optimize import nnls
from threadpoolctl import threadpool_limits

RATE=44100
BLOCK=441
TICK=735
REDUCTION=1
PHASES=(73,220,367)

def read_stereo(path,rate=RATE):
    data,sr=sf.read(path,always_2d=True,dtype='float32')
    if data.shape[1]==1:data=np.repeat(data,2,axis=1)
    data=data[:,:2]
    if sr!=rate:
        divisor=math.gcd(sr,rate);data=resample_poly(data,rate//divisor,sr//divisor,axis=0)
    return data.astype(np.float32)

def load_stereo_bank(project=Path('.'),max_seconds=.30):
    root=Path(os.environ['FACTORIO_DATA'])
    source=(root/'base/prototypes/entity/circuit-network.lua').read_text(encoding='utf-8')
    instruments=json.loads((Path(project)/'work/runtime/script-output/prototype_probe.json').read_text(encoding='utf-8'))['instruments']
    bank=[]
    for instrument_id,instrument in enumerate(instruments):
        heading=re.search(r'name\s*=\s*"'+re.escape(instrument['name'])+r'"\s*,\s*notes\s*=\s*\{',source)
        entries=re.findall(r'\{\s*name\s*=\s*"([^"]+)"\s*,\s*sound\s*=\s*\{\s*filename\s*=\s*"([^"]+)"([^}]*)\}',source[heading.end():])
        for note,(actual,filename,options)in enumerate(entries[:len(instrument['notes'])]):
            assert actual==instrument['notes'][note]
            # This alarm has a category-specific volume modifier. Exclude it
            # until that backend-dependent modifier is acoustically calibrated.
            if 'modifiers' in options:continue
            path=root/filename.replace('__base__/','base/').replace('__core__/','core/')
            audio=read_stereo(path)[:round(max_seconds*RATE)]
            bank.append({'instrument':instrument_id,'note':note,'name':actual,'audio':audio,'path':str(path)})
    return bank

def boundary(tick,phase):return math.ceil((tick*TICK+phase)/BLOCK)

def model_dictionary(bank,depth=8,preemphasis=.5):
    low=[resample_poly(x['audio'],1,REDUCTION,axis=0)for x in bank]
    keys=[(sample,age)for age in range(depth)for sample in range(len(bank))]
    dictionaries=[];layouts=[]
    block=BLOCK//REDUCTION
    for context in range(3):
        pieces=[];layout=[]
        for phase in PHASES:
            blocks=boundary(context+1,phase)-boundary(context,phase)
            length=blocks*block;part=np.zeros((length*2,len(keys)),np.float32)
            for column,(sample,age)in enumerate(keys):
                a=(boundary(context,phase)-boundary(context-age,phase))*block
                data=low[sample]
                segment=np.zeros((length+1,2),np.float32)
                lo=max(a-1,0);hi=min(a+length,len(data))
                if hi>lo:segment[lo-(a-1):hi-(a-1)]=data[lo:hi]
                feature=segment[1:]-preemphasis*segment[:-1]
                part[:,column]=feature.reshape(-1)
            pieces.append(part);layout.append((phase,length))
        dictionaries.append(np.concatenate(pieces));layouts.append(layout)
    return dictionaries,np.array(keys,dtype=np.int32),layouts

def target_features(audio,ticks,layouts,preemphasis=.5):
    low=resample_poly(audio,1,REDUCTION,axis=0);positions=np.arange(len(low))
    result=[]
    for tick in range(ticks):
        pieces=[]
        for phase,length in layouts[tick%3]:
            start=boundary(tick,phase)*(BLOCK//REDUCTION)-phase/REDUCTION
            where=start+np.arange(-1,length)
            segment=np.stack([np.interp(where,positions,low[:,c],left=0,right=0)for c in range(2)],axis=1)
            pieces.append((segment[1:]-preemphasis*segment[:-1]).reshape(-1))
        result.append(np.concatenate(pieces))
    return np.array(result,dtype=np.float32)

def fit_block_audio(bank,audio,voices=100,depth=8):
    if voices<1 or depth<1 or len(audio)==0:raise ValueError('Positive voices, depth and nonempty audio required')
    ticks=math.ceil(len(audio)/TICK);audio=np.pad(audio,((0,ticks*TICK-len(audio)),(0,0)))
    started=time.time()
    with threadpool_limits(limits=2):
        dictionaries,keys,layouts=model_dictionary(bank,depth)
        targets=target_features(audio,ticks,layouts)
        units=[];norms=[];grams=[];correlations=[]
        for context,matrix in enumerate(dictionaries):
            norm=np.linalg.norm(matrix,axis=0);unit=matrix/np.maximum(norm,1e-8)
            units.append(unit);norms.append(norm);grams.append(unit.T@unit)
            correlations.append(unit.T@targets[context::3].T)
        print(f'Built stereo block dictionary {len(keys)} atoms, {time.time()-started:.2f}s',flush=True)
        coefficients=np.zeros((ticks,len(keys)),np.float32)
        residual_energy=target_energy=0.
        for tick in range(ticks):
            ctx=tick%3;unit=units[ctx];gram=grams[ctx];original=correlations[ctx][:,tick//3];corr=original.copy();valid=(keys[:,1]<=tick)&(norms[ctx]>.015)
            chosen=[];gain=np.zeros(0)
            for step in range(voices):
                scores=np.where(valid,corr,-np.inf)
                if chosen:scores[chosen]=-np.inf
                best=int(np.argmax(scores))
                if scores[best]<1e-5:break
                chosen.append(best);delta=max(float(corr[best]),0);corr-=gram[:,best]*delta
                if step%16==15:
                    gain,_=nnls(unit[:,chosen].astype(float),targets[tick].astype(float),maxiter=1000)
                    corr=original-gram[:,chosen]@gain.astype(np.float32)
            if chosen:
                gain,_=nnls(unit[:,chosen].astype(float),targets[tick].astype(float),maxiter=1500)
                coefficients[tick,chosen]=gain/np.maximum(norms[ctx][chosen],1e-8)
                residual=targets[tick]-unit[:,chosen]@gain
            else:residual=targets[tick]
            residual_energy+=float(residual@residual);target_energy+=float(targets[tick]@targets[tick])
            if tick%30==0:print(f'Block fit {tick}/{ticks}, {time.time()-started:.1f}s',flush=True)
    report={'method':'independent stereo nonnegative pursuit over three audio-block alignments','rate':RATE,'audio_block_samples':BLOCK,'simulation_tick_samples':TICK,'phase_samples':list(PHASES),'depth_ticks':depth,'max_nonzero_atoms_per_tick':voices,'bank_samples':len(bank),'analysis_rate':RATE//REDUCTION,'analysis_preemphasis':.5,'weighted_relative_error':math.sqrt(residual_energy/max(target_energy,1e-12)),'fit_seconds':round(time.time()-started,2),'actual_game_audio_verified':False,'block_size_locally_measured':False}
    return coefficients,keys,report

def materialize_tracks(coefficients,keys,bank,depth=8,step=None,balanced_start=False):
    if step is not None and step<=0:raise ValueError('Positive amplitude step required')
    instances={}
    for tick,row in enumerate(coefficients):
        for column in np.flatnonzero(row>.001):
            sample,age=map(int,keys[column]);start=tick-age
            key=sample,start
            if key not in instances:instances[key]=np.zeros(depth,dtype=np.float32)
            instances[key][age]+=float(row[column])
    positive=np.concatenate([v[v>0]for v in instances.values()])if instances else np.array([1.])
    # One integer represents one shared linear amplitude step. Large gains can
    # be split across identical voices, avoiding wholesale coefficient clipping.
    if step is None:step=max(float(np.percentile(positive,99))/80,1e-5)if len(positive)else .01
    tracks=[];primers=0
    for(sample,start),envelope in sorted(instances.items(),key=lambda item:(item[0][1],item[0][0])):
        quant=np.rint(envelope/step).astype(int)
        if not np.any(quant):continue
        copies=math.ceil(int(quant.max())/100)
        if balanced_start:
            start_total=max(int(quant[0]),copies)
            start_values=np.full(copies,start_total//copies,dtype=int)
            start_values[:start_total%copies]+=1
        for copy in range(copies):
            volume=np.clip(quant-copy*100,0,100)
            if balanced_start:
                previous=int(volume[0]);volume[0]=int(start_values[copy]);primers+=int(previous==0)
            elif not volume[0]:volume[0]=1;primers+=1
            end=int(np.flatnonzero(volume)[-1])+1
            atom=bank[sample]
            tracks.append({'sample':sample,'instrument':atom['instrument'],'note':atom['note'],'start_tick':start,'end_tick':start+end,'volume':volume[:end].tolist()})
    report={'amplitude_per_integer':step,'tracks':len(tracks),'prime_pulses':primers,'quantization_clipped':False,'prime_reason':'One percent at start ensures a silent-aged sample is actually started. Its contribution is included in previews.'}
    return tracks,report

def render_tracks(bank,tracks,ticks,phase=220,step=1.):
    phase=int(phase);length=ticks*TICK;out=np.zeros((length,2),np.float64)
    for track in tracks:
        start_block=boundary(track['start_tick'],phase);wave=bank[track['sample']]['audio']
        for age,volume in enumerate(track['volume']):
            if not volume:continue
            t=track['start_tick']+age;block=boundary(t,phase);next_block=boundary(t+1,phase)
            start=block*BLOCK-phase;end=next_block*BLOCK-phase;source=(block-start_block)*BLOCK
            a=max(0,start);b=min(length,end,start+len(wave)-source)
            if b>a:out[a:b]+=wave[source+a-start:source+b-start]*volume*step
    return out

def waveform_scores(reference,outputs):
    reports=[]
    for phase,out in outputs:
        size=min(len(reference),len(out));target=reference[:size];out=out[:size]
        error=np.sum((target-out)**2,axis=0);energy=np.sum(target**2,axis=0)
        snr=10*np.log10(np.maximum(energy,1e-12)/np.maximum(error,1e-12))
        reports.append({'phase_samples':phase,'per_ear_snr_db':snr.tolist(),'joint_snr_db':float(10*np.log10(max(float(energy.sum()),1e-12)/max(float(error.sum()),1e-12)))})
    return reports

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--voices',type=int,default=100);parser.add_argument('--seconds',type=float,default=3);parser.add_argument('--depth',type=int,default=8);parser.add_argument('--step',type=float,default=.005)
    args=parser.parse_args();folder=Path('work/audio_model');folder.mkdir(exist_ok=True)
    bank=load_stereo_bank();original=read_stereo(folder/'bad_apple_vocal_20_24.wav')[:round(args.seconds*RATE)]
    preroll=args.depth;audio=np.pad(original,((preroll*TICK,0),(0,0)))
    coeff,keys,report=fit_block_audio(bank,audio,args.voices,args.depth)
    np.savez_compressed(folder/f'fit_{args.voices}_d{args.depth}.npz',coefficients=coeff,keys=keys)
    tracks,detail=materialize_tracks(coeff,keys,bank,args.depth,args.step);report.update(detail)
    outputs=[(phase,render_tracks(bank,tracks,len(coeff),phase,report['amplitude_per_integer']))for phase in PHASES]
    report['scores']=waveform_scores(audio,outputs);report['preroll_ticks']=preroll;report['source_start_seconds']=20;report['source_seconds']=args.seconds
    preview_gain=min(.6,.9/max(max(float(np.max(np.abs(out)))for phase,out in outputs),1e-5))
    report['preview_uniform_gain']=preview_gain
    for phase,out in outputs:sf.write(folder/f'block_{args.voices}_d{args.depth}_phase{phase}.wav',out*preview_gain,RATE,subtype='PCM_16')
    payload={'tracks':tracks,'report':report};(folder/f'block_{args.voices}_d{args.depth}.json').write_text(json.dumps(payload),encoding='utf-8')
    print(json.dumps(report,indent=2))
