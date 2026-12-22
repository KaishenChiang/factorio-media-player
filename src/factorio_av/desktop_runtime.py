"""Local desktop configuration shared by source and frozen entry points."""
import json
import os
from pathlib import Path
import sys

CONFIG_KEYS = {'python', 'separator_python', 'ffmpeg', 'game_data'}


def application_dir():
    return Path(sys.executable).resolve().parent if getattr(sys, 'frozen', False) else Path(__file__).resolve().parents[2]


def resource_path(*parts):
    root = Path(getattr(sys, '_MEIPASS', application_dir()))
    return root.joinpath(*parts)


def workspace_dir():
    """Return a writable cache root beside the app, falling back per-user."""
    preferred = application_dir() / '.factorio-media-player'
    fallback = Path(os.environ.get('LOCALAPPDATA', Path.home())) / 'factorio-media-player'
    for root in (preferred, fallback):
        try:
            root.mkdir(parents=True, exist_ok=True)
            probe = root / ('.write-test-' + str(os.getpid()))
            probe.write_bytes(b'')
            probe.unlink()
            return root
        except OSError:
            continue
    raise OSError('无法在程序目录或用户数据目录创建工作缓存。')


def config_path():
    legacy = application_dir() / '.factouh-runtime.json'
    current = application_dir() / '.factorio-media-player-runtime.json'
    return Path(os.environ.get('FACTOU_RUNTIME_CONFIG', legacy if legacy.exists() and not current.exists() else current)).expanduser().resolve()


def read_config(path=None):
    path = Path(path or config_path())
    value = json.loads(path.read_text(encoding='utf-8-sig')) if path.is_file() else {}
    if not isinstance(value, dict) or set(value) - CONFIG_KEYS:
        raise ValueError('运行配置仅接受python、separator_python、ffmpeg、game_data路径。')
    result = {}
    for key, text in value.items():
        if not isinstance(text, str):
            raise ValueError('运行配置中的路径须为文本。')
        if text:
            target = Path(text).expanduser()
            if not target.is_absolute():
                target = path.parent / target
            result[key] = str(target.resolve())
    return result


def save_config(value, path=None):
    if not isinstance(value, dict) or set(value) - CONFIG_KEYS:
        raise ValueError('运行配置包含不支持的字段。')
    clean = {key:str(Path(text).expanduser().resolve()) for key, text in value.items() if text}
    for key, text in clean.items():
        target = Path(text)
        if (key == 'game_data' and not (target / 'base/prototypes/entity/circuit-network.lua').is_file()) or (key != 'game_data' and not target.is_file()):
            raise ValueError('路径不可用，请核对 ' + key)
    path = Path(path or config_path())
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix('.tmp.json')
    temporary.write_text(json.dumps(clean, ensure_ascii=False, indent=2), encoding='utf-8')
    os.replace(temporary, path)
    return clean


def worker_environment(config=None):
    config = read_config() if config is None else config
    env = os.environ.copy()
    for key, variable in [('separator_python','FACTOU_DEMUCS_PYTHON'), ('ffmpeg','FFMPEG'), ('game_data','FACTORIO_DATA')]:
        if config.get(key):
            env[variable] = config[key]
    package_source = application_dir() / ('python_src' if getattr(sys, 'frozen', False) else 'src')
    env['PYTHONPATH'] = str(package_source) + os.pathsep + env.get('PYTHONPATH', '')
    env['PYTHONUTF8'] = '1'
    env['PYTHONUNBUFFERED'] = '1'
    # Prevent nested BLAS pools from multiplying with independent audio workers.
    env.setdefault('OPENBLAS_NUM_THREADS', '2')
    env.setdefault('OMP_NUM_THREADS', '2')
    return env


def worker_command(request_path, config=None):
    config = read_config() if config is None else config
    executable = config.get('python')
    if executable:
        if not Path(executable).is_file():
            raise ValueError('计算运行环境不存在，请在运行设置中选择可用Python。')
        return [executable, '-m', 'factorio_av.desktop_worker', str(request_path)]
    if getattr(sys, 'frozen', False):
        return [sys.executable, '--desktop-worker', str(request_path)]
    return [sys.executable, '-m', 'factorio_av.desktop_worker', str(request_path)]
