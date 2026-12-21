"""Complete, compact RGB/176 player. Native transport, page-gated ROM and tidy buses."""
from collections import Counter,deque
from pathlib import Path
import math,json
import numpy as np
from .blueprint import condition,output,signed32
from .player import arith,decider
from .player_wiring import PlayerBlueprint
from .complete_controls import controls
from .converter_profile import PROFILE
from .native_player import static_checks

class SupportedTiles:
    def __init__(self,cells):self.cells=sorted(cells)
    def __len__(self):return len(self.cells)
    def __iter__(self):
        for x,y in self.cells:yield dict(name='space-platform-foundation',position=dict(x=x,y=y))

def foundation(bp,width,height):
    cells=set(bp.occupied)
    cells.update((x,y)for x in range(max(width,1))for y in range(height+11))
    for a,_,b,_ in bp.data['wires']:
        p,q=bp.entities[a]['position'],bp.entities[b]['position']
        ax,ay,bx,by=math.floor(p['x']),math.floor(p['y']),math.floor(q['x']),math.floor(q['y'])
        if ay==by:cells.update((x,ay)for x in range(min(ax,bx),max(ax,bx)+1))
        elif ax==bx:cells.update((ax,y)for y in range(min(ay,by),max(ay,by)+1))
        else:raise ValueError('Diagonal foundation wire')
    remaining=set(cells);queue=deque([remaining.pop()])
    while queue:
        x,y=queue.popleft()
        for point in [(x-1,y),(x+1,y),(x,y-1),(x,y+1)]:
            if point in remaining:remaining.remove(point);queue.append(point)
    if remaining:raise ValueError(f'Disconnected platform foundation, {len(remaining)} cells')
    return SupportedTiles(cells)

def address_logic(bp,height,frames_per_word=2,page_size=64,stateful=False):
    shift_bits=13 if stateful else (12 if frames_per_word==2 else 9)
    calcs=[('R' if stateful else 'T','/',2,'F'),('F','/',frames_per_word,'L'),
           ('L','/',page_size,'9'),('L','%',page_size,'7'),
           ('7','+',1,'8'),('9','+',0,'V'),
           ('F','%',frames_per_word,'2'),('2','*',shift_bits,'3'),
           ('3','+',0,'O'),('O','+',0,'U'),('U','+',0,'S'),
           ('T','+',0,'Q'),('Q','/',4,'4'),('Q','%',4,'5'),('5','*',7,'6')]
    for i,args in enumerate(calcs):
        e=arith(bp,-220+(i%3)*3,height+17.5+(i//3)*3,*args)
        bp.bus(e);bp.bus(e,4)
    if stateful:
        prior=arith(bp,-230,height+60.5,'F','+',0,'green');bp.bus(prior);bp.bus(prior,4)
        pulse=decider(bp,-227,height+60.5,[dict(first_signal={'type':'virtual','name':'signal-F'},second_signal={'type':'virtual','name':'signal-green'},comparator='!=',compare_type='and',first_signal_networks=dict(red=False,green=True),second_signal_networks=dict(red=False,green=True))],[output('red')]);bp.bus(pulse)
        previous=pulse
        for k in range(6):
            e=arith(bp,-240+k*3,height+63.5,'red','+',0,'red',green=False);bp.connect(previous,3,e,1);previous=e
        bp.bus(previous,4)


def add_video(bp,video,width,height,cols,top,module_origin_x=None,packed12=True,packed555=False,packed333=False,packed8x4=False):
    channels=PROFILE['channels']
    if packed8x4:
        v=video.astype(np.int32)
        q8=((v[...,0]>>5)<<5)|((v[...,1]>>5)<<2)|(v[...,2]>>6)
        n=math.ceil(len(video)/4);packed_video=np.zeros((n,height,width),np.int64)
        for frame in range(4):packed_video[:len(q8[frame::4])] |= q8[frame::4].astype(np.int64)<<(8*frame)
        source_video=packed_video.astype(np.int64)
    elif packed333:
        quant=((video.astype(np.int32)*7+127)//255).clip(0,7)
        q9=(quant[...,0]<<6)|(quant[...,1]<<3)|quant[...,2]
        pair_count=math.ceil(len(video)/3)
        packed_video=np.zeros((pair_count,height,width),np.int32)
        packed_video[:len(video[::3])] |= q9[::3]
        if len(video)>1: packed_video[:len(video[1::3])] |= q9[1::3]<<9
        if len(video)>2: packed_video[:len(video[2::3])] |= q9[2::3]<<18
        source_video=packed_video
    elif packed555:
        quant=((video.astype(np.int32)*31+127)//255).clip(0,31)
        q15=(quant[...,0]<<10)|(quant[...,1]<<5)|quant[...,2]
        pair_count=math.ceil(len(video)/2)
        packed_video=np.zeros((pair_count,height,width),np.int32)
        packed_video[:len(video[::2])] |= q15[::2]
        if len(video)>1: packed_video[:len(video[1::2])] |= q15[1::2]<<15
        source_video=packed_video
    elif packed12:
        quant=((video.astype(np.int32)+8)//17).clip(0,15)
        q12=(quant[...,0]<<8)|(quant[...,1]<<4)|quant[...,2]
        pair_count=math.ceil(len(video)/2)
        packed_video=np.zeros((pair_count,height,width),np.int32)
        packed_video[:len(video[::2])] |= q12[::2]
        if len(video)>1: packed_video[:len(video[1::2])] |= q12[1::2]<<12
        source_video=packed_video
    else:
        source_video=video
    pages=math.ceil(len(source_video)/64)
    pitch=pages+cols+4
    if packed12 and height:bp.region(-62-2*(height-1),-38,0,height,-66-2*(height-1),-1.5)
    if packed8x4 and height:bp.region(-520,-25,0,height,-524,-1.5)
    lamps=[];banks=[]
    for y in range(height):
        row=[]
        for x in range(width):
            e=bp.add('small-lamp',x+.5,y+.5,always_on=True,control_behavior=dict(circuit_enabled=False,use_colors=True,color_mode=2,rgb_signal=channels[x],input_networks=dict(red=True,green=False)))
            if row:bp.connect(row[-1],1,e,1)
            row.append(e)
        lamps.append(row)
    for y in range(height):
        gx=((y%cols)*152 if module_origin_x is None else module_origin_x-(y%cols)*152);gy=top+(y//cols)*pitch
        bp.region(gx-4,gx+132,gy-1,gy+pages-1,gx-(10 if module_origin_x is not None else 3),gy-2)
        if packed12 or packed555 or packed333 or packed8x4:
            words=source_video[:,y].astype(np.int64)
        else:
            rgb=source_video[:,y].astype(np.int32);words=(rgb[...,0]<<16)|(rgb[...,1]<<8)|rgb[...,2]
        pages_meta=[];readers=[];anchors=[];gates=[]
        for page in range(pages):
            yy=gy+page
            gate=decider(bp,gx-3,yy,[condition('V','=',page)],[output('8',copy=True,red=False,green=True)],'Isolated 64-frame video page')
            bp.bus(gate);gates.append(gate)
            page_readers=[]
            for slot in range(64):
                index=page*64+slot
                if index>=len(source_video):break
                values=words[index];nz=np.flatnonzero(values)
                if not len(nz):continue
                e=decider(bp,gx+1+2*slot,yy,[condition('8','=',slot+1)],[dict(signal=channels[int(i)],constant=int(values[i]),copy_count_from_input=False,networks=dict(red=True,green=False))for i in nz])
                page_readers.append(e);readers.append(e)
            anchor=arith(bp,gx+129,yy,0,'+',0,'0',green=False)
            anchors.append(anchor);pages_meta.append(dict(gate=gate,readers=page_readers,anchor=anchor))
        if packed8x4:
            xx=-150-4*y
            shift=arith(bp,xx+1,y+.5,'each','>>','S','each',green=False)
            bp.entities[shift]['control_behavior']['arithmetic_conditions']['second_signal_networks']=dict(red=False,green=True);bp.bus(shift)
            branches=[]
            for idx,(mask,right,mult) in enumerate([(0xE0,5,585),(0x1C,2,585),(0x03,0,85)]):
                base=xx+4+idx*23
                m=arith(bp,base,y+.5,'each','AND',mask,'each',green=False)
                q=m
                if right:
                    q=arith(bp,base+3,y+.5,'each','>>',right,'each',green=False);bp.connect(m,3,q,1)
                mul=arith(bp,base+6,y+.5,'each','*',mult,'each',green=False);bp.connect(q,3,mul,1)
                if idx<2:
                    scale=arith(bp,base+9,y+.5,'each','>>',4,'each',green=False);bp.connect(mul,3,scale,1);out=scale;delay=3
                else:out=mul;delay=0
                for stage in range(delay):
                    nxt=arith(bp,base+12+3*stage,y+.5,'each','+',0,'each',green=False);bp.connect(out,3,nxt,1);out=nxt
                # Each packed byte is selected by S=0,8,16,24 before channel decode.
                bp.connect(shift,3,m,1);branches.append(out)
            for out in branches[1:]:bp.connect(branches[0],3,out,3)
            decode_out=branches[0]
        elif packed333:
            xx=-120-2*y
            shift=arith(bp,xx+1,y+.5,'each','>>','S','each',green=False)
            bp.entities[shift]['control_behavior']['arithmetic_conditions']['second_signal_networks']=dict(red=False,green=True)
            bp.bus(shift)
            nodes=[]
            for off,mask,right,pos in [(4,0x1C0,6,0x10000),(24,0x038,3,0x100),(44,0x007,0,1)]:
                m=arith(bp,xx+off,y+.5,'each','AND',mask,'each',green=False);q=m
                if right:
                    q=arith(bp,xx+off+3,y+.5,'each','>>',right,'each',green=False);bp.connect(m,3,q,1)
                mul=arith(bp,xx+off+6,y+.5,'each','*',585,'each',green=False);bp.connect(q,3,mul,1)
                scale=arith(bp,xx+off+9,y+.5,'each','>>',4,'each',green=False);bp.connect(mul,3,scale,1)
                if pos!=1:
                    out=arith(bp,xx+off+12,y+.5,'each','*',pos,'each',green=False);bp.connect(scale,3,out,1)
                else: out=scale
                bp.connect(shift,3,m,1);nodes.append(out)
            add1=arith(bp,xx+60,y+.5,'each','+',0,'each',green=False);add2=arith(bp,xx+63,y+.5,'each','+',0,'each',green=False)
            bp.connect(nodes[0],3,add1,1);bp.connect(nodes[1],3,add1,2);bp.connect(add1,3,add2,1);bp.connect(nodes[2],3,add2,2);decode_out=add2
        elif packed555:
            xx=-120-2*y
            shift=arith(bp,xx+1,y+.5,'each','>>','S','each',green=False)
            bp.entities[shift]['control_behavior']['arithmetic_conditions']['second_signal_networks']=dict(red=False,green=True)
            bp.bus(shift)
            nodes=[]
            for off,mask,right,pos in [(4,0x7C00,10,0x10000),(24,0x03E0,5,0x100),(44,0x001F,0,1)]:
                m=arith(bp,xx+off,y+.5,'each','AND',mask,'each',green=False)
                q=m
                if right:
                    q=arith(bp,xx+off+3,y+.5,'each','>>',right,'each',green=False);bp.connect(m,3,q,1)
                mul=arith(bp,xx+off+6,y+.5,'each','*',264,'each',green=False);bp.connect(q,3,mul,1)
                scale=arith(bp,xx+off+9,y+.5,'each','>>',5,'each',green=False);bp.connect(mul,3,scale,1)
                if pos!=1:
                    out=arith(bp,xx+off+12,y+.5,'each','*',pos,'each',green=False);bp.connect(scale,3,out,1)
                else: out=scale
                bp.connect(shift,3,m,1);nodes.append(out)
            add1=arith(bp,xx+60,y+.5,'each','+',0,'each',green=False)
            add2=arith(bp,xx+63,y+.5,'each','+',0,'each',green=False)
            bp.connect(nodes[0],3,add1,1);bp.connect(nodes[1],3,add1,2);bp.connect(add1,3,add2,1);bp.connect(nodes[2],3,add2,2)
            decode_out=add2
        elif packed12:
            xx=-60-2*y
            shift=arith(bp,xx+1,y+.5,'each','>>','S','each',green=False)
            bp.entities[shift]['control_behavior']['arithmetic_conditions']['second_signal_networks']=dict(red=False,green=True)
            bp.bus(shift)
            outputs=[]
            for offset,mask,multiple in [(4,0xF00,0x1100),(10,0x0F0,0x110),(16,0x00F,0x11)]:
                m=arith(bp,xx+offset,y+.5,'each','AND',mask,'each',green=False)
                v=arith(bp,xx+offset+3,y+.5,'each','*',multiple,'each',green=False)
                bp.connect(shift,3,m,1);bp.connect(m,3,v,1);outputs.append(v)
            for v in outputs[1:]:bp.connect(outputs[0],3,v,3)
            decode_out=outputs[0]
        else:
            decode_out=None
        # Keep five real driver stages, matching the ten-tick audio pipeline.
        drivers=[arith(bp,x,y+.5,'each','+',0,'each',green=False)for x in ([-8] if packed12 else [-16,-14,-12,-10,-8])]
        for a,b in zip(drivers,drivers[1:]):bp.connect(a,3,b,1)
        if packed12 or packed555 or packed333 or packed8x4:
            bp.connect(decode_out,3,drivers[0],1)
        else:
            bp.connect(drivers[-1],3,lamps[y][0],1)
        bp.connect(drivers[-1],3,lamps[y][0],1)
        banks.append(dict(readers=readers,drivers=drivers,pages=pages_meta,gates=gates,anchors=anchors,gx=gx,gy=gy,packed12=packed12,packed555=packed555,packed333=packed333,packed8x4=packed8x4,decoder=decode_out if (packed12 or packed555 or packed333 or packed8x4) else None,decoder_input=shift if (packed12 or packed555 or packed333 or packed8x4) else None))
    bp.reindex()
    bends=[]
    for y,bank in enumerate(banks):
        xx=-24-2*y;yy=bank['gy']+pages+(y%cols)+1
        a=bp.point(bank['gx']+129,yy,'red',('video',y))
        b=bp.point(xx,yy,'red',('video',y))
        c=bp.point(xx,y+.5,'red',('video',y))
        bends.append((a,b,c))
    # Route vertical returns from the image downward. Seven-tile stepping
    # staggers relay rows, leaving space for the orthogonal horizontal leads.
    for y,(bank,(a,b,c))in enumerate(zip(banks,bends)):
        token=('video',y)
        bp.line(c,b,'red',token)
        if not (bank.get('packed12') or bank.get('packed555') or bank.get('packed333') or bank.get('packed8x4')):
            bp.line(c,(bank['drivers'][0],1),'red',token)
        else:
            bp.line(c,(bank['decoder_input'],1),'red',token)
        bp.line((bank['anchors'][-1],1),a,'red',token)
    for y,(bank,(a,b,c))in enumerate(zip(banks,bends)):
        token=('video',y)
        bp.line(a,b,'red',token)
        for page,pm in enumerate(bank['pages']):
            nodes=[(e,3)for e in pm['readers']]+[(pm['anchor'],1)]
            for left,right in zip(nodes,nodes[1:]):bp.line(left,right,'red',token)
            if page:bp.line((bank['anchors'][page-1],1),(pm['anchor'],1),'red',token)
            green=[(pm['gate'],4)]+[(e,2)for e in pm['readers']]
            for left,right in zip(green,green[1:]):bp.line(left,right,'green',('page',y,page))
    return lamps,banks,top+math.ceil(height/cols)*pitch

def add_audio(bp,audio,lanes,cols,top,module_origin_x=None,seek_recovery=False):
    channels=PROFILE['channels'];pages=math.ceil(len(audio)/4);rows=math.ceil(pages/64)
    groups=[];metadata=[]
    for group,start in enumerate(range(0,len(lanes),128)):
        batch=lanes[start:start+128];gx=((group%cols)*152 if module_origin_x is None else module_origin_x-(group%cols)*152);gy=top+(group//cols)*(rows+12)
        bp.region(gx-4,gx+143,gy-1,gy+rows+10,gx-(10 if module_origin_x is not None else 3),gy-2)
        values=audio[:,start:start+len(batch)].astype(np.int64)+1
        packed=np.zeros((pages,len(batch)),np.int64)
        for slot in range(4):packed[:len(values[slot::4])]|=values[slot::4]<<(7*slot)
        readers=[]
        for page in range(pages):
            nz=np.flatnonzero(packed[page])
            e=decider(bp,gx+1+2*(page%64),gy+page//64,[condition('4','=',page)],
                [dict(signal=channels[int(i)],constant=int(packed[page,i]),copy_count_from_input=False,networks=dict(red=True,green=False))for i in nz] or [output('0',0)])
            if page%64:bp.connect(readers[-1],2,e,2);bp.connect(readers[-1],3,e,3)
            elif page>=64:bp.connect(readers[page-64],2,e,2);bp.connect(readers[page-64],3,e,3)
            readers.append(e)
        if not readers:
            readers=[decider(bp,gx+1,gy,[condition('4','=',-1)],[output('0',0)])]
        bp.bus(readers[0])
        yy=gy+rows
        shift=arith(bp,gx+1,yy,'each','>>','6','each',green=False)
        bp.entities[shift]['control_behavior']['arithmetic_conditions']['second_signal_networks']=dict(red=False,green=True)
        bp.bus(shift)
        mask=arith(bp,gx+3,yy,'each','AND',127,'each',green=False)
        bp.connect(readers[-(len(readers)%64 or 64)],3,shift,1);bp.connect(shift,3,mask,1)
        # Rebuild sample ages quietly for 16 ticks after seek/resume. Positive
        # samples retain a one-percent primer. Four subsequent ticks fade in.
        active=decider(bp,gx+5,yy,[condition('each','>',0,green=False)],[output('each',1)])
        positive=decider(bp,gx+7,yy,[condition('each','>',1,green=False)],[output('each',copy=True,red=True,green=False)])
        flag=decider(bp,gx+9,yy,[condition('each','>',1,green=False)],[output('each',1)])
        for e in [active,positive,flag]:bp.connect(mask,3,e,1)
        rem=arith(bp,gx+7,yy+1,'each','-',2,'each',green=False);bp.connect(positive,3,rem,1)
        mult=arith(bp,gx+7,yy+2,'each','*','G','each',green=False)
        bp.entities[mult]['control_behavior']['arithmetic_conditions']['second_signal_networks']=dict(red=False,green=True)
        bp.bus(mult);bp.connect(rem,3,mult,1)
        div=arith(bp,gx+7,yy+3,'each','/',100,'each',green=False);bp.connect(mult,3,div,1)
        previous=active;bp.connect(active,3,flag,3)
        for k in range(3):
            e=arith(bp,gx+5,yy+1+k,'each','+',0,'each',green=False)
            bp.connect(previous,3,e,1);previous=e
        gate=decider(bp,gx+13,yy+3,[condition('P','>',0)],[output('everything',copy=True,red=True,green=False)])
        if seek_recovery:bp.entities[gate]['control_behavior']['decider_conditions']['conditions'].append(condition('black','=',0))
        bp.bus(gate);bp.connect(div,3,gate,1);bp.connect(previous,3,gate,1)
        zero=decider(bp,gx+11,yy+3,[condition('each','>',0,green=False),condition('P','=',0),condition('E','>',0)],[output('each',1)])
        bp.bus(zero);bp.connect(gate,1,zero,1);bp.connect(gate,3,zero,3)
        offset=bp.constant(gx+14.5,yy+3,{},'Inactive -1, active zero preserves sample age')
        bp.entities[offset]['control_behavior']['sections']['sections'][0]['filters']=[dict(index=i+1,**channels[i],comparator='=',count=-1)for i in range(len(batch))]
        bp.connect(gate,3,offset,1)
        previous=offset
        for i,lane in enumerate(batch):
            e=bp.add('programmable-speaker',gx+15.5+i,yy+3,
                control_behavior=dict(circuit_condition=dict(first_signal=channels[i],comparator='>=',constant=0),circuit_parameters=dict(signal_value_is_pitch=False,instrument_id=lane['instrument'],note_id=lane['note'],stop_playing_sounds=True)),
                parameters=dict(playback_volume=1.,playback_mode='surface',allow_polyphony=False,volume_controlled_by_signal=True,volume_signal_id=channels[i]),alert_parameters=dict(show_alert=False,show_on_map=False,alert_message=''))
            bp.connect(previous,1,e,1);previous=e;metadata.append(dict(**lane,speaker_entity=e,signal_id=channels[i]))
        groups.append(dict(readers=readers,shift=shift,mask=mask,offset=offset,gate=gate,pause_zero_gate=zero,gx=gx,gy=gy,rows=rows))
    return groups,metadata

def build_player(frames,audio,lanes,folder,*,name='Factouh complete player',layout='default',packed12=False,packed555=False,packed333=False,packed8x4=False,grouped_delta=False,delta_page_size=8,delta_group_rows=2,stateful_delta=False):
    folder=Path(folder);folder.mkdir(parents=True,exist_ok=True)
    if frames.dtype!=np.uint8 or frames.ndim!=4 or frames.shape[-1]!=3:raise ValueError('Expected RGB uint8 frames')
    _,height,width,_=frames.shape;media_ticks=len(audio)-46
    if audio.shape!=(media_ticks+46,len(lanes))or media_ticks<=0 or media_ticks%2:raise ValueError('Audio length mismatch')
    if width and len(frames)*2!=media_ticks:raise ValueError('Video length mismatch')
    video=np.concatenate([np.zeros((8,height,width,3),np.uint8),frames,np.zeros((15,height,width,3),np.uint8)])if width else np.empty((len(audio)//2,0,0,3),np.uint8)
    ui_width=width or 96
    bp=PlayerBlueprint(name+' | J3 K3 176',
        '完整原版播放器。中间播放/暂停，左后退10秒，右前进10秒，画面下方有进度条。正常太空平台供电，无指令或模组依赖。',temporary_dir=folder,compact_export=True)
    controls(bp,ui_width,height,media_ticks,len(audio));address_logic(bp,height,4 if packed8x4 else (3 if packed333 else 2),delta_page_size if grouped_delta else 64,stateful=stateful_delta)
    cols=max(1,min(10,math.ceil(math.sqrt(max(height,1)*(math.ceil(len(video)/64)+5)/152))))
    bp.region(-246,-210,height+16,height+68,-250,height+12.5)
    bp.region(0,ui_width,height,height+11,-6.5,height+12.5)
    if stateful_delta:
        from .seek_recovery import add_seek_recovery
        recovery=add_seek_recovery(bp,(bp.metadata['clock_entity'],4),x=-200,y=height+80,keyframe_ticks=120,flush_ticks=24)
        bp.region(-206,-145,height+78,height+122,-208,height+76.5)
        bp.bus(recovery['video_endpoint'][0],4);bp.bus(recovery['busy_endpoint'][0],4)
        bp.metadata['seek_recovery']=recovery
        for e in bp.entities.values():
            if e.get('player_description','').startswith('RUN -'):
                e['control_behavior']['decider_conditions']['conditions'].append(condition('black','=',0))
        # Preserve the audio cursor at the same media time as the deeper video pipeline.
        qnode=next(e for e in bp.entities.values() if e.get('control_behavior',{}).get('arithmetic_conditions',{}).get('output_signal',{}).get('name')=='signal-Q')
        previous=None
        for k in range(9):
            e=arith(bp,-200+3*k,height+118.5,'T','+',0,'T',green=(k==0))
            if previous is None:bp.bus(e)
            else:bp.connect(previous,3,e,1)
            previous=e
        params=qnode['control_behavior']['arithmetic_conditions'];params['first_signal_networks']=dict(red=True,green=False)
        bp.control_endpoints=[ep for ep in bp.control_endpoints if ep!=(qnode['entity_number'],2)]
        bp.connect(previous,3,qnode['entity_number'],1)
    if layout not in ('default','left'):
        raise ValueError('Unknown player layout')
    module_origin_x=-(cols*152+8) if layout=='left' else None
    if stateful_delta:
        from .stateful_delta_video import add_stateful_video
        lamps,banks,bottom=add_stateful_video(bp,video,width,height,height+14.5,group_rows=delta_group_rows,page_size=64,columns=4)
    elif grouped_delta:
        from .delta_video import add_delta_video
        lamps,banks,bottom=add_delta_video(bp,video,width,height,height+14.5,group_rows=delta_group_rows,page_size=delta_page_size,columns=4)
    else:
        lamps,banks,bottom=add_video(bp,video,width,height,cols,height+14.5,module_origin_x,packed12=packed12,packed555=packed555,packed333=packed333,packed8x4=packed8x4)
    groups,audio_meta=add_audio(bp,audio,lanes,cols,bottom+8,module_origin_x,seek_recovery=stateful_delta)
    if packed8x4:bp.control_trunk_x=-560
    if layout=='left':
        # Put the common control trunk beyond the western edge of every ROM
        # column. Each module then reaches it through the clear service aisle.
        bp.control_trunk_x=module_origin_x-(cols*152+24)
    bp.reindex()
    if layout=='left':
        # Place each green service tap in a verified empty tile pair. Dense
        # full-length ROM rows can otherwise occupy a nominal corner relay.
        for index,(x0,x1,y0,y1,sx,ty) in enumerate(list(bp.regions)):
            if x0 in (-246,0):
                continue
            selected=None
            for candidate in range(math.floor(sx),math.floor(sx)-82,-2):
                cells={(xx,yy) for xx in (candidate-1,candidate)
                       for yy in range(math.floor(y0)-1,math.ceil(y1)+2)}
                if not (cells & bp.occupied):
                    selected=candidate;break
            if selected is None:
                raise ValueError(f'No clear left-side service tap near {(sx,ty)}')
            bp.regions[index]=(x0,x1,y0,y1,selected,ty)
    bp.control_bus(height+12.5)
    source_wires=list(bp.data['wires'])
    source_entity_count=len(bp.entities)
    source_relays={k:dict(v) for k,v in bp.relays.items()}
    source_occupied=set(bp.occupied)
    try:
        bp.normalize_wires()
    except (RecursionError, ValueError):
        # Sparse audio pages already use short sequential links. The legacy
        # normalizer can recurse on the resulting cyclic bus graph, so retain
        # explicit links and repair any remaining long or diagonal segments.
        for number in list(bp.entities):
            if number>source_entity_count:del bp.entities[number]
        del bp.data['entities'][source_entity_count:]
        bp.relays=source_relays;bp.occupied=source_occupied
        bp.reindex()
        original=source_wires;bp.data['wires']=[];bp._wires=set()
        for a,ap,b,bpport in original:
            x,y=bp.position((a,ap));tx,ty=bp.position((b,bpport))
            color='red' if ap in (1,3) else 'green';token=('repair',a,ap,b,bpport)
            if x==tx or y==ty:
                bp.line((a,ap),(b,bpport),color,token)
                continue
            candidates=[(x,ty),(tx,y)]
            done=False
            for bx,by in candidates:
                relay=bp.relay(bx,by,color,token)
                if relay is None:continue
                bp.line((a,ap),relay,color,token);bp.line(relay,(b,bpport),color,token);done=True;break
            if not done:
                # Both direct L corners can be occupied by adjacent circuit
                # entities. Search a nearby parallel orthogonal channel and
                # route three Manhattan legs through two reserved relays.
                lanes=[]
                for step in range(1,25):
                    for lane in (y+step*.5,y-step*.5,ty+step*.5,ty-step*.5):
                        if lane not in lanes:lanes.append(lane)
                for lane in lanes:
                    # Arithmetic relay centers use half-tile Y coordinates.
                    if abs(lane-round(lane))<1e-8:continue
                    if math.dist((x,y),(x,lane))>8.5 or math.dist((tx,lane),(tx,ty))>8.5:continue
                    first=bp.relay(x,lane,color,token)
                    if first is None:continue
                    second=bp.relay(tx,lane,color,token)
                    if second is None:
                        first_number=first[0]
                        from .compact_audio import tile_rectangle
                        ra,rb,rc,rd=tile_rectangle(bp.entities[first_number])
                        bp.occupied.difference_update((xx,yy) for xx in range(ra,rc) for yy in range(rb,rd))
                        bp.relays.pop((x,lane),None)
                        if first_number==len(bp.entities):
                            del bp.entities[first_number];bp.data['entities'].pop()
                        continue
                    bp.line((a,ap),first,color,token)
                    bp.line(first,second,color,token)
                    bp.line(second,(b,bpport),color,token)
                    done=True;break
            if not done:
                raise ValueError(('Unable to repair wire',a,ap,b,bpport,(x,y),(tx,ty)))
    positions=[e['position']for e in bp.entities.values()]
    bounds=[math.floor(min(p['x']for p in positions))-2,-2,math.ceil(max(p['x']for p in positions))+2,math.ceil(max(p['y']for p in positions))+2]
    bp.data['tiles']=foundation(bp,ui_width,height)
    from .wire_pruning import prune_redundant_wires
    bp.data['wires'],bp.metadata['wire_pruning']=prune_redundant_wires(bp.data['wires'])
    bp.metadata.update(name=name,width=width,height=height,fps=30,profile='j3-k3-176-v1',audio_variant='k3',duration_ticks=len(audio),warmup_ticks=16,media_ticks=media_ticks,tail_ticks=30,
        lamps=lamps,banks=banks,audio_lanes=audio_meta,audio_groups=groups,foundation_bounds=bounds,foundation_tiles=len(bp.data['tiles']),foundation_connected=True,entities=len(bp.entities),wires=len(bp.data['wires']),counts=dict(Counter(e['name']for e in bp.entities.values())),channels=PROFILE['channels'],loop=False,video_signal_delay_ticks=19 if stateful_delta else 10,audio_signal_delay_ticks=19 if stateful_delta else 10,audio_gain_delay_ticks=3,audio_pause_delay_ticks=1,acoustic_sync_measured=False,rom_columns=cols,video_page_size=delta_page_size if grouped_delta else 64,layout=layout,module_origin_x=module_origin_x,complete_player=True)
    checks=static_checks(bp,video,audio)
    (folder/'meta.json').write_text(json.dumps(bp.metadata,ensure_ascii=False),encoding='utf-8')
    (folder/'static_checks.json').write_text(json.dumps(checks,indent=2),encoding='utf-8')
    bp.save_encoded(folder/'blueprint.txt');bp.close()
    if stateful_delta:
        from .stateful_delta_video import held_rgb444
        expected=(held_rgb444(video)*17).astype(np.uint8)
    else:
        if packed8x4:
            v=video.astype(np.int32);q=((v[...,0]>>5)<<5)|((v[...,1]>>5)<<2)|(v[...,2]>>6)
            expected=np.stack([(((q>>5)&7)*585>>4),(((q>>2)&7)*585>>4),(q&3)*85],axis=-1).astype(np.uint8)
        else:expected=(((video.astype(np.int32)+8)//17).clip(0,15)*17).astype(np.uint8) if (packed12 or grouped_delta) else video
    np.save(folder/'expected_video.npy',expected);np.save(folder/'expected_audio.npy',audio)
    print('COMPLETE PLAYER',bp.metadata['counts'],bounds,checks,flush=True)
    return folder



