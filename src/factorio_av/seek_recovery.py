"""Native keyframe replay recovery controller for a sparse video state ROM.

The controller publishes video cursor R and busy flag black. Input T is the native
transport cursor. Main transport RUN must require busy black == 0 and audio must be
muted while black > 0. Keyframes must exist at multiples of keyframe_ticks / 2 frames.
All private state is wired locally and is never attached to the common bus.
"""
from __future__ import annotations

from .blueprint import condition, output, sig
from .player import arith, decider


def add_seek_recovery(bp, transport_endpoint, *, x=0, y=0, keyframe_ticks=120, flush_ticks=20):
    """Append native seek recovery entities and return connector handles.

    ``transport_endpoint`` must carry T, and only a stable transport cursor is
    required. Normal changes of up to two ticks are treated as playback. Larger
    jumps restart from the preceding keyframe. ``busy_endpoint`` carries black, and
    ``video_endpoint`` carries R. Local countdown work is bounded by
    keyframe_ticks + flush_ticks simulation ticks following jump detection.

    No circuit wires are attached through PlayerBlueprint.bus. The caller is
    responsible for routing returned endpoints and integrating the Y RUN gate.
    """
    if keyframe_ticks < 2 or keyframe_ticks % 2 or flush_ticks < 8:
        raise ValueError('Recovery requires even keyframe ticks >= 2 and flush ticks >= 8')
    budget = keyframe_ticks + flush_ticks
    created=[]

    def a(col,row,first,op,second,result,green=False):
        e=arith(bp,x+3*col,y+3*row+.5,first,op,second,result,green=green)
        created.append(e)
        return e

    def d(col,row,conds,outs):
        e=decider(bp,x+3*col,y+3*row+.5,conds,outs)
        created.append(e)
        return e

    def wire(left,lp,right,rp):
        bp.connect(left,lp,right,rp)

    original_transport_endpoint=transport_endpoint
    if transport_endpoint[1] in (2,4):
        adapter=a(0,-1,'T','+',0,'T',green=True)
        bp.connect(*transport_endpoint,adapter,2)
        transport_endpoint=(adapter,3)

    # T to previous D and current/delayed difference E. Current T is red,
    # previous D is green, so the operands can never read mixed signals.
    prev=a(0,0,'T','+',0,'D')
    diff=a(1,0,'T','-','D','E')
    bp.entities[diff]['control_behavior']['arithmetic_conditions']['second_signal_networks']={'red':False,'green':True}
    bp.connect(*transport_endpoint,prev,1)
    bp.connect(*transport_endpoint,diff,1)
    wire(prev,4,diff,2)
    jump_hi=d(2,0,[condition('E','>',2,green=False)],[output('J',1)])
    jump_lo=d(3,0,[condition('E','<',-2,green=False)],[output('J',1)])
    wire(diff,3,jump_hi,1);wire(diff,3,jump_lo,1)
    wire(jump_hi,3,jump_lo,3);wire(jump_hi,4,jump_lo,4)
    jump=(jump_hi,3)

    # Keyframe R value is ready in two ticks, like J.
    key_div=a(0,1,'T','/',keyframe_ticks,'K')
    key_mul=a(1,1,'K','*',keyframe_ticks,'R')
    bp.connect(*transport_endpoint,key_div,1);wire(key_div,3,key_mul,1)

    # Private countdown C. Gate both feedback branches on J == 0 so a repeated
    # seek restarts recovery with exactly one new seed instead of adding timers.
    keep_timer=d(0,2,[condition('C','>',0,green=False),condition('J','=',0)],
                 [output('C',copy=True,red=True,green=False)])
    sub_timer=d(1,2,[condition('C','>',0,green=False),condition('J','=',0)],
                [output('C',-1)])
    seed_timer=d(2,2,[condition('J','>',0,green=False)],[output('C',budget)])
    busy=d(3,2,[condition('C','>',0,green=False)],[output('black',1)])
    for e in (keep_timer,sub_timer,busy):wire(keep_timer,3,e,1)
    wire(sub_timer,3,keep_timer,3);wire(seed_timer,3,keep_timer,3)
    for e in (keep_timer,sub_timer):wire(jump_hi,4,e,2)
    bp.connect(*jump,seed_timer,1)

    # A private copy of T can share green with countdown C and jump J.
    target=a(0,3,'T','+',0,'T')
    bp.connect(*transport_endpoint,target,1)
    # Cursor state shares one red feedback network. Cursor update equations are
    # mutually exclusive, preserving exact R during recovery and at the target.
    keep_cursor=d(0,4,[condition('C','>',0),condition('J','=',0)],
                  [output('R',copy=True,red=True,green=False)])
    compare=dict(first_signal=sig('R'),second_signal=sig('T'),comparator='<',
                 compare_type='and',first_signal_networks={'red':True,'green':False},
                 second_signal_networks={'red':False,'green':True})
    step_cursor=d(1,4,[condition('C','>',0),condition('J','=',0),compare],[output('R',1)])
    seed_cursor=d(2,4,[condition('J','>',0)],
                  [output('R',copy=True,red=True,green=False)])
    normal_cursor=d(3,4,[condition('C','=',0),condition('J','=',0),condition('E','<=',2),condition('E','>=',-2)],
                    [output('R',copy=True,red=True,green=False)])
    normal_value=a(2,3,'T','+',0,'R')
    bp.connect(*transport_endpoint,normal_value,1)
    wire(normal_value,3,normal_cursor,1);wire(key_mul,3,seed_cursor,1)
    for e in (keep_cursor,step_cursor):wire(keep_cursor,3,e,1)
    for e in (step_cursor,seed_cursor,normal_cursor):wire(e,3,keep_cursor,3)
    local_green=(keep_cursor,2)
    for e in (step_cursor,seed_cursor,normal_cursor):bp.connect(*local_green,e,2)
    wire(diff,4,keep_cursor,2);wire(keep_timer,4,keep_cursor,2);wire(sub_timer,4,keep_cursor,2);wire(seed_timer,4,keep_cursor,2);wire(jump_hi,4,keep_cursor,2);wire(target,4,keep_cursor,2)
    early_hi=d(0,5,[condition('E','>',2,green=False)],[output('black',1)])
    early_lo=d(1,5,[condition('E','<',-2,green=False)],[output('black',1)])
    wire(diff,3,early_hi,1);wire(diff,3,early_lo,1)
    wire(early_hi,3,busy,3);wire(early_lo,3,busy,3)
    bridge=d(2,5,[condition('J','>',0,green=False)],[output('black',1)])
    bp.connect(*jump,bridge,1);wire(bridge,3,busy,3)
    for col,op,value in [(0,'>',2),(1,'<',-2)]:
        pending=d(col,6,[condition('E',op,value),condition('J','=',0),condition('C','=',0)],[output('R',copy=True,red=True,green=False)])
        wire(keep_cursor,3,pending,1);bp.connect(*local_green,pending,2);wire(pending,3,keep_cursor,3)
    publish_r=a(0,7,'R','+',0,'R')
    publish_busy=a(1,7,'black','+',0,'black')
    wire(keep_cursor,3,publish_r,1);wire(busy,3,publish_busy,1)
    return dict(video_endpoint=(publish_r,3),busy_endpoint=(publish_busy,3),
                jump_endpoint=jump,transport_input=original_transport_endpoint,entities=created,
                keyframe_ticks=keyframe_ticks,flush_ticks=flush_ticks,
                countdown_ticks=budget,busy_signal='black',video_signal='R',
                normal_cursor_delay_ticks=5 if original_transport_endpoint[1] in (2,4) else 4)
