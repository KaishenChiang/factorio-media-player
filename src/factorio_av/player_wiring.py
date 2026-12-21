"""Orthogonal native wiring with isolated networks and disk-backed ROM payloads."""
import math
from collections import defaultdict
from .streaming_blueprint import StreamingBlueprint
from .compact_audio import tile_rectangle
from .compact_audio import Networks
from .player import arith

class PlayerBlueprint(StreamingBlueprint):
    def __init__(self,*args,**kwargs):
        super().__init__(*args,**kwargs)
        self.control_endpoints=[]
        self.occupied=set()
        self.relays={}
        self.regions=[]

    def bus(self,entity,connector=2):
        self.control_endpoints.append((entity,connector))

    def add(self,name,x,y,**fields):
        number=super().add(name,x,y,**fields)
        # Some helpers rotate horizontal combinators immediately after add.
        return number

    def reindex(self):
        self.occupied=set()
        for e in self.entities.values():
            a,b,c,d=tile_rectangle(e)
            cells={(x,y)for x in range(a,c)for y in range(b,d)}
            if cells & self.occupied:raise ValueError(f"Entity overlap at {e['position']}")
            self.occupied |= cells

    def relay(self,x,y,color,token):
        key=(x,y)
        port=1 if color=='red' else 2
        if key in self.relays:
            entry=self.relays[key]
            if entry.get(color)in(None,token):
                entry[color]=token
                return entry['entity'],port
            return None
        integral=abs(x-round(x))<1e-8
        halfx=1 if integral else .5
        cells={(i,j)for i in range(round(x-halfx),round(x+halfx))for j in range(round(y-.5),round(y+.5))}
        if cells & self.occupied:return None
        if integral:number=arith(self,x,y,0,'+',0,'0',green=False)
        else:number=self.constant(x,y,{},'Orthogonal wire relay')
        self.occupied |= cells
        self.relays[key]={'entity':number,color:token}
        return number,port

    def position(self,endpoint):
        p=self.entities[endpoint[0]]['position']
        return p['x'],p['y']

    def line(self,start,end,color,token):
        x,y=self.position(start);tx,ty=self.position(end)
        if x!=tx and y!=ty:raise ValueError(('Nonorthogonal route',start,end,(x,y),(tx,ty)))
        previous=start
        horizontal=y==ty
        value=x if horizontal else y
        target=tx if horizontal else ty
        sign=1 if target>=value else -1
        while abs(target-value)>8:
            options=[]
            if horizontal:
                # Constant relays are centered on half tiles.
                options=[math.floor(value+sign*step)+.5 for step in range(7,1,-1)]
            else:
                options=[value+sign*step for step in range(7,1,-1)]
            selected=None
            for v in options:
                key=(v,y)if horizontal else(x,v)
                entry=self.relays.get(key)
                if entry and entry.get(color)in(None,token)and 0<(v-value)*sign<=8:
                    selected=self.relay(*key,color,token);value=v;break
            for v in options:
                if selected is not None:break
                if not 0<(v-value)*sign<=8:continue
                candidate=self.relay(v,y,color,token)if horizontal else self.relay(x,v,color,token)
                if candidate is not None:
                    selected=candidate;value=v;break
            if selected is None:raise ValueError(('No free straight relay position',color,token,(x,y),(tx,ty),value))
            self.connect(*previous,*selected);previous=selected
        self.connect(*previous,*end)

    def point(self,x,y,color,token):
        # A previously routed half-tile relay may share the same tile footprint
        # as this integral tap. Reuse it when it belongs to the same circuit.
        for (rx,ry),entry in self.relays.items():
            if abs(ry-y)<=1e-8 and abs(rx-x)<=.5 and entry.get(color) in (None,token):
                return entry['entity'],1 if color=='red' else 2
        result=self.relay(x,y,color,token)
        if result is None:raise ValueError(('Occupied wiring bend',x,y,color,token))
        return result

    def region(self,x0,x1,y0,y1,service_x,top_y):
        self.regions.append((x0,x1,y0,y1,service_x,top_y))

    def control_bus(self,spine_y):
        grouped=defaultdict(list)
        for ep in sorted(set(self.control_endpoints), key=lambda item: (self.position(item)[1], self.position(item)[0], item[0], item[1])):
            x,y=self.position(ep)
            found=next((i for i,r in enumerate(self.regions)if r[0]<=x<=r[1] and r[2]<=y<=r[3]),None)
            if found is None:raise ValueError(('No control wiring region',ep,(x,y)))
            grouped[found].append(ep)
        trunk_x=getattr(self,'control_trunk_x',-260)
        trunk=[]
        for index,points in grouped.items():
            _,_,_,_,sx,ty=self.regions[index]
            top=self.point(sx,ty,'green','control');anchors=[top]
            service_x=self.position(top)[0]
            for ep in points:
                x,y=self.position(ep)
                target=ep if x==service_x else self.point(service_x,y,'green','control')
                self.line(ep,target,'green','control');anchors.append(target)
            ordered=sorted(set(anchors),key=lambda ep:self.position(ep)[1])
            for a,b in zip(ordered,ordered[1:]):self.line(a,b,'green','control')
            main=self.point(trunk_x,ty,'green','control');trunk.append(main)
            self.line(top,main,'green','control')
        ordered=sorted(set(trunk),key=lambda ep:self.position(ep)[1])
        for a,b in zip(ordered,ordered[1:]):self.line(a,b,'green','control')
        if hasattr(self,'ui_button_endpoint'):
            x,_=self.position(self.ui_button_endpoint)
            anchor=self.point(x,spine_y,'green','control')
            # Native constant-combinator wire reach is nine tiles. A direct
            # vertical lead keeps relay entities out of the visible controls.
            self.connect(*self.ui_button_endpoint,*anchor)
            main=self.point(trunk_x,spine_y,'green','control')
            self.line(anchor,main,'green','control')

    def normalize_wires(self):
        original=self.data['wires'];nets=Networks(original);members=defaultdict(set)
        for a,ap,b,bp in original:
            for ep in [(a,ap),(b,bp)]:members[nets.root(ep)].add(ep)
        self.data['wires']=[];self._wires=set()
        def straight(a,b,color,token,ports):
            x,y=self.position(a);tx,ty=self.position(b)
            middle=[ep for ep in ports if (self.position(ep)[1]==y==ty and min(x,tx)<=self.position(ep)[0]<=max(x,tx))or(self.position(ep)[0]==x==tx and min(y,ty)<=self.position(ep)[1]<=max(y,ty))]
            axis=0 if y==ty else 1;direction=1 if self.position(b)[axis]>=self.position(a)[axis]else -1
            ordered=sorted(set([a,b]+middle),key=lambda ep:direction*self.position(ep)[axis])
            for left,right in zip(ordered,ordered[1:]):self.line(left,right,color,token)
        for a,ap,b,bport in original:
            start,end=(a,ap),(b,bport);x,y=self.position(start);tx,ty=self.position(end)
            if (x==tx or y==ty)and math.dist((x,y),(tx,ty))<=9:
                self.connect(*start,*end);continue
            root=nets.root(start);ports=members[root];color='red'if ap in(1,3)else'green';token=('existing',root)
            if x==tx or y==ty:straight(start,end,color,token,ports);continue
            done=False
            for bx,by in [(x,ty),(tx,y)]:
                bend=next((ep for ep in ports if self.position(ep)==(bx,by)),None)
                if bend is None:bend=self.relay(bx,by,color,token)
                if bend is not None:
                    straight(start,bend,color,token,ports);straight(bend,end,color,token,ports);done=True;break
            if not done:raise ValueError(('Unable to straighten existing wire',start,end))
