"""Physical vanilla circuit player with pause, bounded seeking and a lamp dashboard."""
from __future__ import annotations
import math
from collections import defaultdict
import numpy as np
from .blueprint import Blueprint, sig, condition, output, PIXEL_NAMES
from .video import pack_frames

CYAN={"r":.08,"g":.9,"b":1}
DIM={"r":.18,"g":.36,"b":.48}
BLUE={"r":.06,"g":.2,"b":.34}
WHITE={"r":.78,"g":.95,"b":1}
SEGMENTS={
 'a':[(0,0),(1,0),(2,0)],'b':[(2,1),(2,2)],'c':[(2,4),(2,5)],
 'd':[(0,6),(1,6),(2,6)],'e':[(0,4),(0,5)],'f':[(0,1),(0,2)],
 'g':[(0,3),(1,3),(2,3)]}
DIGITS=['abcdef','bc','abged','abgcd','fgbc','afgcd','afgecd','abc','abcdefg','abfgcd']

def compare_signals(first,comparator,second):
    result=condition(first,comparator,0)
    result.pop('constant')
    result['second_signal']=sig(second)
    result['second_signal_networks']={'red':False,'green':True}
    return result

def horizontal(bp,number):
    bp.entities[number]['direction']=4
    return number

def arith(bp,x,y,first,op,second,result,green=True,description=''):
    return horizontal(bp,bp.arithmetic(x,y,first,op,second,result,first_red=not green,
                                      second_green=green,description=description))

def decider(bp,x,y,conditions,outputs,description=''):
    return horizontal(bp,bp.decider(x,y,conditions,outputs,description))

def cell_x(column,base=0):
    return base+(column//4)*16+[1,4,7,10][column%4]

def add_transport(bp,duration_ticks):
    run=bp.constant(18.5,49.5,{'P':1},'开始 / 暂停 | PLAY / PAUSE - ON advances. OFF holds position and mutes.',False)
    backward=bp.constant(3.5,49.5,{'B':1},'快退10秒 | -10s - each ON/OFF toggle seeks once, including while paused.',False)
    forward=bp.constant(33.5,49.5,{'A':1},'快进10秒 | +10s - each ON/OFF toggle seeks once, including while paused.',False)
    for entity in [run,backward,forward]:bp.bus(entity,2)
    # Every feedback update takes one simulation tick. Parallel clamp branches
    # implement a saturating integrator, including jumps past either endpoint.
    normal=decider(bp,-9,4,[condition('T','>=',0,green=False),condition('T','<=',duration_ticks,green=False)],
                   [output('T',copy=True,red=True,green=False)],'POSITION - bounded play cursor')
    maximum=decider(bp,-6,4,[condition('T','>',duration_ticks,green=False)],
                    [output('T',duration_ticks)],'POSITION - clamp at end')
    bp.connect(normal,3,maximum,3)
    bp.connect(normal,3,normal,1)
    bp.connect(normal,3,maximum,1)
    bp.bus(normal,4)
    bp.bus(maximum,4)
    advance=decider(bp,-9,1,[condition('P','>',0),condition('T','<',duration_ticks)],
                    [output('T',1)],'RUN - one tick per simulation tick')
    bp.bus(advance)
    bp.connect(advance,3,normal,1)
    delay_forward=arith(bp,-6,1,'A','+',0,'C',description='Forward switch previous state')
    delay_backward=arith(bp,-3,1,'B','+',0,'D',description='Backward switch previous state')
    for entity in [delay_forward,delay_backward]:
        bp.bus(entity)
        bp.bus(entity,4)
    seek_forward=decider(bp,-9,11,[compare_signals('A','!=','C')],[output('T',600)],'FORWARD - single 600-tick pulse per switch edge')
    seek_backward=decider(bp,-6,11,[compare_signals('B','!=','D')],[output('T',-600)],'BACKWARD - single 600-tick pulse per switch edge')
    for entity in [seek_forward,seek_backward]:
        bp.bus(entity)
        bp.connect(entity,3,normal,1)
    previous_play=arith(bp,-3,11,'P','+',0,'E',description='Previous play switch state')
    bp.bus(previous_play)
    bp.bus(previous_play,4)
    restart=decider(bp,-9,14,[condition('P','>',0),condition('E','=',0),condition('T','>=',duration_ticks)],
                    [output('T',-duration_ticks)],'REPLAY - play rising edge at end restarts at zero')
    bp.bus(restart)
    bp.connect(restart,3,normal,1)
    bp.metadata.update(play_entity=run,forward_entity=forward,backward_entity=backward,
                       clock_entity=normal,clock_maximum_entity=maximum,duration_ticks=duration_ticks,
                       controller='saturating tick integrator',button_semantics='native constant-combinator switches')


def add_video(bp,frames,fps):
    count,height,width=frames.shape
    stride=60//fps
    # The final frame is held at EOF. The extra sample is addressable only there.
    held=np.concatenate([frames,frames[-1:]],axis=0)
    packed=pack_frames(held)
    for x,y,first,op,second,name in [(-9,17,'T','+',0,'Z'),(-6,17,'Z','/',stride,'I'),
                                    (-3,17,'I','+',1,'F'),(-9,20,'I','%',32,'J'),(-6,20,'J','+',0,'S')]:
        entity=arith(bp,x,y,first,op,second,name)
        bp.bus(entity)
        bp.bus(entity,4)
    lamps=[]
    rom=[]
    row_outputs=[]
    for y in range(height):
        row=[]
        for x in range(width):
            entity=bp.add('small-lamp',x+2*(x//14)+.5,y+.5,always_on=True,color=WHITE,
                          control_behavior={'circuit_enabled':True,'circuit_condition':{'first_signal':sig(PIXEL_NAMES[x]),'comparator':'>','constant':0}})
            if row:bp.connect(row[-1],1,entity,1)
            row.append(entity)
        lamps.append(row)
        mask=arith(bp,40,y+.5,'each','AND',1,'each',green=False,description=f'Video row {y} bit mask')
        shift=arith(bp,43,y+.5,'each','>>','S','each',green=False,description=f'Video row {y} bit decoder')
        # Data is red, shift control is green, both inputs explicitly selected.
        bp.entities[shift]['control_behavior']['arithmetic_conditions']['second_signal_networks']={'red':False,'green':True}
        bp.bus(shift)
        bp.connect(shift,3,mask,1)
        bp.connect(mask,3,row[-1],1)
        row_outputs.append(mask)
        previous=shift
        connector=1
        for page,words in enumerate(packed):
            values=[output(PIXEL_NAMES[x],int(words[y,x])) for x in range(width) if words[y,x]]
            if not values:values=[output(PIXEL_NAMES[0],0)]
            x=cell_x(page,base=49)
            # Re-anchor to the existing 16-tile power lattice.
            x=[50,53,56,59,66,69,72,75][page] if page<8 else 82+(page-8)*3
            entity=decider(bp,x,y+.5,[condition('F','>=',page*32+1),condition('F','<=',min((page+1)*32,len(held)))],values,f'Video row {y} page {page}')
            bp.bus(entity)
            bp.connect(previous,connector,entity,3)
            previous,connector=entity,3
            rom.append(entity)
    bp.metadata.update(kind='player',width=width,height=height,fps=fps,stride=stride,frame_count=count,
                       frames=frames.tolist(),lamps=lamps,row_outputs=row_outputs,video_rom=rom,
                       video_signal_delay_ticks=6,video_lamp_delay_ticks=1)


def allocate_voices(bank,events):
    lanes=defaultdict(list)
    ends={}
    for event in sorted(events,key=lambda e:(e['start'],e['sample'])):
        atom=bank[event['sample']]
        group=atom['instrument'],event['phase']
        voice=0
        while ends.get((*group,voice),-1)>event['start']:voice+=1
        key=(*group,voice)
        ends[key]=event['end']
        lanes[key].append({**event,'note_value':atom['note']+1})
    return lanes


def add_audio(bp,bank,events,report):
    # Match the six video decoder ticks plus one lamp-control tick. Audio
    # readers add one tick after this six-stage cursor delay.
    previous='T'
    for x,name in zip([40,43,50,53,56,59],['0','1','2','3','4','H']):
        entity=arith(bp,x,64.5,previous,'+',0,name,description='Audio/video phase alignment')
        bp.bus(entity)
        bp.bus(entity,4)
        previous=name
    difference=arith(bp,66,64.5,'T','-','H','info',description='Seek settling distance')
    bp.bus(difference)
    bp.bus(difference,4)
    lanes=allocate_voices(bank,events)
    metadata=[]
    for row,((instrument,phase,voice),items) in enumerate(sorted(lanes.items())):
        y=(row//12)*16+(row%12)+.5
        speaker=bp.add('programmable-speaker',81.5,y,
                       control_behavior={'circuit_condition':{'first_signal':sig('N'),'comparator':'>','constant':0},
                                         'circuit_parameters':{'signal_value_is_pitch':True,'instrument_id':instrument,'note_id':0,'stop_playing_sounds':True}},
                       parameters={'playback_volume':1.,'playback_mode':'surface','allow_polyphony':False,
                                   'volume_controlled_by_signal':True,'volume_signal_id':sig('V')},
                       alert_parameters={'show_alert':False,'show_on_map':False,'alert_message':''},
                       player_description=f'Audio instrument {instrument} phase {phase} voice {voice}')
        readers=[]
        previous=speaker
        connector=1
        for column,event in enumerate(sorted(items,key=lambda e:e['start'])):
            x=cell_x(column,base=83)
            # cell_x base83 places columns84,87,90,93,100... clear of poles at95.
            reader=decider(bp,x,y,[condition('H','>=',event['start']-1),condition('H','<',event['end']-1),condition('P','>',0),
                                  condition('info','>=',-8),condition('info','<=',8),
                                  compare_signals('A','=','C'),compare_signals('B','=','D')],
                           [output('V',event['volume']),output('N',event['note_value'])],f'Audio tick {event["start"]-1}..{event["end"]-1}')
            bp.bus(reader)
            bp.connect(previous,connector,reader,3)
            previous,connector=reader,3
            readers.append(reader)
        metadata.append({'speaker_entity':speaker,'instrument':instrument,'phase':phase,'voice':voice,'events':items,'decoder_entities':readers})
    bp.metadata.update(lanes=metadata,speaker_count=len(metadata),event_count=len(events),audio_report=report,
                       audio_control_delay_ticks=7)


def add_dashboard(bp,duration_ticks):
    red_poles=set()
    def red(entity,connector=1):
        pole=bp.cover(entity)
        bp.connect(entity,connector,pole,1)
        red_poles.add(pole)
    def lamp(x,y,name,color=CYAN,comparator='>',constant=0):
        number=bp.add('small-lamp',x,y,always_on=True,color=color,
                      control_behavior={'circuit_enabled':True,'circuit_condition':{'first_signal':sig(name),'comparator':comparator,'constant':constant}})
        red(number)
        return number
    # Seconds, minute quotient, digit signals and normalized progress share the
    # existing green bus. Seven-segment outputs occupy a separate red bus.
    calculations=[(40,32,'T','/',60,'K'),(43,32,'K','/',60,'L'),(50,32,'K','%',60,'M'),
                  (53,32,'L','/',10,'Q'),(56,32,'L','%',10,'R'),(59,32,'M','/',10,'U'),(66,32,'M','%',10,'V'),
                  (40,35,'T','*',32,'W'),(43,35,'W','/',duration_ticks,'X')]
    for x,y,first,op,second,name in calculations:
        entity=arith(bp,x,y,first,op,second,name)
        bp.bus(entity)
        bp.bus(entity,4)
    digit_lamps=[]
    for digit_index,(origin,signal) in enumerate(zip([.5,4.5,10.5,14.5],['Q','R','U','V'])):
        segment_ids={}
        for segment_index,(segment,points) in enumerate(SEGMENTS.items()):
            name=PIXEL_NAMES[digit_index*7+segment_index]
            segment_ids[segment]=[lamp(origin+dx,32.5+dy,name) for dx,dy in points]
        digit_lamps.append(segment_ids)
        x=[40,43,50,53][digit_index]
        for digit in range(10):
            outputs=[output(PIXEL_NAMES[digit_index*7+i]) for i,s in enumerate(SEGMENTS) if s in DIGITS[digit]]
            reader=decider(bp,x,44.5+digit,[condition(signal,'=',digit)],outputs,f'Display digit {digit_index}: {digit}')
            bp.bus(reader)
            red(reader,3)
    fixed=bp.constant(40.5,60.5,{'Y':1},'Dashboard static illumination')
    red(fixed)
    seconds=duration_ticks//60
    total=f'{seconds//60:02d}{seconds%60:02d}'
    for origin,digit in zip([20.5,24.5,30.5,34.5],total):
        for segment,points in SEGMENTS.items():
            for dx,dy in points:
                if segment in DIGITS[int(digit)]:lamp(origin+dx,32.5+dy,'Y',DIM)
    for x in [8.5,28.5]:
        for y in [34.5,36.5]:lamp(x,y,'Y',DIM)
    progress=[]
    for i in range(32):
        entity=bp.add('small-lamp',i+.5,42.5,always_on=True,color=CYAN,
                      control_behavior={'circuit_enabled':True,'circuit_condition':{'first_signal':sig('X'),'comparator':'>=','constant':i+1}})
        bp.bus(entity)
        progress.append(entity)
    # Compact arrow/play symbols identify native combinator switches. The
    # switches themselves remain normal vanilla entities with no script UI.
    arrows=[(3,[(0,0),(-1,1),(0,2),(1,0),(0,1),(1,2)]),
            (33,[(0,0),(1,1),(0,2),(-1,0),(0,1),(-1,2)])]
    for cx,points in arrows:
        for dx,dy in points:lamp(cx+.5+dx,45.5+dy,'Y',DIM)
    for dx,dy in [(0,0),(0,1),(0,2),(1,1)]:lamp(18.5+dx,45.5+dy,'Y',CYAN)
    # Clear labels remain visible in alt mode, while the lamp interface works
    # with alt mode off.
    labels=[(2.5,28.5,'[color=0.1,0.9,1]NOW[/color]',None),
            (22.5,28.5,'[color=0.3,0.5,0.6]TOTAL[/color]',None),
            (3.5,52.5,'[color=0.7,0.9,1]-10s[/color]',None),
            (18.5,52.5,'[color=0.1,0.9,1]PLAY / PAUSE[/color]',None),
            (33.5,52.5,'[color=0.7,0.9,1]+10s[/color]',None)]
    for x,y,text,_ in labels:
        bp.add('display-panel',x,y,text=text,always_show=True,icon=sig('white'))
    status=bp.add('display-panel',18.5,56.5,always_show=True,icon=sig('white'),
                  control_behavior={'parameters':[
                      {'text':'[color=0.1,0.9,1]RUN[/color]','icon':sig('green'),'condition':{'first_signal':sig('P'),'comparator':'>','constant':0}},
                      {'text':'[color=0.5,0.7,0.8]PAUSED[/color]','icon':sig('white'),'condition':{'first_signal':sig('P'),'comparator':'=','constant':0}}]})
    bp.bus(status)
    # Connect only dashboard poles in a rectangular red network. This network
    # is independent of every video row and audio voice.
    minx=min(bp.entities[n]['position']['x'] for n in red_poles)
    maxx=max(bp.entities[n]['position']['x'] for n in red_poles)
    miny=min(bp.entities[n]['position']['y'] for n in red_poles)
    maxy=max(bp.entities[n]['position']['y'] for n in red_poles)
    for gx in range(round((minx+1)/16),round((maxx+1)/16)+1):
        for gy in range(round((miny-8)/16),round((maxy-8)/16)+1):red_poles.add(bp.pole(gx,gy))
    for key,number in list(bp.poles.items()):
        if number in red_poles:
            for neighbor in [(key[0]-1,key[1]),(key[0],key[1]-1)]:
                if neighbor in bp.poles and bp.poles[neighbor] in red_poles:bp.connect(number,1,bp.poles[neighbor],1)
    bp.metadata.update(dashboard_digits=digit_lamps,progress_lamps=progress,
                       total_seconds=seconds,ui_color='cyan with dim blue total time',progress_cells=32)


def build_player(frames,fps,bank,events,report,label):
    if frames.shape[2]!=32 or 60%fps:raise ValueError('Repaired short-player layout requires width 32 and integral tick frame rates')
    duration_ticks=len(frames)*(60//fps)
    bp=Blueprint(label,'修复版短片播放器。打开中间的开始/暂停开关播放。两侧开关每次切换前后10秒。纯电路控制，无播放脚本。')
    add_transport(bp,duration_ticks)
    add_video(bp,frames,fps)
    add_audio(bp,bank,events,report)
    add_dashboard(bp,duration_ticks)
    bp.finalize_power()
    bp.metadata.update(entity_count=len(bp.entities),blueprint_label=label,medium_poles=0)
    return bp
