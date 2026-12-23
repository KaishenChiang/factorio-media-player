"""Local desktop configuration shared by source and frozen entry points."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

CONFIG_KEYS = {'python', 'separator_python', 'ffmpeg', 'game_data'}
_CUDA_DLL_HANDLES = []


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


def configure_bundled_cuda_runtime():
    """Expose bundled CUDA DLLs to a frozen worker before importing CuPy."""
    if not getattr(sys, 'frozen', False):
        return []
    root = Path(getattr(sys, '_MEIPASS', application_dir()))
    active = []
    for folder in (root / 'nvidia' / 'cu13' / 'bin' / 'x86_64',
                   root / 'nvidia' / 'cu12' / 'bin' / 'x86_64',
                   root / 'cutensor' / 'bin',
                   root / 'cupy_cuda13x.libs', root / 'cupy_cuda12x.libs',
                   root / 'cuda_core.libs', root / 'cuda_bindings.libs'):
        if folder.is_dir():
            os.environ['PATH'] = str(folder) + os.pathsep + os.environ.get('PATH', '')
            try:
                _CUDA_DLL_HANDLES.append(os.add_dll_directory(str(folder)))
            except (AttributeError, OSError):
                pass
            active.append(str(folder))
    if not (root / 'cupy' / '__init__.py').is_file():
        active.extend(configure_external_cuda_runtime())
    return active


def _installed_python_package_paths():
    """Find site-packages for the frozen runtime's Python minor version."""
    override = os.environ.get('FACTOU_CUDA_SITE_PACKAGES')
    candidates = [Path(value).expanduser() for value in (override or '').split(os.pathsep) if value]
    commands = []
    if os.name == 'nt':
        version = f'{sys.version_info.major}.{sys.version_info.minor}'
        launcher = shutil.which('py')
        if launcher:
            commands.append([launcher, '-' + version])
        python = shutil.which('python')
        if python and 'WindowsApps' not in Path(python).parts:
            commands.append([python])
        query = ('import json,site,struct,sys; print(json.dumps({"version":list(sys.version_info[:2]),'
                 '"bits":struct.calcsize("P")*8,"paths":list(dict.fromkeys('
                 '[p for p in sys.path if p]+site.getsitepackages()+[site.getusersitepackages()]))}))')
        for command in commands:
            try:
                result = subprocess.run([*command, '-c', query], capture_output=True,
                                        text=True, encoding='utf-8', errors='replace',
                                        timeout=8, check=False)
                if result.returncode != 0:
                    continue
                info = json.loads(result.stdout.strip().splitlines()[-1])
                if info.get('version') != [sys.version_info.major, sys.version_info.minor] or info.get('bits') != 64:
                    continue
                paths = [Path(value).expanduser() for value in info.get('paths', []) if value]
                cupy_paths = [path for path in paths if (path / 'cupy' / '__init__.py').is_file()]
                if cupy_paths:
                    candidates.extend(cupy_paths)
            except (OSError, subprocess.SubprocessError, ValueError, IndexError, TypeError):
                continue
    result = []
    seen = set()
    for path in candidates:
        try:
            resolved = path.resolve()
        except OSError:
            continue
        key = os.path.normcase(str(resolved))
        if key not in seen and (resolved / 'cupy' / '__init__.py').is_file():
            seen.add(key)
            result.append(resolved)
    return result


def configure_external_cuda_runtime(site_packages=None):
    """Load a matching user-installed CuPy CUDA environment in a frozen app."""
    if not getattr(sys, 'frozen', False) and site_packages is None:
        return []
    if site_packages is None:
        roots = _installed_python_package_paths()
    else:
        roots = [Path(value).expanduser().resolve() for value in site_packages]
    active = []
    for root in roots:
        if not (root / 'cupy' / '__init__.py').is_file():
            continue
        if str(root) not in sys.path:
            sys.path.append(str(root))
        active.append(str(root))
        for variant in ('cu13', 'cu12'):
            component_root = root / 'nvidia' / variant
            if (component_root / 'bin').is_dir():
                # cuPy's pathfinder can then resolve the pip-installed CUDA
                # runtime directly instead of probing through the frozen EXE.
                os.environ['CUDA_PATH'] = str(component_root)
                break
        for folder in (root / 'nvidia' / 'cu13' / 'bin' / 'x86_64',
                       root / 'nvidia' / 'cu12' / 'bin' / 'x86_64',
                       root / 'cutensor' / 'bin',
                       root / 'cupy_cuda13x.libs', root / 'cupy_cuda12x.libs',
                       root / 'cuda_core.libs', root / 'cuda_bindings.libs'):
            if not folder.is_dir():
                continue
            os.environ['PATH'] = str(folder) + os.pathsep + os.environ.get('PATH', '')
            try:
                _CUDA_DLL_HANDLES.append(os.add_dll_directory(str(folder)))
            except (AttributeError, OSError):
                pass
            active.append(str(folder))
    return active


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
