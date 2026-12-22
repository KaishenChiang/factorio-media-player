"""Local trial packaging helpers exclude private media and preserve source."""
import importlib.util
import json
from pathlib import Path
from unittest.mock import patch
import tempfile
import unittest
import xml.etree.ElementTree as ET


spec = importlib.util.spec_from_file_location('factouh_build_local', Path(__file__).resolve().parents[1] / 'scripts' / 'build_local.py')
build_local = importlib.util.module_from_spec(spec)
spec.loader.exec_module(build_local)


class LocalPackagingTests(unittest.TestCase):
    def notice_fixture(self, root):
        for relative in ('LICENSE', 'THIRD_PARTY_NOTICES.md', 'docs/THIRD_PARTY.md', 'docs/DEPENDENCIES.md'):
            path = root / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text('fixture legal text', encoding='utf-8')

    def test_binary_notices_are_required_copied_and_explicitly_not_certified(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary) / 'source';output = Path(temporary) / 'bundle'
            self.notice_fixture(root)
            calls = []
            def collect(command, **options):
                calls.append((command, options))
                target = Path(command[-1]);target.mkdir(parents=True)
                (target / 'dependency_notices.json').write_text(json.dumps(dict(
                    missing_packages=[], packages=[dict(name='fixture', license_files=[dict(file='LICENSE')])],
                    runtime_license_files=[dict(file='python/LICENSE.txt')],
                    manual_review_required=['Review native-library source obligations.'])))
            result = build_local.include_binary_notices(root, output, interpreter='build-python', runner=collect)
            self.assertEqual(calls[0][0][0], 'build-python')
            self.assertTrue(calls[0][1]['check'])
            self.assertTrue((output / 'LICENSE').is_file())
            self.assertTrue((output / 'notices/THIRD_PARTY.md').is_file())
            self.assertFalse(result['legal_compliance_certified'])
            self.assertEqual(result['packages'], 1)

    def test_missing_binary_notice_or_failed_collector_aborts_build(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary) / 'source';output = Path(temporary) / 'bundle'
            root.mkdir()
            with self.assertRaises(FileNotFoundError):build_local.include_binary_notices(root, output)
            self.notice_fixture(root)
            def failed(*args, **kwargs):raise RuntimeError('collector failed')
            with self.assertRaisesRegex(RuntimeError, 'collector failed'):
                build_local.include_binary_notices(root, output, runner=failed)

    def test_product_identity_drives_build_name_and_version(self):
        from factorio_av.product import NAME, LOCAL_VERSION
        self.assertEqual(build_local.NAME, 'factorio-media-player')
        self.assertEqual(build_local.NAME, NAME)
        self.assertEqual(build_local.VERSION, LOCAL_VERSION)

    def test_windows_manifest_enables_long_paths_without_dpi_changes(self):
        manifest = Path(__file__).resolve().parents[1] / 'scripts' / 'factorio-media-player.manifest'
        root = ET.fromstring(manifest.read_text(encoding='utf-8'))
        flags = {element.tag.rsplit('}', 1)[-1]:element for element in root.iter()}
        self.assertEqual(flags['longPathAware'].text, 'true')
        self.assertEqual(flags['requestedExecutionLevel'].attrib['level'], 'asInvoker')
        self.assertNotIn('dpiAware', flags)
        self.assertNotIn('dpiAwareness', flags)

    def test_product_gear_icon_is_checked_into_build_inputs(self):
        icon = Path(__file__).resolve().parents[1] / 'assets' / 'factorio-media-player.ico'
        self.assertTrue(icon.is_file())
        self.assertGreater(icon.stat().st_size, 1000)
        build_script = (Path(__file__).resolve().parents[1] / 'scripts' / 'build_local.py').read_text(encoding='utf-8')
        self.assertIn("'--icon'", build_script)
        self.assertIn('factorio-media-player.ico', build_script)

    def test_source_stage_preserves_runtime_files_without_media_or_bytecode(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / 'source'
            source.mkdir()
            (source / '__pycache__').mkdir()
            (source / 'profiles').mkdir()
            for name in ('worker.py', 'control.lua', 'song.wav', 'coefficients.npy'):
                (source / name).write_text('fixture')
            (source / 'profiles' / 'profile.json').write_text('{}')
            (source / '__pycache__' / 'ignored.py').write_text('fixture')
            destination = root / 'destination'
            build_local.include_source(source, destination)
            self.assertEqual(sorted(path.relative_to(destination).as_posix() for path in destination.rglob('*') if path.is_file()),
                             ['control.lua', 'profiles/profile.json', 'worker.py'])

    def test_source_copy_can_filter_research_modules_and_lua_for_public_app(self):
        with tempfile.TemporaryDirectory() as temporary:
            root=Path(temporary);source=root/'source';source.mkdir()
            (source/'worker.py').write_text('runtime')
            (source/'research.py').write_text('private experiment')
            (source/'control.lua').write_text('validation fixture')
            (source/'profiles').mkdir();(source/'profiles'/'rgb.json').write_text('{}')
            destination=root/'destination'
            build_local.include_source(source,destination,module_names={'worker'},include_lua=False)
            self.assertEqual(sorted(p.relative_to(destination).as_posix() for p in destination.rglob('*') if p.is_file()),
                             ['profiles/rgb.json','worker.py'])

    def test_manifest_allows_python_stdlib_archive_and_rejects_media(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / '_internal').mkdir()
            (root / '_internal' / 'base_library.zip').write_bytes(b'stdlib')
            self.assertEqual(len(build_local.tree_manifest(root)), 1)
            (root / 'song.mp4').write_bytes(b'private media')
            with self.assertRaisesRegex(RuntimeError, 'Unexpected media'):
                build_local.tree_manifest(root)

    def test_bundle_ffmpeg_copies_binary_without_private_source_path(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / 'ffmpeg.exe'
            source.write_bytes(b'ffmpeg fixture')
            output = root / 'bundle'
            completed = type('Completed', (), {'returncode': 0, 'stdout': 'ffmpeg version fixture', 'stderr': ''})()
            with patch.object(build_local.subprocess, 'run', return_value=completed):
                result = build_local.bundle_ffmpeg(source, output)
            bundled = output / 'tools/ffmpeg/ffmpeg.exe'
            notice = output / 'notices/FFMPEG_BUNDLED.txt'
            self.assertEqual(bundled.read_bytes(), source.read_bytes())
            self.assertEqual(result['path'], 'tools/ffmpeg/ffmpeg.exe')
            self.assertIn('license_review_required: true', notice.read_text(encoding='utf-8'))
            self.assertNotIn(str(source), notice.read_text(encoding='utf-8'))


if __name__ == '__main__':
    unittest.main()
