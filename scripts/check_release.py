"""Audit an explicit public-source file set without uploading or modifying it.

Only reviewed project paths are selected. Local media, private environment
configuration and development history are excluded even if Git has no ignore
rules. This is a deterministic privacy/content check, not a complete secret
scanner or a guarantee of licensing compliance.
"""
from __future__ import annotations

import argparse
import ast
import hashlib
import json
import os
from pathlib import Path
import re


ROOT_FILES = (
    'README.md', 'README.zh-CN.md', 'LICENSE', 'CHANGELOG.md', 'CONTRIBUTING.md',
    'SECURITY.md', 'CODE_OF_CONDUCT.md', 'THIRD_PARTY_NOTICES.md', 'pyproject.toml', 'requirements-dev.txt',
    'requirements-lock.txt', 'config/runtime.example.json', 'examples/synthetic-demo.json',
    '.gitignore', '.gitattributes', 'MANIFEST.in', '启动转换器.cmd',
)
SCRIPT_FILES = (
    'scripts/build_local.py', 'scripts/desktop_entry.py',
    'scripts/factorio-media-player.manifest', 'scripts/check_release.py',
    'scripts/prepare_source_release.py', 'scripts/release_allowlist.json',
    'scripts/make_demo.py', 'scripts/collect_dependency_notices.py',
)
PUBLIC_DOCS = tuple(
    'docs/' + name + suffix + '.md'
    for name in ('INSTALLATION', 'BUILDING', 'USAGE', 'TROUBLESHOOTING',
                 'ARCHITECTURE', 'RELEASE_CHECKLIST')
    for suffix in ('', '.zh-CN')
) + ('docs/THIRD_PARTY.md', 'docs/DEPENDENCIES.md', 'docs/assets/ui-zh.png', 'docs/assets/ui-en.png',
     'assets/factorio-media-player.ico', 'assets/GPL-3.0.txt',
     'examples/README.md')
REQUIRED_FILES = (
    'LICENSE', 'CHANGELOG.md', 'CONTRIBUTING.md',
    'SECURITY.md', 'CODE_OF_CONDUCT.md', 'THIRD_PARTY_NOTICES.md', 'pyproject.toml',
    'src/factorio_av/product.py', '.github/workflows/ci.yml',
    '.github/workflows/build-windows.yml', 'scripts/make_demo.py',
    'docs/BUILDING.md', 'docs/RELEASE_CHECKLIST.md', 'docs/DEPENDENCIES.md',
)
RUNTIME_SEEDS = ('__init__', '__main__', 'converter', 'converter_gui',
                 'desktop_worker', 'launcher', 'product')
FORBIDDEN_SUFFIXES = {'.wav', '.mp3', '.mp4', '.mkv', '.mov', '.avi', '.ogg',
                      '.flac', '.aac', '.m4a', '.npy', '.npz', '.zip', '.exe',
                      '.dll', '.pyd', '.pyc', '.pyo', '.whl'}
TEXT_SUFFIXES = {'.py', '.json', '.lua', '.md', '.toml', '.txt', '.yml', '.yaml',
                 '.cmd', '.ps1', '.in', '.manifest', '.svg'}
# Word boundaries exclude URL endings such as the final letter in https://.
PATTERNS = {
    'private_user_path': re.compile(r'(?i)(?<![A-Za-z0-9])(?:[A-Z]:[\\/]+Users[\\/]+)(?!Public(?:[\\/]|\b)|Default(?:[\\/]|\b))[^\\/\s\"\'<>]+'),
    'absolute_development_path': re.compile(r'(?i)(?<![A-Za-z0-9])[A-Z]:[\\/]+(?:ROC|synthetic)[\\/]'),
    'private_key': re.compile(r'-----BEGIN (?:RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----'),
    'github_token': re.compile(r'\b(?:gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{40,})\b'),
    'aws_access_key': re.compile(r'\bAKIA[0-9A-Z]{16}\b'),
}


def is_selected(relative: str) -> bool:
    relative = relative.replace('\\', '/')
    parts = Path(relative).parts
    if '..' in parts or '__pycache__' in parts:
        return False
    if relative in ROOT_FILES + SCRIPT_FILES + PUBLIC_DOCS:
        return True
    if relative.startswith('src/factorio_av/'):
        return Path(relative).suffix.lower() in {'.py', '.json', '.lua'}
    if relative.startswith('tests/'):
        return Path(relative).suffix.lower() == '.py'
    if relative.startswith('.github/'):
        return Path(relative).suffix.lower() in {'.md', '.yml', '.yaml'}
    return False


def runtime_modules(root):
    """Follow the product entry points' relative imports, including lazy imports.

    Research pipelines stay in the development workspace. Source publication
    includes only the desktop/CLI import closure and its profile resources.
    """
    package = Path(root) / 'src/factorio_av'
    pending = list(RUNTIME_SEEDS)
    result = set()
    while pending:
        name = pending.pop()
        if name in result:
            continue
        path = package / (name + '.py')
        if not path.is_file():
            continue
        result.add(name)
        tree = ast.parse(path.read_text(encoding='utf-8-sig'), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.level:
                if node.module:
                    pending.append(node.module.split('.')[0])
                else:
                    pending.extend(alias.name for alias in node.names)
    return result


def test_dependencies(path):
    result = set()
    tree = ast.parse(Path(path).read_text(encoding='utf-8-sig'))
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            if node.module == 'factorio_av':
                result.update(alias.name for alias in node.names)
            elif node.module and node.module.startswith('factorio_av.'):
                result.add(node.module.split('.')[1])
        elif isinstance(node, ast.Import):
            result.update(alias.name.split('.')[1] for alias in node.names
                          if alias.name.startswith('factorio_av.'))
    return result


def relative_path(path, root):
    """Return a stable relative path across Windows 8.3 aliases."""
    path, root = Path(path), Path(root)
    try:
        return path.relative_to(root).as_posix()
    except ValueError:
        cursor = path if path.is_dir() else path.parent
        while True:
            try:
                if os.path.samefile(cursor, root):
                    return Path(os.path.relpath(str(path), str(cursor))).as_posix()
            except (FileNotFoundError, OSError):
                pass
            parent = cursor.parent
            if parent == cursor:
                break
            cursor = parent
        return Path(os.path.relpath(str(path), str(root))).as_posix()


def selected_files(root: Path, *, include_readme=False):
    root = Path(root).resolve()
    modules = runtime_modules(root)
    result = []
    candidates = {root / name for name in ROOT_FILES + SCRIPT_FILES + PUBLIC_DOCS}
    for directory in ('src/factorio_av', 'tests', '.github'):
        folder = root / directory
        if folder.is_dir():
            candidates.update(folder.rglob('*'))
    for path in candidates:
        if not path.is_file():
            continue
        relative = relative_path(path, root)
        if not is_selected(relative):
            continue
        if relative in ('README.md', 'README.zh-CN.md') and not include_readme:
            continue
        if relative.startswith('src/factorio_av/') and path.suffix == '.py' and path.stem not in modules:
            continue
        if relative.startswith('src/factorio_av/') and path.suffix == '.lua':
            continue
        if relative.startswith('tests/') and path.name.startswith('test_') and test_dependencies(path) - modules:
            continue
        # Re-anchor the returned path to the exact root spelling. Windows may
        # expose the same temporary directory through an 8.3 alias such as
        # RUNNER~1, which makes Path.relative_to fail even though the files are
        # in the intended tree.
        result.append(root / relative_path(path, root))
    return sorted(result, key=lambda path: relative_path(path, root))


def _exceptions(root):
    path = Path(root) / 'scripts/release_allowlist.json'
    if not path.is_file():
        return []
    data = json.loads(path.read_text(encoding='utf-8-sig'))
    result = data.get('exceptions', [])
    for value in result:
        if not all(isinstance(value.get(key), str) and value[key]
                   for key in ('path', 'pattern', 'match', 'reason')):
            raise ValueError('Each privacy exception needs path, pattern, match and reason.')
        if value['pattern'] not in PATTERNS:
            raise ValueError('Unknown exception pattern ' + value['pattern'])
        if '*' in value['path']:
            raise ValueError('Privacy exceptions must name exact reviewed files.')
    return result


def audit(root, *, require_complete=True, reject_unselected=False, include_readme=False):
    root = Path(root).resolve()
    files = selected_files(root, include_readme=include_readme)
    issues = []
    waived = []
    exceptions = _exceptions(root)
    names = {relative_path(path, root) for path in files}
    if require_complete:
        for name in REQUIRED_FILES:
            if name not in names:
                issues.append(dict(path=name, kind='missing_required_file', line=None,
                                   detail='Required public project component is absent.'))
    if reject_unselected:
        for path in root.rglob('*'):
            if path.is_file() and relative_path(path, root) not in names:
                issues.append(dict(path=relative_path(path, root),
                    kind='unreviewed_file', line=None, detail='File is outside the public-source allowlist.'))
    manifest = []
    for path in files:
        relative = relative_path(path, root)
        if path.is_symlink():
            issues.append(dict(path=relative, kind='symlink', line=None,
                               detail='Source bundles require ordinary files.'))
            continue
        if path.suffix.lower() in FORBIDDEN_SUFFIXES:
            issues.append(dict(path=relative, kind='forbidden_artifact', line=None,
                               detail='Private media, binary or generated cache is not source.'))
            continue
        payload = path.read_bytes()
        manifest.append(dict(path=relative, bytes=len(payload),
                             sha256=hashlib.sha256(payload).hexdigest()))
        if path.suffix.lower() not in TEXT_SUFFIXES and path.name not in {'LICENSE', '.gitignore', '.gitattributes'}:
            continue
        try:
            text = payload.decode('utf-8-sig')
        except UnicodeDecodeError:
            issues.append(dict(path=relative, kind='text_encoding', line=None,
                               detail='Public text files must use UTF-8.'))
            continue
        for line_number, line in enumerate(text.splitlines(), 1):
            for pattern_name, pattern in PATTERNS.items():
                for match in pattern.finditer(line):
                    exception = next((item for item in exceptions
                        if item['path'] == relative and item['pattern'] == pattern_name
                        and item['match'] in line and match.group(0) in item['match']), None)
                    item = dict(path=relative, kind=pattern_name, line=line_number,
                                detail=match.group(0))
                    if exception:
                        waived.append(dict(**item, reason=exception['reason']))
                    else:
                        issues.append(item)
    return dict(status='passed' if not issues else 'blocked',
                scope='Selected public source only. No files were uploaded.',
                readme_status='included_for_editorial_review' if include_readme else 'pending_separate_editorial_task',
                runtime_modules=sorted(runtime_modules(root)),
                issue_count=len(issues), issues=issues, reviewed_exceptions=waived,
                files=manifest, file_count=len(manifest),
                total_bytes=sum(value['bytes'] for value in manifest))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('root', nargs='?', type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument('--report', type=Path)
    parser.add_argument('--allow-incomplete', action='store_true', help='Audit current candidates while docs are still being written.')
    parser.add_argument('--strict-tree', action='store_true', help='Reject files outside the public allowlist in a prepared tree.')
    parser.add_argument('--include-readme', action='store_true', help='Include README files after the separate editorial task is integrated.')
    args = parser.parse_args(argv)
    result = audit(args.root, require_complete=not args.allow_incomplete,
                   reject_unselected=args.strict_tree, include_readme=args.include_readme)
    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps({key:value for key, value in result.items() if key != 'files'}, ensure_ascii=False, indent=2))
    return 0 if result['status'] == 'passed' else 1


if __name__ == '__main__':
    raise SystemExit(main())
