"""File protocol remains usable without a console or a visible game."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import numpy as np

from factorio_av import desktop_worker as worker
from factorio_av.media_input import MediaInfo


class DesktopWorkerTests(unittest.TestCase):
    def run_request(self, root, **options):
        request = dict(action='probe',input_file='synthetic.wav',events_file=str(root/'events.jsonl'),
                       log_file=str(root/'worker.log'),cancel_file=str(root/'cancel.requested'))
        request.update(options)
        path = root / 'request.json'
        path.write_text(json.dumps(request),encoding='utf-8')
        result = worker.main(path)
        events = [json.loads(line) for line in (root/'events.jsonl').read_text(encoding='utf-8').splitlines()]
        return result,events

    def test_probe_uses_durable_started_and_done_events(self):
        info = MediaInfo('synthetic.wav',.25,False,True)
        with tempfile.TemporaryDirectory() as temporary, patch('factorio_av.media_input.probe',return_value=info) as probe:
            code,events = self.run_request(Path(temporary))
            self.assertEqual(code,0)
            self.assertEqual([value['kind'] for value in events],['started','done'])
            self.assertEqual(events[-1]['report']['duration'],.25)
            self.assertEqual(events[-1]['action'],'probe')
            probe.assert_called_once_with('synthetic.wav')
            self.assertTrue(all('log_file' in value and 'elapsed_seconds' in value for value in events))

    def test_preflight_estimates_rom_before_conversion_prepare(self):
        with tempfile.TemporaryDirectory() as temporary:
            root=Path(temporary)
            risk=dict(level='warning',metrics=dict(txt_bytes=120_000_000))
            info=MediaInfo('synthetic.mp4',30,True,True,160,90)
            with patch('factorio_av.media_input.probe',return_value=info), \
                    patch('factorio_av.resource_risk.estimate_video_file',return_value=risk) as estimate, \
                    patch('factorio_av.converter.prepare') as prepare:
                code,events=self.run_request(root,action='preflight',input_file='synthetic.mp4',
                    content='av',resolution='160x90',color='rgb555')
            self.assertEqual(code,0)
            self.assertEqual(events[-1]['action'],'preflight')
            self.assertEqual(events[-1]['report']['risk'],risk)
            estimate.assert_called_once_with(info,'160x90',color='rgb555')
            prepare.assert_not_called()

    def test_device_preflight_returns_gpu_unavailable_reason_without_conversion(self):
        with tempfile.TemporaryDirectory() as temporary, \
                patch('factorio_av.audio_options.probe_audio_device',return_value=dict(
                    available=False,requested='cuda',reason='CuPy missing')), \
                patch('factorio_av.converter.prepare') as prepare:
            code,events=self.run_request(Path(temporary),action='device_preflight',audio_device='cuda')
        self.assertEqual(code,0)
        self.assertEqual(events[-1]['action'],'device_preflight')
        self.assertFalse(events[-1]['report']['available'])
        self.assertIn('CuPy missing',events[-1]['report']['reason'])
        prepare.assert_not_called()

    def test_conversion_device_race_uses_structured_gpu_error(self):
        with tempfile.TemporaryDirectory() as temporary, \
                patch('factorio_av.converter_audio.game_data',return_value=Path(temporary)), \
                patch('factorio_av.audio_options.resolve_audio_device',side_effect=ValueError('CUDA vanished')), \
                patch('factorio_av.converter.prepare') as prepare:
            code,events=self.run_request(Path(temporary),action='convert',content='audio',
                audio_quality='high',audio_device='cuda',output_dir=str(Path(temporary)/'output'))
        self.assertEqual(code,1)
        self.assertEqual(events[-1]['kind'],'error')
        self.assertEqual(events[-1]['error_code'],'audio_device_unavailable')
        self.assertIn('CUDA vanished',events[-1]['detail'])
        prepare.assert_not_called()

    def test_environment_emits_capabilities_without_conversion(self):
        report = dict(cuda=dict(available=False),separator=dict(available=False))
        with tempfile.TemporaryDirectory() as temporary, patch.object(worker,'environment_report',return_value=report), \
                patch('factorio_av.converter.prepare') as prepare:
            code,events = self.run_request(Path(temporary),action='environment')
            self.assertEqual(code,0)
            self.assertEqual(events[-1]['report'],report)
            prepare.assert_not_called()

    def test_failures_are_terminal_events_and_full_local_tracebacks(self):
        with tempfile.TemporaryDirectory() as temporary, patch('factorio_av.media_input.probe',side_effect=ValueError('bad synthetic input')):
            root=Path(temporary)
            code,events=self.run_request(root)
            self.assertEqual(code,1)
            self.assertEqual(events[-1]['kind'],'error')
            self.assertEqual(events[-1]['error_type'],'ValueError')
            self.assertEqual(events[-1]['message'],'bad synthetic input')
            self.assertIn('Traceback',(root/'worker.log').read_text(encoding='utf-8'))

    def test_unknown_action_is_rejected_without_spawning(self):
        with tempfile.TemporaryDirectory() as temporary:
            code,events=self.run_request(Path(temporary),action='unexpected')
            self.assertEqual(code,1)
            self.assertEqual(events[-1]['kind'],'error')

    def test_environment_report_keeps_missing_optional_separator_nonfatal(self):
        with patch('factorio_av.media_input.ffmpeg',return_value='ffmpeg.exe'), \
                patch('factorio_av.converter_audio.game_data',side_effect=ValueError('game absent')), \
                patch('factorio_av.cuda_audio.cuda_status',return_value=dict(available=False,name=None,reason='CPU only')), \
                patch('factorio_av.audio_options.separator_python',side_effect=ValueError('separator absent')):
            report=worker.environment_report()
        self.assertEqual(report['ffmpeg'],'ffmpeg.exe')
        self.assertIsNone(report['game_data'])
        self.assertIn('game absent',report['errors'])
        self.assertFalse(report['separator']['available'])
        self.assertIn('separator absent',report['separator']['reason'])

    def test_silent_high_quality_conversion_does_not_require_separator(self):
        with tempfile.TemporaryDirectory() as temporary:
            root=Path(temporary);result=root/'result';result.mkdir()
            (result/'result.json').write_text('{}',encoding='utf-8')
            prepared=(result,np.empty((1,0,0,3),np.uint8),np.zeros((1470,2),np.float32),{})
            with patch('factorio_av.converter.prepare',return_value=prepared), \
                    patch('factorio_av.converter.finish',return_value=result), \
                    patch('factorio_av.converter_audio.game_data',return_value=root/'data'), \
                    patch('factorio_av.audio_options.resolve_audio_device',return_value=dict(backend='cpu')), \
                    patch('factorio_av.audio_options.separator_python',side_effect=AssertionError('silence needs no separator'))as separator:
                code,events=self.run_request(root,action='convert',content='audio',audio_quality='high',
                                             audio_device='cpu',output_dir=str(root/'output'))
            self.assertEqual(code,0,events)
            self.assertEqual(events[-1]['kind'],'done')
            self.assertIn('desktop_conversion_seconds',events[-1]['report'])
            separator.assert_not_called()

    def test_cancel_file_terminates_at_next_logged_conversion_checkpoint(self):
        with tempfile.TemporaryDirectory() as temporary:
            root=Path(temporary);(root/'cancel.requested').touch()
            def prepare(*args,**options):
                options['log']('synthetic checkpoint')
                raise AssertionError('Cancellation did not stop preparation')
            with patch('factorio_av.converter.prepare',side_effect=prepare), \
                    patch('factorio_av.converter.finish')as finish:
                code,events=self.run_request(root,action='convert',content='video',output_dir=str(root/'output'))
            self.assertEqual(code,2,events)
            self.assertEqual(events[-1]['kind'],'cancelled')
            finish.assert_not_called()

    def test_optional_txt_export_keeps_work_separate_and_returns_public_parent(self):
        with tempfile.TemporaryDirectory() as temporary:
            root=Path(temporary);media=root/'test movie.mp4';media.write_bytes(b'synthetic')
            result=root/'internal-result';result.mkdir()
            (result/'result.json').write_text('{}',encoding='utf-8')
            (result/'blueprint.txt').write_text('0synthetic-blueprint',encoding='utf-8')
            prepared=(result,np.empty((1,0,0,3),np.uint8),None,dict(media_ticks=24))
            with patch('factorio_av.converter.prepare',return_value=prepared)as prepare, \
                    patch('factorio_av.converter.finish',return_value=result):
                code,events=self.run_request(root,action='convert',input_file=str(media),content='video',
                    output_dir=str(root),export_txt=True,language='en',resolution='96x54',color='rgb333')
            self.assertEqual(code,0,events)
            self.assertIn('.factorio-media-player',str(prepare.call_args.args[3]))
            final=events[-1]
            self.assertTrue(Path(final['folder']).samefile(root))
            exported=Path(final['blueprint'])
            self.assertEqual(exported.name,'test movie_96x54_rgb333_only-video.txt')
            self.assertEqual(exported.read_text(),'0synthetic-blueprint')
            self.assertEqual(final['report']['work_folder'],str(result))
            self.assertEqual(final['overall_fraction'],1.)
            self.assertEqual(final['language'],'en')
            self.assertTrue(all('message_key'in event and 'eta_seconds_range'in event for event in events))


if __name__ == '__main__':
    unittest.main()
