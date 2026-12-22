import unittest,tempfile,json,base64,zlib
from pathlib import Path
from factorio_av.resource_risk import assess_resources,MB
from factorio_av.streaming_blueprint import StreamingBlueprint
from factorio_av.blueprint import condition,output

class ResourceRiskTests(unittest.TestCase):
 def test_only_txt_over_100mb_triggers_single_warning(self):
  self.assertEqual(assess_resources(dict(txt_bytes=50*MB,uncompressed_json_bytes=2_000*MB,entities=500000))['level'],'normal')
  self.assertEqual(assess_resources(dict(txt_bytes=100*MB))['level'],'normal')
  result=assess_resources(dict(txt_bytes=100*MB+1))
  self.assertEqual(result['level'],'warning')
  self.assertEqual(len(result['triggers']),1)
  self.assertEqual(result['triggers'][0]['metric'],'txt_bytes')
 def test_file_preflight_samples_distributed_sections_and_labels_estimate(self):
  import numpy as np
  from unittest.mock import patch
  from factorio_av.media_input import MediaInfo
  from factorio_av.resource_risk import estimate_video_file
  info=MediaInfo('sample.mp4',30,True,False,1920,1080)
  frame=np.zeros((60,54,96,3),dtype=np.uint8)
  with patch('factorio_av.media_input.decode',return_value=(frame,None,60,{})) as decode:
   report=estimate_video_file(info,(96,54),color='rgb555')
  self.assertEqual(decode.call_count,3)
  self.assertTrue(report['estimated']);self.assertTrue(report['sampled'])
  self.assertEqual(report['sample_seconds'],6.)
  self.assertEqual(report['duration_seconds'],30.)

 def test_file_preflight_accepts_product_resolution_string(self):
  import numpy as np
  from unittest.mock import patch
  from factorio_av.media_input import MediaInfo
  from factorio_av.resource_risk import estimate_video_file
  info=MediaInfo('sample.mp4',3,True,False,1920,1080)
  frame=np.zeros((90,90,160,3),dtype=np.uint8)
  with patch('factorio_av.media_input.decode',return_value=(frame,None,90,{})) as decode:
   report=estimate_video_file(info,'160x90',color='rgb555')
  self.assertTrue(report['estimated'])
  self.assertEqual(decode.call_args.args[2],(160,90))

 def test_file_preflight_closes_decoded_memmap_before_temp_cleanup(self):
  import numpy as np
  from unittest.mock import patch
  from factorio_av.media_input import MediaInfo
  from factorio_av.resource_risk import estimate_video_file
  info=MediaInfo('sample.mp4',3,True,False,1920,1080)
  with tempfile.TemporaryDirectory() as directory:
   backing=Path(directory)/'source.rgb'
   frames=np.memmap(backing,mode='w+',dtype=np.uint8,shape=(90,90,160,3))
   frames[:]=0;frames.flush()
   with patch('factorio_av.media_input.decode',return_value=(frames,None,90,{})):
    report=estimate_video_file(info,'160x90',color='rgb555')
   self.assertTrue(report['estimated'])
   backing.unlink()

 def test_warning_is_advisory_and_not_automatic_engine_limit(self):
  r=assess_resources(dict(txt_bytes=100*MB+1,uncompressed_json_bytes=1024*MB,entities=300000))
  self.assertFalse(r['engine_limit']);self.assertTrue(r['thresholds_provisional']);self.assertIn('不会自动降低画质',r['message'])
  self.assertEqual(assess_resources(dict(txt_bytes=MB,entities=1000))['level'],'normal')
 def test_available_memory_changes_risk_without_claiming_failure(self):
  r=assess_resources(dict(uncompressed_json_bytes=200*MB),available_bytes=1000*MB)
  self.assertTrue(r['memory_pressure_warning']);self.assertEqual(r['level'],'normal')
  self.assertIsNone(assess_resources({})['projected_import_peak_bytes'])
 def test_streaming_counts_actual_uncompressed_and_txt_bytes(self):
  with tempfile.TemporaryDirectory() as folder:
   b=StreamingBlueprint('counter',temporary_dir=folder);b.decider(0,.5,[condition('A','=',1)],[output(str(i),i) for i in range(8)])
   f=Path(folder)/'blueprint.txt';r=b.save_encoded(f);b.close();code=f.read_bytes()
   self.assertEqual(r['txt_bytes'],len(code));self.assertEqual(r['uncompressed_json_bytes'],len(zlib.decompress(base64.b64decode(code[1:]))))

 def test_preflight_counts_match_generated_video_output_items(self):
  import numpy as np
  from factorio_av.resource_risk import estimate_video_resources
  from factorio_av.rectangular_player import build_player
  frames=np.random.default_rng(7).integers(0,256,(8,8,16,3),dtype=np.uint8)
  with tempfile.TemporaryDirectory() as root:
   for color,deadband in [('rgb555',1),('rgb444',1)]:
    r=estimate_video_resources(frames,color=color,deadband=deadband)
    folder=Path(root)/color
    build_player(frames,np.empty((62,0),np.int16),[],folder,color=color,delta=True,deadband=deadband)
    m=json.loads((folder/'serialization.json').read_text())
    meta=json.loads((folder/'meta.json').read_text())
    self.assertEqual(m['video_rom_output_items'],r['metrics']['rom_output_items'])
    self.assertEqual(r['color'],color);self.assertTrue(r['estimated']);self.assertTrue(r['audio_excluded'])
    x0,y0,x1,y1=meta['foundation_bounds']
    self.assertEqual(meta['foundation_tile_count'],(x1-x0+1)*(y1-y0+1))

if __name__=='__main__':unittest.main()
