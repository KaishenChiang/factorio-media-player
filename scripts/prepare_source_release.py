"""Stage a reviewed source tree and ZIP locally. Never creates a GitHub release."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import time
import zipfile

from check_release import audit


def project_version(root):
    import tomllib
    metadata = tomllib.loads((Path(root) / 'pyproject.toml').read_text(encoding='utf-8-sig'))
    project = metadata['project']
    if project['name'] != 'factorio-media-player':
        raise ValueError('Unexpected public project name.')
    version = project['version']
    if not re.fullmatch(r'[0-9]+(?:\.[0-9]+){1,3}(?:[a-zA-Z0-9.-]+)?', version):
        raise ValueError('Version cannot be used in a source archive name.')
    return version


def prepare(root, output, *, include_readme=False):
    root, output = Path(root).resolve(), Path(output).resolve()
    if output == root or output in root.parents:
        raise ValueError('Output must be a separate child or external staging directory.')
    report = audit(root, include_readme=include_readme)
    if report['status'] != 'passed':
        output.mkdir(parents=True, exist_ok=True)
        failure = output / ('blocked_audit_' + str(time.time_ns()) + '.json')
        failure.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
        raise ValueError('Public-source audit failed. Review ' + str(failure))
    version = project_version(root)
    name = 'factorio-media-player-' + version + '-source'
    stage = output / name
    archive = output / (name + '.zip')
    if stage.exists() or archive.exists():
        raise FileExistsError('A prepared source package already exists. Choose a fresh output directory.')
    output.mkdir(parents=True, exist_ok=True)
    stage.mkdir()
    for item in report['files']:
        source = root / item['path']
        destination = stage / item['path']
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, destination)
    staged_audit = audit(stage, reject_unselected=True, include_readme=include_readme)
    if staged_audit['status'] != 'passed':
        raise RuntimeError('Staged tree did not pass its second audit.')
    # Re-check digests after staging to catch edits that raced with a local copy.
    original = {item['path']:item['sha256'] for item in report['files']}
    copied = {item['path']:item['sha256'] for item in staged_audit['files']}
    if original != copied:
        raise RuntimeError('Source files changed while staging. Keep this directory for review and retry in a new directory.')
    with zipfile.ZipFile(archive, 'x', compression=zipfile.ZIP_DEFLATED, compresslevel=9) as bundle:
        for item in staged_audit['files']:
            bundle.write(stage / item['path'], name + '/' + item['path'])
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    (output / (archive.name + '.sha256')).write_text(digest + '  ' + archive.name + '\n', encoding='ascii')
    manifest = dict(project='factorio-media-player', version=version,
                    source_directory=str(stage), archive=str(archive),
                    archive_sha256=digest, file_count=staged_audit['file_count'],
                    total_source_bytes=staged_audit['total_bytes'],
                    source_audit=staged_audit, github_published=False,
                    binary_release_included=False,
                    readme_included=include_readme,
                    buildable_source=include_readme and (stage / 'README.md').is_file(),
                    status='prepared_for_local_review' if include_readme else 'prepared_components_readme_pending')
    (output / (name + '.manifest.json')).write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding='utf-8')
    return manifest


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument('--output', type=Path, default=Path(__file__).resolve().parents[1] / 'work' / 'publish_stage')
    parser.add_argument('--include-readme', action='store_true', help='Include README after its separate editorial work is approved.')
    args = parser.parse_args(argv)
    result = prepare(args.root, args.output, include_readme=args.include_readme)
    print(json.dumps({key:value for key, value in result.items() if key != 'source_audit'}, ensure_ascii=False, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
