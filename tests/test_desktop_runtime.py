"""Desktop runtime paths are explicit and remain local to the machine."""
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from factorio_av import desktop_runtime as runtime


class DesktopRuntimeTests(unittest.TestCase):
    def test_missing_config_is_optional_and_relative_paths_follow_config(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / 'config.json'
            self.assertEqual(runtime.read_config(path), {})
            path.write_text(json.dumps({'python':'runtime/python.exe', 'ffmpeg':'tools/ffmpeg.exe'}), encoding='utf-8-sig')
            actual = runtime.read_config(path)
            self.assertEqual(actual['python'], str((path.parent/'runtime/python.exe').resolve()))
            self.assertEqual(actual['ffmpeg'], str((path.parent/'tools/ffmpeg.exe').resolve()))

    def test_config_rejects_unknown_fields_and_bad_path_types(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / 'config.json'
            for value in ([1], {'command':'arbitrary'}, {'python':123}):
                path.write_text(json.dumps(value), encoding='utf-8')
                with self.assertRaises(ValueError):
                    runtime.read_config(path)

    def test_save_config_validates_local_paths_and_game_data_marker(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            path = root / 'runtime.json'
            marker = root / 'data/base/prototypes/entity/circuit-network.lua'
            marker.parent.mkdir(parents=True)
            marker.write_text('synthetic marker', encoding='utf-8')
            saved = runtime.save_config({'python':sys.executable,'game_data':str(root/'data')}, path)
            self.assertEqual(saved, runtime.read_config(path))
            self.assertFalse(path.with_suffix('.tmp.json').exists())
            with self.assertRaises(ValueError):
                runtime.save_config({'ffmpeg':str(root/'absent.exe')}, path)
            self.assertEqual(saved, runtime.read_config(path))

    def test_worker_environment_maps_dependencies_and_preserves_parent_values(self):
        config = dict(separator_python='separator.exe',ffmpeg='media.exe',game_data='game-data')
        with patch.dict(os.environ, {'PATH':'parent-path', 'OPENBLAS_NUM_THREADS':'1'}, clear=False), \
                patch.object(runtime, 'application_dir', return_value=Path('D:/synthetic/root')):
            env = runtime.worker_environment(config)
        self.assertEqual(env['FACTOU_DEMUCS_PYTHON'], 'separator.exe')
        self.assertEqual(env['FFMPEG'], 'media.exe')
        self.assertEqual(env['FACTORIO_DATA'], 'game-data')
        self.assertEqual(env['PYTHONUTF8'], '1')
        self.assertEqual(env['OPENBLAS_NUM_THREADS'], '1')
        self.assertEqual(env['PATH'], 'parent-path')
        self.assertTrue(env['PYTHONPATH'].startswith(str(Path('D:/synthetic/root')/'src')))

    def test_worker_commands_choose_configured_source_or_frozen_entry(self):
        request = Path('request.json')
        self.assertEqual(runtime.worker_command(request, {'python':sys.executable}),
                         [sys.executable,'-m','factorio_av.desktop_worker','request.json'])
        with patch.object(sys,'frozen',False,create=True):
            self.assertEqual(runtime.worker_command(request, {}),
                             [sys.executable,'-m','factorio_av.desktop_worker','request.json'])
        with patch.object(sys,'frozen',True,create=True):
            self.assertEqual(runtime.worker_command(request, {}),
                             [sys.executable,'--desktop-worker','request.json'])
        with self.assertRaises(ValueError):
            runtime.worker_command(request, {'python':'absent-interpreter.exe'})

    def test_frozen_worker_can_add_external_cupy_package_and_cuda_dll_paths(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary) / 'site-packages'
            (root / 'cupy').mkdir(parents=True)
            (root / 'cupy' / '__init__.py').write_text('', encoding='utf-8')
            cuda_bin = root / 'nvidia' / 'cu13' / 'bin' / 'x86_64'
            cuda_bin.mkdir(parents=True)
            original_path = os.environ.get('PATH', '')
            original_cuda_path = os.environ.get('CUDA_PATH')
            original_sys_path = list(sys.path)
            handles = list(runtime._CUDA_DLL_HANDLES)
            try:
                with patch.object(sys, 'frozen', True, create=True):
                    active = runtime.configure_external_cuda_runtime([root])
                self.assertIn(str(root.resolve()), active)
                self.assertIn(str(cuda_bin.resolve()), active)
                self.assertIn(str(root.resolve()), sys.path)
                self.assertTrue(os.environ['PATH'].startswith(str(cuda_bin.resolve())))
                self.assertEqual(os.environ['CUDA_PATH'], str((root/'nvidia'/'cu13').resolve()))
            finally:
                os.environ['PATH'] = original_path
                if original_cuda_path is None:os.environ.pop('CUDA_PATH',None)
                else:os.environ['CUDA_PATH']=original_cuda_path
                sys.path[:] = original_sys_path
                for handle in runtime._CUDA_DLL_HANDLES[len(handles):]:
                    try:handle.close()
                    except (AttributeError, OSError):pass
                runtime._CUDA_DLL_HANDLES[:] = handles



if __name__ == '__main__':
    unittest.main()
