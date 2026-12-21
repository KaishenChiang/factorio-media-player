"""Windows long-path-safe internal cache paths without changing OS settings."""
import os
from pathlib import Path


def internal_path(value):
    path = Path(value).expanduser().resolve()
    if os.name != 'nt':
        return path
    text = str(path)
    if text.startswith('\\\\?\\'):
        return path
    if text.startswith('\\\\'):
        return Path('\\\\?\\UNC\\' + text[2:])
    return Path('\\\\?\\' + text)
