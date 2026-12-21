"""Array-only regression tests for local K3 vocal-priority preparation."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np

from factorio_av.converter_audio import reference_audio
from factorio_av.converter_dsp import high_shelf_target
from factorio_av.vocal_priority_target import (
    DEFAULT_GAINS,
    STEM_NAMES,
    _pcm_identity,
    mix_stem_target,
    prepare_vocal_priority,
)


class VocalPriorityTargetTests(unittest.TestCase):
    def setUp(self):
        rng = np.random.default_rng(310)
        self.source = (rng.normal(size=(7350, 2)) * .15).astype(np.float32)
        self.stems = {name: (rng.normal(size=self.source.shape) * .025).astype(np.float32)
                      for name in STEM_NAMES}

    def test_mix_preserves_residual_and_uses_linear_stem_gains(self):
        mixed, report = mix_stem_target(self.source, self.stems)
        expected = self.source.astype(np.float64)
        for name, gain in DEFAULT_GAINS.items():
            expected += (gain - 1) * self.stems[name].astype(np.float64)
        np.testing.assert_array_equal(mixed, expected.astype(np.float32))
        expected_residual = self.source.astype(np.float64) - sum(
            stem.astype(np.float64) for stem in self.stems.values())
        self.assertAlmostEqual(report['residual_rms'],
                               float(np.sqrt(np.mean(expected_residual**2))), places=9)
        self.assertFalse(report['input_gain_applied_to_returned_pcm'])
        self.assertFalse(report['k3_high_shelf_applied_to_returned_pcm'])

    def test_default_gains_match_accepted_exp3db_candidate(self):
        self.assertEqual(DEFAULT_GAINS['vocals'], 1.0)
        self.assertAlmostEqual(DEFAULT_GAINS['drums'], 10**(-3/20), places=15)
        self.assertEqual(DEFAULT_GAINS['bass'], .9)
        self.assertEqual(DEFAULT_GAINS['other'], .9)

    def test_preparation_matches_accepted_rms_and_returns_pre_shelf_pcm(self):
        with tempfile.TemporaryDirectory() as temp:
            target, report = prepare_vocal_priority(
                self.source, self.stems, cache_dir=Path(temp), media_ticks=10)
            reference = high_shelf_target(reference_audio(self.source, 10), 2.0)
            actual = high_shelf_target(reference_audio(target, 10), 2.0)
            rms = lambda x: float(np.sqrt(np.mean(np.asarray(x, np.float64)**2)))
            self.assertAlmostEqual(rms(actual), rms(reference), delta=rms(reference)*2e-7)
            np.testing.assert_allclose(
                target,
                mix_stem_target(self.source, self.stems)[0] * np.float32(report['global_rms_match_scale']),
                atol=1e-7, rtol=1e-7)
            self.assertFalse(report['rms_calibration']['input_gain_applied_to_returned_pcm'])
            self.assertTrue(report['rms_calibration']['input_gain_applied_once_for_calibration'])
            self.assertFalse(report['rms_calibration']['high_shelf_applied_to_returned_pcm'])
            self.assertLess(report['rms_calibration']['rms_relative_error_after_match'], 2e-7)

    def test_target_cache_uses_pcm_stem_and_gain_identity(self):
        with tempfile.TemporaryDirectory() as temp:
            first, report1 = prepare_vocal_priority(self.source, self.stems,
                                                     cache_dir=Path(temp), media_ticks=10)
            second, report2 = prepare_vocal_priority(self.source, self.stems,
                                                      cache_dir=Path(temp), media_ticks=10)
            np.testing.assert_array_equal(first, second)
            self.assertFalse(report1['target_cache_hit'])
            self.assertTrue(report2['target_cache_hit'])
            self.assertEqual(report1['cache_key'], report2['cache_key'])
            altered = dict(DEFAULT_GAINS, drums=.8)
            _, report3 = prepare_vocal_priority(self.source, self.stems, gains=altered,
                                                 cache_dir=Path(temp), media_ticks=10)
            self.assertNotEqual(report1['cache_key'], report3['cache_key'])
            changed = dict(self.stems)
            changed['vocals'] = changed['vocals'].copy()
            changed['vocals'][0, 0] += .001
            _, report4 = prepare_vocal_priority(self.source, changed,
                                                 cache_dir=Path(temp), media_ticks=10)
            self.assertNotEqual(report1['cache_key'], report4['cache_key'])

    def test_source_separation_cache_keys_pcm_and_worker_model_version(self):
        with tempfile.TemporaryDirectory() as temp:
            info = {'separator': 'demucs-infer', 'version': '4.4.0',
                    'model': 'htdemucs', 'model_signature': '955717e8',
                    'model_version_identity': '955717e8-8726e21a.th',
                    'worker_python': 'fake-python', 'worker_executable_sha256': 'w',
                    'torch_version': '2.x', 'cuda_version': '13.x',
                    'cuda_available': True, 'requested_device': 'auto',
                    'resolved_device': 'cuda', 'checkpoint_filename': '955717e8-8726e21a.th'}
            calls = []
            def fake_run(*args):
                calls.append(1)
                return {name: value.copy() for name, value in self.stems.items()}
            with patch('factorio_av.vocal_priority_target._worker_identity', return_value=(info, 'fake-python')), \
                 patch('factorio_av.vocal_priority_target._run_demucs_worker', side_effect=fake_run):
                _, report1 = prepare_vocal_priority(self.source, worker_python='fake-python',
                                                     cache_dir=Path(temp), media_ticks=10)
                _, report2 = prepare_vocal_priority(self.source, worker_python='fake-python',
                                                     cache_dir=Path(temp), media_ticks=10)
                self.assertEqual(len(calls), 1)
                self.assertFalse(report1['separator']['stem_cache_hit'])
                self.assertTrue(report2['separator']['stem_cache_hit'])
                changed_source = self.source.copy(); changed_source[0, 0] += .001
                _, report3 = prepare_vocal_priority(changed_source, worker_python='fake-python',
                                                     cache_dir=Path(temp), media_ticks=10)
                self.assertEqual(len(calls), 2)
                self.assertNotEqual(report1['separator']['stem_cache_key'],
                                    report3['separator']['stem_cache_key'])

    def test_rejects_misaligned_or_nonfinite_stems_and_bad_gains(self):
        with self.assertRaises(ValueError):
            mix_stem_target(self.source, {**self.stems, 'drums':self.stems['drums'][:-1]})
        with self.assertRaises(ValueError):
            bad = dict(self.stems); bad['other'] = bad['other'].copy(); bad['other'][0, 0] = np.nan
            mix_stem_target(self.source, bad)
        with self.assertRaises(ValueError):
            mix_stem_target(self.source, self.stems, dict(DEFAULT_GAINS, drums=float('nan')))
        with self.assertRaises(ValueError):
            mix_stem_target(self.source, {name:value for name,value in self.stems.items()
                                          if name != 'other'})

    def test_duration_is_bounded_without_truncation(self):
        too_long = np.zeros((300 * 44_100 + 1, 2), dtype=np.float32)
        with tempfile.TemporaryDirectory() as temp:
            with self.assertRaises(ValueError):
                prepare_vocal_priority(too_long, {name:too_long for name in STEM_NAMES},
                                       cache_dir=Path(temp))

    def test_pcm_identity_includes_shape_and_samples(self):
        a = np.zeros((4, 2), dtype=np.float32)
        b = a.copy(); b[0, 0] = .001
        self.assertNotEqual(_pcm_identity(a), _pcm_identity(b))
        self.assertNotEqual(_pcm_identity(a), _pcm_identity(a[:3]))


if __name__ == '__main__':
    unittest.main()
