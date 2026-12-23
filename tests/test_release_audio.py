"""Release audio lineage, device policy, resume and cache isolation regressions."""
from contextlib import ExitStack
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

import numpy as np

from factorio_av import converter_audio as ca
from factorio_av import release_audio as release
from factorio_av.audio_options import DEFAULT_AUDIO_DEVICE, probe_audio_device, resolve_audio_device
from factorio_av.block_audio import TICK
from factorio_av.converter_dsp import high_shelf_target


class AudioDevicePolicyTests(unittest.TestCase):
    def test_cpu_does_not_probe_cuda(self):
        probe = Mock(side_effect=AssertionError('CPU must not probe CUDA'))
        result = resolve_audio_device('cpu', probe=probe)
        self.assertEqual(result['backend'], 'cpu')
        probe.assert_not_called()

    def test_unavailable_gpu_errors_with_the_probe_reason(self):
        probe = lambda: dict(available=False, name=None, reason='optional runtime absent')
        with self.assertRaisesRegex(ValueError, 'optional runtime absent'):
            resolve_audio_device('cuda', probe=probe)

    def test_available_gpu_is_selected(self):
        probe = lambda: dict(available=True, name='test GPU', reason='')
        result = resolve_audio_device('cuda', probe=probe)
        self.assertEqual(result['backend'], 'cuda')
        self.assertEqual(result['gpu_name'], 'test GPU')
        self.assertFalse(result['fallback'])

    def test_default_device_is_gpu(self):
        self.assertEqual(DEFAULT_AUDIO_DEVICE, 'cuda')

    def test_device_preflight_preserves_cuda_failure_reason(self):
        report = probe_audio_device('cuda', probe=lambda: dict(
            available=False, name=None, reason='CuPy import failed'))
        self.assertFalse(report['available'])
        self.assertEqual(report['reason'], 'CuPy import failed')
        self.assertEqual(report['requested'], 'cuda')


class ReleaseAudioTests(unittest.TestCase):
    def setUp(self):
        self.media_ticks = 2
        self.audio = np.full((self.media_ticks * TICK, 2), .1, np.float32)
        self.bank = [dict(instrument=3, note=0, name='synthetic',
                          audio=np.ones((3000, 2), np.float32) * .01)]
        self.keys = np.array([(0, age) for age in range(ca.DEPTH)], np.int32)
        self.execution = dict(requested='cuda', backend='cuda', gpu_name='test GPU',
                              fallback=False, reason='test GPU')

    def run_mocked(self, *, quality='high', requested='cuda', audio=None, separator_error=None):
        source = self.audio if audio is None else audio
        calls = []
        def fit(bank, reference, folder, ident, log, **options):
            coefficients = np.full((len(reference) // TICK, ca.DEPTH),
                                   .1 if options['quality'] != 'vocal-refine' else .2,
                                   np.float32)
            calls.append(dict(reference=reference.copy(), ident=ident,
                              options=options, coefficients=coefficients))
            return coefficients, self.keys, dict(cache_hit=True)
        with tempfile.TemporaryDirectory() as temp, ExitStack() as stack:
            stack.enter_context(patch.object(release, 'load_bank', return_value=self.bank))
            stack.enter_context(patch.object(release, 'resolve_audio_device',
                return_value=dict(self.execution, requested=requested)))
            if separator_error is None:
                worker = stack.enter_context(patch.object(release, 'separator_python',
                                                           return_value='worker-python'))
            else:
                worker = stack.enter_context(patch.object(release, 'separator_python',
                                                           side_effect=separator_error))
            separator = stack.enter_context(patch(
                'factorio_av.vocal_priority_target.prepare_vocal_priority',
                return_value=(source * .75, dict(target_cache_hit=True))))
            stack.enter_context(patch.object(release, 'fit_continuous', side_effect=fit))
            exporter = stack.enter_context(patch.object(release, 'export_controls',
                return_value=(np.empty((self.media_ticks + 46, 0), np.int16), [], [],
                              dict(peak_enabled=0))))
            result = release.fit_release_audio(source, self.media_ticks, Path(temp),
                quality=quality, device=requested, log=lambda _: None)
            return result, calls, separator, worker, exporter

    def test_high_original_target_then_vocal_refinement(self):
        result, calls, separator, worker, exporter = self.run_mocked()
        self.assertEqual(len(calls), 2)
        baseline, vocal = calls
        np.testing.assert_array_equal(baseline['reference'],
                                     ca.reference_audio(self.audio, self.media_ticks))
        np.testing.assert_array_equal(vocal['reference'],
                                     ca.reference_audio(self.audio * .75, self.media_ticks))
        self.assertEqual(baseline['options']['quality'], 'high')
        self.assertEqual(vocal['options']['quality'], 'vocal-refine')
        self.assertIs(vocal['options']['initial'], baseline['coefficients'])
        self.assertEqual(vocal['ident']['solver']['initial_sha256'],
                         ca.hash_array(baseline['coefficients']))
        self.assertTrue(result[3]['cache_hit'])
        self.assertIn('vocal_refinement', result[3]['stages'])
        np.testing.assert_array_equal(exporter.call_args.args[3], vocal['reference'])
        worker.assert_called_once()
        separator.assert_called_once()

    def test_gpu_choice_passes_request_to_separator(self):
        _, calls, separator, _, _ = self.run_mocked(requested='cuda')
        self.assertEqual(separator.call_args.kwargs['device'], 'cuda')
        self.assertEqual(calls[0]['options']['backend'], 'cuda')

    def test_fast_retains_old_target_and_skips_separation(self):
        result, calls, separator, worker, exporter = self.run_mocked(quality='fast')
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0]['options']['quality'], 'fast')
        np.testing.assert_array_equal(calls[0]['reference'],
                                     ca.reference_audio(self.audio, self.media_ticks))
        separator.assert_not_called()
        worker.assert_not_called()
        self.assertTrue(result[3]['target']['omitted'])

    def test_silence_needs_no_separator_or_vocal_stage(self):
        _, calls, separator, worker, _ = self.run_mocked(audio=np.zeros_like(self.audio))
        self.assertEqual(len(calls), 1)
        separator.assert_not_called()
        worker.assert_not_called()
        self.assertFalse(np.any(calls[0]['reference']))

    def test_high_quality_falls_back_to_baseline_without_optional_separator(self):
        with patch('factorio_av.vocal_priority_target.prepare_vocal_priority', side_effect=AssertionError('fallback should skip vocal stage')):
            result, calls, _, _, exporter = self.run_mocked(separator_error=ValueError('optional separator absent'))
        self.assertEqual(len(calls), 1)
        self.assertTrue(result[3]['separator_fallback'])
        self.assertTrue(result[3]['target']['omitted'])
        self.assertEqual(result[3]['target']['fallback'], 'baseline high-quality K3')
        exporter.assert_called_once()

    def test_cache_keys_separate_quality_backend_and_initial(self):
        reference = ca.reference_audio(self.audio, self.media_ticks)
        variants = [
            dict(quality='high', backend='cpu'),
            dict(quality='fast', backend='cpu'),
            dict(quality='high', backend='cuda'),
            dict(quality='vocal-refine', backend='cpu', initial_sha256='first'),
            dict(quality='vocal-refine', backend='cpu', initial_sha256='second'),
        ]
        identities = [ca.identity(reference, self.bank, **options) for options in variants]
        with tempfile.TemporaryDirectory() as temp:
            folders = [ca.cache_folder(temp, value) for value in identities]
            self.assertEqual(len(set(folders)), len(variants))
        self.assertEqual(len({value['pcm'] for value in identities}), 1)


class K3LineageTests(unittest.TestCase):
    def setUp(self):
        self.ticks = 48
        self.bank = [dict(instrument=3, note=0, name='synthetic',
                          audio=np.ones((3000, 2), np.float32) * .01)]
        self.reference = np.full((self.ticks * TICK, 2), .03, np.float32)
        self.keys = np.array([(0, age) for age in range(ca.DEPTH)], np.int32)
        self.limits = np.full((self.ticks, ca.DEPTH), .85, np.float32)

    def test_high_runs_five_stages_then_resumes_final_cache(self):
        seed = np.full((self.ticks, 8), .02, np.float32)
        calls = []
        def refine(bank, target, initial, **options):
            calls.append((target.copy(), options))
            return initial.copy(), self.keys, [], [], dict(fit_seconds=0)
        with tempfile.TemporaryDirectory() as temp, ExitStack() as stack:
            stack.enter_context(patch.object(ca, 'fit_block_audio',
                                             return_value=(seed, [], {})))
            stack.enter_context(patch.object(ca, 'refine_spectral',
                                             return_value=(seed, [], [], [], {})))
            stack.enter_context(patch('factorio_av.converter_dsp.source_limits',
                                      return_value=(self.limits, {})))
            first = ca._fit_short_legacy(self.bank, self.reference, Path(temp),
                                         {'test': 'five'}, lambda _: None, refine=refine)
            second = ca._fit_short_legacy(self.bank, self.reference, Path(temp),
                                          {'test': 'five'}, lambda _: None, refine=refine)
            self.assertEqual([item[1]['iterations'] for item in calls], [80, 90, 90, 90, 120])
            for target, _ in calls[:-1]:
                np.testing.assert_array_equal(target, self.reference)
            np.testing.assert_array_equal(calls[-1][0], high_shelf_target(self.reference, 2.))
            self.assertFalse(first[2]['cache_hit'])
            self.assertTrue(second[2]['cache_hit'])
            np.testing.assert_array_equal(first[0], second[0])

    def test_vocal_120_parameters_match_accepted_final_stage_and_resume(self):
        initial = np.full((self.ticks, ca.DEPTH), .04, np.float32)
        refine = Mock(return_value=(initial, self.keys, [], [], dict(fit_seconds=0)))
        with tempfile.TemporaryDirectory() as temp, patch(
                'factorio_av.converter_dsp.source_limits', return_value=(self.limits, {})):
            ca._fit_vocal_refinement(self.bank, self.reference, Path(temp), {'test': 'vocal'},
                                     initial, refine, lambda _: None)
            resumed = ca._fit_vocal_refinement(self.bank, self.reference, Path(temp),
                {'test': 'vocal'}, initial, refine, lambda _: None)
        refine.assert_called_once()
        options = refine.call_args.kwargs
        expected = dict(depth=16, iterations=120, smooth=.45, group_penalty=.1,
                        max_groups_per_tick=9, fill_envelope=True, whitening=.7,
                        anchor_low=.65, log_weight=.85, excess_weight=1.1,
                        maximum_gain=.85, edge_weight=.35)
        for name, value in expected.items():
            self.assertEqual(options[name], value)
        np.testing.assert_array_equal(refine.call_args.args[1],
                                     high_shelf_target(self.reference, 2.))
        self.assertTrue(resumed[2]['cache_hit'])

    def test_cuda_solver_is_explicitly_injected(self):
        fake_cuda = Mock()
        sentinel = (None, None, {'selected': True})
        with tempfile.TemporaryDirectory() as temp, patch(
                'factorio_av.cuda_audio.joint_refine_cuda', fake_cuda), patch.object(
                ca, '_fit_short_legacy', return_value=sentinel) as legacy:
            result = ca.fit_short(self.bank, self.reference, Path(temp), {},
                                 quality='high', backend='cuda')
            self.assertIs(result, sentinel)
            self.assertIs(legacy.call_args.kwargs['refine'], fake_cuda)

    def test_continuous_refinement_passes_correct_seed_windows(self):
        ticks = 1200
        expected = np.zeros((ticks, ca.DEPTH), np.float32)
        for age in range(ca.DEPTH):
            expected[age:, age] = .02 + .001 * age
        seen = []
        def fit(bank, reference, folder, ident, log, **options):
            lo, hi = ident['window']
            np.testing.assert_array_equal(options['initial'], expected[lo:hi])
            seen.append((lo, hi))
            result = expected[lo:hi].copy()
            for age in range(ca.DEPTH):
                result[:age, age] = 0
            return result, self.keys, dict(cache_hit=True)
        with tempfile.TemporaryDirectory() as temp, patch.object(ca, 'fit_short', side_effect=fit):
            actual, _, report = ca.fit_continuous(self.bank,
                np.zeros((ticks * TICK, 2), np.float32), Path(temp), {}, lambda _: None,
                quality='vocal-refine', backend='cuda', initial=expected)
            np.testing.assert_allclose(actual, expected, atol=1e-8)
            self.assertTrue(report['cache_hit'])
            self.assertEqual(report['workers'], 1)
            del actual
        self.assertEqual(len(seen), 3)


if __name__ == '__main__':
    unittest.main()
