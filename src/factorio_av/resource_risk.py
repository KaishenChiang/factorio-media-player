"""Advisory blueprint import budgets calibrated on local vanilla tests.

These are product warning levels, never engine hard limits. File compression,
ROM payload, hardware, other applications, GUI import, and sound/rendering all
change observed behavior. Warnings never lower quality or block conversion.
"""
from __future__ import annotations
import ctypes,json
from pathlib import Path
import tempfile

MB=1_000_000
ROM_WARNING_BYTES=100*MB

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
    level='warning' if numbers['txt_bytes']>ROM_WARNING_BYTES else 'normal'
    triggers=([dict(metric='txt_bytes',value=numbers['txt_bytes'],threshold=ROM_WARNING_BYTES)]
              if level=='warning' else [])
    raw=numbers['uncompressed_json_bytes']
    # 13s local clean-import peaks were about 0.3--0.5GB + 4--6x raw
    # JSON. Widen the upper envelope and label the long-file extrapolation.
    projected=[int(500*MB+4*raw),int(500*MB+8*raw)] if raw else None
    memory_warning=False
    if available_bytes is not None and projected and projected[1]>.6*available_bytes:
        memory_warning=True
    sentences=[]
    if level!='normal':
        sentences.append(f"蓝图TXT约 {numbers['txt_bytes']/MB:.1f} MB，超过100 MB提示线。复制和游戏导入可能明显卡顿，但仍可能成功导入并播放。")
        if memory_warning:sentences.append('本机当前可用内存偏少，实际导入等待可能更长。')
        sentences.append('该提示不是游戏限制，也不代表一定会导入失败。转换器不会自动降低画质。')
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


def estimate_video_file(info, resolution, *, color='rgb555', sample_seconds=2.0):
    """Quick, content-aware ROM estimate from three short, separated samples.

    This is deliberately a preflight estimate. It decodes at most six seconds
    of video, applies the production J3 processing, then scales sampled ROM
    output by duration. The final size still depends on the complete footage.
    """
    import numpy as np
    from .converter_profile import RESOLUTIONS, process_picture, video_encoding
    from .media_input import decode

    if isinstance(resolution, str):
        try:
            resolution = RESOLUTIONS[resolution]
        except KeyError as exc:
            raise ValueError('不支持的预估分辨率：' + resolution) from exc
    elif (not isinstance(resolution, (tuple, list)) or len(resolution) != 2
          or any(not isinstance(value, int) for value in resolution)):
        raise ValueError('ROM预估分辨率必须是支持的选项或宽高整数对。')
    else:
        resolution = tuple(resolution)

    duration = float(info.duration)
    if duration <= sample_seconds * 3:
        windows = [(0.0, duration)]
    else:
        span = sample_seconds
        windows = [(0.0, span), ((duration - span) / 2, span), (duration - span, span)]
    chunks = []
    decoded_seconds = 0.0
    with tempfile.TemporaryDirectory(prefix='fmp-rom-preflight-') as temporary:
        for index, window in enumerate(windows):
            raw, _, count, _ = decode(info, 'video', resolution,
                Path(temporary) / str(index), window=window)
            if raw is None or not count:
                continue
            try:
                chunks.append(process_picture(raw))
                decoded_seconds += len(raw) / 30.0
            finally:
                # FFmpeg frames are returned as a read-only memmap. Windows
                # cannot remove its backing source.rgb until that handle closes.
                mapping = getattr(raw, '_mmap', None)
                if mapping is not None:
                    mapping.close()
    if not chunks or decoded_seconds <= 0:
        raise ValueError('无法抽取视频画面进行ROM预估。')
    frames = np.concatenate(chunks, axis=0)
    _, profile = video_encoding(color)
    sampled = estimate_video_resources(frames, color=color,
                                       deadband=profile['temporal_deadband'])
    values = dict(sampled['metrics'])
    scale = max(1.0, duration / decoded_seconds)
    values['rom_output_items'] = int(round(values['rom_output_items'] * scale))
    values['txt_bytes'] = int(round(values['txt_bytes'] * scale))
    values['uncompressed_json_bytes'] = int(round(values['uncompressed_json_bytes'] * scale))
    values['entities'] = int(round(values['entities'] * scale))
    risk = assess_resources(values, available_bytes=available_memory_bytes())
    risk.update(estimated=True, sampled=True, sample_seconds=decoded_seconds,
                duration_seconds=duration, video_only=True, audio_excluded=True,
                color=color, estimate_method='three distributed samples scaled by duration')
    risk['message'] = ''
    return risk
