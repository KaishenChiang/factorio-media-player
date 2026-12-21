import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

import numpy as np

from factorio_av import converter
from factorio_av import converter_audio
from factorio_av.launcher import runtime_command
from factorio_av.media_input import MediaInfo


class ConverterReleaseOptionsTests(unittest.TestCase):
    def test_cli_passes_two_audio_settings(self):
        with patch.object(sys, 'argv', ['converter', 'test.mp4', '--audio-quality', 'fast',
            '--audio-device', 'cpu', '--color', 'rgb333']), patch.object(converter, 'convert') as run:
            converter.main()
        self.assertEqual(run.call_args.kwargs['audio_quality'], 'fast')
        self.assertEqual(run.call_args.kwargs['audio_device'], 'cpu')
        self.assertEqual(run.call_args.kwargs['color'], 'rgb333')

    def test_parameter_changes_preserve_old_result_and_share_audio_cache(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / 'source.bin'
            source.write_bytes(b'synthetic media identity')
            info = MediaInfo(str(source), .1, True, False, 96, 54)
            frames = np.zeros((3, 54, 96, 3), np.uint8)
            output = root / 'result'
            with patch.object(converter, 'probe', return_value=info), patch.object(converter,
                'decode', return_value=(frames, None, 3, {})):
                first, _, _, one = converter.prepare(source, 'video', '96x54', output, color='rgb555', log=lambda _: None)
                marker = first / 'blueprint.txt'
                marker.write_text('keep existing artifact')
                second, _, _, two = converter.prepare(source, 'video', '96x54', output, color='rgb333', log=lambda _: None)
                again, _, _, _ = converter.prepare(source, 'video', '96x54', output, color='rgb333', log=lambda _: None)
                self.assertNotEqual(first, second)
                self.assertEqual(second, again)
                self.assertEqual(marker.read_text(), 'keep existing artifact')
                self.assertEqual(one['audio_cache_root'], two['audio_cache_root'])
                self.assertEqual(two['video_encoding']['temporal_deadband'], 1)

    def test_new_audio_identity_ignores_video_profile_only_changes(self):
        reference = np.zeros((735, 2), np.float32)
        bank = [dict(instrument=3, note=0, name='test', audio=reference)]
        before = converter_audio.identity(reference, bank, quality='high')
        with patch.object(converter_audio, 'PROFILE_SHA', 'video-only-change'):
            after = converter_audio.identity(reference, bank, quality='high')
        self.assertEqual(before, after)

    def test_launcher_configuration_is_local_and_optional(self):
        with tempfile.TemporaryDirectory() as temp:
            config = Path(temp) / 'local.json'
            command, env = runtime_command(config, ['--help'])
            self.assertEqual(command[0], str(Path(sys.executable).resolve()))
            self.assertEqual(command[1:], ['-m', 'factorio_av.converter', '--help'])
            config.write_text(json.dumps(dict(python=sys.executable, separator_python=sys.executable)))
            command, env = runtime_command(config)
            self.assertEqual(env['FACTOU_DEMUCS_PYTHON'], str(Path(sys.executable).resolve()))
            config.write_text(json.dumps(dict(python='missing-executable')))
            with self.assertRaises(ValueError):
                runtime_command(config)


if __name__ == '__main__':
    unittest.main()
