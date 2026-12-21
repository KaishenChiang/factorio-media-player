"""Repack existing audio control data into adjacent, compact circuit modules.

This module reads locally generated blueprint specifications only. It never
starts Factorio, refits audio, or changes the source speaker sound settings.
"""
from __future__ import annotations

import argparse
from collections import Counter
from copy import deepcopy
import json
import math
from pathlib import Path


from .audio_test_blueprint import AudioTestBlueprint
from .blueprint import condition, decode, output
from .player import arith, decider


def compact_blueprint(spec, *, block_columns=4, rom_columns=26):
    if block_columns < 1 or rom_columns < 1:
        raise ValueError('Column counts must be positive')
    lanes = spec['meta']['lanes']
    if not lanes:
        raise ValueError('No audio lanes to compact')
    ticks = spec['meta']['duration_ticks']
    if any(len(lane['values']) != ticks for lane in lanes):
        raise ValueError('Lane duration mismatch')
    original = {e['entity_number']: e for e in decode(spec['code'])['blueprint']['entities']}
    pages = math.ceil(ticks / 4)
    rom_rows = math.ceil(pages / rom_columns)
    width = max(rom_columns * 2, 37)
    height = rom_rows + 1
    bp = AudioTestBlueprint(spec['label'] + ' - compact r6',
        'Compact layout of the r5 audio test. Sound data unchanged. PLAY starts, OFF resets. Static checks only, no in-game acceptance for this layout yet.')
    run = bp.constant(.5, -1.5, {'P': 1, 'T': 1}, 'PLAY / RESET - ON plays, OFF stops and resets.', False)
    timer = decider(bp, 2, -1.5, [condition('P', '>', 0)],
                    [output('T', copy=True, red=False, green=True)], 'Audio test cursor')
    bp.connect(run, 2, timer, 2)
    bp.connect(timer, 4, timer, 2)
    bp.bus(timer, 4)
    for x, a, op, b, result in [(4, 'T', '+', 0, 'A'), (6, 'A', '+', 0, 'B'), (8, 'A', '%', 4, 'C'), (10, 'C', '*', 7, 'S')]:
        entity = arith(bp, x, -1.5, a, op, b, result)
        bp.bus(entity)
        bp.bus(entity, 4)
    metadata = []
    groups = []
    readers_all = []
    for group, start in enumerate(range(0, len(lanes), 32)):
        batch = lanes[start:start + 32]
        if len({lane['signal'] for lane in batch}) != len(batch):
            raise ValueError('A source lane group contains duplicate signal names')
        gx = (group % block_columns) * width
        gy = (group // block_columns) * height
        readers = []
        for page in range(pages):
            values = {}
            for lane in sorted(batch, key=lambda lane: lane['signal']):
                word = 0
                for bit in range(4):
                    tick = page * 4 + bit
                    value = int(lane['values'][tick]) + 1 if tick < ticks else 0
                    if not 0 <= value <= 101:
                        raise ValueError('A stored audio value is outside -1..100')
                    word |= value << (bit * 7)
                if word:
                    values[lane['signal']] = word
            reader = decider(bp, gx + 1 + (page % rom_columns) * 2, gy + .5 + page // rom_columns,
                [condition('B', '>=', page * 4 + 4), condition('B', '<', (page + 1) * 4 + 4)],
                [output(name, value) for name, value in values.items()] or [output('0', 0)],
                f'Audio group {group}, four-tick page {page}')
            bp.bus(reader)
            if page % rom_columns:
                bp.connect(readers[-1], 3, reader, 3)
            elif page >= rom_columns:
                bp.connect(readers[page - rom_columns], 3, reader, 3)
            readers.append(reader)
            readers_all.append(reader)
        y = gy + rom_rows + .5
        shift = arith(bp, gx + 1, y, 'each', '>>', 'S', 'each', green=False)
        bp.entities[shift]['control_behavior']['arithmetic_conditions']['second_signal_networks'] = {'red': False, 'green': True}
        bp.bus(shift)
        bp.connect(readers[0], 3, shift, 1)
        mask = arith(bp, gx + 3, y, 'each', 'AND', 127, 'each', green=False)
        bp.connect(shift, 3, mask, 1)
        offset = bp.constant(gx + 4.5, y, {lane['signal']: -1 for lane in sorted(batch, key=lambda lane: lane['signal'])}, 'Idle -1, active silent voice 0.')
        bp.connect(mask, 3, offset, 1)
        previous = offset
        speakers = []
        for index, lane in enumerate(batch):
            old = original[lane['speaker_entity']]
            fields = {key: deepcopy(value) for key, value in old.items() if key not in ('entity_number', 'name', 'position')}
            speaker = bp.add('programmable-speaker', gx + 5.5 + index, y, **fields)
            bp.connect(previous, 1, speaker, 1)
            previous = speaker
            metadata.append({**deepcopy(lane), 'speaker_entity': speaker})
            speakers.append(speaker)
        groups.append({'readers': readers, 'shift': shift, 'mask': mask, 'offset': offset, 'speakers': speakers})
    bp.finish_control()
    rects = [tile_rectangle(entity) for entity in bp.entities.values()]
    bounds = [min(r[0] for r in rects) - 1, min(r[1] for r in rects) - 1,
              max(r[2] for r in rects) + 1, max(r[3] for r in rects) + 1]
    bp.data['tiles'] = [{'name': 'space-platform-foundation', 'position': {'x': x, 'y': y}}
                        for x in range(bounds[0], bounds[2]) for y in range(bounds[1], bounds[3])]
    bp.metadata.update(kind='compact-audio-r6', play_entity=run, clock_entity=timer, lanes=metadata,
        groups=groups, duration_ticks=ticks, speaker_count=len(lanes), entity_count=len(bp.entities),
        foundation_bounds_exclusive=bounds, foundation_tiles=len(bp.data['tiles']),
        foundation_width=bounds[2] - bounds[0], foundation_height=bounds[3] - bounds[1],
        module_width=width, module_height=height, module_columns=block_columns,
        audio_rom=readers_all, poles=0, waveform_data_changed=False, game_tested=False)
    return bp


def tile_rectangle(entity):
    """Tile footprint based on the installed vanilla prototype selection boxes."""
    x, y = entity['position']['x'], entity['position']['y']
    combinator = entity['name'] in ('arithmetic-combinator', 'decider-combinator')
    if combinator:
        horizontal = entity.get('direction', 0) in (4, 12)
        half_x, half_y = (1, .5) if horizontal else (.5, 1)
    else:
        half_x = half_y = .5
    return (round(x - half_x), round(y - half_y), round(x + half_x), round(y + half_y))


class Networks:
    def __init__(self, wires):
        self.parents = {}
        for a, ca, b, cb in wires:
            self.join((a, ca), (b, cb))

    def root(self, port):
        self.parents.setdefault(port, port)
        if self.parents[port] != port:
            self.parents[port] = self.root(self.parents[port])
        return self.parents[port]

    def join(self, a, b):
        a, b = self.root(a), self.root(b)
        if a != b:
            self.parents[a] = b


def static_checks(bp, spec):
    """Check footprint, reach, network isolation, packed values and sound data."""
    occupied = {}
    for number, entity in bp.entities.items():
        x0, y0, x1, y1 = tile_rectangle(entity)
        assert x1 > x0 and y1 > y0
        for x in range(x0, x1):
            for y in range(y0, y1):
                assert (x, y) not in occupied, ('Overlapping footprint', number, occupied.get((x, y)))
                occupied[x, y] = number
    foundation = {(tile['position']['x'], tile['position']['y']) for tile in bp.data['tiles']}
    assert set(occupied) <= foundation
    longest = 0
    for a, ca, b, cb in bp.data['wires']:
        assert ca % 2 == cb % 2, 'Mixed wire colors'
        ea, eb = bp.entities[a], bp.entities[b]
        for e, connector in [(ea, ca), (eb, cb)]:
            assert 1 <= connector <= (4 if e['name'] in ('decider-combinator', 'arithmetic-combinator') else 2)
        distance = math.dist(tuple(ea['position'].values()), tuple(eb['position'].values()))
        longest = max(longest, distance)
        assert distance <= 9, ('Wire beyond vanilla reach', a, b, distance)
    nets = Networks(bp.data['wires'])
    control = nets.root((bp.metadata['clock_entity'], 4))
    assert nets.root((bp.metadata['play_entity'], 2)) == control
    all_red = set()
    source_entities = {e['entity_number']: e for e in decode(spec['code'])['blueprint']['entities']}
    words_checked = 0
    source_roles = {}
    target_roles = {}
    def match_role(old_number, new_number, role):
        old = source_entities[old_number]
        new = bp.entities[new_number]
        keys = ('name', 'direction', 'control_behavior', 'parameters', 'alert_parameters')
        assert {k: old.get(k) for k in keys} == {k: new.get(k) for k in keys}, ('Functional settings differ', role)
        source_roles[old_number] = role
        target_roles[new_number] = role
    for number in range(1, 7):
        match_role(number, number, ('control', number))
    for group, ids in enumerate(bp.metadata['groups']):
        readers, shift, mask, offset = (ids[key] for key in ('readers', 'shift', 'mask', 'offset'))
        batch = bp.metadata['lanes'][group * 32:(group + 1) * 32]
        data_root = nets.root((readers[0], 3))
        decoded_root = nets.root((offset, 1))
        shifted_root = nets.root((shift, 3))
        group_red = {data_root, shifted_root, decoded_root}
        assert len(group_red) == 3 and not (group_red & all_red), 'Merged audio groups'
        all_red |= group_red
        assert nets.root((shift, 1)) == data_root
        assert nets.root((shift, 2)) == control
        assert nets.root((mask, 1)) == shifted_root
        assert nets.root((mask, 3)) == decoded_root
        old_readers = spec['meta']['audio_rom'][group * len(readers):(group + 1) * len(readers)]
        for role_index, new_number in enumerate((shift, mask, offset)):
            match_role(old_readers[-1] + role_index + 1, new_number, ('decoder', group, role_index))
        for page, reader in enumerate(readers):
            match_role(old_readers[page], reader, ('page', group, page))
            assert nets.root((reader, 2)) == control
            assert nets.root((reader, 3)) == data_root
            settings = bp.entities[reader]['control_behavior']['decider_conditions']
            assert settings['conditions'] == [condition('B', '>=', page * 4 + 4), condition('B', '<', (page + 1) * 4 + 4)]
            words = {item['signal']['name'][7:]: item['constant'] for item in settings['outputs']}
            for lane in batch:
                word = words.get(lane['signal'], 0)
                for bit in range(4):
                    tick = page * 4 + bit
                    value = lane['values'][tick] if tick < bp.metadata['duration_ticks'] else -1
                    assert ((word >> (7 * bit)) & 127) - 1 == value
                    words_checked += 1
        for speaker in ids['speakers']:
            assert nets.root((speaker, 1)) == decoded_root
    for lane_index, (old_lane, new_lane) in enumerate(zip(spec['meta']['lanes'], bp.metadata['lanes'], strict=True)):
        match_role(old_lane['speaker_entity'], new_lane['speaker_entity'], ('speaker', lane_index))
        assert {k: v for k, v in old_lane.items() if k != 'speaker_entity'} == {k: v for k, v in new_lane.items() if k != 'speaker_entity'}
        old = source_entities[old_lane['speaker_entity']]
        new = bp.entities[new_lane['speaker_entity']]
        assert {k: v for k, v in old.items() if k not in ('entity_number', 'position')} == {k: v for k, v in new.items() if k not in ('entity_number', 'position')}
    def canonical_networks(entities, wires, roles):
        for number, entity in entities.items():
            if number not in roles:
                # Empty constant combinators are passive wire relays.
                sections = entity.get('control_behavior', {}).get('sections', {}).get('sections', [])
                assert entity['name'] == 'constant-combinator'
                assert all(not section.get('filters') for section in sections)
        networks = Networks(wires)
        members = {}
        for number, connector in list(networks.parents):
            if number in roles:
                members.setdefault(networks.root((number, connector)), set()).add((roles[number], connector))
        return {frozenset(ports) for ports in members.values() if ports}
    source_bp = decode(spec['code'])['blueprint']
    assert canonical_networks(source_entities, source_bp['wires'], source_roles) == canonical_networks(bp.entities, bp.data['wires'], target_roles), 'Logical network changed'
    names = Counter(e['name'] for e in bp.entities.values())
    assert set(names) <= {'arithmetic-combinator', 'decider-combinator', 'constant-combinator', 'programmable-speaker'}
    return {'status': 'passed', 'validation': 'static only', 'headless_started': False,
        'game_placement_tested': False, 'audio_data_and_speaker_parameters_unchanged': True,
        'collision_tiles_checked': len(occupied), 'packed_volume_values_checked': words_checked,
        'wire_count': len(bp.data['wires']), 'maximum_wire_distance_tiles': longest,
        'group_network_isolation': 'passed', 'functional_netlist_equivalence': 'passed after removing empty wire relays', 'entity_counts': dict(names),
        'entity_count': len(bp.entities), 'speaker_count': bp.metadata['speaker_count'],
        'foundation_width': bp.metadata['foundation_width'], 'foundation_height': bp.metadata['foundation_height'],
        'foundation_tiles': bp.metadata['foundation_tiles'],
        'previous_foundation_tiles': spec['meta']['foundation_tiles'],
        'foundation_reduction_percent': 100 * (1 - bp.metadata['foundation_tiles'] / spec['meta']['foundation_tiles'])}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--specs', type=Path, default=Path('work/audio_v5/specs.json'))
    parser.add_argument('--output', type=Path, default=Path('work/audio_r6/generated'))
    parser.add_argument('--variant', choices=['baseline', 'refined'], default='refined')
    args = parser.parse_args()
    specs = json.loads(args.specs.read_text(encoding='utf-8'))
    spec = next(item for item in specs if args.variant in item['label'])
    board = compact_blueprint(spec)
    report = static_checks(board, spec)
    board.save(args.output, f'vocal_{args.variant}_compact_r6')
    args.output.mkdir(parents=True, exist_ok=True)
    (args.output / 'static_checks.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
    print(json.dumps(report, indent=2))


if __name__ == '__main__':
    main()

