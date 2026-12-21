"""Variable-resolution native circuit exporter, derived from the validated J3 topology."""
from collections import Counter
from pathlib import Path
import json, math
import numpy as np
from .blueprint import Blueprint,condition,output,encode
from .player import arith,decider
from .compact_audio import tile_rectangle,Networks
from .converter_profile import PROFILE
from .streaming_blueprint import StreamingBlueprint,FoundationTiles
WARMUP,TAIL=16,30

def build_player(frames,audio,lanes,folder,*,name='Factouh',_streaming=True):
    folder=Path(folder);folder.mkdir(parents=True,exist_ok=True)
    if frames.dtype!=np.uint8 or frames.ndim!=4 or frames.shape[-1]!=3:
        raise ValueError('Expected RGB uint8 video, including an empty video for audio-only')
    _,HEIGHT,WIDTH,_=frames.shape
    channels=PROFILE['channels']
    if WIDTH>160 or HEIGHT>90:raise ValueError('Unsupported screen size')
    media_ticks=len(audio)-WARMUP-TAIL
    if media_ticks<=0 or media_ticks%2:raise ValueError('Expected positive even media duration')
    if WIDTH and len(frames)*2!=media_ticks:raise ValueError('Video/audio duration mismatch')
    if not WIDTH:
        frames=np.zeros((media_ticks//2,0,0,3),np.uint8)
    if audio.shape!=(media_ticks+WARMUP+TAIL,len(lanes)):raise ValueError('Lane shape mismatch')
    video=np.concatenate([np.zeros((WARMUP//2,HEIGHT,WIDTH,3),np.uint8),frames,np.zeros((TAIL//2,HEIGHT,WIDTH,3),np.uint8)])
    cls=StreamingBlueprint if _streaming else Blueprint
    bp=cls(name+' | J3 + K3 / 176',
        'J3 color / K3 constrained audio. ON plays once. OFF resets. Normal Space Age platform power required. No game commands or mods.',
        **({'temporary_dir':folder}if _streaming else {}))
    run=bp.constant(WIDTH//2+.5,HEIGHT+2.5,{'P':1,'T':1},'PLAY / RESET. ON plays once. OFF resets. Wait one second before replay.',False)
    clock=decider(bp,-20,HEIGHT+6.5,[condition('P','>',0)],[output('T',copy=True,red=False,green=True)],'One-switch cursor')
    endpoints=[(clock,2),(clock,4)]
    for x,a,op,b,res in [(-24,'T','/',2,'F'),(-30,'T','+',0,'Q'),(-34,'Q','/',4,'A'),(-38,'Q','%',4,'B'),(-42,'B','*',7,'R')]:
        e=arith(bp,x,HEIGHT+6.5,a,op,b,res);endpoints.extend([(e,2),(e,4)])
    main=bp.constant(WIDTH//2+.5,HEIGHT+6.5,{},'Straight main control bus');endpoints.append((main,2));bp.connect(run,2,main,2)
    picture=[];banks=[]
    for y in range(HEIGHT):
        row=[]
        for x in range(WIDTH):
            e=bp.add('small-lamp',x+.5,y+.5,always_on=True,
                control_behavior=dict(circuit_enabled=False,use_colors=True,color_mode=2,rgb_signal=channels[x],input_networks=dict(red=True,green=False)))
            if row:bp.connect(row[-1],1,e,1)
            row.append(e)
        picture.append(row)
        readers=[];rgb=video[:,y].astype(np.int32);words=(rgb[...,0]<<16)|(rgb[...,1]<<8)|rgb[...,2]
        for frame in range(len(video)):
            vals=words[frame];nz=np.flatnonzero(vals)
            if not len(nz):continue
            e=decider(bp,-12-2*len(readers),y+.5,[condition('F','=',frame)],
                [dict(signal=channels[int(i)],constant=int(vals[i]),copy_count_from_input=False,networks=dict(red=True,green=False))for i in nz])
            if readers:bp.connect(readers[-1],3,e,3);bp.connect(readers[-1],2,e,2)
            readers.append(e)
        if not readers:readers=[decider(bp,-12,y+.5,[condition('F','=',-1)],[output('0',0)])]
        if y:bp.connect(banks[-1]['readers'][0],2,readers[0],2)
        previous=readers[0];drivers=[]
        for x in [-10,-8,-6]:
            e=arith(bp,x,y+.5,'each','+',0,'each',green=False);bp.connect(previous,3,e,1);previous=e;drivers.append(e)
        bp.connect(previous,3,row[0],1);banks.append(dict(readers=readers,drivers=drivers))
    if banks:
        video_branch=arith(bp,-12,HEIGHT+6.5,0,'+',0,'0',green=False);endpoints.append((video_branch,2));bp.connect(video_branch,2,banks[-1]['readers'][0],2)
    groups,audio_meta,branches=add_audio(bp,audio,lanes,channels,height=HEIGHT)
    finish(bp,endpoints,branches,height=HEIGHT)
    positions=[e['position']for e in bp.entities.values()]
    bounds=[math.floor(min(p['x']for p in positions))-2,-2,math.ceil(max(p['x']for p in positions))+2,math.ceil(max(p['y']for p in positions))+2]
    tiles=FoundationTiles(bounds)
    bp.data['tiles']=tiles if _streaming else list(tiles)
    bp.metadata.update(name=name,width=WIDTH,height=HEIGHT,fps=30,profile="j3-k3-176-v1",audio_variant="k3",
        duration_ticks=len(audio),warmup_ticks=WARMUP,media_ticks=media_ticks,tail_ticks=TAIL,
        play_entity=run,clock_entity=clock,lamps=picture,banks=banks,audio_lanes=audio_meta,audio_groups=groups,
        foundation_bounds=bounds,foundation_tiles=len(bp.data['tiles']),entities=len(bp.entities),wires=len(bp.data['wires']),
        counts=dict(Counter(e['name']for e in bp.entities.values())),channels=channels,loop=False,
        video_signal_delay_ticks=5,audio_signal_delay_ticks=5,acoustic_sync_measured=False)
    checks=static_checks(bp,video,audio)
    (folder/'static_checks.json').write_text(json.dumps(checks,indent=2),encoding='utf-8')
    (folder/'meta.json').write_text(json.dumps(bp.metadata,ensure_ascii=False),encoding='utf-8')
    if _streaming:
        bp.save_encoded(folder/'blueprint.txt')
        bp.close()
    else:
        (folder/'blueprint.txt').write_text(encode(bp.value()),encoding='ascii')
    np.save(folder/'expected_video.npy',video);np.save(folder/'expected_audio.npy',audio)
    print(name,bp.metadata['counts'],bounds,checks,flush=True)
    return folder

def add_audio(bp,audio,lanes,channels,*,height=90):
    groups=[];audio_meta=[];branches=[]
    for group,start in enumerate(range(0,len(lanes),128)):
        batch=lanes[start:start+128];values=audio[:,start:start+len(batch)].astype(np.int64)+1
        pages=math.ceil(len(audio)/4);packed=np.zeros((pages,len(batch)),np.int64)
        for slot in range(4):packed[:len(values[slot::4])]|=values[slot::4]<<(7*slot)
        gx=-136+(group%3)*144;gy=height+20.5+(group//3)*max(8,math.ceil(math.ceil(len(audio)/4)/64)+3);readers=[]
        for page in range(pages):
            nz=np.flatnonzero(packed[page])
            e=decider(bp,gx+1+2*(page%64),gy+page//64,
                [condition('A','=',page)],
                [dict(signal=channels[int(i)],constant=int(packed[page,i]),copy_count_from_input=False,networks=dict(red=True,green=False))for i in nz] or [output('0',0)])
            if page%64:bp.connect(readers[-1],3,e,3);bp.connect(readers[-1],2,e,2)
            elif page>=64:bp.connect(readers[page-64],3,e,3);bp.connect(readers[page-64],2,e,2)
            readers.append(e)
        if not readers:
            readers=[decider(bp,gx+1,gy,[condition('A','=',-1)],[output('0',0)])]
        yy=gy+math.ceil(pages/64)
        shift=arith(bp,gx+1,yy,'each','>>','R','each',green=False)
        bp.entities[shift]['control_behavior']['arithmetic_conditions']['second_signal_networks']=dict(red=False,green=True)
        mask=arith(bp,gx+3,yy,'each','AND',127,'each',green=False)
        last_row=readers[-(len(readers)%64 or 64)]
        bp.connect(readers[0] if yy-gy<=8 else last_row,3,shift,1);bp.connect(last_row,2,shift,2);bp.connect(shift,3,mask,1)
        offset=bp.constant(gx+4.5,yy,{},'Inactive -1. Active zero preserves age.')
        bp.entities[offset]['control_behavior']['sections']['sections'][0]['filters']=[dict(channels[i],index=i+1,comparator='=',count=-1)for i in range(len(batch))]
        bp.connect(mask,3,offset,1);prev=offset
        for i,lane in enumerate(batch):
            e=bp.add('programmable-speaker',gx+5.5+i,yy,
                control_behavior=dict(circuit_condition=dict(first_signal=channels[i],comparator='>=',constant=0),
                    circuit_parameters=dict(signal_value_is_pitch=False,instrument_id=lane['instrument'],note_id=lane['note'],stop_playing_sounds=True)),
                parameters=dict(playback_volume=1.,playback_mode='surface',allow_polyphony=False,volume_controlled_by_signal=True,volume_signal_id=channels[i]),
                alert_parameters=dict(show_alert=False,show_on_map=False,alert_message=''))
            bp.connect(prev,1,e,1);prev=e;audio_meta.append(dict(**lane,speaker_entity=e,signal_id=channels[i]))
        groups.append(dict(readers=readers,shift=shift,mask=mask,offset=offset));branches.append((gx-3,gy,readers[0]))
    return groups,audio_meta,branches

def finish(bp,endpoints,branches,*,height=90):
    previous_by_x={}
    for x,gy,reader in branches:
        if x not in previous_by_x:
            e=arith(bp,x,height+6.5,0,'+',0,'0',green=False);endpoints.append((e,2));previous_by_x[x]=e
        prev=previous_by_x[x];y=bp.entities[prev]['position']['y']
        while y<gy:
            y=min(gy,y+7);e=arith(bp,x,y,0,'+',0,'0',green=False);bp.connect(prev,2,e,2);prev=e
        bp.connect(prev,2,reader,2);previous_by_x[x]=prev
    endpoints.sort(key=lambda p:bp.entities[p[0]]['position']['x'])
    for start,end in zip(endpoints,endpoints[1:]):
        a,port=start;target=bp.entities[end[0]]['position']['x'];x=bp.entities[a]['position']['x']
        while target-x>8:
            x=math.floor(x+6)+.5;e=bp.constant(x,height+6.5,{},'Straight control bus relay');bp.connect(a,port,e,2);a,port=e,2
        bp.connect(a,port,*end)

def static_checks(bp,video,audio):
    _,HEIGHT,WIDTH,_=video.shape
    occupied=set();nets=Networks(bp.data['wires']);diagonal=0;longest=0
    for e in bp.entities.values():
        a,b,c,d=tile_rectangle(e);cells={(x,y)for x in range(a,c)for y in range(b,d)}
        assert cells and not cells&occupied,('overlap',e['entity_number'],e['position']);occupied|=cells
    for a,ap,b,bp2 in bp.data['wires']:
        assert (ap in (1,3)) == (bp2 in (1,3)),('wire color mismatch',a,ap,b,bp2)
        p,q=[bp.entities[e]['position']for e in [a,b]];distance=math.dist(tuple(p.values()),tuple(q.values()));longest=max(longest,distance)
        assert distance<=9,(a,b,distance)
        diagonal+=p['x']!=q['x']and p['y']!=q['y']
    assert diagonal==0,diagonal
    assert np.all(audio[-TAIL:]==-1)
    for y,row in enumerate(bp.metadata['lamps']):
        root=nets.root((row[0],1));assert root==nets.root((bp.metadata['banks'][y]['drivers'][-1],3))
        for e in row:assert nets.root((e,1))==root
    roots=[nets.root((r[0],1))for r in bp.metadata['lamps']]
    if bp.metadata.get('video_row_networks_shared'):
        groups=bp.metadata['delta_video_groups']
        assert len(set(roots))==len(groups)
        seen=set()
        for y,row in enumerate(bp.metadata['lamps']):
            for x,lamp in enumerate(row):
                sid=bp.metadata['pixel_channels'][y][x]
                key=(roots[y],sid['type'],sid['name'],sid.get('quality','normal'))
                assert key not in seen,('pixel channel collision',y,x)
                seen.add(key)
    else:
        assert len(set(roots))==HEIGHT
    for e in bp.entities.values():
        if e['name']in ['decider-combinator','arithmetic-combinator']:
            p=e['position'];assert p['x']<=-6 or p['x']>=WIDTH+6 or p['y']>=HEIGHT+6
    return dict(status='passed',diagonal_center_lines=diagonal,maximum_wire_distance=longest,
                occupied_tiles=len(occupied),independent_picture_rows=HEIGHT,picture_wiring='red horizontal only',
                min_logic_gap=5,tail_inactive=True)
