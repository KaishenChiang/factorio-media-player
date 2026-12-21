import importlib.util
from pathlib import Path
import tempfile
import unittest
import wave

spec=importlib.util.spec_from_file_location('make_demo',Path(__file__).resolve().parents[1]/'scripts/make_demo.py')
demo=importlib.util.module_from_spec(spec);spec.loader.exec_module(demo)


class SyntheticDemoTests(unittest.TestCase):
    def test_audio_is_original_stereo_and_existing_files_are_kept(self):
        with tempfile.TemporaryDirectory() as temp:
            result=demo.make_demo(temp,seconds=.1,audio_only=True)
            self.assertTrue(result['original_synthetic'])
            with wave.open(str(Path(temp)/result['wav']),'rb') as stream:
                self.assertEqual(stream.getnchannels(),2)
                self.assertEqual(stream.getnframes(),4410)
                self.assertEqual(stream.getsampwidth(),2)
            with self.assertRaises(FileExistsError):demo.make_demo(temp,seconds=.1,audio_only=True)

    def test_demo_duration_is_bounded(self):
        for value in (0,11,float('nan')):
            with self.assertRaises(ValueError):demo.make_demo('.',seconds=value,audio_only=True)
