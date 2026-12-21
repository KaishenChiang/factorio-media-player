"""Remove redundant native circuit wires while preserving connector components.

Every vertex is an (entity_number, wire_connector_id) pair. Arithmetic and
comparison combinator inputs and outputs remain distinct vertices. Red and green
wires are validated independently. No new edges or relay entities are added.
"""
from __future__ import annotations

from collections import Counter
from typing import Iterable, Sequence


def _wire_color(connector: int) -> str:
    if connector in (1, 3):
        return 'red'
    if connector in (2, 4):
        return 'green'
    raise ValueError(f'Unsupported circuit connector {connector!r}')


def prune_redundant_wires(wires: Iterable[Sequence[int]]) -> tuple[list[list[int]], dict]:
    """Keep an input-order spanning forest for each circuit network.

    ``wires`` uses native blueprint quadruples ``[a, a_port, b, b_port]``.
    Only red and green circuit connectors 1 through 4 are accepted. This
    deliberately rejects copper or unknown connector types. Physical wire reach
    and appearance of retained edges are unchanged because the result is a
    subset of the input. Redundancy is evaluated per connector, never per entity.
    Isolated vertices represented only by self loops are counted in the report.
    Their self loops are removed because they connect no distinct vertices.

    Return a newly allocated wire list and a count-only report. The algorithm
    performs no entity deletion, rewiring, parameter changes or game execution.
    """
    parent: dict[tuple[int, int], tuple[int, int]] = {}
    sizes: dict[tuple[int, int], int] = {}
    seen_edges: set[tuple[tuple[int, int], tuple[int, int]]] = set()
    counts: Counter = Counter()
    kept: list[list[int]] = []

    def root(node: tuple[int, int]) -> tuple[int, int]:
        if node not in parent:
            parent[node] = node
            sizes[node] = 1
        while node != parent[node]:
            parent[node] = parent[parent[node]]
            node = parent[node]
        return node

    for raw in wires:
        if len(raw) != 4 or any(type(value) is not int for value in raw):
            raise ValueError('Circuit wire must contain four integer fields')
        a, ap, b, bp = raw
        if a <= 0 or b <= 0:
            raise ValueError('Circuit wire entity numbers must be positive')
        color = _wire_color(ap)
        if _wire_color(bp) != color:
            raise ValueError('A circuit wire cannot connect red and green ports')
        counts['before'] += 1
        counts[color + '_before'] += 1
        left, right = (a, ap), (b, bp)
        lr, rr = root(left), root(right)
        edge = tuple(sorted((left, right)))
        if edge in seen_edges:
            counts['duplicates_removed'] += 1
            continue
        seen_edges.add(edge)
        if left == right:
            counts['self_loops_removed'] += 1
            continue
        if lr == rr:
            counts['cycle_edges_removed'] += 1
            continue
        if sizes[lr] < sizes[rr]:
            lr, rr = rr, lr
        parent[rr] = lr
        sizes[lr] += sizes[rr]
        kept.append([a, ap, b, bp])
        counts[color + '_after'] += 1

    components = {root(node) for node in parent}
    report = {
        'wires_before': counts['before'],
        'wires_after': len(kept),
        'wires_removed': counts['before'] - len(kept),
        'duplicates_removed': counts['duplicates_removed'],
        'self_loops_removed': counts['self_loops_removed'],
        'cycle_edges_removed': counts['cycle_edges_removed'],
        'connector_vertices': len(parent),
        'connected_components': len(components),
        'red_components': sum(_wire_color(node[1]) == 'red' for node in components),
        'green_components': sum(_wire_color(node[1]) == 'green' for node in components),
        'red_wires_before': counts['red_before'],
        'red_wires_after': counts['red_after'],
        'green_wires_before': counts['green_before'],
        'green_wires_after': counts['green_after'],
        'new_edges_added': 0,
        'entities_removed': 0,
        'partition_preserved': True,
        'retained_edges_are_input_subset': True,
    }
    return kept, report
