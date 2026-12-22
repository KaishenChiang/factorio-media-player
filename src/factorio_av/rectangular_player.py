"""Rectangular native media player with two-frame RGB ROM.

ROM, decoder, and state cells use fixed tiles to the right of the picture.
No perimeter returns, searching bends, or fallback detour router are used.
A signed additive delta accumulator supports sequential playback without
periodic keyframes. RGB555 differences fit two signed 16-bit fields.
"""
from __future__ import annotations
from collections import Counter
from pathlib import Path
import json,math
import numpy as np
from .blueprint import condition,output,sig
from .player import arith,decider,compare_signals,CYAN
from .player_wiring import PlayerBlueprint
from .stateful_delta_video import pixel_channels
from .streaming_blueprint import FoundationTiles
from .native_player import static_checks

BITS={'rgb333':(3,3,3),'rgb444':(4,4,4),'rgb555':(5,5,5),'rgb565':(5,6,5)}

def encode_video(video,*,color='rgb555',delta=False,deadband=0,keyframe_interval=None):
    bits=BITS[color];maxima=np.array([(1<<b)-1 for b in bits],np.int32)
    if deadband<0:raise ValueError('Invalid temporal hold')
    if delta and color=='rgb565':raise ValueError('Signed RGB565 changes require 17 bits and do not fit two fields')
    if delta and keyframe_interval is not None:raise ValueError('Sequential additive state requires explicit resets for periodic absolute frames')
    q=(video.astype(np.int32)*maxima+127)//255
    if delta and deadband:
        for t in range(1,len(q)):
            keep=np.all(np.abs(q[t]-q[t-1])<=deadband,axis=-1)
            q[t][keep]=q[t-1][keep]
    expected=((q*255+maxima//2)//maxima).astype(np.uint8)
    color_values=(q[...,0]<<(bits[1]+bits[2]))|(q[...,1]<<bits[2])|q[...,2]
    field=sum(bits)+int(delta)
    values=color_values.copy()
    if delta:values[1:]=color_values[1:]-color_values[:-1]
    unsigned=values.astype(np.int64)&((1<<field)-1)
    words=unsigned[::2].copy();words[:len(unsigned[1::2])] |= unsigned[1::2]<<field
    words=((words+(1<<31))%(1<<32)-(1<<31)).astype(np.int32)
    metadata=dict(color=color,bits=list(bits),field_bits=field,frames_per_word=2,delta=delta,deadband=deadband,keyframe_interval=None,nonzero_values=int(np.count_nonzero(values)))
    return words,expected,metadata

def build_player(frames,audio,lanes,folder,*,color='rgb555',delta=False,deadband=0,group_rows=4,name=None):
    folder=Path(folder);folder.mkdir(parents=True,exist_ok=True)
    n,h,w,_=frames.shape;total=len(audio);end=16+2*n;ui_width=w or 96
    if frames.dtype!=np.uint8 or total!=n*2+46 or audio.shape[1]!=len(lanes):raise ValueError('Media dimensions mismatch')
    if group_rows<4:raise ValueError('Four physical decoder rows required')
    video=np.concatenate([np.zeros((8,h,w,3),np.uint8),frames,np.zeros((15,h,w,3),np.uint8)])
    words,expected,encoding=encode_video(video,color=color,delta=delta,deadband=deadband)
    field=encoding['field_bits'];nwords=len(words);groups=math.ceil(h/group_rows)
    rom_cols=math.ceil(nwords/group_rows) if h else 1
    # Every group occupies four adjacent physical rows. All local data travel
    # through these rows and two short vertical buses inside the decoder tile.
    decoder_left=-64;rom_right=decoder_left-6
    rom_left=rom_right-2*(rom_cols-1)
    control_x=rom_left-4
    rect_height=max(groups*group_rows,h)+12
    bp=PlayerBlueprint(name or f'Factouh Hua69 {color.upper()} '+('Delta' if delta else 'Packed'),
        'Native rectangular player. One play/pause switch and progress. OFF pauses. Toggle after end to replay. No seek.',temporary_dir=folder,compact_export=True)
    def a(x,y,u,op,v,out,green=False):return arith(bp,x,y,u,op,v,out,green=green)
    def d(x,y,conds,outs):return decider(bp,x,y,conds,outs)
    # Main transport and address chain live to the far right of the picture
    # circuit. Keeping this chain on the right avoids a long empty left-side
    # rail when the video ROM is mirrored.
    cy=h+4.5;cx=ui_width+40;bus_x=ui_width-control_x+20
    run=bp.constant(ui_width//2+.5,h+3.5,{'P':1},'PLAY / PAUSE - toggle after end to replay',False)
    bp.bus(run)
    hold=d(cx,cy,[condition('K','=',0)],[output('T',copy=True,red=True,green=False)])
    bp.connect(hold,3,hold,1);bp.bus(hold,4)
    advance=d(cx+3,cy,[condition('P','>',0),condition('T','<',end),condition('K','=',0)],[output('T')]);bp.bus(advance);bp.connect(advance,3,hold,1)
    prev=a(cx+6,cy,'P','+',0,'E',True);bp.bus(prev);bp.bus(prev,4)
    replay=d(cx+9,cy,[condition('P','>',0),condition('E','=',0),condition('T','>=',end)],[output('K')]);bp.bus(replay);bp.bus(replay,4);bp.bus(hold)
    address=[]
    for i,args in enumerate([('T','/',2,'F'),('F','/',2,'L'),('F','%',2,'U'),('U','*',field,'S')]):
        e=a(cx+12+3*i,cy,*args,green=True);bp.bus(e);bp.bus(e,4);address.append(e)
    # Explicit one-tick pulse after six arithmetic stages from F, matching
    # the signed patch decoder. It stops while paused, then resumes once.
    if delta:
        prior=a(cx+24,cy,'F','+',0,'Z',True);bp.bus(prior);bp.bus(prior,4)
        pulse=d(cx+27,cy,[compare_signals('F','!=','Z')],[output('W')]);bp.bus(pulse)
        previous=pulse
        for k in range(5):
            e=a(cx+30+3*k,cy,'W','+',0,'W');bp.connect(previous,3,e,1);previous=e
        bp.bus(previous,4)
    # Preserve the existing K3 quiet primer and 16-tick resume recovery.
    gy=h+8.5
    rise=d(cx,gy,[condition('P','>',0),condition('E','=',0)],[output('N')]);bp.bus(rise);bp.bus(rise,4)
    keep=d(cx+3,gy,[condition('H','>=',0,green=False),condition('H','<=',20,green=False),condition('N','=',0)],[output('H',copy=True,red=True,green=False)])
    ceiling=d(cx+6,gy,[condition('H','>',20,green=False),condition('N','=',0)],[output('H',20)])
    step=d(cx+9,gy,[condition('P','>',0),condition('H','<',20),condition('N','=',0)],[output('H')])
    fresh=d(cx+12,gy,[condition('P','>',0),condition('E','=',0),condition('T','<=',16)],[output('H',20)])
    restart=d(cx+15,gy,[condition('P','>',0),condition('E','=',0),condition('T','>=',end)],[output('H',20)])
    bp.connect(keep,3,keep,1);bp.connect(keep,3,ceiling,1)
    for e in [ceiling,step,fresh,restart]:bp.connect(e,3,keep,1)
    for e in [keep,ceiling]:bp.bus(e);bp.bus(e,4)
    for e in [step,fresh,restart]:bp.bus(e)
    raw=a(cx+18,gy,'H','-',16,'I',True);bp.bus(raw)
    positive=d(cx+21,gy,[condition('I','>',0,green=False),condition('I','<=',4,green=False)],[output('I',copy=True,red=True,green=False)])
    limit=d(cx+24,gy,[condition('I','>',4,green=False)],[output('I',4)])
    bp.connect(raw,3,positive,1);bp.connect(raw,3,limit,1);bp.connect(positive,4,limit,4)
    gain=a(cx+27,gy,'I','*',25,'G',True);bp.connect(positive,4,gain,2);bp.bus(gain,4)
    # Common green address network uses the left edge and each ROM row.
    # Decoder green inputs connect directly along their own row.
    bp.region(cx-5,bus_x+10,h+1,h+10,bus_x,h+3.5)
    bp.region(rom_left-1,-6,-1,groups*group_rows,control_x,-.5)
    bp.control_trunk_x=bus_x
    channels=pixel_channels(group_rows*w)
    lamps=[];banks=[None]*h;pixel_ids=[];gmeta=[];video_output_items=0
    for y in range(h):
        ids=channels[(y%group_rows)*w:(y%group_rows+1)*w];row=[];pixel_ids.append(ids)
        for x in range(w):
            e=bp.add('small-lamp',x+.5,y+.5,always_on=True,control_behavior=dict(circuit_enabled=False,use_colors=True,color_mode=2,rgb_signal=ids[x],input_networks=dict(red=True,green=False)))
            if row:bp.connect(row[-1],1,e,1)
            row.append(e)
        lamps.append(row)
    for g in range(groups):
        y0=g*group_rows;rows=min(group_rows,h-y0);ids=channels[:rows*w]
        data=words[:,y0:y0+rows].reshape(nwords,-1)
        video_output_items+=int(np.count_nonzero(data))
        readers=[];anchors=[];green_taps=[]
        for r in range(group_rows):
            yy=y0+r+.5;line=[]
            for col in range(rom_cols):
                word=col*group_rows+r
                if word>=nwords:break
                vals=data[word];nz=np.flatnonzero(vals)
                if not len(nz):continue
                e=d(rom_left+col*2,yy,[condition('L','=',word)],[dict(signal=ids[int(j)],constant=int(vals[j]),copy_count_from_input=False,networks=dict(red=True,green=False))for j in nz])
                line.append(e);readers.append(e)
            anchor=bp.constant(rom_right+2.5,yy,{})
            anchors.append(anchor);green_taps.append((anchor,2));bp.bus(line[0] if line else anchor)
            for u,v in zip(line,line[1:]):bp.connect(u,3,v,3);bp.connect(u,2,v,2)
            if line:bp.connect(line[-1],3,anchor,1);bp.connect(line[-1],2,anchor,2)
        for u,v in zip(anchors,anchors[1:]):bp.connect(u,1,v,1)
        yy=y0+.5
        shift=a(decoder_left,yy,'each','>>','S','each');bp.entities[shift]['control_behavior']['arithmetic_conditions']['second_signal_networks']=dict(red=False,green=True)
        bp.connect(anchors[0],1,shift,1);bp.connect(anchors[0],2,shift,2)
        mask=a(decoder_left+3,yy,'each','AND',(1<<field)-1,'each');bp.connect(shift,3,mask,1)
        previous=mask;state=None
        if delta:
            xor=a(decoder_left+6,yy,'each','XOR',1<<(field-1),'each')
            sub=a(decoder_left+9,yy,'each','-',1<<(field-1),'each')
            gate=d(decoder_left+12,yy,[condition('W','=',1)],[output('everything',copy=True,red=True,green=False)])
            state=d(decoder_left+15,yy,[condition('T','>',6)],[output('everything',copy=True,red=True,green=False)])
            for u,v in [(mask,xor),(xor,sub),(sub,gate),(gate,state)]:bp.connect(u,3,v,1)
            bp.connect(state,3,state,1);bp.connect(anchors[0],2,gate,2);bp.connect(anchors[0],2,state,2);previous=state
        # All color branches have the same latency. Their small local vertical
        # input/output buses remain inside this group's decoder rectangle.
        input_nodes=[];ends=[];bits=BITS[color]
        branches=[(bits[0],bits[1]+bits[2],65536),(bits[1],bits[2],256),(bits[2],0,1)]
        for r,(nbits,right,pos) in enumerate(branches,start=1):
            yy=y0+r+.5;nodes=[];maximum=(1<<nbits)-1
            for k,args in enumerate([('each','>>',right,'each'),('each','AND',maximum,'each'),('each','*',255,'each'),('each','+',maximum//2,'each'),('each','/',maximum,'each'),('each','*',pos,'each')]):nodes.append(a(decoder_left+21+3*k,yy,*args))
            input_nodes.append(nodes[0]);ends.append(nodes[-1])
            for u,v in zip(nodes,nodes[1:]):bp.connect(u,3,v,1)
        # Vertical local input lead and branch sums. These straight bus segments
        # replace the old far-away L-shaped output returns.
        tap=bp.constant(decoder_left+18.5,y0+.5,{})
        bp.connect(previous,3,tap,1)
        taps=[]
        for r,node in enumerate(input_nodes,start=1):
            p=bp.constant(decoder_left+18.5,y0+r+.5,{});bp.connect(tap,1,p,1);bp.connect(p,1,node,1);taps.append(p);tap=p
        out_taps=[]
        for r,end_node in enumerate(ends,start=1):
            p=bp.constant(-20.5,y0+r+.5,{});bp.connect(end_node,3,p,1);out_taps.append(p)
        for u,v in zip(out_taps,out_taps[1:]):bp.connect(u,1,v,1)
        top_out=bp.constant(-20.5,y0+.5,{})
        bp.connect(top_out,1,out_taps[0],1)
        out_taps=[top_out]+out_taps
        drivers=[]
        for r in range(group_rows):
            driver=a(-8,y0+r+.5,'each','+',0,'each');drivers.append(driver)
            source=out_taps[min(r,3)]
            bp.connect(source,1,driver,1)
            if r<rows:bp.connect(driver,3,lamps[y0+r][0],1)
        # r=0 has one extra vertical segment, without an extra logic stage.
        gout=dict(group=g,start_row=y0,rows=rows,readers=readers,drivers=drivers,memory=state,anchors=anchors)
        gmeta.append(gout)
        for r in range(rows):banks[y0+r]=dict(readers=readers if r==0 else [],drivers=[drivers[r]],group=g)
    # Centered progress, play icon and label. No other transport buttons.
    pcx=cx+51
    elapsed=a(pcx,cy,'T','-',16,'info',True);bp.bus(elapsed)
    scale=a(pcx+3,cy,'info','*',ui_width,'X',True);bp.bus(elapsed,4);bp.bus(scale);bp.bus(scale,4)
    div=a(pcx+6,cy,'X','/',n*2,'J',True);bp.bus(div);bp.bus(div,4)
    progress=[]
    for x in range(ui_width):
        e=bp.add('small-lamp',x+.5,h+1.5,always_on=True,color=CYAN,control_behavior=dict(circuit_enabled=True,circuit_condition=dict(first_signal=sig('J'),comparator='>=',constant=x+1)))
        if progress:bp.connect(progress[-1],2,e,2)
        progress.append(e)
    # Play switch joins the progress bus directly.
    # One vertical two-tile connection from switch to progress row. Progress
    # supplies the global bus without wrapping around the screen.
    bp.connect(run,2,progress[ui_width//2],2)
    for dx,dy in [(-1,0),(-1,1),(0,1),(1,1),(-1,2)]:bp.add('small-lamp',ui_width//2+.5+dx,h+4.5+dy,always_on=True,color=CYAN,control_behavior=dict(circuit_enabled=False))
    bp.add('display-panel',ui_width//2+.5,h+7.5,text='播放 / 暂停',always_show=True,icon=sig('white'))
    # Mirror the video ROM, decoder, and their control relays across the lamp
    # array center. Keep the lamp matrix and on-screen controls in place.
    audio_start=len(bp.entities)+1
    audio_control_endpoint_start=len(bp.control_endpoints)
    for entity_id,entity in bp.entities.items():
        if entity_id>=audio_start or entity_id==run or entity['position']['y']>h+1:continue
    old_control,old_rom=bp.regions
    for entity_id,entity in bp.entities.items():
        if entity_id>=audio_start or entity_id==run:continue
        if entity['name'] in ('constant-combinator','arithmetic-combinator','decider-combinator'):
            entity['position']['x']=ui_width-entity['position']['x']
    rom_region=(ui_width-old_rom[1],ui_width-old_rom[0],old_rom[2],old_rom[3],ui_width-old_rom[4],old_rom[5])
    # The mirrored decoder leaves a small output-driver chain at negative x
    # because those drivers were authored on the lamp side. Move that chain
    # beside the right-hand video module so the entire left side stays empty.
    left_video=[e for i,e in bp.entities.items() if i<audio_start and e['position']['x']<0 and e['position']['y']<=rect_height]
    if left_video:
        shift=(ui_width+6)-min(e['position']['x'] for e in left_video)
        for e in left_video:e['position']['x']+=shift
        moved_x=[e['position']['x'] for e in left_video]
        rom_region=(min(rom_region[0],min(moved_x)),max(rom_region[1],max(moved_x)),rom_region[2],rom_region[3],rom_region[4],rom_region[5])
    mirrored_control=(cx-5,bus_x+10,old_control[2],old_control[3],bus_x,old_control[5])
    ui_x=[]
    for endpoint in bp.control_endpoints:
        x,y=bp.position(endpoint)
        if old_control[2]<=y<=old_control[3] and not (rom_region[0]<=x<=rom_region[1] and rom_region[2]<=y<=rom_region[3]):ui_x.append(x)
    control_region=(mirrored_control[0],mirrored_control[1],old_control[2],old_control[3],mirrored_control[4],old_control[5])
    bp.regions=[rom_region,control_region]
    bp.control_trunk_x=bus_x
    # Audio occupies a second complete four-row module matrix under the screen.
    # All ROM links are straight rows, with one short in-module vertical sum.
    a_groups=[];audio_meta=[];audio_output_items=0
    acount=math.ceil(len(lanes)/128);apages=math.ceil(total/4)
    audio_cols=math.ceil(apages/4);audio_width=2*audio_cols+64
    ax=1;ay=h+16.5;audio_control_taps=[]
    for g,start in enumerate(range(0,len(lanes),128)):
        gy=ay+g*5;batch=lanes[start:start+128];ids=pixel_channels(len(batch))
        values=audio[:,start:start+len(batch)].astype(np.int64)+1
        aw=np.zeros((apages,len(batch)),np.int64)
        for slot in range(4):aw[:len(values[slot::4])] |= values[slot::4]<<(7*slot)
        audio_output_items+=int(np.count_nonzero(aw))
        readers=[];anchors=[]
        for r in range(4):
            yy=gy+r;line=[]
            for col in range(audio_cols):
                page=col*4+r
                if page>=apages:break
                nz=np.flatnonzero(aw[page]);e=d(ax+1+col*2,yy,[condition('A','=',page)],[dict(signal=ids[int(j)],constant=int(aw[page,j]),copy_count_from_input=False,networks=dict(red=True,green=False))for j in nz]or[output('0',0)])
                if line:bp.connect(line[-1],3,e,3);bp.connect(line[-1],2,e,2)
                line.append(e);readers.append(e)
            anchor=bp.constant(ax+audio_cols*2+.5,yy,{})
            if line:bp.connect(line[-1],3,anchor,1);bp.connect(line[-1],2,anchor,2);tap=bp.constant(.5,yy,{});bp.connect(tap,2,line[0],2);audio_control_taps.append((tap,2))
            anchors.append(anchor)
        for u,v in zip(anchors,anchors[1:]):bp.connect(u,1,v,1)
        xx=ax+audio_cols*2+4;yy=gy
        shift=a(xx,yy,'each','>>','B','each');bp.entities[shift]['control_behavior']['arithmetic_conditions']['second_signal_networks']=dict(red=False,green=True)
        bp.connect(anchors[0],1,shift,1);bp.connect(anchors[0],2,shift,2)
        mask=a(xx+3,yy,'each','AND',127,'each');bp.connect(shift,3,mask,1)
        active=d(xx+6,yy,[condition('each','>',0,green=False)],[output('each',1)])
        positive=d(xx+6,yy+1,[condition('each','>',1,green=False)],[output('each',copy=True,red=True,green=False)])
        flag=d(xx+6,yy+2,[condition('each','>',1,green=False)],[output('each',1)])
        for e in [active,positive,flag]:bp.connect(mask,3,e,1)
        rem=a(xx+9,yy+1,'each','-',2,'each');bp.connect(positive,3,rem,1)
        mult=a(xx+12,yy+1,'each','*','G','each');bp.entities[mult]['control_behavior']['arithmetic_conditions']['second_signal_networks']=dict(red=False,green=True)
        bp.connect(rem,3,mult,1)
        div=a(xx+15,yy+1,'each','/',100,'each');bp.connect(mult,3,div,1)
        bp.connect(active,3,flag,3);previous=active
        for j in range(3):
            e=a(xx+9+3*j,yy,'each','+',0,'each');bp.connect(previous,3,e,1);previous=e
        gate=d(xx+18,yy,[condition('P','>',0)],[output('everything',copy=True,red=True,green=False)])
        bp.connect(div,3,gate,1);bp.connect(previous,3,gate,1)
        zero=d(xx+18,yy+1,[condition('each','>',0,green=False),condition('P','=',0),condition('E','>',0)],[output('each',1)])
        bp.connect(gate,1,zero,1);bp.connect(gate,3,zero,3)
        for r in range(3):
            tap=bp.constant(xx-1.5,yy+r,{})
            if r==0:bp.connect(anchors[0],2,tap,2)
            else:bp.connect(previous_tap,2,tap,2)
            if r==0:bp.connect(tap,2,gate,2)
            if r==1:bp.connect(tap,2,zero,2);bp.connect(tap,2,mult,2)
            previous_tap=tap
        offset=bp.constant(xx+21.5,yy,{})
        bp.entities[offset]['control_behavior']['sections']['sections'][0]['filters']=[dict(index=j+1,**sid,comparator='=',count=-1)for j,sid in enumerate(ids)]
        bp.connect(gate,3,offset,1)
        speaker_taps=[offset]
        for r in range(1,4):
            tap=bp.constant(xx+21.5,gy+r,{});bp.connect(speaker_taps[-1],1,tap,1);speaker_taps.append(tap)
        for r in range(4):
            previous=speaker_taps[r]
            for c in range(32):
                j=r*32+c
                if j>=len(batch):break
                lane=batch[j]
                e=bp.add('programmable-speaker',xx+23.5+c,gy+r,control_behavior=dict(circuit_condition=dict(first_signal=ids[j],comparator='>=',constant=0),circuit_parameters=dict(signal_value_is_pitch=False,instrument_id=lane['instrument'],note_id=lane['note'],stop_playing_sounds=True)),parameters=dict(playback_volume=1.,playback_mode='surface',allow_polyphony=False,volume_controlled_by_signal=True,volume_signal_id=ids[j]),alert_parameters=dict(show_alert=False,show_on_map=False,alert_message=''))
                bp.connect(previous,1,e,1);previous=e;audio_meta.append(dict(**lane,speaker_entity=e,signal_id=ids[j]))
        a_groups.append(dict(readers=readers,shift=shift,mask=mask,gate=gate))
    # Audio cursor runs with the same total circuit delay as video.
    vdelay=15 if delta else 12
    # Read+shift+mask+gate is four ticks, Q division/modulo/multiply is three.
    prev=None
    for k in range(vdelay-10):
        e=a(cx+k*3,h+6.5,'T','+',0,'T',green=(k==0))
        if prev is None:bp.bus(e)
        else:bp.connect(prev,3,e,1)
        prev=e
    q=a(cx+30,h+6.5,'T','+',0,'Q');bp.connect(prev,3,q,1);bp.bus(q,4)
    for i,args in enumerate([('Q','/',4,'A'),('Q','%',4,'C'),('C','*',7,'B')]):
        e=a(cx+33+i*3,h+6.5,*args,green=True);bp.bus(e);bp.bus(e,4)
    audio_control_positions=[bp.position(ep)for ep in bp.control_endpoints[audio_control_endpoint_start:]]
    audio_control_x0=min([control_x]+[p[0]for p in audio_control_positions])-1
    audio_control_x1=max([control_x]+[p[0]for p in audio_control_positions])+1
    audio_control_y0=min([h+3.5]+[p[1]for p in audio_control_positions])-1
    audio_control_y1=max([h+3.5]+[p[1]for p in audio_control_positions])+1
    bp.region(audio_control_x0,audio_control_x1,audio_control_y0,audio_control_y1,bus_x,h+10.5)
    # Restrict each region to its intended direct green bus, no detour search.
    bp.reindex()
    for u,v in zip([(progress[0],2)]+audio_control_taps,audio_control_taps):bp.line(u,v,'green','control')
    bp.control_bus(h+3.5);bp.normalize_wires()
    positions=[e['position']for e in bp.entities.values()]
    bounds=[math.floor(min(p['x']for p in positions))-2,math.floor(min(p['y']for p in positions))-2,math.ceil(max(p['x']for p in positions))+2,math.ceil(max(p['y']for p in positions))+2]
    # One solid, contiguous platform covering the full electrical blueprint
    # bounds. Force-build can also create foundation beneath ghosts, while
    # explicit tiles keep ordinary blueprint placement reliable and remove
    # holes between the separated circuit modules.
    bp.data['tiles']=FoundationTiles(bounds)
    audio_rectangle=[ax-4,min(ay-1,audio_control_y0),max(ax+audio_width,audio_control_x1),max(ay+max(acount*5,1),audio_control_y1)]
    video_rectangle=[min(ui_width+6,cx-5),-1,max(ui_width-control_x+1,bus_x+10),rect_height]
    metadata=dict(name=name or folder.name,width=w,height=h,fps=30,play_entity=run,clock_entity=hold,progress_lamps=progress,progress_cells=ui_width,lamps=lamps,banks=banks,pixel_channels=pixel_ids,channels=pixel_ids[0] if pixel_ids else [],video_groups=gmeta,delta_video_groups=gmeta,video_row_networks_shared=False,audio_lanes=audio_meta,audio_groups=a_groups,duration_ticks=total,warmup_ticks=16,media_ticks=n*2,tail_ticks=30,playback_end_tick=end,video_signal_delay_ticks=vdelay,audio_signal_delay_ticks=vdelay,audio_control_values_preserved=True,audio_resume_envelope_preserved=True,audio_gain_delay_ticks=3,audio_pause_delay_ticks=1,foundation_bounds=bounds,foundation_tile_count=len(bp.data['tiles']),foundation_layout='solid rectangle covering full electrical blueprint bounds',entities=len(bp.entities),wires=len(bp.data['wires']),counts=dict(Counter(e['name']for e in bp.entities.values())),video_rom_output_items=video_output_items,audio_rom_output_items=audio_output_items,video_rectangle=video_rectangle,audio_rectangle=audio_rectangle,encoding=encoding,group_rows=group_rows,seek=False,pause=True,loop=False,layout='fixed rectangular local buses, video ROM to the right of the lamp array',video_mirror_axis=ui_width/2,video_circuit_side='right',audio_entity_start=audio_start)
    bp.metadata.update(metadata);checks=static_checks(bp,expected,audio)
    from .compact_audio import Networks
    networks=Networks(bp.data['wires'])
    assert networks.root((run,2))==networks.root((advance,2)), 'Disconnected play switch'
    for entity in bp.entities.values():
        if entity['name'] not in ('arithmetic-combinator','decider-combinator','programmable-speaker'):continue
        x,y=entity['position']['x'],entity['position']['y']
        assert any(r[0]<=x<=r[2] and r[1]<=y<=r[3] for r in (metadata['video_rectangle'],metadata['audio_rectangle'])),('Outside module rectangles',entity['entity_number'])
    checks.update(play_switch_connected=True,logic_in_two_rectangles=True,external_video_return_routes=0)

    (folder/'meta.json').write_text(json.dumps(metadata,ensure_ascii=False),encoding='utf-8');(folder/'static_checks.json').write_text(json.dumps(checks,indent=2))
    serialization=bp.save_encoded(folder/'blueprint.txt');bp.close();np.save(folder/'expected_video.npy',expected);np.save(folder/'expected_audio.npy',audio)
    serialization.update(entities=metadata['entities'],wires=metadata['wires'],rom_output_items=video_output_items+audio_output_items,video_rom_output_items=video_output_items,audio_rom_output_items=audio_output_items)
    (folder/'serialization.json').write_text(json.dumps(serialization,indent=2),encoding='utf-8')
    print(json.dumps(dict(folder=str(folder),encoding=encoding,entities=metadata['entities'],counts=metadata['counts'],bytes=(folder/'blueprint.txt').stat().st_size,checks=checks)),flush=True)
    return folder










