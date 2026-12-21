import unittest
from copy import deepcopy
from factorio_av.audio_test_blueprint import build_audio_test
from factorio_av.blueprint import encode
from factorio_av.compact_audio import compact_blueprint, static_checks


class CompactAudioTests(unittest.TestCase):
    def source(self, count=33):
        tracks = [{'sample': 0, 'instrument': 3, 'note': 0, 'start_tick': 1, 'end_tick': 6,
                   'volume': [1, 0, 20, 50, 1]} for _ in range(count)]
        board = build_audio_test(tracks, [{'name': 'test'}], 8, 'refined unit test')
        return {'code': encode(board.value()), 'meta': board.metadata, 'label': 'refined unit test'}

    def test_multiple_modules_keep_logical_netlist(self):
        spec = self.source()
        board = compact_blueprint(spec, block_columns=1)
        report = static_checks(board, spec)
        self.assertEqual(report['speaker_count'], 33)
        self.assertEqual(report['packed_volume_values_checked'], 33 * 8)
        self.assertIn('passed', report['functional_netlist_equivalence'])
        self.assertLessEqual(report['maximum_wire_distance_tiles'], 9)

    def test_bad_geometry_rejected(self):
        with self.assertRaises(ValueError):
            compact_blueprint(self.source(1), block_columns=0)

    def test_overlap_detected(self):
        spec = self.source(1)
        board = compact_blueprint(spec)
        first = board.metadata['groups'][0]['readers'][0]
        second = board.metadata['groups'][0]['readers'][1]
        board.entities[second]['position'] = deepcopy(board.entities[first]['position'])
        with self.assertRaises(AssertionError):
            static_checks(board, spec)

    def test_data_change_detected(self):
        spec = self.source(1)
        board = compact_blueprint(spec)
        board.metadata['lanes'][0]['values'][3] += 1
        with self.assertRaises(AssertionError):
            static_checks(board, spec)

    def test_changed_network_detected(self):
        spec = self.source()
        board = compact_blueprint(spec, block_columns=1)
        a, b = board.metadata['groups']
        board.connect(a['speakers'][0], 1, b['speakers'][0], 1)
        with self.assertRaises(AssertionError):
            static_checks(board, spec)


if __name__ == '__main__':
    unittest.main()
