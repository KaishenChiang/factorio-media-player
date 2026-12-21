import json
import random
import unittest
from collections import defaultdict
from copy import deepcopy
from pathlib import Path

from factorio_av.wire_pruning import prune_redundant_wires


def partition(wires, vertices=None):
    adjacent = defaultdict(set)
    for a, ap, b, bp in wires:
        left, right = (a, ap), (b, bp)
        adjacent[left].add(right)
        adjacent[right].add(left)
    if vertices is not None:
        for node in vertices:
            adjacent[node]
    remaining = set(adjacent)
    components = set()
    while remaining:
        current = {remaining.pop()}
        stack = list(current)
        while stack:
            for other in adjacent[stack.pop()]:
                if other not in current:
                    current.add(other)
                    remaining.discard(other)
                    stack.append(other)
        components.add(frozenset(current))
    return components


class WirePruningTests(unittest.TestCase):
    def assert_partition_unchanged(self, source, actual):
        vertices = {(v[i], v[i+1]) for v in source for i in (0, 2)}
        self.assertEqual(partition(source, vertices), partition(actual, vertices))

    def test_empty_and_generator(self):
        actual, report = prune_redundant_wires(iter([]))
        self.assertEqual(actual, [])
        self.assertEqual(report['connected_components'], 0)
        actual, report = prune_redundant_wires(iter([[1, 1, 2, 1]]))
        self.assertEqual(actual, [[1, 1, 2, 1]])

    def test_cycle_duplicates_and_self_loops(self):
        source = [[1, 1, 2, 1], [2, 1, 3, 1], [3, 1, 1, 1],
                  [2, 1, 1, 1], [4, 2, 4, 2]]
        actual, report = prune_redundant_wires(source)
        self.assertEqual(actual, source[:2])
        self.assertEqual(report['cycle_edges_removed'], 1)
        self.assertEqual(report['duplicates_removed'], 1)
        self.assertEqual(report['self_loops_removed'], 1)
        self.assertEqual(report['red_components'], 1)
        self.assertEqual(report['green_components'], 1)
        self.assert_partition_unchanged(source, actual)

    def test_entity_input_and_output_are_separate(self):
        source = [[1, 1, 2, 1], [1, 3, 2, 3], [1, 2, 2, 2], [1, 4, 2, 4]]
        actual, report = prune_redundant_wires(source)
        self.assertEqual(actual, source)
        self.assertEqual(report['connected_components'], 4)
        self.assertEqual(report['connector_vertices'], 8)
        self.assert_partition_unchanged(source, actual)

    def test_native_feedback_edge_is_kept(self):
        source = [[1, 3, 1, 1], [1, 3, 2, 1], [2, 1, 1, 1]]
        actual, report = prune_redundant_wires(source)
        self.assertEqual(actual, source[:2])
        self.assertEqual(report['cycle_edges_removed'], 1)
        self.assert_partition_unchanged(source, actual)

    def test_immutable_input_independent_output_and_deterministic(self):
        source = [[1, 1, 2, 1], [2, 1, 3, 1], [3, 1, 1, 1]]
        before = deepcopy(source)
        first, r1 = prune_redundant_wires(source)
        second, r2 = prune_redundant_wires(source)
        self.assertEqual(first, second)
        self.assertEqual(r1, r2)
        self.assertEqual(source, before)
        first[0][0] = 123
        self.assertEqual(source, before)

    def test_random_graph_partitions_and_forest_size(self):
        random_source = random.Random(176)
        for _ in range(200):
            source = []
            count = random_source.randrange(1, 50)
            for _ in range(random_source.randrange(0, 250)):
                ports = random_source.choice([(1, 3), (2, 4)])
                source.append([random_source.randint(1, count), random_source.choice(ports),
                               random_source.randint(1, count), random_source.choice(ports)])
            before = deepcopy(source)
            actual, report = prune_redundant_wires(source)
            self.assert_partition_unchanged(source, actual)
            self.assertEqual(report['wires_after'], report['connector_vertices'] - report['connected_components'])
            self.assertEqual(report['wires_removed'], report['duplicates_removed'] + report['self_loops_removed'] + report['cycle_edges_removed'])
            self.assertEqual(source, before)
            self.assertTrue(all(edge in source for edge in actual))
            again, _ = prune_redundant_wires(actual)
            self.assertEqual(actual, again)

    def test_invalid_wires_are_rejected(self):
        for source in [[[1, 1, 2]], [[1, 1, 2, 1, 3]], [[1, 1, 2, 2]],
                       [[1, 5, 2, 5]], [[0, 1, 2, 1]], [[1.0, 1, 2, 1]],
                       [[True, 1, 2, 1]], [[1, -1, 2, -1]]]:
            with self.subTest(source=source):
                with self.assertRaises(ValueError):
                    prune_redundant_wires(source)


if __name__ == '__main__':
    unittest.main()
