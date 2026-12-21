"""Advisory blueprint import budgets calibrated on local vanilla tests.

These are product warning levels, never engine hard limits. File compression,
ROM payload, hardware, other applications, GUI import, and sound/rendering all
change observed behavior. Warnings never lower quality or block conversion.
"""
from __future__ import annotations
import ctypes,json
from pathlib import Path

MB=1_000_000
TIERS=(
 ('notice',dict(txt_bytes=10*MB,uncompressed_json_bytes=128*MB,entities=25_000)),
 ('high',dict(txt_bytes=50*MB,uncompressed_json_bytes=512*MB,entities=100_000)),
 ('very_high',dict(txt_bytes=100*MB,uncompressed_json_bytes=1024*MB,entities=250_000)),
)

def available_memory_bytes():
    class Status(ctypes.Structure):
        _fields_=[('length',ctypes.c_ulong),('load',ctypes.c_ulong)]+[(n,ctypes.c_ulonglong) for n in ['total_phys','available_phys','total_page','available_page','total_virtual','available_virtual','extended']]
    try:
        status=Status();status.length=ctypes.sizeof(status)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):return int(status.available_phys)
    except (AttributeError,OSError):pass
    return None

def assess_resources(metrics,*,available_bytes=None):
    numbers={k:int(metrics.get(k,0)) for k in ['txt_bytes','uncompressed_json_bytes','entities','wires','rom_output_items']}
    level='normal';triggers=[]
    for tier,limits in TIERS:
        hit=[dict(metric=k,value=numbers[k],threshold=v) for k,v in limits.items() if numbers[k]>=v]
        if hit:level=tier;triggers=hit
    raw=numbers['uncompressed_json_bytes']
    # 13s local clean-import peaks were about 0.3--0.5GB + 4--6x raw
    # JSON. Widen the upper envelope and label the long-file extrapolation.
    projected=[int(500*MB+4*raw),int(500*MB+8*raw)] if raw else None
    memory_warning=False
    if available_bytes is not None and projected and projected[1]>.6*available_bytes:
        memory_warning=True
        if level in ('normal','notice'):level='high'
    sentences=[]
    if level!='normal':
        if numbers['txt_bytes']>=10*MB:sentences.append(f"蓝图TXT {numbers['txt_bytes']/MB:.1f} MB，打开、全选、复制和粘贴可能卡顿。")
        if raw:sentences.append(f"解压后JSON {raw/MB:.0f} MB，游戏导入还需解析与临时内存。")
        if numbers['entities']:sentences.append(f"包含{numbers['entities']:,}个实体，建造、存档与播放性能需要独立验证。")
        if level in ('high','very_high'):sentences.append('属于高风险大型蓝图，可能长时间无响应，内存不足时可能导入失败。')
        if projected:sentences.append(f"导入进程峰值粗估{projected[0]/1e9:.1f}—{projected[1]/1e9:.1f} GB，按本机短片经验外推，并非内存保证。")
        if memory_warning:sentences.append('当前可用物理内存相对估计导入需求偏少，风险升高。')
        sentences.append('建议关闭不需要的应用并先保存游戏。转换器不会自动降低画质或阻止生成。')
    return dict(level=level,metrics=numbers,triggers=triggers,available_memory_bytes=available_bytes,projected_import_peak_bytes=projected,memory_pressure_warning=memory_warning,message='\n'.join(sentences),engine_limit=False,thresholds_provisional=True,calibration='Factorio 2.1.25 / six 13-second headless samples, GUI clipboard and full-file limits unverified')

def report_for_folder(folder):
    folder=Path(folder);metrics=json.loads((folder/'serialization.json').read_text(encoding='utf-8'))
    result=assess_resources(metrics,available_bytes=available_memory_bytes())
    (folder/'resource_risk.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    return result


def estimate_video_resources(frames,*,color='rgb555',deadband=None):
    """Count selected packed-delta video items before fitting audio.

    Text/JSON bytes are rough serialization estimates, not generated sizes.
    Four-row grouping matches the production builder. Audio is excluded.
    """
    import math
    import numpy as np
    from .rectangular_player import encode_video
    from .converter_profile import video_encoding
    if deadband is None:
        _,profile=video_encoding(color)
        deadband=profile['temporal_deadband']
    n,height,width,_=frames.shape
    outputs=0;readers=0
    for y in range(0,height,4):
        rows=min(4,height-y)
        part=np.concatenate([np.zeros((8,rows,width,3),np.uint8),frames[:,y:y+rows],np.zeros((15,rows,width,3),np.uint8)])
        words,_,_=encode_video(part,color=color,delta=True,deadband=deadband)
        outputs+=int(np.count_nonzero(words));readers+=int(np.count_nonzero(np.any(words!=0,axis=(1,2))))
    metrics=dict(txt_bytes=outputs*12+readers*80,uncompressed_json_bytes=outputs*160+readers*700+width*height*200,entities=readers+width*height+math.ceil(height/4)*36+width+80,rom_output_items=outputs,wires=0)
    risk=assess_resources(metrics,available_bytes=available_memory_bytes())
    risk.update(estimated=True,video_only=True,audio_excluded=True,video_rom_readers=readers,color=color,temporal_deadband=deadband,description=f'{color.upper()} delta output-item counts are exact, bytes/entity overhead are provisional estimates before audio fitting')
    return risk
