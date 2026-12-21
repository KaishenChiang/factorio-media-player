"""Local FFmpeg input normalization. No media uploads or remote dependencies."""
from dataclasses import dataclass, asdict
from pathlib import Path
import json
import math
import os
import re
import shutil
import subprocess
import struct
import sys
import numpy as np
import soundfile as sf

MAX_SECONDS = 300
FPS = 30
RATE = 44100

def run_media(arguments):
    result = subprocess.run(arguments, capture_output=True, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    if result.returncode:
        raise ValueError('FFmpeg无法处理输入文件\n' + result.stderr.decode('utf-8', errors='replace')[-2500:])
    return result

def _bundled_ffmpeg_candidates():
    """Return packaged FFmpeg locations for frozen and source runs."""
    roots = []
    if getattr(sys, 'frozen', False):
        roots.append(Path(sys.executable).resolve().parent)
    else:
        roots.extend([Path(__file__).resolve().parents[2], Path.cwd()])
    for root in roots:
        yield root / 'tools' / 'ffmpeg' / 'ffmpeg.exe'
        yield root / 'tools' / 'ffmpeg' / 'ffmpeg'


def ffmpeg():
    configured = os.environ.get('FFMPEG')
    candidates = [Path(configured)] if configured else []
    candidates.extend(_bundled_ffmpeg_candidates())
    system = shutil.which('ffmpeg')
    if system:
        candidates.append(Path(system))
    for candidate in candidates:
        if candidate.is_file():
            return str(candidate.resolve())
    raise ValueError('找不到FFmpeg，请使用程序包内版本，或将ffmpeg加入PATH。')

@dataclass(frozen=True)
class MediaInfo:
    path: str
    duration: float
    video: bool
    audio: bool
    width: int = 0
    height: int = 0
    sar: float = 1
    rotation: int = 0
    source_fps: float = 0
    probe_backend: str = 'ffmpeg'

def validate_duration(value):
    if not math.isfinite(value) or value <= 0:
        raise ValueError('无法确定有效时长，或文件为空。')
    if value > MAX_SECONDS + 1e-7:
        raise ValueError(f'输入时长{value:.6f}秒，超过300秒上限，不会自动截取。')

def exact_container_duration(path):
    """Recover precise WAV/FLAC or ISO media duration when ffprobe is absent."""
    try:
        # Some SoundFile builds accept an unsupported MP4 container but report
        # duration 0.0 instead of raising. Treat that as unavailable so the
        # FFmpeg banner fallback can provide the real duration.
        duration = float(sf.info(path).duration)
        if math.isfinite(duration) and duration > 0:
            return duration
    except (RuntimeError, OSError):
        pass
    with Path(path).open('rb') as stream:
        size = Path(path).stat().st_size
        def boxes(start, end):
            position = start
            while position + 8 <= end:
                stream.seek(position)
                header = stream.read(8)
                length, kind = struct.unpack('>I4s', header)
                head = 8
                if length == 1:
                    value = stream.read(8)
                    if len(value) != 8: return
                    length = struct.unpack('>Q', value)[0]
                    head = 16
                elif length == 0:
                    length = end - position
                if length < head or position + length > end: return
                yield kind, position + head, position + length
                position += length
        for kind, begin, end in boxes(0, size):
            if kind != b'moov': continue
            for child, a, b in boxes(begin, end):
                if child != b'mvhd': continue
                stream.seek(a)
                payload = stream.read(min(32, b-a))
                if len(payload) < 20: return None
                if payload[0] == 0:
                    timescale, duration = struct.unpack('>II', payload[12:20])
                elif payload[0] == 1 and len(payload) >= 32:
                    timescale = struct.unpack('>I', payload[20:24])[0]
                    duration = struct.unpack('>Q', payload[24:32])[0]
                else: return None
                return duration / timescale if timescale else None
    return None

def _valid_duration(value):
    """Return a usable positive duration, or None for malformed metadata."""
    try:
        seconds = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return seconds if math.isfinite(seconds) and seconds > 0 else None

def _fallback_duration_from_ffmpeg(path, exe):
    """Recover duration when ffprobe metadata is absent or unusable."""
    seconds = _valid_duration(exact_container_duration(path))
    if seconds is not None:
        return seconds
    result = subprocess.run([exe, '-hide_banner', '-i', str(path)], capture_output=True,
                            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    text = result.stderr.decode('utf-8', errors='replace')
    match = re.search(r'Duration: (\d+):(\d+):(\d+(?:\.\d+)?)', text)
    if not match:
        raise ValueError('无法探测媒体有效时长。可安装与FFmpeg同版本的ffprobe改善格式兼容性。')
    seconds = int(match[1]) * 3600 + int(match[2]) * 60 + float(match[3])
    if not math.isfinite(seconds) or seconds <= 0:
        raise ValueError('无法确定有效时长，或文件为空。')
    return seconds

def probe(path):
    path = Path(path).resolve()
    if not path.is_file():
        raise ValueError('输入文件不存在。')
    exe = ffmpeg()
    companion = Path(exe).with_name('ffprobe.exe' if os.name == 'nt' else 'ffprobe')
    ffprobe = shutil.which('ffprobe') or (str(companion) if companion.exists() else None)
    if ffprobe:
        result = run_media([ffprobe, '-v', 'error', '-show_streams', '-show_format', '-of', 'json', str(path)])
        data = json.loads(result.stdout)
        streams = data.get('streams', [])
        videos = [s for s in streams if s.get('codec_type') == 'video' and not s.get('disposition', {}).get('attached_pic')]
        audios = [s for s in streams if s.get('codec_type') == 'audio']
        v = videos[0] if videos else {}
        def ratio(value):
            try:
                a, b = re.split('[:/]', value)
                return float(a) / float(b)
            except (ValueError, ZeroDivisionError, TypeError):
                return 1.
        durations = [_valid_duration(s.get('duration')) for s in videos + audios]
        durations = [seconds for seconds in durations if seconds is not None]
        format_duration = _valid_duration(data.get('format', {}).get('duration'))
        if format_duration is not None:
            durations.append(format_duration)
        duration = max(durations, default=None)
        if duration is None:
            duration = _fallback_duration_from_ffmpeg(path, exe)
        rotation = next((int(s.get('rotation', 0)) for s in v.get('side_data_list', []) if 'rotation' in s), int(v.get('tags', {}).get('rotate', 0)))
        info = MediaInfo(str(path), duration, bool(videos), bool(audios), v.get('width', 0), v.get('height', 0), ratio(v.get('sample_aspect_ratio', '1:1')), rotation, ratio(v.get('avg_frame_rate', '0/1')), 'ffprobe')
    else:
        # FFmpeg's English stream banner is stable and sufficient for common local files.
        result = subprocess.run([exe, '-hide_banner', '-i', str(path)], capture_output=True, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        text = result.stderr.decode('utf-8', errors='replace')
        duration = re.search(r'Duration: (\d+):(\d+):(\d+(?:\.\d+)?)', text)
        if not duration:
            raise ValueError('无法探测媒体有效时长。可安装与FFmpeg同版本的ffprobe改善格式兼容性。')
        seconds = _valid_duration(exact_container_duration(path))
        if seconds is None:
            seconds = int(duration[1]) * 3600 + int(duration[2]) * 60 + float(duration[3])
        lines = text.splitlines()
        video = next((s for s in lines if re.search(r'Stream #.*Video:', s) and '(attached pic)' not in s), '')
        size = re.search(r'(\d{2,6})x(\d{2,6})(?:\s|,|\[)', video)
        sar = re.search(r'SAR (\d+):(\d+)', video)
        fps = re.search(r'([\d.]+) fps', video)
        rotation = re.search(r'rotation of ([\d.-]+) degrees', text)
        info = MediaInfo(str(path), seconds, bool(video), bool(re.search(r'Stream #.*Audio:', text)), int(size[1]) if size else 0, int(size[2]) if size else 0, int(sar[1]) / int(sar[2]) if sar else 1., round(float(rotation[1])) if rotation else 0, float(fps[1]) if fps else 0)
    validate_duration(info.duration)
    if not info.video and not info.audio:
        raise ValueError('输入没有可用的视频或音频流。')
    return info

def compatible_contents(info):
    return (['av', 'audio', 'video'] if info.video and info.audio else ['video'] if info.video else ['audio'])

def fit_rectangle(info, width, height):
    if info.width <= 0 or info.height <= 0 or info.sar <= 0:
        raise ValueError('无法确定源视频显示比例。')
    w, h = info.width * info.sar, info.height
    if abs(info.rotation) % 180 == 90:
        w, h = h, w
    scale = min(width / w, height / h)
    fw, fh = max(1, min(width, round(w * scale))), max(1, min(height, round(h * scale)))
    return fw, fh, (width - fw) // 2, (height - fh) // 2

def decode(info, content, resolution, folder, *, window=None):
    """window is an internal regression fixture, never a product option."""
    if content not in compatible_contents(info):
        raise ValueError('输入媒体流不支持所选输出内容。')
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    start, duration = (0, info.duration) if window is None else window
    if start < 0 or duration <= 0 or start + duration > info.duration + .03:
        raise ValueError('内部测试片段超出媒体时长。')
    base = [ffmpeg(), '-v', 'error', '-threads', '2', '-y']
    if start:
        base += ['-ss', str(start)]
    base += ['-i', info.path]
    # A sentinel beyond 300s prevents an inaccurate short container duration from silently truncating a long stream.
    limit = str(duration if window is not None else MAX_SECONDS + 1 / FPS)
    raw = folder / 'source.rgb'
    frames = None
    fit = None
    if content in ('av', 'video'):
        width, height = resolution
        fit = fit_rectangle(info, width, height)
        fw, fh, x, y = fit
        vf = f'fps=30,scale={fw}:{fh}:flags=area,setsar=1,pad={width}:{height}:{x}:{y}:color=black,format=rgb24'
        run_media(base + ['-t', limit, '-map', '0:V:0', '-vf', vf, '-an', '-f', 'rawvideo', '-pix_fmt', 'rgb24', str(raw)])
        count, remainder = divmod(raw.stat().st_size, width * height * 3)
        if not count or remainder:
            raise ValueError('视频解码没有产生完整帧。')
        if count > MAX_SECONDS * FPS:
            raise ValueError('实际视频流超过300秒，不会自动截断。')
        frames = np.memmap(raw, mode='r', dtype=np.uint8, shape=(count, height, width, 3))
    audio = None
    if content in ('av', 'audio'):
        wav = folder / 'source.wav'
        run_media(base + ['-t', limit, '-vn', '-map', '0:a:0', '-ar', str(RATE), '-ac', '2', '-c:a', 'pcm_s16le', str(wav)])
        audio, rate = sf.read(wav, dtype='float32', always_2d=True)
        if len(audio) == 0:
            raise ValueError('音频流为空。')
        if len(audio) > MAX_SECONDS * RATE:
            raise ValueError('实际音频流超过300秒，不会自动截断。')
    # Round UP to an even tick count. Longest selected stream remains intact, final video frame is held if needed.
    count = max(len(frames) if frames is not None else 0, math.ceil(len(audio) / RATE * FPS) if audio is not None else 0)
    report = dict(probe=asdict(info), decoded_frames=len(frames) if frames is not None else 0, decoded_audio_samples=len(audio) if audio is not None else 0, output_frames=count, output_seconds=count / FPS, fitted_rectangle=fit, preserve_aspect=True, black_padding=True, internal_fixture=window)
    return frames, audio, count, report
