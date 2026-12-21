"""Two explicit audio quality levels and independent execution-device policy."""
import importlib.util
import os
from pathlib import Path
import sys

AUDIO_QUALITIES = ('high', 'fast')
AUDIO_DEVICES = ('auto', 'cpu', 'cuda')
DEFAULT_AUDIO_QUALITY = 'high'
DEFAULT_AUDIO_DEVICE = 'auto'


def validate_audio_options(quality, device):
    if quality not in AUDIO_QUALITIES:
        raise ValueError('音频精细度须为 high 或 fast。')
    if device not in AUDIO_DEVICES:
        raise ValueError('音频设备须为 auto、cpu 或 cuda。')


def resolve_audio_device(device, *, probe=None):
    validate_audio_options('high', device)
    if device == 'cpu':
        return dict(requested=device, backend='cpu', gpu_name=None,
                    fallback=False, reason='用户选择仅CPU，未探测CUDA。')
    if probe is None:
        from .cuda_audio import cuda_status
        probe = cuda_status
    status = probe()
    if status['available']:
        return dict(requested=device, backend='cuda', gpu_name=status['name'],
                    fallback=False, reason='CUDA可用，CPU继续承担准备、求解调度与导出。')
    if device == 'cuda':
        raise ValueError('已选择NVIDIA CUDA，但当前运行环境不可用。'
                         '请安装匹配的可选CUDA依赖或改选自动/CPU。\n' + status['reason'])
    return dict(requested=device, backend='cpu', gpu_name=None,
                fallback=True, reason='CUDA不可用，自动使用CPU。' + status['reason'])


def separator_python(explicit=None):
    """Use a configured local worker or the installed current interpreter."""
    selected = explicit or os.environ.get('FACTOU_DEMUCS_PYTHON')
    if selected:
        path = Path(selected).expanduser().resolve()
        if not path.is_file():
            raise ValueError('FACTOU_DEMUCS_PYTHON未指向有效的本地Python解释器。')
        return str(path)
    if importlib.util.find_spec('demucs_infer') is not None:
        return sys.executable
    raise ValueError('高质量音频需要本地demucs-infer运行环境。'
                     '请安装项目的quality可选依赖，或设置FACTOU_DEMUCS_PYTHON。'
                     '不会自动改成快速档，也不会上传音频。')


def audio_preflight(quality, device, duration_seconds):
    validate_audio_options(quality, device['requested'])
    notes = []
    if device['fallback']:
        notes.append(device['reason'])
    if quality == 'fast':
        notes.append('快速K3使用稀疏初值和12轮细化，可能有嘶声、爆破等可闻噪声。')
    elif device['backend'] == 'cpu' and duration_seconds >= 60:
        notes.append('高质量长音频仅用CPU可能等待较久。可考虑CUDA、快速K3或断点续算，音质不会自动下调。')
    return dict(quality=quality, device=device, duration_seconds=duration_seconds,
                estimated_fit_seconds_range=None,
                estimate_status='首次分块完成后按本机实测更新，不使用缓存细化速度预测冷拟合。',
                message='\n'.join(notes),
                scope='音频设备仅控制转换计算，游戏内播放不需要CUDA。')
