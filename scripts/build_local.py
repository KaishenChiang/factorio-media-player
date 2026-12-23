"""Build a local onedir trial without copying private media or game samples.

Run under the project's Python with PyInstaller available on PYTHONPATH. The
optional private runtime file is intentionally opt-in and makes this artifact a
machine-local trial. It must be removed or replaced before public release.
"""
from __future__ import annotations

import argparse
import hashlib
from importlib import metadata
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time


ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / 'src' / 'factorio_av'
sys.path.insert(0, str(ROOT / 'src'))
from factorio_av.product import NAME, LOCAL_VERSION
VERSION = LOCAL_VERSION


def cuda_bundle_details(variant):
    """Require one matching CuPy wheel and its installed CUDA component files."""
    if variant not in ('cuda12', 'cuda13'):
        raise ValueError('CUDA bundle variant must be cuda12 or cuda13.')
    selected = 'cupy-cuda12x' if variant == 'cuda12' else 'cupy-cuda13x'
    other = 'cupy-cuda13x' if variant == 'cuda12' else 'cupy-cuda12x'
    try:
        distribution = metadata.distribution(selected)
    except metadata.PackageNotFoundError as exc:
        raise RuntimeError('Install the project ' + variant + ' extra in the build environment first.') from exc
    try:
        metadata.version(other)
    except metadata.PackageNotFoundError:
        pass
    else:
        raise RuntimeError('Only one CuPy CUDA variant may be included in a package.')
    package_root = Path(distribution.locate_file('')).resolve()
    component_folder = 'cu12' if variant == 'cuda12' else 'cu13'
    component_root = package_root / 'nvidia' / component_folder
    if not (component_root / 'bin').is_dir() or not (component_root / 'include').is_dir():
        raise RuntimeError('The selected CuPy CUDA component files are incomplete: ' + str(component_root))
    cutensor = metadata.distribution('cutensor-cu13' if variant == 'cuda13' else 'cutensor-cu12')
    cutensor_root = package_root / 'cutensor'
    if not (cutensor_root / 'bin').is_dir():
        raise RuntimeError('The selected CuPy CUDA component is missing cuTENSOR files: ' + str(cutensor_root))
    return dict(variant=variant, cupy_distribution=selected,
                cupy_version=distribution.version, component_root=component_root,
                component_bundle='nvidia/' + component_folder,
                cutensor_version=cutensor.version, cutensor_root=cutensor_root)


def include_source(source, destination, *, module_names=None, include_lua=True):
    destination.mkdir(parents=True, exist_ok=True)
    for path in source.rglob('*'):
        if '__pycache__' in path.parts or path.suffix not in ('.py', '.json', '.lua'):
            continue
        if path.suffix == '.lua' and not include_lua:
            continue
        if path.suffix == '.py' and module_names is not None and path.stem not in module_names:
            continue
        target = destination / path.relative_to(source)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, target)


def tree_manifest(directory):
    forbidden = {'.wav', '.mp3', '.mp4', '.mkv', '.ogg', '.flac', '.npy', '.npz', '.zip'}
    files = []
    for path in directory.rglob('*'):
        if not path.is_file():
            continue
        relative = path.relative_to(directory).as_posix()
        if path.suffix.lower() in forbidden and relative != '_internal/base_library.zip':
            raise RuntimeError('Unexpected media/cache/archive in local build: ' + relative)
        files.append(dict(path=relative, bytes=path.stat().st_size))
    return files


def bundle_ffmpeg(source, output):
    """Copy a reviewed FFmpeg executable into a single-user bundle.

    The source distribution never includes this binary.  The build caller must
    provide the exact executable and review its license and enabled codecs.
    """
    source = Path(source).expanduser().resolve()
    if not source.is_file():
        raise FileNotFoundError('FFmpeg executable does not exist: ' + str(source))
    probe = subprocess.run([str(source), '-version'], capture_output=True,
                           text=True, encoding='utf-8', errors='replace',
                           creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
                           timeout=15)
    if probe.returncode != 0:
        raise RuntimeError('The supplied FFmpeg executable failed -version: ' + str(source))
    target = Path(output) / 'tools' / 'ffmpeg' / 'ffmpeg.exe'
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, target)
    version_text = (probe.stdout or probe.stderr or '').strip()
    license_source = ROOT / 'assets' / 'GPL-3.0.txt'
    notices_dir = Path(output) / 'notices'
    notices_dir.mkdir(parents=True, exist_ok=True)
    if '--enable-gpl' in version_text and not license_source.is_file():
        raise FileNotFoundError('Bundled GPL FFmpeg requires assets/GPL-3.0.txt')
    if license_source.is_file() and '--enable-gpl' in version_text:
        shutil.copy2(license_source, notices_dir / 'FFMPEG_GPL-3.0.txt')
    metadata = (
        'Bundled FFmpeg metadata\n'
        '=======================\n'
        'source_build_input: withheld from the public bundle\n'
        f'bundled_path: {target.relative_to(output).as_posix()}\n'
        f'sha256: {hashlib.sha256(source.read_bytes()).hexdigest()}\n'
        'license_review_required: true\n'
        'license: GNU GPL version 3 or later for this GPL-enabled build\n'
        'upstream_source_offer: https://ffmpeg.org/releases/ffmpeg-9.0.2.tar.xz\n'
        'license_note: FFmpeg licensing depends on the exact build and enabled codecs. '
        'The included GPL text is a notice, not a certification that the upstream source exactly matches this binary. '
        'Provide corresponding source or a valid source-offer path for the exact build before public redistribution.\n'
        'version_output:\n'
        + version_text + '\n'
    )
    notice = Path(output) / 'notices' / 'FFMPEG_BUNDLED.txt'
    notice.parent.mkdir(parents=True, exist_ok=True)
    notice.write_text(metadata, encoding='utf-8')
    return dict(path=target.relative_to(output).as_posix(),
                sha256=hashlib.sha256(source.read_bytes()).hexdigest(),
                version_output=version_text,
                license_review_required=True,
                notice=notice.relative_to(output).as_posix())


def include_binary_notices(root, output, *, interpreter=None, runner=None):
    """Collect exact-build legal texts and keep remaining review explicit."""
    root, output = Path(root), Path(output)
    required = ('LICENSE', 'THIRD_PARTY_NOTICES.md',
                'docs/THIRD_PARTY.md', 'docs/DEPENDENCIES.md')
    for relative in required:
        source = root / relative
        if not source.is_file():
            raise FileNotFoundError('Required distribution notice is missing: ' + relative)
        target = output / ('LICENSE' if relative == 'LICENSE' else 'notices/' + Path(relative).name)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)
    destination = output / 'third_party'
    command = [str(interpreter or sys.executable),
               str(root / 'scripts/collect_dependency_notices.py'),
               '--scope', 'core', '--output', str(destination)]
    (runner or subprocess.run)(command, cwd=root, check=True)
    inventory = json.loads((destination / 'dependency_notices.json').read_text(encoding='utf-8'))
    if inventory.get('missing_packages'):
        raise RuntimeError('Core dependency notices are incomplete: ' + ', '.join(inventory['missing_packages']))
    if not inventory.get('runtime_license_files'):
        raise RuntimeError('Python and Tcl/Tk runtime notices are missing from this build environment.')
    legal_files = sum(len(package.get('license_files') or []) for package in inventory.get('packages', []))
    if not inventory.get('packages') or not legal_files:
        raise RuntimeError('No installed core dependency legal texts were collected.')
    return dict(inventory='third_party/dependency_notices.json',
                packages=len(inventory['packages']),
                package_license_files=legal_files,
                runtime_license_files=len(inventory['runtime_license_files']),
                legal_compliance_certified=False,
                manual_review_required=list(inventory.get('manual_review_required') or []),
                scope='Base desktop runtime only. Optional compute environments and models are not bundled.')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=ROOT / 'releases' / (NAME + '-' + VERSION))
    parser.add_argument('--private-runtime', type=Path, help='Optional local-only configuration copied beside executable')
    parser.add_argument('--ffmpeg', type=Path, help='Optional reviewed FFmpeg executable to bundle for a single-package Windows build')
    parser.add_argument('--cuda-variant', choices=('cuda12', 'cuda13'),
                        help='Bundle one matching CuPy and CUDA runtime variant from the build environment')
    parser.add_argument('--public-release', action='store_true', help='Mark the generated package as a release candidate rather than a local trial')
    parser.add_argument('--work-root', type=Path, help='Independent build and QA evidence directory')
    args = parser.parse_args()
    output = args.output.resolve()
    if output.exists() and any(output.iterdir()):
        raise ValueError('Build output already contains files. Choose a fresh output directory to preserve the prior build.')
    cuda_bundle = cuda_bundle_details(args.cuda_variant) if args.cuda_variant else None
    if cuda_bundle and args.private_runtime:
        configured = json.loads(args.private_runtime.read_text(encoding='utf-8-sig'))
        if configured.get('python'):
            raise ValueError('A bundled CUDA package must use its bundled worker runtime, not external python.')
    work = (args.work_root or ROOT / 'work' / 'converter' / ('build_' + VERSION)).resolve()
    work.mkdir(parents=True, exist_ok=True)
    from check_release import runtime_modules
    runtime_module_names = runtime_modules(ROOT)
    # Each build gets a fresh source stage, so deleted/renamed Python modules
    # from an earlier build cannot accidentally remain in the next package.
    source_stage = work / ('source_data_' + str(time.time_ns()))
    include_source(PACKAGE, source_stage / 'factorio_av',
                   module_names=runtime_module_names, include_lua=False)
    command = [sys.executable, '-m', 'PyInstaller', '--noconfirm', '--clean',
               '--onedir', '--windowed', '--name', NAME,
               '--manifest', str(ROOT / 'scripts' / 'factorio-media-player.manifest'),
               '--icon', str(ROOT / 'assets' / 'factorio-media-player.ico'),
               '--add-data', str(ROOT / 'assets' / 'factorio-media-player.ico') + os.pathsep + 'assets',
               '--add-data', str(ROOT / 'assets' / 'factorio-media-player.png') + os.pathsep + 'assets',
               '--paths', str(ROOT / 'src'),
               '--distpath', str(work / 'dist'), '--workpath', str(work / 'build'),
               '--specpath', str(work / 'spec'),
               '--add-data', str(source_stage / 'factorio_av') + os.pathsep + 'factorio_av',
               '--hidden-import', 'factorio_av.desktop_worker',
               '--hidden-import', 'factorio_av.desktop_jobs',
               '--hidden-import', 'factorio_av.release_audio',
               '--hidden-import', 'factorio_av.cuda_audio',
               '--hidden-import', 'factorio_av.vocal_priority_target',
               '--hidden-import', 'graphlib']
    if cuda_bundle:
        command.extend([
            '--hidden-import', 'cupy',
            '--collect-all', 'cupy',
            '--collect-all', 'cupy_backends',
            '--collect-all', 'cupyx',
            '--collect-all', 'cuda',
            '--collect-all', 'nvmath',
            '--add-data', str(cuda_bundle['component_root']) + os.pathsep + cuda_bundle['component_bundle'],
            '--add-data', str(cuda_bundle['cutensor_root']) + os.pathsep + 'cutensor',
        ])
    else:
        # Leave optional CUDA Python modules to the user's matching site-packages.
        # Partial PyInstaller copies shadow the complete external CuPy install.
        for module in ('cupy', 'cupy_backends', 'cupyx', 'cuda', 'nvmath', 'cutensor'):
            command.extend(['--exclude-module', module])
    command.extend([
        '--exclude-module', 'torch',
        '--exclude-module', 'demucs_infer',
        '--exclude-module', 'matplotlib',
        str(ROOT / 'scripts' / 'desktop_entry.py')])
    subprocess.run(command, cwd=ROOT, check=True)
    built = work / 'dist' / NAME
    output.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(built, output, dirs_exist_ok=True)
    include_source(PACKAGE, output / 'python_src' / 'factorio_av',
                   module_names=runtime_module_names, include_lua=False)
    ffmpeg_bundle = bundle_ffmpeg(args.ffmpeg, output) if args.ffmpeg else None
    local_config = args.private_runtime is not None
    config = {}
    if local_config:
        config = json.loads(args.private_runtime.read_text(encoding='utf-8'))
    if ffmpeg_bundle:
        # The relative path keeps the public package portable.  It is resolved
        # relative to this configuration file by desktop_runtime.read_config.
        config['ffmpeg'] = ffmpeg_bundle['path']
    if config:
        (output / '.factorio-media-player-runtime.json').write_text(json.dumps(config, ensure_ascii=False, indent=2), encoding='utf-8')
    ffmpeg_message = ('本包已包含FFmpeg，并会优先使用包内版本。\n' if ffmpeg_bundle else
                      '本包未包含FFmpeg，需要通过环境检查提供本机FFmpeg。\n')
    media_note = (
        '视频ROM按选择的RGB色深量化颜色，每个电路字打包两帧并存储帧间颜色差分，最后压缩整个蓝图字符串。\n'
        if args.public_release else
        '视频ROM使用RGB色彩量化、两帧打包和帧间差分，再压缩蓝图字符串。\n'
    )
    package_heading = (f'{NAME} {VERSION} Windows release / Windows发行版' if args.public_release
                       else NAME + ' 本地试用版 / Local trial')
    cuda_note_zh = ('本包内置CuPy和CUDA ' + cuda_bundle['variant'][-2:] +
                    '运行组件，仍需安装兼容的NVIDIA显示驱动。GPU加速不可用时可切换为仅CPU。\n'
                    if cuda_bundle else
                    '本包不内置CuPy或CUDA运行组件。GPU加速需要匹配的本机环境，否则可选择仅CPU。\n')
    cuda_note_en = ('This package includes CuPy and CUDA ' + cuda_bundle['variant'][-2:] +
                    ' runtime components. A compatible NVIDIA display driver is still required. Switch to CPU only if GPU acceleration is unavailable.\n'
                    if cuda_bundle else
                    'This package does not include CuPy or CUDA runtime components. GPU acceleration requires a matching local environment. CPU-only mode is available otherwise.\n')
    readme = (
        package_heading + '\n\n'
        '双击' + NAME + '.exe启动。请保留整个文件夹，不能只复制exe。\n'
        '本包包含转换器界面与CPU基础运行库。高质量档在没有可选分离环境时仍使用高质量K3基线，CUDA和人声优先细化属于可选加速与增强。\n'
        + media_note +
        '不会上传媒体，也不包含游戏音样、用户歌曲、录音或拟合缓存。\n'
        '游戏音样需要本机合法安装Factorio。' + ffmpeg_message +
        cuda_note_zh +
        ('可从GitHub Release下载。\n' if args.public_release else '先本地试用，尚未公开发布GitHub。\n')
        + ('\n本包带本机私有运行路径，仅供当前电脑试用，不可直接公开分发。\n' if local_config else '')
        + '\nOpen ' + NAME + '.exe and keep the entire folder together.\n'
        'The GUI and basic CPU runtime are included. High quality falls back to the accepted K3 baseline when optional stem separation is absent.\n' +
        cuda_note_en +
        'Video ROM data is quantized, packs two frames per circuit word, stores frame deltas, then compresses the blueprint string.\n' +
        ('FFmpeg is bundled and selected through a relative runtime configuration.\n' if ffmpeg_bundle else
         'FFmpeg is not bundled and must be supplied by the local environment.\n') +
        (f'No user media, game audio samples, or fitting caches are bundled. This package is prepared for the v{VERSION} release.\n'
         if args.public_release else
         'No user media, game audio samples, or fitting caches are bundled. This is a local trial, not a public GitHub release.\n')
    )
    (output / '本地试用说明.txt').write_text(readme, encoding='utf-8-sig')
    notices = include_binary_notices(ROOT, output)
    cuda_notices = None
    if cuda_bundle:
        cuda_notice_dir = output / 'third_party_cuda'
        cuda_command = [sys.executable, str(ROOT / 'scripts' / 'collect_dependency_notices.py'),
                        '--scope', 'cuda', '--output', str(cuda_notice_dir)]
        cutensor_package = 'cutensor-cu13' if args.cuda_variant == 'cuda13' else 'cutensor-cu12'
        for package in ('nvidia-cublas', 'nvidia-cuda-nvrtc', 'nvidia-cuda-runtime',
                        'nvidia-cufft', 'nvidia-nvjitlink', 'nvidia-cusolver',
                        'nvidia-cusparse', 'nvidia-curand', 'nvidia-cuda-cccl', cutensor_package):
            cuda_command.extend(['--include', package])
        subprocess.run(cuda_command, cwd=ROOT, check=True)
        cuda_inventory = json.loads((cuda_notice_dir / 'dependency_notices.json').read_text(encoding='utf-8'))
        if cuda_inventory.get('missing_packages'):
            raise RuntimeError('CUDA dependency notices are incomplete: ' + ', '.join(cuda_inventory['missing_packages']))
        cuda_notices = dict(inventory='third_party_cuda/dependency_notices.json',
                            packages=len(cuda_inventory.get('packages', [])),
                            legal_compliance_certified=False,
                            manual_review_required=list(cuda_inventory.get('manual_review_required') or []),
                            scope='Selected CuPy/CUDA variant. Review every native component and NVIDIA EULA before redistribution.')
    executable = output / (NAME + '.exe')
    files = tree_manifest(output)
    manifest = dict(version=VERSION, private_machine_configuration=local_config,
                    public_release=bool(args.public_release), github_published=False,
                    bundled_cuda_variant=(cuda_bundle['variant'] if cuda_bundle else None),
                    bundled_cupy_version=(cuda_bundle['cupy_version'] if cuda_bundle else None),
                    cuda_dependency_notices=cuda_notices,
                    bundled_ffmpeg=ffmpeg_bundle,
                    dependency_notices=notices, legal_compliance_certified=False,
                    executable=executable.name, executable_sha256=hashlib.sha256(executable.read_bytes()).hexdigest(),
                    file_count=len(files), total_bytes=sum(f['bytes'] for f in files), files=files)
    (work / 'build_manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps({key:value for key,value in manifest.items() if key != 'files'}, ensure_ascii=False, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
