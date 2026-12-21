import json
import struct
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from factorio_av import media_input


class MediaInputDurationTests(unittest.TestCase):
    def test_zero_soundfile_duration_is_unavailable(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'zero.mp4'
            path.write_bytes(b'not-a-soundfile')
            with patch.object(media_input.sf, 'info', return_value=SimpleNamespace(duration=0.0)):
                self.assertIsNone(media_input.exact_container_duration(path))

    def test_ffmpeg_banner_is_used_when_container_helper_returns_zero(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'synthetic_unicode.mp4'
            path.write_bytes(b'fixture')
            banner = ("Input #0, mov,mp4,m4a,3gp,3g2,mj2, from 'x':\n"
                      "  Duration: 00:03:39.20, start: 0.000000, bitrate: 443 kb/s\n"
                      "    Stream #0:0: Video: h264, 512x384, 30 fps\n"
                      "    Stream #0:1: Audio: aac, 44100 Hz, stereo\n").encode()
            completed = SimpleNamespace(stderr=banner)
            with patch.object(media_input, 'ffmpeg', return_value='ffmpeg.exe'), \
                 patch.object(media_input.shutil, 'which', return_value=None), \
                 patch.object(media_input.subprocess, 'run', return_value=completed), \
                 patch.object(media_input, 'exact_container_duration', return_value=0.0):
                info = media_input.probe(path)
            self.assertAlmostEqual(info.duration, 219.2)
            self.assertTrue(info.video)
            self.assertTrue(info.audio)
            self.assertEqual((info.width, info.height), (512, 384))
            self.assertEqual(info.probe_backend, 'ffmpeg')

    def test_ffprobe_zero_duration_falls_back_to_ffmpeg_banner(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'zero_metadata.mp4'
            path.write_bytes(b'fixture')
            ffprobe_json = {
                'streams': [
                    {'codec_type': 'video', 'width': 512, 'height': 384,
                     'sample_aspect_ratio': '1:1', 'avg_frame_rate': '30/1',
                     'duration': 'N/A'},
                    {'codec_type': 'audio', 'duration': '0'},
                ],
                'format': {'duration': 'not-a-number'},
            }
            banner = ("Input #0, mov,mp4,m4a,3gp,3g2,mj2, from 'x':\n"
                      "  Duration: 00:03:39.20, start: 0.000000, bitrate: 443 kb/s\n"
                      "    Stream #0:0: Video: h264, 512x384, 30 fps\n"
                      "    Stream #0:1: Audio: aac, 44100 Hz, stereo\n").encode()
            with patch.object(media_input, 'ffmpeg', return_value='ffmpeg.exe'), \
                 patch.object(media_input.shutil, 'which', return_value='ffprobe.exe'), \
                 patch.object(media_input, 'run_media', return_value=SimpleNamespace(stdout=json.dumps(ffprobe_json).encode())), \
                 patch.object(media_input, 'exact_container_duration', return_value=0.0), \
                 patch.object(media_input.subprocess, 'run', return_value=SimpleNamespace(stderr=banner)):
                info = media_input.probe(path)
            self.assertAlmostEqual(info.duration, 219.2)
            self.assertTrue(info.video)
            self.assertTrue(info.audio)

    def test_positive_iso_mvhd_duration_remains_exact(self):
        def box(kind, payload):
            return struct.pack('>I4s', 8 + len(payload), kind) + payload
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'fixture.mp4'
            payload = bytes([0, 0, 0, 0]) + b'\0' * 8 + struct.pack('>II', 90000, 27000001)
            path.write_bytes(box(b'ftyp', b'isom') + box(b'moov', box(b'mvhd', payload)))
            with patch.object(media_input.sf, 'info', side_effect=RuntimeError('unsupported')):
                self.assertAlmostEqual(media_input.exact_container_duration(path), 300 + 1 / 90000)

    def test_bundled_ffmpeg_is_selected_before_system_path(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            bundled = root / 'tools' / 'ffmpeg' / 'ffmpeg.exe'
            bundled.parent.mkdir(parents=True)
            bundled.write_bytes(b'fixture')
            with patch.object(media_input, '_bundled_ffmpeg_candidates', return_value=iter([bundled])), \
                 patch.object(media_input.shutil, 'which', return_value='C:/system/ffmpeg.exe'):
                self.assertEqual(media_input.ffmpeg(), str(bundled.resolve()))


if __name__ == '__main__':
    unittest.main()
