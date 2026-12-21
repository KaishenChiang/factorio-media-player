import unittest
import numpy as np
from factorio_av.block_audio import TICK,materialize_tracks,render_tracks
from factorio_av.joint_audio import WaveformOperator,envelopes,from_envelopes,spectrum_loss,joint_refine,suppress_exhausted_sources


class JointAudioTests(unittest.TestCase):
    def test_envelope_mapping_round_trip_on_valid_ages(self):
        x=np.arange(6*3*2,dtype=float).reshape(6,6)
        for age in range(3):x[:age,age*2:age*2+2]=0
        np.testing.assert_array_equal(from_envelopes(envelopes(x,2,3)),x)

    def test_envelopes_follow_same_start_instance(self):
        x=np.zeros((6,6));x[1,0]=1;x[2,2]=2;x[3,4]=3
        np.testing.assert_array_equal(envelopes(x,2,3)[1,:,0],[1,2,3])

    def test_spectrum_gradient_at_both_resolutions(self):
        rng=np.random.default_rng(41);x=rng.normal(size=(2205,2))*.1;y=rng.normal(size=(2205,2))*.1;d=rng.normal(size=x.shape)
        for nfft,hop in[(1024,256),(4096,1024)]:
            loss,g=spectrum_loss(x,y,nfft,hop,log_weight=.5,excess_weight=.75)
            h=1e-6;finite=(spectrum_loss(x+h*d,y,nfft,hop,log_weight=.5,excess_weight=.75)[0]-spectrum_loss(x-h*d,y,nfft,hop,log_weight=.5,excess_weight=.75)[0])/(2*h)
            self.assertAlmostEqual(finite,float(np.sum(g*d)),places=5)

    def test_identical_signal_has_zero_joint_loss(self):
        x=np.random.default_rng(31).normal(size=(2205,2))*.01
        loss,g=spectrum_loss(x,x)
        self.assertLess(loss,1e-15);self.assertLess(np.linalg.norm(g),1e-10)

    def test_waveform_operator_matches_renderer(self):
        rng=np.random.default_rng(4);bank=[{'audio':rng.normal(size=(10000,2)).astype(np.float32)*.01,'instrument':3,'note':0}]
        coefficients=np.zeros((8,2),np.float32);coefficients[1,0]=.2;coefficients[2,1]=.3;coefficients[4,0]=.1
        operator=WaveformOperator(bank,8,2);outputs=operator.forward(coefficients)
        tracks,_=materialize_tracks(coefficients,operator.keys,bank,2,1e-3,balanced_start=True)
        for phase,wave in outputs.items():np.testing.assert_allclose(wave,render_tracks(bank,tracks,8,phase,1e-3),atol=2e-8,rtol=2e-5)

    def test_waveform_operator_adjoint(self):
        rng=np.random.default_rng(6);bank=[{'audio':rng.normal(size=(10000,2)).astype(np.float32)*.01}]
        operator=WaveformOperator(bank,8,2);x=rng.normal(size=(8,2)).astype(np.float32);gradient={p:rng.normal(size=(8*TICK,2)).astype(np.float32)for p in(73,220,367)}
        wave=operator.forward(x);lhs=sum(float(np.sum(wave[p]*gradient[p]))for p in wave);rhs=float(np.sum(x*operator.backward(gradient)))
        self.assertAlmostEqual(lhs,rhs,places=5)

    def test_exhausted_source_controls_are_removed(self):
        bank=[{'audio':np.ones((1000,2),np.float32)*.1}]
        keys=np.array([[0,0],[0,1],[0,2],[0,3]])
        x=np.ones((6,4),np.float32)
        clean,removed=suppress_exhausted_sources(x,keys,bank)
        self.assertTrue(np.all(clean[:,0]==1))
        self.assertTrue(np.all(clean[:,3]==0))
        self.assertGreater(removed,0)

    def test_bad_seed_rejected(self):
        with self.assertRaises(ValueError):joint_refine([{'audio':np.zeros((10000,2))}],np.zeros((735,2)),np.zeros((2,8)))

if __name__=='__main__':unittest.main()
