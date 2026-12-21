"""Balanced low-data color keeps neutral gray and the shared rectangular path."""
import json
from pathlib import Path
import tempfile
import unittest
import numpy as np
from factorio_av.converter_profile import VIDEO_ENCODINGS, video_encoding
from factorio_av.rectangular_player import encode_video, build_player
from factorio_av.resource_risk import estimate_video_resources

class LowColorVideoTests(unittest.TestCase):
    def test_profile_exposes_three_color_modes_and_no_binary_mode(self):
        self.assertEqual(tuple(VIDEO_ENCODINGS), ('rgb555','rgb444','rgb333'))
        for color in VIDEO_ENCODINGS:
            self.assertEqual(video_encoding(color)[1]['temporal_deadband'], 1)
        with self.assertRaises(ValueError):
            video_encoding('mono1')

    def test_balanced_nine_bit_color_retains_eight_neutral_grays(self):
        gray=np.arange(256,dtype=np.uint8)
        frames=np.repeat(gray[None,None,:,None],3,axis=-1)
        _,expected,meta=encode_video(frames,color='rgb333',delta=True)
        self.assertEqual(len(np.unique(expected[...,0])),8)
        np.testing.assert_array_equal(expected[...,0],expected[...,1])
        np.testing.assert_array_equal(expected[...,0],expected[...,2])
        self.assertEqual(meta['bits'],[3,3,3])
        self.assertEqual(meta['field_bits'],10)
        self.assertEqual(meta['frames_per_word'],2)
        self.assertGreater(np.unique(expected).size,2)

    def test_shared_sequential_reconstruction_with_odd_tail(self):
        frames=np.random.default_rng(90).integers(0,256,(35,4,8,3),dtype=np.uint8)
        for color,bits in [('rgb333',3),('rgb444',4),('rgb555',5)]:
            words,expected,meta=encode_video(frames,color=color,delta=True,deadband=1)
            state=np.zeros((4,8),np.int32);field=meta['field_bits'];maximum=(1<<bits)-1
            for tick in range(len(frames)):
                raw=(words[tick//2]>>(field*(tick%2)))&((1<<field)-1)
                state+=(raw^(1<<(field-1)))-(1<<(field-1))
                q=np.stack([(state>>(bits*2))&maximum,(state>>bits)&maximum,state&maximum],axis=-1)
                np.testing.assert_array_equal(((q*255+maximum//2)//maximum).astype(np.uint8),expected[tick])

    def test_all_rgb_outputs_match_independent_previous_formula(self):
        frames=np.random.default_rng(18).integers(0,256,(19,3,5,3),dtype=np.uint8)
        for color,bits in [('rgb333',(3,3,3)),('rgb444',(4,4,4)),('rgb555',(5,5,5))]:
            maxima=np.array([(1<<b)-1 for b in bits],np.int32)
            q=(frames.astype(np.int32)*maxima+127)//255
            for t in range(1,len(q)):
                keep=np.all(np.abs(q[t]-q[t-1])<=1,axis=-1)
                q[t][keep]=q[t-1][keep]
            expected=((q*255+maxima//2)//maxima).astype(np.uint8)
            packed=(q[...,0]<<(bits[1]+bits[2]))|(q[...,1]<<bits[2])|q[...,2]
            packed[1:]=packed[1:]-packed[:-1]
            field=sum(bits)+1;unsigned=packed.astype(np.int64)&((1<<field)-1)
            wanted=unsigned[::2].copy();wanted[:len(unsigned[1::2])]|=unsigned[1::2]<<field
            wanted=((wanted+(1<<31))%(1<<32)-(1<<31)).astype(np.int32)
            actual,render,_=encode_video(frames,color=color,delta=True,deadband=1)
            np.testing.assert_array_equal(actual,wanted);np.testing.assert_array_equal(render,expected)

    def test_low_color_builder_and_resource_counter_share_encoding(self):
        frames=np.random.default_rng(5).integers(0,256,(8,4,8,3),dtype=np.uint8)
        with tempfile.TemporaryDirectory() as directory:
            folder=Path(directory);risk=estimate_video_resources(frames,color='rgb333')
            build_player(frames,np.empty((62,0),np.int16),[],folder,color='rgb333',delta=True,deadband=1)
            meta=json.loads((folder/'meta.json').read_text());serial=json.loads((folder/'serialization.json').read_text())
            self.assertEqual(meta['encoding']['field_bits'],10)
            self.assertEqual(meta['video_circuit_side'],'right')
            self.assertEqual(meta['video_signal_delay_ticks'],meta['audio_signal_delay_ticks'])
            self.assertEqual(serial['video_rom_output_items'],risk['metrics']['rom_output_items'])
            self.assertFalse(meta['seek'])
            self.assertTrue(json.loads((folder/'static_checks.json').read_text())['logic_in_two_rectangles'])

if __name__=='__main__':unittest.main()
