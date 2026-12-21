"""Collect installed dependency notices without importing optional runtimes.

Run this with the interpreter used to build a binary, or pass additional local
site-packages directories. Outputs intentionally omit absolute environment paths.
The manifest is evidence for manual release review, not a legal certification.
"""
from __future__ import annotations

import argparse
import hashlib
from importlib import metadata
import json
from pathlib import Path, PurePosixPath
import re
import shutil
import sys
import sysconfig


SCOPES = {
    'core': ('numpy', 'scipy', 'pillow', 'soundfile', 'threadpoolctl'),
    'quality': ('demucs-infer',),
    'cuda': ('cupy-cuda12x', 'cupy-cuda13x'),
    'build': ('pyinstaller',),
}
NOTICE_NAME = re.compile(r'^(?:licen[cs]e(?:[._-].*)?|copying(?:[._-].*)?|notice(?:[._-].*)?|authors(?:[._-].*)?)$', re.I)
NATIVE_SUFFIXES = ('.dll', '.pyd', '.so', '.dylib')


def canonical(name):
    return re.sub(r'[-_.]+', '-', name).lower()


def notice_file(path):
    """Match legal texts, excluding Python modules inside a licenses package."""
    value = PurePosixPath(str(path).replace('\\', '/'))
    return bool(NOTICE_NAME.fullmatch(value.name)) and value.suffix.lower() not in ('.py', '.pyc', '.pyd')


def installed_distributions(roots):
    result = {}
    for distribution in metadata.distributions(path=[str(path) for path in roots]):
        name = distribution.metadata.get('Name')
        if name:
            key = canonical(name)
            if key in result and result[key].version != distribution.version:
                raise ValueError('Conflicting installed versions for ' + name + '. Collect each environment separately.')
            result[key] = distribution
    return result


def dependency_names(distribution):
    """Resolve normal runtime markers and exclude optional extras.

    packaging is part of the build toolchain. When absent, names are collected
    conservatively and the manifest records that marker review is required.
    """
    try:
        from packaging.requirements import Requirement
    except ImportError:
        names = []
        for value in distribution.requires or ():
            found = re.match(r'[A-Za-z0-9][A-Za-z0-9_.-]*', value)
            if found:
                names.append(canonical(found[0]))
        return names, False
    names = []
    for value in distribution.requires or ():
        requirement = Requirement(value)
        if requirement.marker is None or requirement.marker.evaluate({'extra': ''}):
            names.append(canonical(requirement.name))
    return names, True


def selected_distributions(available, names):
    pending = [canonical(name) for name in names]
    selected, missing = {}, set()
    markers_complete = True
    while pending:
        name = pending.pop()
        if name in selected or name in missing:
            continue
        distribution = available.get(name)
        if distribution is None:
            missing.add(name)
            continue
        selected[name] = distribution
        dependencies, evaluated = dependency_names(distribution)
        markers_complete &= evaluated
        pending.extend(dependencies)
    return selected, sorted(missing), markers_complete


def _inside(path, roots):
    return any(path.is_relative_to(root.resolve()) for root in roots)


def _copy_notice(source, relative, output):
    destination = output / relative
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, destination)
    payload = destination.read_bytes()
    return dict(file=relative.as_posix(), bytes=len(payload), sha256=hashlib.sha256(payload).hexdigest())


def collect(output, *, roots=None, names=None, scopes=('core',), python_home=None):
    # Effective runtime dependencies can be inherited through a local .pth
    # file. Include all active site-packages roots, without importing them.
    default_roots = [sysconfig.get_paths()['purelib'], *[entry for entry in sys.path
        if entry and Path(entry).name.lower() in ('site-packages', 'dist-packages')]]
    roots = list(dict.fromkeys(Path(path).resolve() for path in (roots or default_roots)))
    output = Path(output).resolve()
    output.mkdir(parents=True, exist_ok=True)
    available = installed_distributions(roots)
    requested = list(names or ())
    for scope in scopes:
        requested.extend(SCOPES[scope])
    # Either CUDA variant satisfies the optional CUDA scope on this machine.
    if 'cuda' in scopes:
        variants = [name for name in SCOPES['cuda'] if canonical(name) in available]
        if variants:
            requested = [name for name in requested if name not in SCOPES['cuda']] + variants
    selected, missing, markers_complete = selected_distributions(available, requested)
    packages = []
    review = []
    if missing:
        review.append('Some selected distributions or their runtime dependencies are absent from the inspected environment.')
    if not markers_complete:
        review.append('The packaging module was unavailable. Dependency environment markers require manual review.')
    for name, distribution in sorted(selected.items()):
        legal, native = [], []
        for entry in distribution.files or ():
            relative = PurePosixPath(str(entry).replace('\\', '/'))
            located = Path(distribution.locate_file(entry)).resolve()
            if not located.is_file() or not _inside(located, roots):
                continue
            if str(relative).lower().endswith(NATIVE_SUFFIXES):
                native.append(relative.name)
            if notice_file(relative) and '..' not in relative.parts and not relative.is_absolute():
                legal.append(_copy_notice(located, Path('licenses') / name / Path(*relative.parts), output))
        license_field = distribution.metadata.get('License')
        expression = distribution.metadata.get('License-Expression')
        if license_field:
            target = output / 'licenses' / name / 'METADATA-LICENSE.txt'
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(license_field + '\n', encoding='utf-8')
            legal.append(dict(file=target.relative_to(output).as_posix(), bytes=target.stat().st_size,
                              sha256=hashlib.sha256(target.read_bytes()).hexdigest(), source='installed METADATA License field'))
        if not legal:
            review.append('No legal text was found in installed package ' + distribution.metadata['Name'] + '.')
        packages.append(dict(name=distribution.metadata['Name'], version=distribution.version,
            declared_license_expression=expression, declared_license_field=license_field,
            project_urls=distribution.metadata.get_all('Project-URL') or [],
            license_files=legal, native_binaries=sorted(set(native)),
            manual_native_component_review=bool(native)))

    runtime = []
    home = Path(python_home or sys.base_prefix).resolve()
    for entry in [home / 'LICENSE.txt', *sorted((home / 'tcl').glob('*/license.terms'))]:
        if entry.is_file():
            runtime.append(_copy_notice(entry, Path('licenses/python-runtime') / entry.relative_to(home), output))
    if not runtime:
        review.append('Python and Tcl/Tk runtime texts were not found. Supply the actual binary-build Python home for a desktop distribution.')
    review.extend([
        'Inspect bundled native libraries and their exact versions. Metadata alone does not prove complete notice or source-offer compliance.',
        'Model weights, FFmpeg, NVIDIA runtimes, game assets and user media have independent terms. This inventory grants no additional rights.',
    ])
    result = dict(schema=1, scopes=list(scopes), python_version=sys.version.split()[0],
                  requested_packages=sorted(set(requested)), packages=packages,
                  missing_packages=missing, dependency_markers_evaluated=markers_complete,
                  runtime_license_files=runtime, manual_review_required=review,
                  legal_compliance_certified=False, absolute_environment_paths_included=False)
    (output / 'dependency_notices.json').write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    lines = ['# Third-party dependency notices', '',
             'Generated from the inspected installed environment. Declared metadata is recorded without relicensing components.', '',
             '| Component | Version | Declared license |', '| --- | --- | --- |']
    for package in packages:
        field = package['declared_license_expression'] or package['declared_license_field'] or 'Not declared'
        field = field.splitlines()[0].replace('|', '\\|')
        lines.append(f"| {package['name']} | {package['version']} | {field} |")
    lines.extend(['', 'License texts and hashes are listed in `dependency_notices.json` and copied under `licenses/`.', '',
                  '## Manual review', ''])
    lines.extend('- ' + item for item in review)
    (output / 'THIRD_PARTY_NOTICES.md').write_text('\n'.join(lines) + '\n', encoding='utf-8')
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--site-packages', type=Path, action='append')
    parser.add_argument('--scope', choices=tuple(SCOPES), action='append')
    parser.add_argument('--include', action='append', default=[])
    parser.add_argument('--python-home', type=Path)
    args = parser.parse_args()
    result = collect(args.output, roots=args.site_packages, names=args.include,
                     scopes=tuple(args.scope or ('core',)), python_home=args.python_home)
    print(json.dumps(dict(packages=len(result['packages']), missing=result['missing_packages'],
                          runtime_texts=len(result['runtime_license_files']), manual_review=True)))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
