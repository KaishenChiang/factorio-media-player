"""Original monochrome temporal packing and lamp player."""
import math
import subprocess
import numpy as np
from .blueprint import Blueprint, Grid, sig, signed32, condition, output, add_clock

def extract_gray(media, start, duration, width=32, height=24, fps=15):
    args = ["ffmpeg", "-v", "error", "-threads", "2", "-ss", str(start), "-i", str(media),
            "-t", str(duration), "-vf", f"fps={fps},scale={width}:{height}:flags=area,format=gray",
            "-f", "rawvideo", "-pix_fmt", "gray", "-"]
    result = subprocess.run(args, check=True, capture_output=True)
    gray = np.frombuffer(result.stdout, np.uint8).reshape(-1, height, width)
    return gray


def extract_frames(media, start, duration, width=32, height=24, fps=15):
    gray = extract_gray(media, start, duration, width, height, fps)
    return (gray >= 128).astype(np.uint8)

def pack_frames(frames):
    packed = []
    for start in range(0, len(frames), 32):
        words = np.zeros(frames.shape[1:], dtype=np.uint32)
        for bit, frame in enumerate(frames[start:start+32]):
            words |= frame.astype(np.uint32) << bit
        packed.append(words.view(np.int32))
    return np.array(packed)

def build_video(frames, fps=15, label="Video mechanism sample"):
    count, height, width = frames.shape
    if width > 36 or 60 % fps:
        raise ValueError("Stage-one encoder supports width <=36 and integer tick frame rates")
    bp = Blueprint(label, "Stage 1. Connect power. Enable PLAY. Disable to reset. Video only.")
    add_clock(bp, 60//fps)
    packed = pack_frames(frames)
    grid = Grid(top=math.ceil((height+8)/16)*16, columns=40, bp=bp)
    lamps = []
    row_outputs = []
    from .blueprint import PIXEL_NAMES
    for y in range(height):
        row_lamps = []
        for x in range(width):
            number = bp.add("small-lamp", x+2*(x//14)+.5, y+.5,
                            control_behavior={"circuit_enabled": True,
                                              "circuit_condition": {"first_signal": sig(PIXEL_NAMES[x]), "comparator": ">", "constant": 0}},
                            always_on=True)
            row_lamps.append(number)
            if x:
                bp.connect(row_lamps[-2],1,number,1)
        lamps.append(row_lamps)
    for y,row_lamps in enumerate(lamps):
        readers = []
        for page, words in enumerate(packed):
            x0,y0 = grid.next()
            end = min((page+1)*32,count)
            conditions = [condition("F", ">=", page*32+1), condition("F", "<=", end), condition("P", ">", 0), condition("T", ">=", 4)]
            values = [output(PIXEL_NAMES[x], int(words[y,x])) for x in range(width) if words[y,x] != 0]
            # An all-zero page can be omitted without losing clear-to-black semantics.
            if not values:
                continue
            reader = bp.decider(x0,y0,conditions,values,f"ROW {y} PAGE {page}")
            bp.bus(reader)
            if readers:
                bp.route(readers[-1],3,reader,3)
            readers.append(reader)
        x0,y0 = grid.next()
        shift = bp.arithmetic(x0,y0,"each",">>","S","each",second_green=True,description=f"ROW {y} - temporal bit")
        bp.bus(shift)
        if readers:
            bp.route(readers[-1],3,shift,1)
        x0,y0 = grid.next()
        mask = bp.arithmetic(x0,y0,"each","AND",1,"each",description=f"ROW {y} - unsigned mask")
        bp.route(shift,3,mask,1)
        bp.route(mask,3,row_lamps[-1],1)
        row_outputs.append(mask)
    bp.metadata.update(kind="video", width=width,height=height,fps=fps,frame_count=count,
                       frames=frames.tolist(),lamps=lamps,row_outputs=row_outputs,
                       duration_ticks=count*(60//fps),pipeline_latency_ticks=6)
    bp.finalize_power()
    return bp

def diagnostic_frames(width=16,height=12,count=70):
    data=np.zeros((count,height,width),dtype=np.uint8)
    for f in range(count):
        if f < 8:
            data[f]=f%2
        elif f < 20:
            data[f,:,f%width]=1
        else:
            yy,xx=np.indices((height,width))
            data[f]=((xx//2+yy//2+f//3)%2).astype(np.uint8)
        for bit in range(min(7,width)):
            data[f,0,bit]=(f>>bit)&1
    return data

def build_color_test():
    palette=[0xff0000,0x00ff00,0x0000ff,0xffffff,0x000000,0x404040,0x808080,0xc0c0c0,
             0xffff00,0x00ffff,0xff00ff,0xff8000,0x8000ff,0x0080ff,0x80ff00,0xff0080]
    frames=np.array([np.roll(palette,i).reshape(4,4) for i in range(8)],dtype=np.int32)
    bp=Blueprint('05 - RGB and grayscale test','Stage 1. Color test, 4 seconds. Connect power and enable PLAY.')
    add_clock(bp,30)
    names='0123456789ABCDEF'
    lamps=[]
    for y in range(4):
        row=[]
        for x in range(4):
            name=names[y*4+x]
            lamp=bp.add('small-lamp',x+.5,y+.5,always_on=True,
                        control_behavior={'use_colors':True,'color_mode':2,'rgb_signal':sig(name),
                                          'circuit_enabled':True,'circuit_condition':{'first_signal':sig(name),'comparator':'>','constant':0}})
            row.append(lamp)
        lamps.append(row)
    flat=[v for row in lamps for v in row]
    for a,b in zip(flat,flat[1:]):bp.route(a,1,b,1)
    grid=Grid(top=16,columns=10,bp=bp)
    previous=flat[-1]
    connector=1
    for i,frame in enumerate(frames):
        x,y=grid.next()
        reader=bp.decider(x,y,[condition('T','>=',i*30+1),condition('T','<',(i+1)*30+1),condition('P','>',0)],
                          [output(names[k],int(v)) for k,v in enumerate(frame.flat) if v],f'COLOR FRAME {i}')
        bp.bus(reader)
        bp.route(previous,connector,reader,3)
        previous,connector=reader,3
    bp.metadata.update(kind='video',color_test=True,width=4,height=4,fps=2,frame_count=8,
                       frames=frames.tolist(),lamps=lamps,duration_ticks=240,pipeline_latency_ticks=1)
    bp.finalize_power()
    return bp
