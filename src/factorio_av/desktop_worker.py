"""File-protocol worker used by both the source GUI and local EXE."""
from dataclasses import asdict
import contextlib
import json
import os
from pathlib import Path
import shutil
import sys
import time
import traceback
from .desktop_progress import ProgressTracker, app_work_folder, desktop_work_folder, export_blueprint_txt
from .desktop_runtime import workspace_dir, configure_bundled_cuda_runtime


class ConversionCancelled(Exception):
    pass


class ProgressLog:
    """Keep verbose solver diagnostics on disk and expose occasional detail."""
    def __init__(self, stream, emit, cancel, tracker=None):
        self.stream, self.emit, self.cancel = stream, emit, cancel
        self.tracker = tracker
        self.pending = ''
        self.last_update = 0.

    def write(self, value):
        self.stream.write(value)
        self.pending += value
        lines = self.pending.split('\n')
        self.pending = lines.pop()[-2000:]
        for line in lines:
            if line.startswith(('Joint objective call ', 'Block fit ', 'Built stereo ', 'Spectral ', '音频并行调度')):
                if self.cancel.exists():
                    raise ConversionCancelled()
                now = time.monotonic()
                if now-self.last_update >= 1.:
                    progress = self.tracker.observe(line) if self.tracker else {}
                    self.emit('detail', message=line[:240], **progress)
                    self.last_update = now
        return len(value)

    def flush(self):
        self.stream.flush()


def environment_report():
    from .media_input import ffmpeg
    from .converter_audio import game_data
    from .cuda_audio import cuda_status
    from .audio_options import separator_python
    from .vocal_priority_target import _worker_identity
    report = dict(python=sys.executable, ffmpeg=None, game_data=None, cuda=None,
                  separator=None, errors=[])
    for name, action in [('ffmpeg', ffmpeg), ('game_data', game_data)]:
        try:
            report[name] = str(action())
        except (OSError, ValueError) as exc:
            report['errors'].append(str(exc))
    report['cuda'] = cuda_status()
    try:
        python = separator_python()
        info, _ = _worker_identity(python, 'htdemucs', 'auto')
        report['separator'] = dict(python=python, device=info['resolved_device'],
                                   available=True, model='htdemucs', version=info['version'])
    except (OSError, ValueError, RuntimeError) as exc:
        report['separator'] = dict(available=False, reason=str(exc))
    return report


def main(request_path):
    configure_bundled_cuda_runtime()
    request = json.loads(Path(request_path).read_text(encoding='utf-8-sig'))
    events_file = Path(request['events_file'])
    events_file.parent.mkdir(parents=True, exist_ok=True)
    log_file = Path(request['log_file'])
    cancel = Path(request['cancel_file'])
    tracker = ProgressTracker(request.get('audio_quality','high'),request.get('content','av'),clock=time.perf_counter)
    started = tracker.started
    language = request.get('language','zh')
    if language not in ('zh','en'):language='zh'
    with events_file.open('a', encoding='utf-8', buffering=1) as events, \
            log_file.open('a', encoding='utf-8', buffering=1) as logfile, \
            contextlib.redirect_stdout(logfile), contextlib.redirect_stderr(logfile):
        def emit(kind, **data):
            defaults = tracker.snapshot(tracker.stage,tracker.stage_fraction,tracker.overall)
            defaults.update(data)
            events.write(json.dumps(dict(kind=kind, elapsed_seconds=time.perf_counter()-started,
                                         log_file=str(log_file), language=language, **defaults), ensure_ascii=False) + '\n')
            events.flush()

        def log(message):
            if cancel.exists():
                raise ConversionCancelled()
            print(message, flush=True)
            warning = message.startswith(('生成前画面部分预估', '等待时间提醒', '容量建议'))
            emit('warning' if warning else 'progress', message=str(message), **tracker.observe(message))

        # Solver calls print independently of the public stage logger.
        sys.stdout = ProgressLog(logfile, emit, cancel, tracker)

        try:
            emit('started', message='正在检查本地环境')
            action = request.get('action', 'convert')
            if action == 'environment':
                emit('done', action=action, report=environment_report(), message='环境检测完成')
                return 0
            if action == 'probe':
                from .media_input import probe
                emit('done', action=action, report=asdict(probe(request['input_file'])), message='媒体探测完成')
                return 0
            if action == 'device_preflight':
                from .audio_options import probe_audio_device
                requested = request.get('audio_device', 'cuda')
                report = probe_audio_device(requested)
                emit('done', action=action, report=report,
                     message='GPU加速环境检查未通过' if not report['available'] else '音频计算设备检查完成')
                return 0
            if action == 'preflight':
                from .media_input import probe, compatible_contents
                info = probe(request['input_file'])
                content = request.get('content', 'av')
                if content not in compatible_contents(info):
                    raise ValueError('输入不包含所选输出需要的视频或音频流。')
                if content == 'audio':
                    risk = None
                else:
                    from .resource_risk import estimate_video_file
                    risk = estimate_video_file(info, request.get('resolution', '160x90'),
                                               color=request.get('color', 'rgb555'))
                emit('done', action=action, report=dict(media=asdict(info), risk=risk),
                     message='生成前风险预检完成')
                return 0
            if action != 'convert':
                raise ValueError('不支持的桌面任务。')
            from .converter import prepare, finish, write_json_atomic
            from .audio_options import DEFAULT_AUDIO_DEVICE, resolve_audio_device, separator_python
            from .converter_audio import game_data
            from .vocal_priority_target import _worker_identity
            content = request.get('content', 'av')
            quality = request.get('audio_quality', 'high')
            device = request.get('audio_device', DEFAULT_AUDIO_DEVICE)
            # Fail before a long video decode when a required audio dependency
            # is absent. No quality level is changed to make a request pass.
            if content != 'video':
                game_data()
                try:
                    execution = resolve_audio_device(device)
                except ValueError as exc:
                    emit('error', error_code='audio_device_unavailable',
                         requested_device=device, detail=str(exc), message=str(exc))
                    return 1
                emit('device', report=execution, message='拟合设备 ' + execution['backend'].upper())
            output = Path(request['output_dir']).expanduser().absolute()
            output.mkdir(parents=True, exist_ok=True)
            workspace = workspace_dir()
            work_output = app_work_folder(workspace, request['input_file'])
            work_output.mkdir(parents=True,exist_ok=True)
            free = shutil.disk_usage(output).free
            emit('progress', message=f'输出磁盘可用 {free/1e9:.1f} GB，开始解码并估算ROM')
            if free < 2_000_000_000:
                emit('warning', message='输出磁盘剩余不足2GB，长素材的画面、系数缓存和蓝图可能无法写入，请考虑更换目录。')
            # The same output root can serve independent parameter variants.
            # Serialize writes there so a second app instance cannot corrupt
            # prepared data or a final blueprint from an identical request.
            from .cache_lock import cache_lock
            with cache_lock(work_output / '.conversion.lock', log):
                folder, frames, audio, report = prepare(request['input_file'], content,
                    request.get('resolution', '160x90'), work_output, color=request.get('color', 'rgb555'),
                    audio_quality=quality, audio_device=device,
                    audio_cache_root=workspace / 'audio-cache',
                    legacy_audio_cache_roots=[desktop_work_folder(Path(request['input_file']).parent, request['input_file']) / 'shared_audio_cache'],
                    log=log)
                emit('prepared', report=report, message='画面准备完成，开始音频拟合或蓝图生成', **tracker.set_prepared(report))
                risk = report.get('video_preflight_risk') or {}
                if risk.get('level') not in (None, 'normal') and not request.get('risk_confirmed'):
                    continuation = Path(request['confirmation_file'])
                    emit('risk_gate', report=risk, confirmation_file=str(continuation),
                         message='生成前ROM风险确认')
                    while not continuation.exists():
                        if cancel.exists():
                            raise ConversionCancelled()
                        time.sleep(.15)
                import numpy as np
                if quality == 'high' and audio is not None and np.any(audio):
                    try:
                        worker = separator_python()
                        info, _ = _worker_identity(worker, 'htdemucs', device)
                        emit('progress', message='人声分离设备 ' + str(info['resolved_device']).upper())
                    except Exception as exc:
                        emit('warning', message='可选人声分离不可用，将继续使用高质量K3基线：' + str(exc))
                result = finish(folder, frames, audio, report, log=log)
            summary = json.loads((result / 'result.json').read_text(encoding='utf-8'))
            summary['desktop_conversion_seconds'] = time.perf_counter()-started
            exported = result / 'blueprint.txt'
            if request.get('export_txt'):
                emit('progress',message='正在保存蓝图TXT',**tracker.snapshot('txt_export',None,.997))
                exported = export_blueprint_txt(exported,request['input_file'],output,content=content,
                    resolution=request.get('resolution','160x90'),color=request.get('color','rgb555'),quality=quality)
                summary.update(blueprint=str(exported),work_folder=str(result),work_blueprint=str(result/'blueprint.txt'))
            write_json_atomic(result / 'result.json', summary)
            # Copy only this job's durable log. It contains local paths and is
            # explicitly private diagnostic material, never an upload action.
            logfile.flush()
            emit('done', action=action, folder=str(exported.parent), blueprint=str(exported),
                 report=summary, message='转换完成', **tracker.snapshot('done',1.,1.,message_key='progress.done'))
            return 0
        except ConversionCancelled:
            emit('cancelled', message='已停止，已完成的音频阶段保留。')
            return 2
        except Exception as exc:
            traceback.print_exc(file=logfile)
            logfile.flush()
            emit('error', message=str(exc) or type(exc).__name__, error_type=type(exc).__name__)
            return 1


if __name__ == '__main__':
    import multiprocessing
    multiprocessing.freeze_support()
    raise SystemExit(main(sys.argv[1]))
