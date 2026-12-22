import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from factorio_av.desktop_progress import (ProgressTracker, desktop_work_folder, app_work_folder,
                                          export_blueprint_txt, safe_stem)


class DesktopProgressTests(unittest.TestCase):
    def test_first_estimate_is_unknown_then_uses_real_step_elapsed(self):
        clock=[0.]
        tracker=ProgressTracker(clock=lambda:clock[0])
        self.assertIsNone(tracker.observe('拟合原音轨K3系数')['eta_seconds_range'])
        tracker.observe('音频阶段 quality')
        clock[0]=10.
        value=tracker.observe('音频阶段 budget128')
        self.assertEqual(value['stage'],'audio_baseline')
        self.assertTrue(value['estimated'])
        self.assertGreater(value['eta_seconds_range'][0],0)
        self.assertEqual(value['eta_scope'],'current_audio_phase')

    def test_long_audio_chunks_progress_and_scope_are_not_whole_conversion(self):
        tracker=ProgressTracker(duration_seconds=30)
        value=tracker.observe('音频 high 分块 1/4，本阶段预计剩余 1.2—2.4 分钟（随实际耗时更新）')
        self.assertEqual(value['stage_fraction'],.25)
        self.assertEqual(value['eta_seconds_range'],[138.,138.])
        self.assertEqual(value['message_args'],dict(completed=1,total=4))
        self.assertLess(value['overall_fraction'],.78)

    def test_vocal_uses_separate_phase_and_progress_never_recedes(self):
        tracker=ProgressTracker()
        values=[]
        for line in ['探测并解码媒体','应用固定J3图像处理','拟合原音轨K3系数',
                     '音频阶段 quality','Joint objective call 80, loss 1, 1s',
                     '音频阶段 quality','音频阶段 k3','人声优先K3细化，120轮',
                     '量化音量、调度轨道并检查176声音预设安全预算','生成原版电路与蓝图TXT']:
            values.append(tracker.observe(line)['overall_fraction'])
        self.assertEqual(values,sorted(values))
        result=tracker.snapshot('done',1.,1.)
        self.assertEqual(result['overall_fraction'],1.)

    def test_objective_uses_calls_as_estimate_not_exact_iterations(self):
        clock=[0.]
        tracker=ProgressTracker(clock=lambda:clock[0])
        tracker.observe('拟合原音轨K3系数');tracker.observe('音频阶段 quality')
        tracker.observe('Joint objective call 10, loss 1, 1s')
        clock[0]=3.
        value=tracker.observe('Joint objective call 20, loss 1, 3s')
        self.assertEqual(value['eta_scope'],'current_audio_phase')
        self.assertEqual(value['message_args']['calls'],20)
        self.assertTrue(value['estimated'])

    def test_fast_and_video_have_compatible_structured_fields(self):
        fast=ProgressTracker(quality='fast')
        self.assertEqual(fast.observe('快速K3拟合')['stage'],'audio_fast')
        video=ProgressTracker(content='video')
        value=video.observe('生成原版电路与蓝图TXT')
        for key in ('stage','stage_fraction','overall_fraction','estimated','eta_seconds_range','eta_scope','message_key','message_args'):
            self.assertIn(key,value)
        self.assertLess(value['overall_fraction'],1.)

    def test_total_estimate_is_unknown_until_observed_work_is_sufficient(self):
        clock=[0.]
        tracker=ProgressTracker(clock=lambda:clock[0])
        first=tracker.observe('拟合原音轨K3系数')
        self.assertIsNone(first['total_seconds_range'])
        tracker.observe('音频阶段 quality')
        clock[0]=10.
        measured=tracker.observe('音频阶段 budget128')
        self.assertEqual(measured['estimate_scope'],'full_conversion')
        self.assertEqual(measured['estimate_reliability'],'low')
        self.assertGreater(measured['remaining_seconds_range'][0],0.)
        self.assertGreater(measured['total_seconds_range'][0],10.)
        self.assertGreater(measured['total_seconds_range'][1],measured['total_seconds_range'][0])
        self.assertTrue(any('vocal' in value for value in measured['estimate_basis']))
        for total,remaining in zip(measured['total_seconds_range'],measured['remaining_seconds_range']):
            self.assertAlmostEqual(total,10.+remaining)

    def test_total_estimate_includes_preparation_and_carries_into_vocal(self):
        clock=[0.]
        tracker=ProgressTracker(clock=lambda:clock[0])
        tracker.set_prepared(dict(media_ticks=780,video_preflight_risk=dict(metrics=dict(rom_output_items=100000))))
        clock[0]=5.
        tracker.observe('拟合原音轨K3系数')
        tracker.observe('音频阶段 quality')
        clock[0]=25.
        tracker.observe('音频阶段 k3')
        clock[0]=35.
        value=tracker.observe('人声优先K3细化，120轮')
        self.assertIsNotNone(value['total_seconds_range'])
        self.assertGreaterEqual(value['total_seconds_range'][0],35.)
        self.assertIn('measured_original_K3_phase_duration',value['estimate_basis'])
        clock[0]=40.
        done=tracker.snapshot('done',1.,1.)
        self.assertEqual(done['total_seconds_range'],[40.,40.])
        self.assertEqual(done['remaining_seconds_range'],[0.,0.])
        self.assertEqual(done['estimate_reliability'],'completed')

    def test_cache_skips_do_not_invent_cold_or_warm_history(self):
        clock=[0.]
        tracker=ProgressTracker(clock=lambda:clock[0])
        tracker.observe('拟合原音轨K3系数')
        clock[0]=.05
        value=tracker.observe('量化音量、调度轨道并检查176声音预设安全预算')
        self.assertIsNone(value['total_seconds_range'])
        self.assertEqual(value['estimate_reliability'],'unavailable')

    def test_long_audio_total_scales_to_remaining_chunks(self):
        clock=[0.]
        tracker=ProgressTracker(duration_seconds=30,clock=lambda:clock[0])
        tracker.observe('拟合原音轨K3系数')
        clock[0]=20.
        value=tracker.observe('音频 high 分块 1/4，本阶段预计剩余 1.2—2.4 分钟（随实际耗时更新）')
        self.assertGreater(value['remaining_seconds_range'][0],30.)
        self.assertTrue(any('vocal' in value for value in value['estimate_basis']))

    def test_video_only_estimate_starts_after_rom_preparation(self):
        tracker=ProgressTracker(content='video')
        value=tracker.set_prepared(dict(media_ticks=24,
            video_preflight_risk=dict(metrics=dict(rom_output_items=100000,txt_bytes=1_000_000))))
        self.assertEqual(value['eta_scope'],'blueprint_serialization')
        self.assertEqual(value['eta_seconds_range'][0],value['eta_seconds_range'][1])


class DesktopTxtExportTests(unittest.TestCase):
    def test_safe_stems_handle_reserved_names_and_invalid_characters(self):
        self.assertEqual(safe_stem('CON'),'_CON')
        self.assertEqual(safe_stem('a:b?c'),'a_b_c')
        self.assertLessEqual(len(safe_stem('x'*200)),64)

    def test_work_folder_is_separate_and_source_identity_avoids_same_stem_collision(self):
        root=Path('/output')
        one=desktop_work_folder(root,Path('/a/movie.mp4'))
        two=desktop_work_folder(root,Path('/b/movie.mp4'))
        self.assertEqual(one.parent,root/'.factorio-media-player')
        self.assertNotEqual(one,two)
        self.assertEqual(one,desktop_work_folder(root,Path('/a/movie.mp4')))

    def test_app_work_folder_is_outside_media_directory_and_stable_per_source(self):
        root=Path('/application/.factorio-media-player')
        one=app_work_folder(root,Path('/media/movie.mp4'))
        self.assertEqual(one.parent,root/'jobs')
        self.assertNotEqual(one,app_work_folder(root,Path('/other/movie.mp4')))
        self.assertEqual(one,app_work_folder(root,Path('/media/movie.mp4')))

    def test_export_is_complete_reuses_equal_content_and_preserves_different_files(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);work=root/'work';work.mkdir();source=work/'blueprint.txt';source.write_text('0abc')
            output=root/'exports'
            one=export_blueprint_txt(source,'movie.mp4',output)
            self.assertEqual(one.name,'movie_160x90_rgb555_high.txt')
            self.assertEqual(one.read_text(),'0abc')
            self.assertEqual(export_blueprint_txt(source,'movie.mp4',output),one)
            source.write_text('0different')
            two=export_blueprint_txt(source,'movie.mp4',output)
            self.assertEqual(two.name,'movie_160x90_rgb555_high (2).txt')
            self.assertEqual(one.read_text(),'0abc');self.assertEqual(two.read_text(),'0different')
            self.assertEqual(sorted(x.suffix for x in output.iterdir()),['.txt','.txt'])

    def test_export_falls_back_when_destination_does_not_support_hard_links(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);source=root/'source';source.write_bytes(b'0fallback')
            with patch('factorio_av.desktop_progress.os.link',side_effect=OSError('unsupported')):
                result=export_blueprint_txt(source,'song.wav',root/'output',content='audio',quality='fast')
                self.assertEqual(result.name,'song_fast_only-audio.txt')
            self.assertEqual(result.read_bytes(),b'0fallback')

    def test_all_output_contents_include_every_requested_filename_parameter(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);source=root/'source';source.write_text('0same')
            for content in ('av','video','audio'):
                result=export_blueprint_txt(source,'song.v2.mp4',root/content,content=content,
                    resolution='128x72',color='rgb444',quality='fast')
                if content == 'video':
                    self.assertEqual(result.name,'song.v2_128x72_rgb444_only-video.txt')
                elif content == 'audio':
                    self.assertEqual(result.name,'song.v2_fast_only-audio.txt')
                else:
                    self.assertEqual(result.name,'song.v2_128x72_rgb444_fast.txt')


if __name__=='__main__':unittest.main()
