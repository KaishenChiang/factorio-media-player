"""Compact localized desktop controls are tested with hidden native windows."""
from pathlib import Path
import tempfile
import tkinter as tk
import unittest
from unittest.mock import Mock,patch
from factorio_av import converter_gui as gui
from factorio_av.converter_gui import (AUDIO_DEVICE_NAMES,AUDIO_QUALITY_NAMES,color_labels,visible_sections,resource_summary,human_duration)
from factorio_av.desktop_i18n import STRINGS
from tkinter import ttk

class ConverterGuiSettingsTests(unittest.TestCase):
    def make_app(self):
        try:root=tk.Tk()
        except tk.TclError as exc:self.skipTest(str(exc))
        root.withdraw();app=gui.ConverterApp(root,auto_check=False,language='zh')
        self.addCleanup(root.destroy)
        return root,app

    def test_all_options_are_mutually_exclusive_visible_buttons(self):
        root,app=self.make_app()
        self.assertIsNotNone(app.window_icon)
        self.assertEqual(tuple(app.mode.buttons),('av','video','audio'))
        self.assertEqual(tuple(app.devices.buttons),('cuda','cpu'))
        self.assertEqual(app.device.get(),'cuda')
        self.assertEqual(tuple(app.colors.buttons),('rgb555','rgb444','rgb333'))
        self.assertEqual(tuple(app.qualities.buttons),('high','fast'))
        app.colors.buttons['rgb333'].invoke();self.assertEqual(app.color.get(),'rgb333')
        app.qualities.buttons['fast'].invoke();self.assertEqual(app.quality.get(),'fast')
        self.assertEqual(app.colors.buttons['rgb333'].cget('text'),'RGB333 9位')
        self.assertEqual(app.mode.buttons['av'].cget('text'),'音视频')
        self.assertTrue(all(int(button.cget('indicatoron'))==1 for group in app.controls for button in group.buttons.values()))
        self.assertEqual(app.audio_title.cget('text'),'音频')
        self.assertEqual(app.video_title.cget('text'),'视频')
        self.assertEqual(app.video_title.cget('style'),app.audio_title.cget('style'))
        self.assertIsInstance(app.video_frame,ttk.LabelFrame)
        self.assertIsInstance(app.audio_frame,ttk.LabelFrame)
        self.assertEqual(app.ui_fonts['body'].cget('size'),11)
        self.assertEqual(app.ui_fonts['small'].cget('size'),10)
        self.assertEqual(app.qualities.buttons['high'].cget('text'),'高质量拟合')
        self.assertEqual(app.qualities.buttons['fast'].cget('text'),'快速拟合')
        self.assertIsInstance(app.progress,gui.MinimalProgress)
        self.assertFalse(hasattr(app,'settings_button'));self.assertFalse(hasattr(app,'environment_button'))

    def test_file_choice_is_left_of_the_path_and_visually_emphasized(self):
        root,app=self.make_app()
        self.assertEqual(app.choose_button.grid_info()['column'],0)
        self.assertEqual(app.source_entry.grid_info()['column'],1)
        self.assertEqual(app.choose_button.cget('style'),'Input.TButton')

    def test_language_switch_preserves_font_metrics_and_major_widget_geometry(self):
        root,app=self.make_app()
        root.attributes('-alpha',0)
        root.deiconify();root.update()
        widgets=[app.choose_button,app.source_entry,app.video_frame,app.audio_frame,
                 app.generate,app.stop_button,app.open_button,app.copy_button,app.details_button]
        choices=[button for group in app.controls for button in group.buttons.values()]
        def snapshot():
            return ([font.actual()for font in app.ui_fonts.values()],
                    [(widget.winfo_rootx(),widget.winfo_rooty(),widget.winfo_width(),widget.winfo_height())for widget in widgets+choices],
                    [group.layout_columns for group in app.controls],app.frame.winfo_reqheight())
        for width,height in ((740,650),(600,460)):
            root.geometry(f'{width}x{height}')
            app.language.set('zh');app.localize();root.update()
            chinese=snapshot()
            app.language.set('en');app.localize();root.update()
            english=snapshot()
            self.assertEqual(chinese,english)
        root.withdraw()

    def test_sections_and_requests_use_stable_ids_and_default_parent_output(self):
        root,app=self.make_app()
        app.content.set('audio');app.mode_changed()
        self.assertFalse(app.video_frame.grid_info());self.assertTrue(app.audio_frame.grid_info())
        app.content.set('video');app.mode_changed()
        self.assertTrue(app.video_frame.grid_info());self.assertFalse(app.audio_frame.grid_info())
        app.content.set('av');app.mode_changed()
        with tempfile.TemporaryDirectory() as temp:
            source=Path(temp)/'test.mp4';source.write_bytes(b'test')
            with patch.object(gui.filedialog,'askopenfilename',return_value=str(source)),patch.object(app,'launch_job') as launch:
                app.choose()
                self.assertTrue(Path(app.output.get()).samefile(source.parent))
                self.assertEqual(launch.call_args.args[0]['action'],'probe')
                app.start();request=launch.call_args.args[0]
                self.assertEqual(request['action'],'device_preflight')
                self.assertEqual(request['audio_device'],'cuda')
                self.assertEqual(app.pending_conversion['audio_quality'],'high');self.assertEqual(app.pending_conversion['audio_device'],'cuda')
                app.handle_event(dict(kind='done',action='device_preflight',report=dict(available=True)))
                self.assertEqual(launch.call_args.args[0]['action'],'preflight')
            self.assertTrue(app.pending_conversion['export_txt']);self.assertTrue(Path(app.pending_conversion['output_dir']).samefile(source.parent))
        app.set_busy(True)
        self.assertEqual(str(app.devices.buttons['cuda']['state']),'disabled')
        self.assertEqual(str(app.stop_button['state']),'normal');app.set_busy(False)

    def test_switch_to_english_preserves_selection_and_refreshes_labels(self):
        root,app=self.make_app()
        app.color.set('rgb333');app.quality.set('fast');app.device.set('cpu');app.content.set('audio')
        before=(app.color.get(),app.quality.get(),app.device.get(),app.content.get())
        with tempfile.TemporaryDirectory() as temp,patch.object(gui,'preferences_path',return_value=Path(temp)/'preferences.json'):
            app.toggle_language()
        self.assertEqual(app.language.get(),'en')
        self.assertEqual(app.generate.cget('text'),'Generate blueprint')
        self.assertEqual(app.qualities.buttons['high'].cget('text'),'High-quality fitting')
        self.assertEqual(app.devices.buttons['cuda'].cget('text'),'GPU acceleration')
        self.assertEqual((app.color.get(),app.quality.get(),app.device.get(),app.content.get()),before)
        self.assertIn('takes longer',app.audio_note.cget('text'))
        self.assertEqual(app.audio_title.cget('text'),'Audio')
        self.assertEqual(app.video_title.cget('text'),'Video')
        self.assertEqual(app.languages.buttons['zh'].cget('text'),'中文')
        self.assertEqual(app.languages.buttons['en'].cget('text'),'English')

    def test_preflight_shows_compact_rom_and_time_warnings_before_conversion(self):
        root,app=self.make_app()
        app.job_action='preflight';app.pending_time_estimate=4800
        app.pending_conversion=dict(action='convert',input_file='movie.mp4',risk_confirmed=True)
        app.set_busy(True)
        calls=[]
        with patch.object(app,'risk_dialog',side_effect=lambda title,body: calls.append((title,body)) or True), \
                patch.object(app,'launch_job') as launch:
            app.handle_event(dict(kind='done',action='preflight',report=dict(risk=dict(level='warning',metrics=dict(txt_bytes=125_000_000)))))
        self.assertEqual(len(calls),1)
        self.assertIn('125 MB',calls[0][1])
        self.assertIn('1小时20分',calls[0][1])
        self.assertNotIn('历史冷拟合',calls[0][1])
        self.assertEqual(launch.call_args.args[0]['risk_confirmed'],True)

    def test_declining_preflight_keeps_conversion_unstarted(self):
        root,app=self.make_app()
        app.pending_time_estimate=7200
        app.pending_conversion=dict(action='convert',input_file='movie.mp4')
        app.set_busy(True)
        with patch.object(app,'risk_dialog',return_value=False),patch.object(app,'launch_job') as launch:
            app.handle_event(dict(kind='done',action='preflight',report=dict(risk=None)))
        launch.assert_not_called()
        self.assertIsNone(app.pending_conversion)
        self.assertFalse(app.busy)

    def test_compact_risk_strings_are_localized(self):
        self.assertIn('100 MB',STRINGS['rom_warning_short'][0])
        self.assertNotIn('本机历史冷拟合',STRINGS['time_warning_short'][0])

    def test_completion_enables_result_actions_and_displays_actual_size(self):
        root,app=self.make_app()
        with tempfile.TemporaryDirectory() as temp:
            folder=Path(temp);blueprint=folder/'movie_rgb333.txt';blueprint.write_text('0test')
            report=dict(resource_risk=dict(metrics=dict(txt_bytes=2_000_000,uncompressed_json_bytes=20_000_000,rom_output_items=123,entities=456)))
            app.handle_event(dict(kind='done',action='convert',folder=temp,blueprint=str(blueprint),report=report,elapsed_seconds=5))
            self.assertEqual(app.last_blueprint,blueprint);self.assertEqual(str(app.copy_button['state']),'normal')
            self.assertIn('2.00 MB',app.resources.cget('text'));self.assertEqual(float(app.progress['value']),100)
            with patch.object(gui,'open_local') as open_path:app.open_result()
            open_path.assert_called_once_with(folder)
            with patch.object(root,'clipboard_clear') as clear,patch.object(root,'clipboard_append') as append:app.copy_blueprint()
            clear.assert_called_once();append.assert_called_once_with('0test')

    def test_rom_warning_uses_one_hundred_mb_threshold_and_red_label(self):
        root,app=self.make_app()
        report=dict(resource_risk=dict(level='warning',metrics=dict(txt_bytes=101_000_000,
            uncompressed_json_bytes=300_000_000,rom_output_items=123,entities=456)))
        app.resource_report=(report,False);app.render_resources()
        self.assertIn('100 MB',app.resources.cget('text'))
        self.assertEqual(str(app.resources.cget('foreground')),'#b42318')
        app.resource_report=(dict(resource_risk=dict(level='normal',metrics=dict(txt_bytes=50_000_000,
            uncompressed_json_bytes=900_000_000,rom_output_items=123,entities=456))),False)
        app.render_resources()
        self.assertNotIn('100 MB',app.resources.cget('text'))
        self.assertNotEqual(str(app.resources.cget('foreground')),'#b42318')

    def test_progress_displays_one_remaining_estimate_and_remains_monotonic(self):
        root,app=self.make_app();app.job_action='convert';app.set_busy(True)
        app.apply_progress(dict(stage='audio_vocal',overall_fraction=.6,eta_seconds_range=[60,120],eta_scope='current_audio_phase',total_seconds_range=[180,300],elapsed_seconds=60))
        self.assertEqual(app.eta.cget('text'),app.t('remaining_eta',time=gui.human_duration(90,app.language.get())))
        self.assertEqual(app.remaining.cget('text'),app.t('estimate_hint'))
        self.assertEqual(app.progress_label.cget('text'),app.t('estimated_progress',percent='60'))
        self.assertEqual(app.status.cget('text'),'人声优先细化')
        app.apply_progress(dict(stage='audio_vocal',overall_fraction=.3))
        self.assertEqual(float(app.progress['value']),60)
        app.set_busy(False)

    def test_stage_estimate_is_presented_as_one_remaining_value(self):
        root,app=self.make_app();app.job_action='convert';app.set_busy(True)
        app.apply_progress(dict(stage='audio_vocal',eta_seconds_range=[60,120],eta_scope='current_audio_phase'))
        self.assertEqual(app.eta.cget('text'),app.t('remaining_eta',time=gui.human_duration(90,app.language.get())))
        self.assertTrue(app.remaining.grid_info())
        app.set_busy(False)

    def test_unmeasured_work_does_not_show_a_fabricated_countdown(self):
        root,app=self.make_app();app.job_action='convert';app.set_busy(True)
        app.apply_progress(dict(stage='audio_vocal',total_seconds_range=[5,10],elapsed_seconds=30))
        self.assertEqual(app.eta.cget('text'),app.t('unknown_eta'))
        self.assertFalse(app.remaining.grid_info())
        app.set_busy(False)

    def test_auto_environment_result_does_not_interrupt_active_conversion(self):
        root,app=self.make_app();app.job_action='convert';app.set_busy(True);app.set_status('fitting')
        report=dict(ffmpeg='ffmpeg',game_data='data',cuda=dict(available=True),separator=dict(available=True,device='cuda'))
        app.handle_event(dict(kind='done',channel='environment',report=report,message='环境检测完成'))
        self.assertTrue(app.busy);self.assertEqual(app.status.cget('text'),'拟合音频')
        self.assertFalse(app.fix_button.grid_info())
        app.set_busy(False)

    def test_resize_supports_smaller_window_and_scroll_content(self):
        root,app=self.make_app();root.attributes('-alpha',0);root.deiconify();root.geometry('600x460');root.update()
        self.assertEqual(root.minsize(),(580,430))
        self.assertEqual(tuple(root.resizable()),(1,1))
        self.assertEqual(root.winfo_width(),600)
        self.assertLess(app.frame.winfo_width(),610)
        self.assertTrue(app.scrollbar.grid_info())

    def test_two_quality_and_two_device_choices_default_to_gpu(self):
        self.assertEqual(tuple(AUDIO_QUALITY_NAMES),('high','fast'))
        self.assertEqual(tuple(AUDIO_DEVICE_NAMES),('cuda','cpu'))
        self.assertEqual(AUDIO_QUALITY_NAMES['fast'],'快速拟合')

    def test_unavailable_gpu_switches_to_cpu_and_waits_for_generate_button(self):
        root,app=self.make_app()
        app.pending_conversion=dict(action='convert',input_file='movie.mp4',content='av',
            resolution='160x90',color='rgb555',audio_device='cuda')
        app.active_conversion_request=app.pending_conversion
        app.job_action='device_preflight';app.set_busy(True)
        with patch.object(app,'device_unavailable_dialog',return_value=True) as dialog, \
                patch.object(app,'launch_job') as launch:
            app.handle_event(dict(kind='done',action='device_preflight',report=dict(
                available=False,reason='CuPy runtime missing')))
        dialog.assert_called_once()
        self.assertIn('CuPy runtime missing',dialog.call_args.args[0])
        self.assertEqual(app.device.get(),'cpu')
        launch.assert_not_called()
        self.assertIsNone(app.pending_conversion)
        self.assertIsNone(app.active_conversion_request)
        self.assertIsNone(app.pending_time_estimate)
        self.assertFalse(app.busy)
        self.assertEqual(app.status_key,'idle')
        self.assertEqual(str(app.generate['state']),'normal')
        with tempfile.TemporaryDirectory() as temporary:
            source=Path(temporary)/'movie.mp4';source.write_bytes(b'test')
            app.source.set(str(source))
            with patch.object(app,'launch_job') as launch:
                app.generate.invoke()
            self.assertEqual(launch.call_args.args[0]['action'],'device_preflight')
            self.assertEqual(launch.call_args.args[0]['audio_device'],'cpu')
            self.assertEqual(app.pending_conversion['audio_device'],'cpu')

    def test_runtime_gpu_error_switches_to_cpu_without_restarting(self):
        root,app=self.make_app()
        app.active_conversion_request=dict(action='convert',input_file='movie.mp4',audio_device='cuda')
        app.job_action='convert';app.pending_time_estimate=7200;app.set_busy(True)
        with patch.object(app,'device_unavailable_dialog',return_value=True),patch.object(app,'launch_job') as launch:
            app.handle_event(dict(kind='error',error_code='audio_device_unavailable',detail='CUDA unavailable'))
        launch.assert_not_called()
        self.assertEqual(app.device.get(),'cpu')
        self.assertIsNone(app.pending_conversion)
        self.assertIsNone(app.active_conversion_request)
        self.assertIsNone(app.pending_time_estimate)
        self.assertFalse(app.busy)
        self.assertEqual(app.status_key,'idle')
        self.assertEqual(str(app.generate['state']),'normal')

    def test_declining_runtime_gpu_fallback_keeps_gpu_selected_and_clears_request(self):
        root,app=self.make_app()
        app.active_conversion_request=dict(action='convert',input_file='movie.mp4',audio_device='cuda')
        app.job_action='convert';app.set_busy(True)
        with patch.object(app,'device_unavailable_dialog',return_value=False),patch.object(app,'launch_job') as launch:
            app.handle_event(dict(kind='error',error_code='audio_device_unavailable',detail='CUDA unavailable'))
        launch.assert_not_called()
        self.assertEqual(app.device.get(),'cuda')
        self.assertIsNone(app.active_conversion_request)
        self.assertFalse(app.busy)

    def test_declining_gpu_fallback_does_not_start_conversion(self):
        root,app=self.make_app()
        app.pending_conversion=dict(action='convert',input_file='movie.mp4',content='av',audio_device='cuda')
        app.active_conversion_request=app.pending_conversion
        app.job_action='device_preflight';app.set_busy(True)
        with patch.object(app,'device_unavailable_dialog',return_value=False),patch.object(app,'launch_job') as launch:
            app.handle_event(dict(kind='done',action='device_preflight',report=dict(
                available=False,reason='No NVIDIA GPU')))
        launch.assert_not_called()
        self.assertIsNone(app.pending_conversion)
        self.assertIsNone(app.active_conversion_request)

    def test_all_localization_keys_have_both_languages(self):
        for key,pair in STRINGS.items():
            self.assertEqual(len(pair),2,key)
            self.assertTrue(all(isinstance(x,str) and x for x in pair),key)

    def test_sections_follow_content(self):
        self.assertEqual(visible_sections('av'),(True,True));self.assertEqual(visible_sections('audio'),(False,True))
        with self.assertRaises(ValueError):visible_sections('unknown')

    def test_time_and_resource_labels_are_translated(self):
        self.assertEqual(human_duration(65),'1分05秒');self.assertEqual(human_duration(65,'en'),'1m 05s')
        labels=color_labels({'rgb555':{},'rgb444':{},'rgb333':{}},'rgb555')
        self.assertEqual(labels['rgb333'],'RGB333 9位')
        report=dict(video_preflight_risk=dict(metrics=dict(txt_bytes=1,entities=2,rom_output_items=3)))
        self.assertIn('Video estimate',resource_summary(report,True,'en'))

if __name__=='__main__':unittest.main()
