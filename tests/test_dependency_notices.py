import importlib.util
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

spec = importlib.util.spec_from_file_location('collect_dependency_notices',
    Path(__file__).resolve().parents[1] / 'scripts/collect_dependency_notices.py')
notices = importlib.util.module_from_spec(spec)
spec.loader.exec_module(notices)


class DependencyNoticeTests(unittest.TestCase):
    def test_notice_match_avoids_python_modules_in_license_packages(self):
        for name in ('LICENSE', 'licenses/LICENSE.txt', 'COPYING', 'NOTICE.md', 'tk8.6/license.terms'):
            self.assertTrue(notices.notice_file(name), name)
        for name in ('licenses/__init__.py', 'licenses/_spdx.py', 'license.pyc', 'song.wav'):
            self.assertFalse(notices.notice_file(name), name)

    def test_collects_declared_text_hashes_and_runtime_without_private_paths(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            site = root / 'site'
            package = site / 'sample_pkg-1.0.dist-info'
            package.mkdir(parents=True)
            (package / 'METADATA').write_text('Metadata-Version: 2.4\nName: sample-pkg\nVersion: 1.0\nLicense-Expression: MIT\n', encoding='utf-8')
            (package / 'LICENSE').write_text('Sample legal text\n', encoding='utf-8')
            (package / 'RECORD').write_text('sample_pkg-1.0.dist-info/METADATA,,\nsample_pkg-1.0.dist-info/LICENSE,,\n', encoding='utf-8')
            home = root / 'python'
            home.mkdir()
            (home / 'LICENSE.txt').write_text('Python legal text\n', encoding='utf-8')
            output = root / 'notices'
            result = notices.collect(output, roots=[site], names=['sample-pkg'], scopes=(), python_home=home)
            self.assertEqual(result['packages'][0]['declared_license_expression'], 'MIT')
            self.assertEqual(result['packages'][0]['license_files'][0]['sha256'],
                hashlib.sha256((package / 'LICENSE').read_bytes()).hexdigest())
            self.assertEqual(len(result['runtime_license_files']), 1)
            self.assertEqual(result['missing_packages'], [])
            manifest = (output / 'dependency_notices.json').read_text(encoding='utf-8')
            self.assertNotIn(str(root), manifest)
            self.assertFalse(json.loads(manifest)['legal_compliance_certified'])

    def test_missing_dependency_and_undeclared_legal_text_are_reported(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            package = root / 'site' / 'incomplete-1.0.dist-info'
            package.mkdir(parents=True)
            (package / 'METADATA').write_text('Metadata-Version: 2.4\nName: incomplete\nVersion: 1.0\nRequires-Dist: absent-package\n', encoding='utf-8')
            (package / 'RECORD').write_text('incomplete-1.0.dist-info/METADATA,,\n', encoding='utf-8')
            result = notices.collect(root / 'out', roots=[root / 'site'], names=['incomplete'], scopes=(), python_home=root / 'none')
            self.assertEqual(result['missing_packages'], ['absent-package'])
            self.assertTrue(any('No legal text' in message for message in result['manual_review_required']))


if __name__ == '__main__':
    unittest.main()
