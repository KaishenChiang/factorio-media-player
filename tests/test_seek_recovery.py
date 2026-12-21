import unittest
from factorio_av.player_wiring import PlayerBlueprint
from factorio_av.seek_recovery import add_seek_recovery


class SeekRecoveryTests(unittest.TestCase):
    def test_green_transport_adapter_and_published_outputs(self):
        bp=PlayerBlueprint('Seek recovery structural test')
        try:
            source=bp.constant(.5,.5,{'T':100})
            result=add_seek_recovery(bp,(source,2),x=3,y=3)
            self.assertEqual(result['normal_cursor_delay_ticks'],5)
            self.assertEqual(result['busy_signal'],'black')
            self.assertEqual(result['video_signal'],'R')
            for name,signal in [('video_endpoint','R'),('busy_endpoint','black')]:
                number,port=result[name]
                entity=bp.entities[number]
                params=entity['control_behavior']['arithmetic_conditions']
                self.assertEqual(port,3)
                self.assertEqual(params['first_signal']['name'],'signal-'+signal)
                self.assertEqual(params['operation'],'+')
                self.assertEqual(params['second_constant'],0)
                self.assertEqual(params['first_signal_networks'],{'red':True,'green':False})
            self.assertTrue(all((w[1] in (1,3))==(w[3] in (1,3)) for w in bp.data['wires']))
            bp.reindex()
            bp.normalize_wires()
            self.assertTrue(all((w[1] in (1,3))==(w[3] in (1,3)) for w in bp.data['wires']))
        finally:
            bp.close()

    def test_red_transport_delay_and_argument_validation(self):
        bp=PlayerBlueprint('Seek recovery red test')
        try:
            source=bp.constant(.5,.5,{'T':100})
            result=add_seek_recovery(bp,(source,1),x=3,y=3,keyframe_ticks=96,flush_ticks=16)
            self.assertEqual(result['normal_cursor_delay_ticks'],4)
            self.assertEqual(result['countdown_ticks'],112)
        finally:
            bp.close()
        for key,flush in [(1,16),(3,16),(0,16),(120,2)]:
            bp=PlayerBlueprint('Invalid')
            try:
                with self.assertRaises(ValueError):
                    add_seek_recovery(bp,(1,1),keyframe_ticks=key,flush_ticks=flush)
            finally:
                bp.close()


if __name__=='__main__': unittest.main()
