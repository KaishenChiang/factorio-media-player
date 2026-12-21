import unittest,tempfile,json
from pathlib import Path
import numpy as np
from factorio_av.rectangular_player import encode_video,build_player
from factorio_av.blueprint import decode
from factorio_av.compact_audio import tile_rectangle

class RectangularPlayerTests(unittest.TestCase):
 def test_two_signed_fields_and_exact_sequential_reconstruction(self):
  rng=np.random.default_rng(55);v=rng.integers(0,256,(31,4,8,3),dtype=np.uint8)
  for color in ['rgb444','rgb555','rgb565']:
   for delta in [False,True]:
    if delta and color=='rgb565':continue
    words,e,m=encode_video(v,color=color,delta=delta);state=np.zeros((4,8),np.int64);maxima=np.array([(1<<b)-1 for b in m['bits']])
    for t in range(len(v)):
     field=m['field_bits'];value=(words[t//2].astype(np.int64)>>(field*(t%2)))&((1<<field)-1)
     if delta:value=(value^(1<<(field-1)))-(1<<(field-1));state+=value
     else:state=value
     b=m['bits'];actual=np.stack([(state>>(b[1]+b[2]))&((1<<b[0])-1),(state>>b[2])&((1<<b[1])-1),state&((1<<b[2])-1)],axis=-1)
     actual=(actual*255+maxima//2)//maxima
     np.testing.assert_array_equal(actual,e[t])
    if m['field_bits']==16:self.assertTrue(np.any(words<0))
 def test_exact_rgb555_has_bounded_four_level_error(self):
  v=np.arange(256,dtype=np.uint8).reshape(256,1,1,1).repeat(3,axis=-1)
  _,e,_=encode_video(v,color='rgb555');self.assertLessEqual(np.abs(e.astype(int)-v).max(),4)
  with self.assertRaises(ValueError):encode_video(v,color='rgb565',delta=True)
 def test_temporal_hold_is_bounded_against_current_input(self):
  rng=np.random.default_rng(7);v=rng.integers(0,256,(31,4,8,3),dtype=np.uint8)
  _,a,_=encode_video(v,color='rgb555');_,b,_=encode_video(v,color='rgb555',delta=True,deadband=1)
  self.assertLessEqual(np.abs(a.astype(int)-b).max(),9)
 def test_rectangular_geometry_pause_and_native_speaker_count(self):
  with tempfile.TemporaryDirectory() as f:
   frames=np.zeros((12,8,16,3),np.uint8);frames[2:8]=[160,30,200]
   audio=np.full((70,2),-1,np.int16);audio[20:25]=[3,5]
   build_player(frames,audio,[dict(instrument=3,note=0),dict(instrument=3,note=2)],f,delta=True)
   m=json.loads((Path(f)/'meta.json').read_text());bp=decode((Path(f)/'blueprint.txt').read_text())['blueprint']
   self.assertFalse(m['seek']);self.assertTrue(m['pause']);self.assertEqual(m['counts']['programmable-speaker'],2)
   self.assertEqual(m['video_signal_delay_ticks'],m['audio_signal_delay_ticks'])
   self.assertEqual(m['encoding']['field_bits'],16)
   entities={x['entity_number']:x for x in bp['entities']}
   self.assertEqual(m['video_circuit_side'],'right')
   self.assertGreaterEqual(m['video_rectangle'][0],16+6)
   self.assertFalse([x for x in bp['entities'] if x['name'] in ('constant-combinator','arithmetic-combinator','decider-combinator') and x['position']['x']<0])
   for group in m['video_groups']:
    ids=group['readers']+group['drivers']+group['anchors']+([group['memory']]if group['memory'] is not None else [])
    self.assertTrue(all(entities[i]['position']['x']>=m['video_rectangle'][0]for i in ids))
   for x in bp['entities']:
    if x['name'] in ['arithmetic-combinator','decider-combinator']:
     px,py=x['position']['x'],x['position']['y'];r=m['video_rectangle'];s=m['audio_rectangle']
     self.assertTrue(r[0]<=px<=r[2] and r[1]<=py<=r[3] or s[0]<=px<=s[2] and s[1]<=py<=s[3],(px,py))
   for a,ap,b,bpport in bp['wires']:
    p,q=entities[a]['position'],entities[b]['position'];self.assertTrue(p['x']==q['x'] or p['y']==q['y'])
   from factorio_av.compact_audio import Networks
   nets=Networks(bp['wires'])
   self.assertEqual(nets.root((m['play_entity'],2)),nets.root((m['clock_entity'],2)))
   np.testing.assert_array_equal(np.load(Path(f)/'expected_audio.npy'),audio)

 def test_product_resolutions_and_audio_only_share_rectangular_builder(self):
  from factorio_av.converter_profile import RESOLUTIONS
  for width,height in list(RESOLUTIONS.values())+[(0,0)]:
   with tempfile.TemporaryDirectory() as folder:
    f=np.zeros((2,height,width,3),np.uint8);a=np.empty((50,0),np.int16)
    build_player(f,a,[],folder,color='rgb444',delta=True)
    m=json.loads((Path(folder)/'meta.json').read_text())
    self.assertEqual(m['progress_cells'],width or 96);self.assertFalse(m['seek'])
    self.assertTrue(json.loads((Path(folder)/'static_checks.json').read_text())['logic_in_two_rectangles'])

 def test_converter_routes_default_to_rgb555_hold1_rectangular_delta(self):
  import factorio_av.converter as converter
  from factorio_av.rectangular_player import build_player as rectangular
  self.assertIs(converter.build_player,rectangular)
  with tempfile.TemporaryDirectory() as folder:
   frames=np.zeros((2,54,96,3),np.uint8)
   converter.finish(folder,frames,None,dict(duration_ticks=50),log=lambda _:None)
   m=json.loads((Path(folder)/'player/meta.json').read_text())
   self.assertEqual(m['encoding']['color'],'rgb555');self.assertTrue(m['encoding']['delta'])
   self.assertEqual(m['encoding']['deadband'],1);self.assertFalse(m['seek'])

 def test_converter_routes_rgb444_choice_to_same_hold1_delta(self):
  import factorio_av.converter as converter
  with tempfile.TemporaryDirectory() as folder:
   frames=np.zeros((2,54,96,3),np.uint8)
   converter.finish(folder,frames,None,dict(duration_ticks=50),color='rgb444',log=lambda _:None)
   m=json.loads((Path(folder)/'player/meta.json').read_text())
   self.assertEqual(m['encoding']['color'],'rgb444');self.assertEqual(m['encoding']['deadband'],1)

 def test_prepare_preflight_uses_selected_color_profile(self):
  from unittest.mock import patch
  import factorio_av.converter as converter
  with tempfile.TemporaryDirectory() as folder:
   media=Path(folder)/'sample.bin';media.write_bytes(b'x')
   source=np.full((2,54,96,3),128,np.uint8)
   with patch.object(converter,'probe',return_value=object()),patch.object(converter,'compatible_contents',return_value=('video',)),patch.object(converter,'decode',return_value=(source,None,2,dict(duration=2))):
    out,frames,audio,report=converter.prepare(media,'video','96x54',Path(folder)/'out',color='rgb444',log=lambda _:None)
   self.assertEqual(report['video_encoding'],dict(color='rgb444',delta=True,temporal_deadband=1))
   self.assertEqual(report['video_preflight_risk']['color'],'rgb444')
   self.assertEqual(json.loads((out/'request.json').read_text())['color'],'rgb444')
   del frames

if __name__=='__main__':unittest.main()
