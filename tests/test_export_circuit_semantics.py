"""Regression coverage for exact circuit semantics in streaming exports."""
from __future__ import annotations

from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from factorio_av.blueprint import condition, decode, output, sig
from factorio_av.streaming_blueprint import StreamingBlueprint


class ExportCircuitSemanticsTests(unittest.TestCase):
    def fixture(self, folder, compact):
        bp = StreamingBlueprint('Semantic regression', temporary_dir=folder, compact_export=compact)
        constant=bp.constant(.5,.5,{'P':1,'A':-1},'Description needed by the builder',False)
        params=[condition('T','>=',0,green=False),condition('T','<=',700,green=False),condition('K','=',0)]
        params[1]['compare_type']='and'
        params[2]['compare_type']='and'
        gates=bp.decider(3,.5,params,[output('T',600),output('G',copy=True,red=False,green=True)],'FORWARD - builder semantic')
        arith=bp.arithmetic(6,.5,'each','>>','S','each',first_red=True,second_green=True,description='Correct network operands')
        # More than four outputs selects the spool-backed serialization path.
        spooled=bp.decider(9,.5,[condition('A','=',9)],
                           [output(str(i),i*4097,red=True,green=False) for i in range(6)],
                           'Spool semantic')
        post=bp.constant(12.5,.5,{})
        bp.entities[post]['control_behavior']['sections']['sections'][0]['filters']=[
            dict(index=1,type='virtual',name='signal-Z',count=-1,comparator='='),
            dict(index=2,type='virtual',name='signal-0',quality='uncommon',count=7,comparator='=')]
        bp.connect(constant,2,gates,2)
        bp.connect(gates,3,arith,1)
        bp.connect(arith,3,spooled,1)
        path=Path(folder)/('compact.txt' if compact else 'regular.txt')
        bp.save_encoded(path)
        bp.close()
        return decode(path.read_text(encoding='ascii'))['blueprint']

    def test_compact_and_regular_circuit_fields_are_identical(self):
        with TemporaryDirectory() as folder:
            regular=self.fixture(folder,False)
            compact=self.fixture(folder,True)
        self.assertEqual(compact,regular)

    def test_and_grouping_and_explicit_networks_survive(self):
        with TemporaryDirectory() as folder:
            result=self.fixture(folder,True)
        entity=result['entities'][1]
        d=entity['control_behavior']['decider_conditions']
        self.assertEqual([v['compare_type'] for v in d['conditions']],['and','and','and'])
        self.assertEqual(d['conditions'][0]['first_signal_networks'],{'red':True,'green':False})
        self.assertEqual(d['conditions'][2]['first_signal_networks'],{'red':False,'green':True})
        self.assertFalse(d['outputs'][0]['copy_count_from_input'])
        self.assertEqual(d['outputs'][0]['constant'],600)
        self.assertEqual(d['outputs'][0]['networks'],{'red':True,'green':False})
        self.assertEqual(d['outputs'][1]['networks'],{'red':False,'green':True})
        self.assertEqual(entity['player_description'],'FORWARD - builder semantic')

    def test_arithmetic_first_red_second_green_survive(self):
        with TemporaryDirectory() as folder:
            result=self.fixture(folder,True)
        p=result['entities'][2]['control_behavior']['arithmetic_conditions']
        self.assertEqual(p['first_signal_networks'],{'red':True,'green':False})
        self.assertEqual(p['second_signal_networks'],{'red':False,'green':True})
        self.assertEqual(p['operation'],'>>')

    def test_constant_quality_at_creation_and_after_mutation(self):
        with TemporaryDirectory() as folder:
            result=self.fixture(folder,True)
        first=result['entities'][0]['control_behavior']
        self.assertFalse(first['is_on'])
        self.assertTrue(all(v['quality']=='normal' for v in first['sections']['sections'][0]['filters']))
        mutated=result['entities'][-1]['control_behavior']['sections']['sections'][0]['filters']
        self.assertEqual(mutated[0]['quality'],'normal')
        self.assertEqual(mutated[0]['count'],-1)
        self.assertEqual(mutated[1]['quality'],'uncommon')
        self.assertEqual(mutated[1]['count'],7)

    def test_spooled_constant_outputs_are_not_default_copy_outputs(self):
        with TemporaryDirectory() as folder:
            result=self.fixture(folder,True)
        d=result['entities'][3]['control_behavior']['decider_conditions']
        self.assertEqual(len(d['outputs']),6)
        for i,v in enumerate(d['outputs']):
            self.assertFalse(v['copy_count_from_input'])
            self.assertEqual(v['constant'],i*4097)
            self.assertEqual(v['networks'],{'red':True,'green':False})
        self.assertEqual(d['conditions'][0]['compare_type'],'and')


if __name__=='__main__':
    unittest.main()
