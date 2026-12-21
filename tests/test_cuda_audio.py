"""Optional CUDA backend compatibility and small numerical regressions."""
import inspect
import subprocess
import sys
import unittest
from unittest.mock import patch

import numpy as np

from factorio_av import cuda_audio
from factorio_av.block_audio import PHASES, TICK
from factorio_av.joint_audio import (
    WaveformOperator, joint_refine, prepare_spectrum_target, spectrum_loss_batch,
)


class CudaCompatibilityTests(unittest.TestCase):
    def test_import_does_not_load_cupy(self):
        script = (
            "import sys; import factorio_av.cuda_audio; "
            "assert 'cupy' not in sys.modules"
        )
        result = subprocess.run([sys.executable, '-c', script], capture_output=True,
                                text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_public_solver_signature_matches_cpu(self):
        self.assertEqual(inspect.signature(cuda_audio.joint_refine_cuda),
                         inspect.signature(joint_refine))

    def test_missing_optional_package_is_reported(self):
        with patch.object(cuda_audio.importlib, 'import_module',
                          side_effect=ModuleNotFoundError('cupy absent')):
            status = cuda_audio.cuda_status()
            self.assertFalse(status['available'])
            self.assertIsNone(status['name'])
            self.assertIn('CuPy', status['reason'])

    def test_broken_runtime_is_reported(self):
        with patch.object(cuda_audio, '_require_cupy',
                          side_effect=RuntimeError('driver unavailable')):
            status = cuda_audio.cuda_status()
            self.assertFalse(status['available'])
            self.assertIn('driver unavailable', status['reason'])

    def test_bad_solver_inputs_rejected_before_cuda_import(self):
        bank = [{'audio': np.ones((2000, 2), np.float32)}]
        with patch.object(cuda_audio, '_require_cupy',
                          side_effect=AssertionError('must validate first')):
            with self.assertRaises(ValueError):
                cuda_audio.joint_refine_cuda(bank, np.zeros((TICK, 2)),
                                             np.zeros((2, 8)))
            with self.assertRaises(ValueError):
                cuda_audio.joint_refine_cuda(bank, np.zeros((TICK, 2)),
                                             np.zeros((1, 8)), edge_weight=-1)


class CudaNumericalTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        status = cuda_audio.cuda_status()
        if not status['available']:
            raise unittest.SkipTest(status['reason'])

    def setUp(self):
        rng = np.random.default_rng(924)
        self.bank = [{
            'audio': (rng.normal(size=(10000, 2)) * .025).astype(np.float32),
            'instrument': 3, 'note': 0, 'name': 'synthetic',
        }]

    def test_resident_operator_forward_and_adjoint_match_cpu(self):
        rng = np.random.default_rng(925)
        cpu = WaveformOperator(self.bank, 8, 2)
        gpu = cuda_audio.ResidentWaveformOperator(self.bank, 8, 2)
        coef = rng.normal(size=(8, 2)).astype(np.float32)
        grad = {p: rng.normal(size=(8 * TICK, 2)).astype(np.float32) for p in PHASES}
        expected = cpu.forward(coef)
        actual = gpu.forward(coef)
        for phase in PHASES:
            np.testing.assert_allclose(actual[phase], expected[phase], rtol=2e-5, atol=2e-7)
        np.testing.assert_allclose(gpu.backward(grad), cpu.backward(grad),
                                   rtol=2e-5, atol=2e-5)

    def test_spectral_loss_gradient_match_cpu(self):
        rng = np.random.default_rng(926)
        target = (rng.normal(size=(2205, 2)) * .03).astype(np.float32)
        signals = (rng.normal(size=(3, 2205, 2)) * .03).astype(np.float32)
        for nfft, hop in ((1024, 256), (4096, 1024)):
            prepared = prepare_spectrum_target(target, nfft, hop, .7, .65,
                                                .02, .85, 1.1)
            cpu_loss, cpu_grad = spectrum_loss_batch(signals, target, nfft, hop,
                                                     prepared=prepared)
            gpu = cuda_audio.CudaSpectrum(target, nfft, hop, prepared=prepared)
            gpu_loss, gpu_grad = gpu.host(signals)
            self.assertAlmostEqual(gpu_loss, cpu_loss, delta=abs(cpu_loss) * 2e-6)
            relative = np.linalg.norm(gpu_grad - cpu_grad) / np.linalg.norm(cpu_grad)
            self.assertLess(relative, 2e-5)

    def test_one_iteration_joint_objective_matches_cpu(self):
        seed = np.zeros((8, 2), np.float32)
        seed[1, 0] = .2
        seed[2, 1] = .16
        operator = WaveformOperator(self.bank, 8, 2)
        target = operator.forward(seed)[PHASES[0]]
        options = dict(depth=2, iterations=1, smooth=.45, group_penalty=.1,
                       whitening=.7, anchor_low=.65, max_groups_per_tick=1,
                       fill_envelope=True, log_weight=.85, excess_weight=1.1,
                       maximum_gain=.85, edge_weight=.35)
        cpu = joint_refine(self.bank, target, seed, **options)
        gpu = cuda_audio.joint_refine_cuda(self.bank, target, seed, **options)
        np.testing.assert_allclose(gpu[4]['objective_history'],
                                   cpu[4]['objective_history'], rtol=2e-5, atol=1e-6)
        np.testing.assert_allclose(gpu[0], cpu[0], rtol=5e-4, atol=2e-6)
        self.assertEqual(gpu[4]['backend'], 'cuda')


if __name__ == '__main__':
    unittest.main()
