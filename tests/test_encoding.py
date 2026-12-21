import unittest
import numpy as np
from factorio_av.blueprint import encode,decode,signed32,condition
from factorio_av.video import pack_frames,diagnostic_frames

class BlueprintTests(unittest.TestCase):
    def test_signed_word_limits(self):
        self.assertEqual(signed32(0xffffffff),-1)
        self.assertEqual(signed32(0x80000000),-(2**31))
        self.assertEqual(signed32(0x7fffffff),2**31-1)

    def test_round_trip(self):
        value={'blueprint':{'description':'原版测试','entities':[{'entity_number':1,'value':-1}]}}
        self.assertEqual(decode(encode(value)),value)

    def test_marker_rejected(self):
        with self.assertRaises(ValueError):decode('1unsupported')

    def test_condition_is_and(self):
        self.assertEqual(condition('T','>',0)['compare_type'],'and')

    def test_temporal_packing_every_bit(self):
        frames=diagnostic_frames(count=70)
        words=pack_frames(frames)
        for frame in range(len(frames)):
            decoded=(words[frame//32].astype(np.int64)>>(frame%32))&1
            np.testing.assert_array_equal(decoded,frames[frame])

    def test_empty_tail_pads_black(self):
        frames=np.ones((33,1,1),dtype=np.uint8)
        words=pack_frames(frames)
        self.assertEqual(int(words[0,0,0]),-1)
        self.assertEqual(int(words[1,0,0]),1)

if __name__=='__main__':unittest.main()
