"""Public-source staging excludes developer history and private runtime data."""
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import unittest
import zipfile


SCRIPTS = Path(__file__).resolve().parents[1] / 'scripts'
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))
from check_release import (PATTERNS, REQUIRED_FILES, audit, is_selected,
                           runtime_modules, selected_files)
from prepare_source_release import prepare


class SourceReleaseTests(unittest.TestCase):
    def fixture(self, root):
        for name in REQUIRED_FILES:
            path = root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text('# reviewed fixture\n', encoding='utf-8')
        (root / 'pyproject.toml').write_text(
            '[project]\nname="factorio-media-player"\nversion="0.1.3"\n', encoding='utf-8')
        package = root / 'src/factorio_av'
        (package / 'product.py').write_text('NAME="factorio-media-player"\n', encoding='utf-8')
        (package / 'converter.py').write_text('from . import product\nfrom .lazy import entry\n', encoding='utf-8')
        (package / 'lazy.py').write_text('def entry():\n    from . import cache\n', encoding='utf-8')
        (package / 'cache.py').write_text('CACHE_VERSION=1\n', encoding='utf-8')
        (package / 'old_research.py').write_text('UNPUBLISHED=True\n', encoding='utf-8')
        return package

    def test_allowlist_excludes_media_work_history_and_private_configuration(self):
        for name in ('work/private.py', 'HANDOFF_NEXT.md', '.factorio-media-player-runtime.json',
                     'releases/program.exe', 'music/song.mp3', 'docs/AUDIO_OLD.md',
                     'src/factorio_av/__pycache__/test.py', 'tests/fixture.npy'):
            self.assertFalse(is_selected(name), name)
        for name in ('src/factorio_av/converter.py', 'tests/test_converter.py',
                     '.github/workflows/ci.yml', 'docs/BUILDING.md'):
            self.assertTrue(is_selected(name), name)

    def test_runtime_closure_contains_lazy_imports_and_excludes_old_research(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            self.fixture(root)
            modules = runtime_modules(root)
            self.assertTrue({'converter', 'product', 'lazy', 'cache'} <= modules)
            self.assertNotIn('old_research', modules)
            names = {path.relative_to(root).as_posix() for path in selected_files(root)}
            self.assertNotIn('src/factorio_av/old_research.py', names)

    def test_tests_importing_excluded_modules_are_not_silently_bundled(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.fixture(root)
            tests = root / 'tests'
            tests.mkdir()
            (tests / 'test_product.py').write_text('from factorio_av.product import NAME\n')
            (tests / 'test_research.py').write_text('from factorio_av.old_research import UNPUBLISHED\n')
            names = {path.name for path in selected_files(root)}
            self.assertIn('test_product.py', names)
            self.assertNotIn('test_research.py', names)

    def test_private_user_paths_and_tokens_are_reported_without_uploading(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            package = self.fixture(root)
            private = 'C:' + '/Users/' + 'private-user/project'
            token = 'ghp_' + 'A' * 36
            (package / 'product.py').write_text('PATH=' + repr(private) + '\nTOKEN=' + repr(token), encoding='utf-8')
            result = audit(root)
            kinds = {item['kind'] for item in result['issues']}
            self.assertIn('private_user_path', kinds)
            self.assertIn('github_token', kinds)
            self.assertEqual(result['status'], 'blocked')

    def test_exact_review_exception_has_reason_and_does_not_waive_other_files(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            package = self.fixture(root)
            fake = 'D:' + '/synthetic/root'
            (package / 'product.py').write_text('PATH=' + repr(fake), encoding='utf-8')
            allow = root / 'scripts/release_allowlist.json'
            allow.parent.mkdir(exist_ok=True)
            allow.write_text(json.dumps({'exceptions':[
                dict(path='src/factorio_av/product.py', pattern='absolute_development_path',
                     match=fake, reason='Explicit fictional test fixture.'),
                dict(path='scripts/release_allowlist.json', pattern='absolute_development_path',
                     match=fake, reason='Exact fictional value documented in the exception file.')]}), encoding='utf-8')
            result = audit(root)
            self.assertEqual(result['status'], 'passed', result['issues'])
            self.assertEqual(len(result['reviewed_exceptions']), 3)
            (package / 'cache.py').write_text('PATH=' + repr(fake), encoding='utf-8')
            self.assertEqual(audit(root)['status'], 'blocked')

    def test_readme_is_reserved_for_the_separate_editorial_task(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.fixture(root)
            (root / 'README.md').write_text('Editorial draft')
            self.assertNotIn('README.md', {p.name for p in selected_files(root)})
            self.assertIn('README.md', {p.name for p in selected_files(root, include_readme=True)})
            self.assertEqual(audit(root)['readme_status'], 'pending_separate_editorial_task')

    def test_staging_creates_zip_hash_manifest_and_preserves_existing_output(self):
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            root = base / 'source'
            root.mkdir()
            self.fixture(root)
            (root / 'README.md').write_text('Separately supplied readme', encoding='utf-8')
            output = base / 'artifacts'
            result = prepare(root, output, include_readme=True)
            archive = Path(result['archive'])
            self.assertTrue(archive.is_file())
            self.assertFalse(result['github_published'])
            self.assertTrue(result['buildable_source'])
            self.assertTrue(Path(str(archive) + '.sha256').is_file())
            with zipfile.ZipFile(archive) as bundle:
                names = bundle.namelist()
            self.assertTrue(any(name.endswith('/README.md') for name in names))
            self.assertFalse(any('old_research' in name for name in names))
            with self.assertRaises(FileExistsError):
                prepare(root, output, include_readme=True)

    def test_failed_audit_produces_a_report_and_no_archive(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary) / 'source'
            root.mkdir()
            output = Path(temporary) / 'output'
            with self.assertRaises(ValueError):
                prepare(root, output)
            self.assertTrue(list(output.glob('blocked_audit_*.json')))
            self.assertFalse(list(output.glob('*.zip')))


if __name__ == '__main__':
    unittest.main()
