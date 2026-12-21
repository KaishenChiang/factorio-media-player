import math
import unittest
import numpy as np
from factorio_av.player import build_player, allocate_voices, DIGITS

class PlayerTests(unittest.TestCase):
    def setUp(self):
        self.bank=[{'instrument':3,'instrument_name':'piano','note':0,'name':'F3'}]
        self.frames=np.ones((60,4,32),dtype=np.uint8)
        self.events=[{'sample':0,'phase':0,'start':1,'end':9,'volume':20}]

    def test_repaired_player_has_no_medium_poles(self):
        b=build_player(self.frames,15,self.bank,self.events,{},'test')
        self.assertEqual(sum(e['name']=='medium-electric-pole'for e in b.entities.values()),0)
        self.assertIn('forward_entity',b.metadata)
        self.assertIn('backward_entity',b.metadata)
        self.assertEqual(len(b.metadata['progress_lamps']),32)

    def test_seven_segment_definitions(self):
        self.assertEqual(len(DIGITS),10)
        self.assertEqual(set(DIGITS[0]),set('abcdef'))
        self.assertEqual(set(DIGITS[1]),set('bc'))
        self.assertEqual(set(DIGITS[8]),set('abcdefg'))
        for segments in DIGITS:
            self.assertEqual(len(segments),len(set(segments)))

    def test_empty_video_page_keeps_wire_chain(self):
        frames=np.zeros((65,4,32),dtype=np.uint8)
        frames[-1]=1
        b=build_player(frames,15,self.bank,self.events,{},'test')
        # Every row includes all three pages, even all-zero pages.
        self.assertEqual(len(b.metadata['video_rom']),12)
        for a,ca,c,cc in b.data['wires']:
            first=b.entities[a]['position'];second=b.entities[c]['position']
            distance=math.dist((first['x'],first['y']),(second['x'],second['y']))
            maximum=18 if b.entities[a]['name']=='substation' and b.entities[c]['name']=='substation' else 12
            self.assertLessEqual(distance,maximum)

    def test_voice_allocation_preserves_nonoverlap(self):
        events=[{'sample':0,'phase':0,'start':1,'end':9,'volume':20},
                {'sample':0,'phase':0,'start':3,'end':7,'volume':20}]
        self.assertEqual(len(allocate_voices(self.bank,events)),2)

if __name__=='__main__':unittest.main()
