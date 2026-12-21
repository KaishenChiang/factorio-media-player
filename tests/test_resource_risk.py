import unittest,tempfile,json,base64,zlib
from pathlib import Path
from factorio_av.resource_risk import assess_resources,MB
from factorio_av.streaming_blueprint import StreamingBlueprint
from factorio_av.blueprint import condition,output

class ResourceRiskTests(unittest.TestCase):
 def test_each_independent_metric_triggers_warning(self):
  for metric,value in [('txt_bytes',10*MB),('uncompressed_json_bytes',128*MB),('entities',25000)]:
   self.assertEqual(assess_resources({metric:value})['level'],'notice')
  for metric,value in [('txt_bytes',50*MB),('uncompressed_json_bytes',512*MB),('entities',100000)]:
   self.assertEqual(assess_resources({metric:value})['level'],'high')
  for metric,value in [('txt_bytes',100*MB),('uncompressed_json_bytes',1024*MB),('entities',250000)]:
   self.assertEqual(assess_resources({metric:value})['level'],'very_high')
 def test_warning_is_advisory_and_not_automatic_engine_limit(self):
  r=assess_resources(dict(txt_bytes=100*MB,uncompressed_json_bytes=1024*MB,entities=300000))
  self.assertFalse(r['engine_limit']);self.assertTrue(r['thresholds_provisional']);self.assertIn('不会自动降低画质',r['message'])
  self.assertEqual(assess_resources(dict(txt_bytes=MB,entities=1000))['level'],'normal')
 def test_available_memory_changes_risk_without_claiming_failure(self):
  r=assess_resources(dict(uncompressed_json_bytes=200*MB),available_bytes=1000*MB)
  self.assertTrue(r['memory_pressure_warning']);self.assertEqual(r['level'],'high')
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
    self.assertEqual(m['video_rom_output_items'],r['metrics']['rom_output_items'])
    self.assertEqual(r['color'],color);self.assertTrue(r['estimated']);self.assertTrue(r['audio_excluded'])

if __name__=='__main__':unittest.main()
