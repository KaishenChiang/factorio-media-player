"""Frozen Windows entry point for the local factorio-media-player trial."""
from __future__ import annotations

import json
import multiprocessing
import os
from pathlib import Path
import sys
import traceback


def self_check(output):
    import tkinter
    import numpy
    import scipy
    import soundfile
    from factorio_av.converter_profile import PROFILE, VIDEO_ENCODINGS
    from factorio_av.audio_options import AUDIO_QUALITIES
    from factorio_av import converter_audio
    from factorio_av.product import NAME, VERSION

    application = Path(sys.executable).resolve().parent
    source = Path(converter_audio.__file__).with_suffix('.py')
    result = dict(
        frozen=bool(getattr(sys, 'frozen', False)),
        executable=str(Path(sys.executable).resolve()),
        application_directory=str(application),
        bundle_directory=str(getattr(sys, '_MEIPASS', application)),
        numpy=numpy.__version__, scipy=scipy.__version__,
        soundfile=soundfile.__version__, tkinter=tkinter.TkVersion,
        profile=PROFILE['version'], colors=list(VIDEO_ENCODINGS),
        audio_qualities=list(AUDIO_QUALITIES),
        product_name=NAME, product_version=VERSION,
        solver_source_available=source.is_file(),
        external_python_source_available=(application / 'python_src' / 'factorio_av' / 'desktop_worker.py').is_file(),
        runtime_config_available=any((application / name).is_file() for name in ('.factorio-media-player-runtime.json', '.factouh-runtime.json')),
        status='passed',
    )
    if result['colors'] != ['rgb555', 'rgb444', 'rgb333']:
        raise RuntimeError('Unexpected product colors in packaged application')
    if not result['solver_source_available']:
        raise RuntimeError('Audio cache identity requires included solver source files')
    Path(output).resolve().write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    return 0


def gui_self_check(output):
    import tkinter as tk
    from factorio_av.converter_gui import ConverterApp, MinimalProgress
    from factorio_av.product import NAME
    root = tk.Tk()
    root.withdraw()
    try:
        app = ConverterApp(root, auto_check=False, language='zh')
        root.update_idletasks()
        assert not app.busy
        assert app.quality.get() == 'high'
        assert len(app.colors.buttons) == 3
        assert len(app.qualities.buttons) == 2
        assert len(app.devices.buttons) == 2
        assert app.device.get() == 'cuda'
        assert len(app.mode.buttons) == 3
        assert app.audio_title.cget('text') == '音频'
        assert app.video_title.cget('text') == '视频'
        assert app.video_title.cget('style') == app.audio_title.cget('style')
        assert app.ui_fonts['body'].cget('size') == 11
        assert app.ui_fonts['small'].cget('size') == 10
        assert app.font_families['zh'] == app.font_families['en']
        assert app.choose_button.grid_info()['column'] == 0
        assert app.source_entry.grid_info()['column'] == 1
        assert app.video_frame.winfo_class() == 'TLabelframe'
        assert app.audio_frame.winfo_class() == 'TLabelframe'
        assert app.qualities.buttons['high'].cget('text') == '高质量拟合'
        assert app.qualities.buttons['fast'].cget('text') == '快速拟合'
        assert all(int(button.cget('indicatoron')) == 1 for group in app.controls for button in group.buttons.values())
        assert tuple(app.languages.buttons) == ('zh', 'en')
        assert isinstance(app.progress, MinimalProgress)
        app.progress.configure(value=37)
        assert app.progress['value'] == 37
        assert root.resizable() == (1, 1)
        assert root.minsize() == (580, 430)
        app.content.set('audio')
        app.mode_changed()
        assert not app.video_frame.grid_info() and app.audio_frame.grid_info()
        app.content.set('video')
        app.mode_changed()
        assert app.video_frame.grid_info() and not app.audio_frame.grid_info()
        app.content.set('av')
        app.mode_changed()
        assert app.video_frame.grid_info() and app.audio_frame.grid_info()
        stable_ids = (app.content.get(), app.resolution.get(), app.color.get(), app.quality.get(), app.device.get())
        stable_fonts = [font.actual() for font in app.ui_fonts.values()]
        chinese = {key:button.cget('text') for key, button in app.devices.buttons.items()}
        app.language.set('en')
        app.localize()
        english = {key:button.cget('text') for key, button in app.devices.buttons.items()}
        assert english['cuda'] == 'GPU acceleration'
        assert english['cpu'] == 'CPU only'
        assert app.audio_title.cget('text') == 'Audio'
        assert app.video_title.cget('text') == 'Video'
        assert app.qualities.buttons['high'].cget('text') == 'High-quality fitting'
        assert app.qualities.buttons['fast'].cget('text') == 'Fast fitting'
        assert english != chinese
        assert stable_ids == (app.content.get(), app.resolution.get(), app.color.get(), app.quality.get(), app.device.get())
        assert stable_fonts == [font.actual() for font in app.ui_fonts.values()]
        app.language.set('zh')
        app.localize()
        assert app.devices.buttons['cuda'].cget('text') == 'GPU加速'
        app.job_action = 'convert'
        app.set_busy(True)
        app.apply_progress(dict(stage='audio_baseline', overall_fraction=.37,
                                total_seconds_range=[240, 420], elapsed_seconds=60,
                                estimate_scope='full_conversion'))
        assert app.eta.cget('text') == app.t('unknown_eta')
        assert not app.remaining.grid_info()
        assert app.progress['value'] == 37
        app.set_busy(False)
        root.attributes('-alpha', 0)
        root.deiconify()
        checked_widgets = [app.choose_button, app.source_entry, app.video_frame, app.audio_frame,
                           app.generate, app.stop_button, app.open_button, app.copy_button, app.details_button]
        checked_widgets += [button for group in app.controls for button in group.buttons.values()]
        def geometry_snapshot():
            return [(widget.winfo_rootx(), widget.winfo_rooty(), widget.winfo_width(), widget.winfo_height())
                    for widget in checked_widgets]
        for size in ('740x650', '600x460'):
            root.geometry(size)
            app.language.set('zh');app.localize();root.update()
            chinese_geometry = geometry_snapshot()
            app.language.set('en');app.localize();root.update()
            assert chinese_geometry == geometry_snapshot(), 'Language change moved or resized a control'
        app.language.set('zh');app.localize()
        root.withdraw()
        root.geometry('600x460')
        root.update_idletasks()
        assert app.canvas.cget('yscrollcommand')
        report = dict(status='passed', product_name=NAME, frozen=bool(getattr(sys, 'frozen', False)),
                      hidden_window=True, parameter_sections='passed',
                      color_choices={key:button.cget('text') for key,button in app.colors.buttons.items()},
                      audio_quality_choices={key:button.cget('text') for key,button in app.qualities.buttons.items()},
                      device_choices=chinese, device_choices_english=english,
                      language_switch_preserves_ids=True, resizable=True,
                      language_switch_preserves_font_metrics=True,
                      language_switch_preserves_control_geometry=True,
                      left_file_button=True, outlined_video_audio_sections=True,
                      minimum_size=list(root.minsize()), small_window_scroll=True,
                      circular_radio_choices=True, flat_progress_track=True,
                      total_estimate_display='passed',
                      audio_section_title=app.audio_title.cget('text'),
                      video_section_title=app.video_title.cget('text'),
                      body_font=app.ui_fonts['body'].actual(),
                      supporting_font=app.ui_fonts['small'].actual(),
                      default_quality=app.quality.get())
        Path(output).resolve().write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    finally:
        root.destroy()
    return 0


def main():
    # The parent application is windowed, so stdout/stderr can be None. Worker
    # protocol writes its own events file and subprocess job handles streams.
    os.environ.setdefault('PYTHONUTF8', '1')
    os.environ.setdefault('OPENBLAS_NUM_THREADS', '2')
    if len(sys.argv) == 3 and sys.argv[1] == '--desktop-worker':
        from factorio_av.desktop_worker import main as worker_main
        return worker_main(sys.argv[2])
    if len(sys.argv) == 3 and sys.argv[1] == '--self-check':
        return self_check(sys.argv[2])
    if len(sys.argv) == 3 and sys.argv[1] == '--gui-self-check':
        return gui_self_check(sys.argv[2])
    from factorio_av.converter_gui import launch
    launch()
    return 0


if __name__ == '__main__':
    multiprocessing.freeze_support()
    try:
        raise SystemExit(main())
    except Exception:
        details = traceback.format_exc()
        destination = Path(os.environ.get('LOCALAPPDATA', str(Path.home()))) / 'factorio-media-player'
        destination.mkdir(parents=True, exist_ok=True)
        (destination / 'startup-error.log').write_text(details, encoding='utf-8')
        try:
            import ctypes
            ctypes.windll.user32.MessageBoxW(None, '启动失败 / Startup failed.\n' + str(destination / 'startup-error.log'), 'factorio-media-player', 0x10)
        except Exception:
            pass
        raise
