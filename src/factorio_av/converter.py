"""Local media to native blueprint TXT with selectable resolution and color depth."""
from pathlib import Path
import argparse
import hashlib
import json
import math
import os
import shutil
import numpy as np
from .converter_profile import PROFILE, PROFILE_SHA, RESOLUTIONS, VIDEO_ENCODINGS, process_picture, video_encoding
from .media_input import probe, decode, compatible_contents
from .rectangular_player import build_player
from .product import NAME
from .audio_options import (AUDIO_QUALITIES, AUDIO_DEVICES, DEFAULT_AUDIO_QUALITY,
                            DEFAULT_AUDIO_DEVICE, validate_audio_options)


def write_json_atomic(path, value):
    path = Path(path)
    temporary = path.with_name(path.name + '.tmp')
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding='utf-8')
    os.replace(temporary, path)

def prepare(input_file, content='av', resolution='160x90', output_dir=None, *, color=None,
            audio_quality=DEFAULT_AUDIO_QUALITY, audio_device=DEFAULT_AUDIO_DEVICE,
            audio_cache_root=None, legacy_audio_cache_roots=(), _window=None, log=print):
    validate_audio_options(audio_quality, audio_device)
    if content not in ('av', 'video', 'audio') or resolution not in RESOLUTIONS:
        raise ValueError('输出内容或分辨率不受支持。')
    color, video_profile = video_encoding(color)
    video_deadband = video_profile['temporal_deadband']
    info = probe(input_file)
    if content not in compatible_contents(info):
        raise ValueError('输入不包含所选输出需要的视频或音频流。')
    folder = Path(output_dir or Path(input_file).with_name(Path(input_file).stem + '_factouh')).resolve()
    folder.mkdir(parents=True, exist_ok=True)
    output_root = folder
    source_hash = hashlib.sha256()
    with Path(input_file).open('rb') as source_stream:
        for data in iter(lambda: source_stream.read(8 * 1024 * 1024), b''):
            source_hash.update(data)
    # Refuse accidental replacement of a result belonging to a different source.
    request = dict(input=str(Path(input_file).resolve()), source_sha256=source_hash.hexdigest(), content=content, resolution=resolution, color=color,
                   audio_quality=audio_quality if content != 'video' else None,
                   audio_device=audio_device if content != 'video' else None,
                   window=_window, profile=PROFILE_SHA)
    request = json.loads(json.dumps(request))
    request_path = folder / 'request.json'
    if request_path.exists() and json.loads(request_path.read_text(encoding='utf-8')) != request:
        # Preserve existing artifacts while allowing ordinary parameter changes
        # under one chosen output root. Shared audio cache stays independent of
        # resolution and color.
        request_key = hashlib.sha256(json.dumps(request, sort_keys=True).encode()).hexdigest()[:16]
        folder = output_root / ('conversion_' + request_key)
        folder.mkdir(parents=True, exist_ok=True)
        request_path = folder / 'request.json'
        if request_path.exists() and json.loads(request_path.read_text(encoding='utf-8')) != request:
            raise ValueError('转换子目录身份不匹配，请保留该目录并选择其它输出位置。')
        log('已有结果保留，新参数结果写入 ' + str(folder))
    write_json_atomic(request_path, request)
    log('探测并解码媒体')
    source, audio, count, media = decode(info, content, RESOLUTIONS[resolution], folder / 'decoded', window=_window)
    width, height = RESOLUTIONS[resolution] if source is not None else (0, 0)
    frames = np.lib.format.open_memmap(folder / 'picture.npy', mode='w+', dtype=np.uint8, shape=(count, height, width, 3))
    if source is not None:
        log('应用固定J3图像处理')
        for start in range(0, len(source), 60):
            # The audio stream can round the output grid up by one 30-FPS
            # frame. Bound the destination to the actual source slice before
            # assigning, then hold the final decoded frame below.
            end = min(start + 60, len(source))
            frames[start:end] = process_picture(source[start:end])
        if count > len(source):
            frames[len(source):] = frames[len(source)-1]
    frames.flush()
    if audio is not None:
        np.save(folder / 'audio_pcm.npy', audio)
    from .resource_risk import assess_resources, estimate_video_resources
    early_risk=estimate_video_resources(frames,color=color,deadband=video_deadband) if height else None
    if early_risk and early_risk['level']=='warning':
        recommendations=[]
        color_comparisons=[]
        size_order=list(RESOLUTIONS)
        current_index=size_order.index(resolution)
        if current_index+1<len(size_order):
            lower=size_order[current_index+1]
            lower_width,lower_height=RESOLUTIONS[lower]
            ratio=(lower_width*lower_height)/(width*height)
            recommendations.append(dict(resolution=lower,color=color,estimated_pixel_ratio=ratio,scope='Lamp count follows this ratio. ROM bytes need a new content-specific estimate.'))
        alternative_color={'rgb555':'rgb444', 'rgb444':'rgb333'}.get(color)
        if alternative_color:
            alternative_profile=VIDEO_ENCODINGS[alternative_color]
            alternative=estimate_video_resources(frames,color=alternative_color,deadband=alternative_profile['temporal_deadband'])
            current_json=early_risk['metrics']['uncompressed_json_bytes']
            alternative_json=alternative['metrics']['uncompressed_json_bytes']
            reduction=1-alternative_json/current_json if current_json else 0
            color_comparisons.append(dict(color=alternative_color,temporal_deadband=alternative_profile['temporal_deadband'],estimated_txt_bytes=alternative['metrics']['txt_bytes'],estimated_json_bytes=alternative_json,estimated_rom_output_items=alternative['metrics']['rom_output_items'],estimated_json_reduction_ratio=reduction))
            if reduction>0:
                recommendations.append(dict(resolution=resolution,color=alternative_color,temporal_deadband=alternative_profile['temporal_deadband'],estimated_txt_bytes=alternative['metrics']['txt_bytes'],estimated_json_bytes=alternative_json,scope='Content-specific ROM item count with estimated serialized bytes.'))
        early_risk['recommendations']=recommendations
        early_risk['color_comparisons']=color_comparisons
        if recommendations:
            messages=[]
            for item in recommendations:
                if item.get('estimated_json_bytes'):
                    messages.append(f"可试{item['resolution']} / {item['color'].upper()}一档时间保持，所选片段的粗估TXT {item['estimated_txt_bytes']/1_000_000:.1f} MB、JSON {item['estimated_json_bytes']/1_000_000:.0f} MB。")
                else:
                    messages.append(f"可先试{item['resolution']}，灯阵像素数约为当前的{item['estimated_pixel_ratio']:.0%}。ROM字节数仍需重新估算。")
            log('容量建议（保留用户选择，不自动降档）\n'+'\n'.join(messages))
        if color_comparisons and not any(item.get('color')==alternative_color for item in recommendations):
            item=color_comparisons[0]
            log(f"已比较{item['color'].upper()}档。按所选片段的输出项估算，JSON约变化{item['estimated_json_reduction_ratio']:+.1%}，未建议将其作为容量优化。")
    video_rom=early_risk['video_rom_readers'] if early_risk else 0
    if early_risk and early_risk['message']:log('生成前画面部分预估，不含音频，文件体积尚未生成\n'+early_risk['message'])
    report = dict(profile=PROFILE['version'], profile_sha256=PROFILE_SHA, content=content, resolution=[width,height], fps=30, sound_setting=176, video_encoding=dict(color=color,delta=True,temporal_deadband=video_deadband), media_ticks=count*2, warmup_ticks=16, tail_ticks=30, duration_ticks=count*2+46, video_rom_readers=video_rom, lamps=width*height, media=media, cold_fit_required=audio is not None, quality_verified_on_arbitrary_media=False, video_preflight_risk=early_risk, estimate_note='ROM output-item count is exact for the decoded J3 frames and selected encoding. TXT/JSON byte counts and import resources are estimates until serialization and client import.')
    report['audio_options'] = dict(quality=audio_quality, device=audio_device)
    report['audio_cache_root'] = str(Path(audio_cache_root) if audio_cache_root else output_root / 'shared_audio_cache')
    report['legacy_audio_cache_roots'] = [str(Path(path)) for path in legacy_audio_cache_roots]
    write_json_atomic(folder / 'prepared.json', report)
    log(f'准备完成，{count}帧，{count/30:.3f}秒，画面ROM {video_rom}个')
    if video_rom > 200000:
        log('长片会生成大量电路与平台基础，实际UPS需要实测。将保持所选分辨率，不自动降画质。')
    return folder, frames, audio, report

def finish(folder, frames, audio, report, *, color=None, audio_quality=None, audio_device=None, log=print):
    folder = Path(folder)
    color, video_profile = video_encoding(color or report.get('video_encoding', {}).get('color'))
    video_deadband = video_profile['temporal_deadband']
    ticks = report['duration_ticks']
    selected_audio = report.get('audio_options', {})
    audio_quality = audio_quality or selected_audio.get('quality', DEFAULT_AUDIO_QUALITY)
    audio_device = audio_device or selected_audio.get('device', DEFAULT_AUDIO_DEVICE)
    validate_audio_options(audio_quality, audio_device)
    preflight = dict(omitted=True)
    if audio is None:
        values, lanes, audio_report = np.empty((ticks, 0), np.int16), [], dict(omitted=True)
    else:
        from .release_audio import fit_release_audio
        values, lanes, tracks, audio_report, preflight = fit_release_audio(
            audio, report['media_ticks'], folder, quality=audio_quality, device=audio_device,
            cache_root=report.get('audio_cache_root'),
            legacy_cache_roots=report.get('legacy_audio_cache_roots', ()), log=log)
        (folder / 'tracks.json').write_text(json.dumps(tracks), encoding='utf-8')
        (folder / 'lanes.json').write_text(json.dumps(lanes), encoding='utf-8')
    (folder / 'audio_report.json').write_text(json.dumps(audio_report, ensure_ascii=False, indent=2), encoding='utf-8')
    log('生成原版电路与蓝图TXT')
    result = build_player(frames, values, lanes, folder / 'player', name=f'{NAME} J3 K3 176 {color.upper()}', color=color, delta=True, deadband=video_deadband)
    shutil.copyfile(result / 'blueprint.txt', folder / 'blueprint.tmp.txt')
    os.replace(folder / 'blueprint.tmp.txt', folder / 'blueprint.txt')
    from .resource_risk import report_for_folder
    risk=report_for_folder(result)
    recommendations=(report.get('video_preflight_risk') or {}).get('recommendations',[])
    if recommendations:
        risk['recommendations']=recommendations
        risk['message']=(risk.get('message','')+'\n预估建议已在准备阶段按所选片段计算或标注。').strip()
        (result/'resource_risk.json').write_text(json.dumps(risk,ensure_ascii=False,indent=2),encoding='utf-8')
    if risk['message']:log(risk['message'])
    summary = dict(**report, audio=audio_report, audio_preflight=preflight, blueprint=str(folder/'blueprint.txt'), native_test_completed=False,encoding=dict(color=color,delta=True,deadband=video_deadband,temporal_hold='one code step against the last displayed frame' if video_deadband else 'exact changes after selected color quantization'),resource_risk=risk)
    write_json_atomic(folder / 'result.json', summary)
    log('已生成 ' + str(folder/'blueprint.txt'))
    return folder

def convert(input_file, content='av', resolution='160x90', output_dir=None, *, color=None,
            audio_quality=DEFAULT_AUDIO_QUALITY, audio_device=DEFAULT_AUDIO_DEVICE,
            audio_cache_root=None, legacy_audio_cache_roots=(), _window=None, log=print):
    folder, frames, audio, report = prepare(input_file, content, resolution, output_dir, color=color,
        audio_quality=audio_quality, audio_device=audio_device, audio_cache_root=audio_cache_root,
        legacy_audio_cache_roots=legacy_audio_cache_roots, _window=_window, log=log)
    return finish(folder, frames, audio, report, color=color, log=log)

def main():
    parser = argparse.ArgumentParser(description='本地视频/音频转原版异星工厂蓝图TXT。30FPS，J3＋两档K3／176。')
    parser.add_argument('input', nargs='?', help='视频或音频文件，最长300秒。省略时打开本地界面。')
    parser.add_argument('--content', choices=('av', 'audio', 'video'), default='av', help='影音/纯音频/纯画面')
    parser.add_argument('--resolution', choices=RESOLUTIONS, default='160x90')
    parser.add_argument('--color', choices=tuple(PROFILE['video_encodings']), default=PROFILE['default_video_color'], help='RGB555、RGB444或低数据量RGB333（渐变可能有色带）')
    parser.add_argument('--audio-quality', choices=AUDIO_QUALITIES, default=DEFAULT_AUDIO_QUALITY, help='high高质量；fast为此前有可闻噪声的快速K3')
    parser.add_argument('--audio-device', choices=AUDIO_DEVICES, default=DEFAULT_AUDIO_DEVICE, help='cuda使用NVIDIA GPU加速（默认）；cpu仅使用CPU。GPU环境不可用时请改选cpu。CPU始终参与准备与导出。')
    parser.add_argument('--output', type=Path, help='输出目录，用于保存结果及断点缓存')
    args = parser.parse_args()
    if args.input is None:
        from .converter_gui import launch
        return launch()
    try:
        convert(args.input, args.content, args.resolution, args.output, color=args.color,
                audio_quality=args.audio_quality, audio_device=args.audio_device)
    except (ValueError, OSError, RuntimeError) as exc:
        parser.exit(1, str(exc) + '\n')

if __name__ == '__main__':
    main()
