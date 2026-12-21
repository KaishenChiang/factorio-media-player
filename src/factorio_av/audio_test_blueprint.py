"""Pole-free audio-only test blueprint with fixed-sample volume streams."""
from __future__ import annotations
import math
from collections import defaultdict
import numpy as np
from scipy.spatial import cKDTree
from .blueprint import Blueprint,sig,condition,output,PIXEL_NAMES
from .player import arith,decider

class AudioTestBlueprint(Blueprint):
    def __init__(self,*args,**kwargs):
        super().__init__(*args,**kwargs);self.control_endpoints=[]
    def bus(self,entity,connector=2):self.control_endpoints.append((entity,connector))
    def finish_control(self):
        points=np.array([[self.entities[e]['position'][c]for c in['x','y']]for e,port in self.control_endpoints])
        parent=list(range(len(points)))
        def root(i):
            while parent[i]!=i:parent[i]=parent[parent[i]];i=parent[i]
            return i
        def merge(i,j):
            a,b=root(i),root(j)
            if a==b:return False
            parent[a]=b;return True
        tree=cKDTree(points)
        edges=sorted((float(np.linalg.norm(points[i]-points[j])),i,j)for i,j in tree.query_pairs(8.5))
        for distance,i,j in edges:
            if merge(i,j):self.connect(*self.control_endpoints[i],*self.control_endpoints[j])
        groups={root(i)for i in range(len(points))}
        if len(groups)!=1:raise ValueError(f'Audio test control bus has {len(groups)} components')

def allocate_fixed_tracks(tracks,ticks):
    by_sample=defaultdict(list)
    for t in tracks:by_sample[t['sample']].append(t)
    lanes=[]
    for sample,items in sorted(by_sample.items()):
        ends=[];streams=[]
        for t in sorted(items,key=lambda x:(x['start_tick'],x['end_tick'])):
            index=next((i for i,end in enumerate(ends)if end<t['start_tick']),len(ends))
            if index==len(ends):ends.append(-1);streams.append([])
            streams[index].append(t);ends[index]=t['end_tick']
        for stream in streams:
            # Inactive -1 stops sound. Active 0 preserves its playback age.
            values=np.full(ticks,-1,dtype=np.int16)
            for t in stream:
                a=t['start_tick'];b=min(ticks,t['end_tick']);values[a:b]=t['volume'][:b-a]
            lanes.append({'sample':sample,'instrument':stream[0]['instrument'],'note':stream[0]['note'],'values':values,'instances':stream})
    return lanes

def build_audio_test(tracks,bank_meta,ticks,label,rom_columns=None):
    bp=AudioTestBlueprint(label,'太空平台音频专项样机。打开左上PLAY开关播放，关闭重置，重新打开重播。固定音样动态音量，纯电路，无播放脚本。')
    run=bp.constant(.5,-5.5,{'P':1,'T':1},'PLAY / RESET - ON plays. OFF stops and resets.',False)
    timer=decider(bp,3,-5.5,[condition('P','>',0)],[output('T',copy=True,red=False,green=True)],'Audio test cursor')
    bp.connect(run,2,timer,2);bp.connect(timer,4,timer,2);bp.bus(timer,4)
    # Cursor delays make page selection and the seven-bit shift arrive together.
    calculations=[(6,-5.5,'T','+',0,'A'),(9,-5.5,'A','+',0,'B'),(12,-5.5,'A','%',4,'C'),(15,-5.5,'C','*',7,'S')]
    for x,y,a,op,b,n in calculations:
        e=arith(bp,x,y,a,op,b,n);bp.bus(e);bp.bus(e,4)
    for x in range(19,75,6):bp.bus(bp.constant(x+.5,-5.5,{},'Audio control relay'))
    lanes=allocate_fixed_tracks(tracks,ticks);groups=math.ceil(len(lanes)/32);pages=math.ceil(ticks/4);metadata=[];readers=[]
    columns=pages if rom_columns is None else max(1,int(rom_columns))
    rom_rows=math.ceil(pages/columns)
    pitch=max(7,rom_rows+2)
    for group in range(groups):
        batch=lanes[group*32:(group+1)*32];top=group*pitch+.5
        # Output chains form one data network per group, isolated from clock.
        previous=None;group_readers=[]
        for page in range(pages):
            values={}
            for i,lane in enumerate(batch):
                word=0
                for bit in range(4):
                    tick=page*4+bit
                    v=int(lane['values'][tick])+1 if tick<ticks else 0
                    word|=v<<(bit*7)
                if word:values[PIXEL_NAMES[i]]=word
            e=decider(bp,79+(page%columns)*3,top+page//columns,[condition('B','>=',page*4+4),condition('B','<',(page+1)*4+4)],
                      [output(name,value)for name,value in values.items()]or[output('0',0)],f'Audio group {group}, four-tick page {page}')
            bp.bus(e);group_readers.append(e);readers.append(e)
            if previous and page%columns:bp.connect(previous,3,e,3)
            elif page>=columns:bp.connect(group_readers[page-columns],3,e,3)
            previous=e
        shift=arith(bp,76,top,'each','>>','S','each',green=False)
        bp.entities[shift]['control_behavior']['arithmetic_conditions']['second_signal_networks']={'red':False,'green':True};bp.bus(shift);bp.connect(group_readers[0],3,shift,1)
        mask=arith(bp,73,top,'each','AND',127,'each',green=False);bp.connect(shift,3,mask,1)
        # each only processes present signals, so add all per-voice -1 offsets
        # before speakers. An enabled-silent voice receives exactly zero.
        offset=bp.constant(70.5,top+2,{PIXEL_NAMES[i]:-1 for i in range(len(batch))},'Idle -1. Zero volume keeps an active sound running.')
        bp.connect(mask,3,offset,1)
        previous=offset
        last_x=(len(batch)-1)*2+.5
        relay_x=65.5
        while bp.entities[previous]['position']['x']-last_x>7:
            relay=bp.constant(relay_x,top+2,{},'Speaker output relay');bp.connect(previous,1,relay,1);previous=relay;relay_x-=6
        for i in reversed(range(len(batch))):
            lane=batch[i];x=i*2+.5
            speaker=bp.add('programmable-speaker',x,top+4,control_behavior={'circuit_condition':{'first_signal':sig(PIXEL_NAMES[i]),'comparator':'>=','constant':0},'circuit_parameters':{'signal_value_is_pitch':False,'instrument_id':lane['instrument'],'note_id':lane['note'],'stop_playing_sounds':True}},parameters={'playback_volume':1.,'playback_mode':'surface','allow_polyphony':False,'volume_controlled_by_signal':True,'volume_signal_id':sig(PIXEL_NAMES[i])},alert_parameters={'show_alert':False,'show_on_map':False,'alert_message':''},player_description=f'Fixed sample {bank_meta[lane["sample"]]["name"]}, voice {group*32+i+1}')
            bp.connect(previous,1,speaker,1);previous=speaker
            metadata.append({'speaker_entity':speaker,'signal':PIXEL_NAMES[i],'sample':lane['sample'],'instrument':lane['instrument'],'note':lane['note'],'values':lane['values'].tolist()})
        # Control rows spaced seven tiles need no poles or helper entities.
    bp.finish_control()
    xs=[e['position']['x']for e in bp.entities.values()];ys=[e['position']['y']for e in bp.entities.values()]
    bounds=[math.floor(min(xs))-2,math.floor(min(ys))-2,math.ceil(max(xs))+2,math.ceil(max(ys))+2]
    bp.data['tiles']=[{'name':'space-platform-foundation','position':{'x':x,'y':y}}for x in range(bounds[0],bounds[2]+1)for y in range(bounds[1],bounds[3]+1)]
    bp.metadata.update(kind='audio-block-test',play_entity=run,clock_entity=timer,lanes=metadata,duration_ticks=ticks,speaker_count=len(lanes),entity_count=len(bp.entities),foundation_bounds=bounds,foundation_tiles=len(bp.data['tiles']),blueprint_label=label,audio_rom=readers,poles=0)
    return bp

