"""Complete native transport and centered, one-row-gap player interface."""
from .blueprint import condition,output,sig
from .player import add_transport,arith,decider,compare_signals,CYAN

def controls(bp,width,height,media_ticks,total_ticks):
    first=len(bp.entities)+1
    playback_end=media_ticks+16
    add_transport(bp,playback_end)
    for number in range(first,len(bp.entities)+1):
        p=bp.entities[number]['position']
        p['x']=-240+(p['x']+9);p['y']+=height+16.5
    center=width//2+.5
    for key,x in [('backward_entity',center-8),('play_entity',center),('forward_entity',center+8)]:
        bp.entities[bp.metadata[key]]['position']={'x':x,'y':height+3.5}
    buttons=[bp.metadata[k]for k in ['backward_entity','play_entity','forward_entity']]
    for left,right in zip(buttons,buttons[1:]):bp.connect(left,2,right,2)
    bp.control_endpoints=[ep for ep in bp.control_endpoints if ep[0]not in buttons]
    bp.ui_button_endpoint=(buttons[0],2)
    # Seek in media time. The silent warmup is not part of the displayed
    # duration, and the silent tail must not add half a second to a seek at end.
    for e in list(bp.entities.values()):
        description=e.get('player_description','')
        if description.startswith('FORWARD -'):
            e['control_behavior']['decider_conditions']['conditions'].append(condition('T','>=',16))
        if e['entity_number']in(bp.metadata['clock_entity'],bp.metadata['clock_maximum_entity'])or description.startswith('RUN -'):
            e['control_behavior']['decider_conditions']['conditions'].append(condition('K','=',0))
    initial=decider(bp,-230,height+41.5,[compare_signals('A','!=','C'),condition('T','<',16)],[output('K')],'Seek from the media start')
    bp.bus(initial);bp.bus(initial,4)
    jump=decider(bp,-227,height+41.5,[condition('K','>',0)],[output('T',min(playback_end,616))],'Exact +10s from warmup')
    bp.bus(jump);bp.connect(jump,3,bp.metadata['clock_entity'],1)
    # Reset a bounded recovery envelope after seek/resume. Fresh starts and replay
    # reach full gain during the existing silent warmup, retaining the K3 track.
    specs=[
        ([condition('P','>',0),condition('E','=',0)],[output('N')]),
        ([dict(first_signal=sig('A'),second_signal=sig('C'),comparator='≠',compare_type='and',first_signal_networks={'red':False,'green':True},second_signal_networks={'red':False,'green':True})],[output('N')]),
        ([dict(first_signal=sig('B'),second_signal=sig('D'),comparator='≠',compare_type='and',first_signal_networks={'red':False,'green':True},second_signal_networks={'red':False,'green':True})],[output('N')]),
        ([condition('P','>',0),condition('E','=',0),condition('T','<=',16)],[output('J')]),
        ([condition('P','>',0),condition('E','=',0),condition('T','>=',playback_end)],[output('J')])]
    for i,(tests,outputs)in enumerate(specs):
        e=decider(bp,-230+(i%3)*3,height+34.5+(i//3)*3,tests,outputs)
        bp.bus(e);bp.bus(e,4)
    keep=decider(bp,-240,height+44.5,[condition('H','>=',0,green=False),condition('H','<=',20,green=False),condition('N','=',0)],[output('H',copy=True,red=True,green=False)])
    clamp=decider(bp,-237,height+44.5,[condition('H','>',20,green=False),condition('N','=',0)],[output('H',20)])
    advance=decider(bp,-234,height+44.5,[condition('P','>',0),condition('H','<',20),condition('N','=',0)],[output('H')])
    fresh=decider(bp,-231,height+44.5,[condition('J','>',0)],[output('H',20)])
    bp.connect(keep,3,keep,1);bp.connect(keep,3,clamp,1)
    for e in [clamp,advance,fresh]:bp.connect(e,3,keep,1)
    for e in [keep,clamp]:bp.bus(e);bp.bus(e,4)
    for e in [advance,fresh]:bp.bus(e)
    raw=arith(bp,-240,height+48.5,'H','-',16,'I');bp.bus(raw)
    positive=decider(bp,-237,height+48.5,[condition('I','>',0,green=False),condition('I','<=',4,green=False)],[output('I',copy=True,red=True,green=False)])
    ceiling=decider(bp,-231,height+48.5,[condition('I','>',4,green=False)],[output('I',4)])
    bp.connect(raw,3,ceiling,1);bp.connect(positive,4,ceiling,4)
    bp.connect(raw,3,positive,1)
    gain=arith(bp,-234,height+48.5,'I','*',25,'G');bp.connect(positive,4,gain,2);bp.bus(gain,4)
    # Media progress excludes both the silent warmup and ending tail.
    raw=arith(bp,-240,height+52.5,'T','-',16,'Z');bp.bus(raw)
    low=decider(bp,-237,height+52.5,[condition('Z','>',0,green=False),condition('Z','<=',media_ticks,green=False)],[output('Z',copy=True,red=True,green=False)])
    high=decider(bp,-234,height+52.5,[condition('Z','>',media_ticks,green=False)],[output('Z',media_ticks)])
    bp.connect(raw,3,low,1);bp.connect(raw,3,high,1);bp.connect(low,3,high,3)
    elapsed=arith(bp,-231,height+52.5,'Z','+',0,'info',green=False);bp.connect(low,3,elapsed,1);bp.bus(elapsed,4)
    mult=arith(bp,-228,height+52.5,'info','*',width,'W');bp.bus(mult);bp.bus(mult,4)
    progress=arith(bp,-225,height+52.5,'W','/',media_ticks,'X');bp.bus(progress);bp.bus(progress,4)
    lamps=[]
    for x in range(width):
        e=bp.add('small-lamp',x+.5,height+1.5,always_on=True,color=CYAN,control_behavior={'circuit_enabled':True,'circuit_condition':{'first_signal':sig('X'),'comparator':'>=','constant':x+1}})
        if lamps:bp.connect(lamps[-1],2,e,2)
        lamps.append(e)
    bp.bus(lamps[0])
    patterns={'back':[(-2,0),(-1,0),(1,0),(2,0),(-3,1),(0,1),(-2,2),(-1,2),(1,2),(2,2)],'play':[(-1,0),(-1,1),(0,1),(1,1),(-1,2)],'forward':[(-2,0),(-1,0),(1,0),(2,0),(0,1),(3,1),(-2,2),(-1,2),(1,2),(2,2)]}
    icons={};panels={}
    for name,x,text in [('back',center-8,'后退10秒'),('play',center,'播放 / 暂停'),('forward',center+8,'前进10秒')]:
        icons[name]=[bp.add('small-lamp',x+dx,height+4.5+dy,always_on=True,color=CYAN,control_behavior={'circuit_enabled':False})for dx,dy in patterns[name]]
        panels[name]=bp.add('display-panel',x,height+7.5,text=text,always_show=True,icon=sig('white'))
    bp.metadata.update(progress_lamps=lamps,progress_cells=width,control_icons=icons,control_panels=panels,ui_gap_rows=1,controls_order=['back','play','forward'],media_duration_ticks=media_ticks,warmup_ticks=16,tail_ticks=30,recovery_ticks=16,recovery_fade_ticks=4,progress_delay_ticks=5,playback_end_tick=playback_end,observable_frame_count=playback_end//2+1)
    bp.reindex()
