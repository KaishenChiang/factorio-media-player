import tempfile
from pathlib import Path
import unittest
from unittest.mock import patch

import numpy as np

from factorio_av import converter


class ConverterFramePaddingTests(unittest.TestCase):
    def test_audio_grid_can_round_up_one_video_frame_and_hold_last_frame(self):
        source = np.zeros((23, 54, 96, 3), np.uint8)
        source[-1] = 123
        audio = np.zeros((24 * 1470, 2), np.float32)
        with tempfile.TemporaryDirectory() as temporary:
            input_path = Path(temporary) / 'synthetic.mp4'
            input_path.write_bytes(b'synthetic fixture')
            with patch.object(converter, 'probe') as probe, patch.object(converter, 'decode',
                    return_value=(source, audio, 24, dict(decoded_frames=23))):
                from factorio_av.media_input import MediaInfo
                probe.return_value = MediaInfo('synthetic', .4, True, True, 6, 4)
                folder, frames, decoded_audio, report = converter.prepare(
                    input_path, 'av', '96x54', Path(temporary), color='rgb555',
                    audio_quality='fast', audio_device='cpu', log=lambda _: None)
                self.assertEqual(frames.shape[0], 24)
                np.testing.assert_array_equal(np.asarray(frames)[23], np.asarray(frames)[22])
                self.assertEqual(report['media_ticks'], 48)
                frames.flush()
                del frames


if __name__ == '__main__':
    unittest.main()
