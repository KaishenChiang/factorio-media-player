import os
from pathlib import Path
import shutil
import tempfile
import unittest

from factorio_av.local_paths import internal_path
from factorio_av.converter_audio import cache_folder


class LocalPathsTests(unittest.TestCase):
    def test_internal_paths_are_absolute_and_idempotent(self):
        path = internal_path('work/local-path-test')
        self.assertTrue(path.is_absolute())
        self.assertEqual(internal_path(path), path)
        if os.name == 'nt':self.assertTrue(str(path).startswith('\\\\?\\'))

    def test_nested_long_cache_path_reads_and_writes_without_system_changes(self):
        # Use the same explicit extended prefix during cleanup. Ordinary
        # TemporaryDirectory cleanup can itself hit Windows MAX_PATH.
        root = Path(tempfile.mkdtemp(prefix='factouh-long-path-'))
        try:
            folder = cache_folder(root / ('a'*100) / ('b'*100), {'long-cache-test':True})
            self.assertGreater(len(str(folder)),260)
            path = folder / 'checkpoint.json'
            path.write_text('{"complete":true}',encoding='utf-8')
            self.assertEqual(path.read_text(encoding='utf-8'),'{"complete":true}')
        finally:
            shutil.rmtree(internal_path(root))
