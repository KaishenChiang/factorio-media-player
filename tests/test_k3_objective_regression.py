"""Independent historical-objective checks, including quiet time-frequency bins."""
import unittest
import numpy as np
from reference.legacy_k3_spectrum import spectrum_loss as legacy_loss
from factorio_av.joint_audio import prepare_spectrum_target, spectrum_loss, spectrum_loss_batch


class K3ObjectiveRegressionTests(unittest.TestCase):
    def test_cached_and_batched_match_original_formula(self):
        rng = np.random.default_rng(280)
        for dtype in (np.float32, np.float64):
            target = (rng.normal(size=(6000, 2)) * .03).astype(dtype)
            target[1700:4200] *= .01
            signals = (rng.normal(size=(3, 6000, 2)) * .04).astype(dtype)
            for nfft, hop in ((1024, 256), (4096, 1024)):
                with self.subTest(dtype=dtype, nfft=nfft):
                    options = dict(nfft=nfft, hop=hop, whitening=.7, anchor_low=.65,
                                   log_weight=.85, excess_weight=1.1)
                    prepared = prepare_spectrum_target(target, **options)
                    expected = [legacy_loss(x, target, **options) for x in signals]
                    for x, (loss, gradient) in zip(signals, expected):
                        actual, adjoint = spectrum_loss(x, target, prepared=prepared, **options)
                        self.assertEqual(loss, actual)
                        np.testing.assert_array_equal(gradient, adjoint)
                    actual, adjoints = spectrum_loss_batch(signals, target, prepared=prepared, **options)
                    tolerance = 3e-6 if dtype is np.float32 else 2e-13
                    np.testing.assert_allclose(actual, sum(x[0] for x in expected), rtol=tolerance)
                    np.testing.assert_allclose(adjoints, np.stack([x[1] for x in expected]),
                                               atol=tolerance * 1e-3, rtol=tolerance)

    def test_quiet_weights_follow_each_frame_and_ear(self):
        rng = np.random.default_rng(600)
        target = rng.normal(size=(8000, 2)).astype(np.float32) * .1
        target[2000:6000] *= .001
        target[:, 1] *= .05
        prepared = prepare_spectrum_target(target, excess_weight=1.)
        quiet = prepared['quiet']
        self.assertEqual(quiet.shape, prepared['desired'].shape)
        self.assertGreater(float(np.ptp(quiet[:, 0, 100])), 1.)
        self.assertGreater(float(np.max(np.abs(quiet[:, 0] - quiet[:, 1]))), .1)
        self.assertTrue(np.all(quiet[..., :35] == 0))

    def test_quiet_signal_with_false_hf_energy_has_higher_loss(self):
        rng = np.random.default_rng(601)
        target = rng.normal(size=(8000, 2)).astype(np.float32) * .02
        target[2000:6000] = 0
        signal = target.copy()
        signal[3000:5000] += (np.sin(np.arange(2000) * 2 * np.pi * 7000 / 44100) * .02)[:, None]
        base, _ = spectrum_loss(signal, target)
        penalized, _ = spectrum_loss(signal, target, excess_weight=1.1)
        self.assertGreater(penalized, base)


if __name__ == '__main__':
    unittest.main()
