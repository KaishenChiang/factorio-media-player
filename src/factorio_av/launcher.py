"""Desktop launcher with optional machine-local dependency environments."""
import json
import os
from pathlib import Path
import subprocess
import sys
from .desktop_runtime import read_config, worker_environment, config_path as default_config_path


def runtime_command(config_path, arguments=()):
    path = Path(config_path).resolve()
    config = read_config(path)
    executable = str(Path(config.get('python', sys.executable)).expanduser().resolve())
    if not Path(executable).is_file():
        raise ValueError('本机运行配置的Python解释器不存在。')
    env = worker_environment(config)
    env['FACTOU_RUNTIME_CONFIG'] = str(path)
    if config.get('separator_python'):
        worker = Path(config['separator_python']).expanduser().resolve()
        if not worker.is_file():
            raise ValueError('本机运行配置的四轨分离解释器不存在。')
        env['FACTOU_DEMUCS_PYTHON'] = str(worker)
    return [executable, '-m', 'factorio_av.converter', *arguments], env


def main():
    config = default_config_path()
    try:
        command, env = runtime_command(config, sys.argv[1:])
        return subprocess.call(command, env=env,
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    except (OSError, ValueError) as exc:
        print(str(exc), file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
