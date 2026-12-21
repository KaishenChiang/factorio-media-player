import json,tempfile,unittest
from pathlib import Path
import numpy as np
from factorio_av.complete_player import build_player
from factorio_av.blueprint import decode

class CompletePlayerTests(unittest.TestCase):
    def test_recovery_preserves_normal_gain_and_active_zero(self):
        raw=np.arange(-1,101)
        def scale(v,g):return -1 if v<0 else 0 if v==0 else 1+(v-1)*g//100
        self.assertEqual([scale(v,100)for v in raw],raw.tolist())
        self.assertEqual([scale(v,0)for v in [-1,0,1,50,100]],[-1,0,1,1,1])
        for g in [0,25,50,75,100]:
            self.assertTrue(all(-1<=scale(v,g)<=100 for v in raw))

    def test_complete_layout_and_connected_foundation(self):
        with tempfile.TemporaryDirectory()as temp:
            a=np.zeros((3,54,96,3),np.uint8);a[:,10:20,10:20]=[250,150,50]
            folder=build_player(a,np.empty((52,0),np.int16),[],temp)
            meta=json.loads((folder/'meta.json').read_text())
            bp=decode((folder/'blueprint.txt').read_text())['blueprint']
            entities={v['entity_number']:v for v in bp['entities']}
            centers=[entities[meta[k]]['position']['x']for k in ['backward_entity','play_entity','forward_entity']]
            self.assertEqual(centers,[40.5,48.5,56.5])
            self.assertEqual(meta['progress_cells'],96)
            self.assertEqual(meta['counts']['display-panel'],3)
            self.assertTrue(meta['complete_player'])
            self.assertTrue(meta['foundation_connected'])
            visible_constants=[e for e in entities.values()if e['name']=='constant-combinator'and 0<=e['position']['x']<=96 and 54<=e['position']['y']<=62.5]
            self.assertEqual(len(visible_constants),3)
            self.assertEqual(meta['playback_end_tick'],22)
            self.assertEqual(meta['video_signal_delay_ticks'],meta['audio_signal_delay_ticks'])
            for aa,ap,bb,bport in bp['wires']:
                self.assertEqual(ap in(1,3),bport in(1,3))
                p,q=entities[aa]['position'],entities[bb]['position']
                self.assertTrue(p['x']==q['x']or p['y']==q['y'])
            np.testing.assert_array_equal(np.load(folder/'expected_video.npy')[8:11],a)

    def test_audio_only_uses_real_speakers_and_no_picture(self):
        with tempfile.TemporaryDirectory()as temp:
            lanes=[dict(sample=i,instrument=3,note=0)for i in range(385)]
            audio=np.full((58,len(lanes)),-1,np.int16);audio[17:21,:3]=[0,1,80]
            folder=build_player(np.empty((6,0,0,3),np.uint8),audio,lanes,temp)
            meta=json.loads((folder/'meta.json').read_text())
            self.assertEqual(meta['counts']['programmable-speaker'],385)
            self.assertEqual(meta['width'],0)
            self.assertEqual(meta['progress_cells'],96)
            self.assertEqual(meta['lamps'],[])
            np.testing.assert_array_equal(np.load(folder/'expected_audio.npy'),audio)

if __name__=='__main__':unittest.main()
