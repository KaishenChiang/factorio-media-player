"""Grouped RGB444 ROM with stateless page-local additive differences.

Every group has distinct quality-qualified pixel signals. Its page deltas sum
on a passive red network into the original two-frame RGB444 packed integer.
A seek reads the requested prefix directly, without replaying intermediate
frames or retaining hidden frame state.
"""
from __future__ import annotations
import math
import numpy as np
from .blueprint import condition, output
from .player import arith, decider
from .converter_profile import PROFILE

QUALITIES = ('normal', 'uncommon', 'rare', 'epic', 'legendary')


def pixel_channels(count):
    """Return deterministic, distinct native signal IDs, including quality."""
    bases = []
    seen = set()
    for s in PROFILE['channels']:
        key = s['type'], s['name']
        if key not in seen:
            bases.append(dict(type=key[0], name=key[1]))
            seen.add(key)
    channels = [dict(s, quality=q) for q in QUALITIES for s in bases]
    if count > len(channels):
        raise ValueError(f'{count} pixel signals exceed available {len(channels)} IDs')
    return channels[:count]


def packed_words(video):
    """Pack two adjacent RGB444 samples into each positive 24-bit integer."""
    quant = ((video.astype(np.int32) + 8) // 17).clip(0, 15)
    pixels = (quant[..., 0] << 8) | (quant[..., 1] << 4) | quant[..., 2]
    words = pixels[::2].copy()
    high = pixels[1::2]
    words[:len(high)] |= high << 12
    return words.reshape(len(words), -1)


def page_differences(words, page_size):
    """Exact signed integer differences with an absolute word per page."""
    data = words.copy()
    data[1:] = words[1:] - words[:-1]
    data[::page_size] = words[::page_size]
    return data


def add_delta_video(bp, video, width, height, top, *, columns=4,
                    group_rows=4, page_size=8, driver_stages=1, delta=True,
                    pages_per_line=8):
    """Add native grouped ROM, equal-depth RGB decoder and clean lamp wiring.

    Address inputs on the common green control bus are V for the page,
    signal-8 for the one-based local slot and S for 0/12 bit selection.
    The caller must align those addresses and account for decoder latency.
    Returns lamps, per-picture-row bank metadata and the next available Y.
    """
    if page_size <= 0 or group_rows <= 0 or driver_stages < 1:
        raise ValueError('Invalid grouped ROM geometry')
    group_count = math.ceil(height / group_rows)
    if not height:
        bp.metadata['delta_video_groups'] = []
        return [], [], top
    columns = max(1, min(columns, group_count))
    nwords = math.ceil(len(video) / 2)
    pages = math.ceil(nwords / page_size)
    page_lines = math.ceil(pages / pages_per_line)
    page_pitch = 2 * page_size + 6
    bank_width = pages_per_line * page_pitch
    pitch_x = bank_width + 16
    decoder_start = 2 * page_lines + 2
    bank_height = decoder_start + 10 + columns + 3
    all_channels = pixel_channels(group_rows * width)
    lamps = []
    groups = []
    row_banks = [None] * height
    stats = dict(outputs=0, readers=0, groups=group_count, page_size=page_size,
                 group_rows=group_rows, delta=delta, words=nwords,
                 zero_difference_readers_omitted=0)
    # Within a bank all picture rows share one circuit network. Quality-qualified
    # IDs keep every pixel independent even though the data bus is shared.
    for y in range(height):
        local_row = y % group_rows
        row = []
        for x in range(width):
            channel = all_channels[local_row * width + x]
            e = bp.add('small-lamp', x + .5, y + .5, always_on=True,
                control_behavior=dict(circuit_enabled=False, use_colors=True,
                    color_mode=2, rgb_signal=channel,
                    input_networks=dict(red=True, green=False)))
            if row:
                bp.connect(row[-1], 1, e, 1)
            row.append(e)
        lamps.append(row)
    bp.reindex()
    for g in range(group_count):
        y0 = g * group_rows
        rows = min(group_rows, height - y0)
        channels = all_channels[:rows * width]
        words = packed_words(video[:, y0:y0+rows])
        data = page_differences(words, page_size) if delta else words
        gx = (g % columns) * pitch_x
        gy = top + (g // columns) * bank_height
        token = ('grouped-video-data', g)
        readers = []
        gates = []
        anchors = []
        service_points = []
        for page in range(pages):
            px = gx + (page % pages_per_line) * page_pitch
            yy = gy + 2 * (page // pages_per_line)
            gate = decider(bp, px, yy, [condition('V', '=', page)],
                [output('8', copy=True, red=False, green=True)],
                'Video page address')
            bp.bus(gate)
            # The gate has its own vertical green lead to the free service row.
            # Routing all gate inputs horizontally across private page wires
            # would short the page selection networks together.
            bp.region(px-1, px+1, yy-.5, yy+.5, px, yy-1)
            gates.append(gate)
            page_readers = []
            for slot in range(page_size):
                i = page * page_size + slot
                if i >= nwords:
                    break
                values = data[i]
                nz = np.flatnonzero(values)
                if len(nz) == 0:
                    stats['zero_difference_readers_omitted'] += 1
                    continue
                e = decider(bp, px + 3 + 2*slot, yy,
                    [condition('8', '>=' if delta else '=', slot+1)],
                    [dict(signal=channels[int(j)], constant=int(values[j]),
                        copy_count_from_input=False,
                        networks=dict(red=True, green=False)) for j in nz])
                stats['outputs'] += len(nz)
                readers.append(e)
                page_readers.append(e)
            anchor = arith(bp, px + 2*page_size + 3, yy,
                           0, '+', 0, '0', green=False)
            anchors.append(anchor)
            # These links are short and need no relay entities.
            for a, b in zip([gate] + page_readers, page_readers):
                bp.connect(a, 4 if a == gate else 2, b, 2)
            for a, b in zip(page_readers, page_readers[1:] + [anchor]):
                bp.connect(a, 3, b, 3 if b != anchor else 1)
            service_points.append((anchor, yy-1))
        # Restore geometry occupancy before creating orthogonal passive relays.
        bp.reindex()
        row_points = {}
        for anchor, sy in service_points:
            ax, _ = bp.position((anchor, 1))
            p = bp.point(ax, sy, 'red', token)
            bp.line((anchor, 1), p, 'red', token)
            row_points.setdefault(sy, []).append(p)
        spine_x = gx + bank_width + 2
        spine = []
        for sy, points in sorted(row_points.items()):
            points.sort(key=lambda ep: bp.position(ep)[0])
            for a, b in zip(points, points[1:]):
                bp.line(a, b, 'red', token)
            p = bp.point(spine_x, sy, 'red', token)
            bp.line(points[-1], p, 'red', token)
            spine.append(p)
        for a, b in zip(spine, spine[1:]):
            bp.line(a, b, 'red', token)
        # Each RGB branch is mask -> multiply, so every channel has equal delay.
        dy = gy + decoder_start
        shift = arith(bp, gx + 1, dy+2, 'each', '>>', 'S', 'each', green=False)
        params = bp.entities[shift]['control_behavior']['arithmetic_conditions']
        params['second_signal_networks'] = dict(red=False, green=True)
        bp.bus(shift)
        bp.region(gx, gx+2, dy+1.5, dy+2.5, gx+1, dy-1)
        masks = []
        multipliers = []
        for k, (mask, multiplier) in enumerate([(0xF00, 0x1100),
                                              (0x0F0, 0x110),
                                              (0x00F, 0x11)]):
            yy = dy + 2*k
            m = arith(bp, gx+4, yy, 'each', 'AND', mask, 'each', green=False)
            u = arith(bp, gx+7, yy, 'each', '*', multiplier, 'each', green=False)
            bp.connect(m, 3, u, 1)
            masks.append(m)
            multipliers.append(u)
        drivers = [arith(bp, gx+13+3*k, dy+2,
                         'each', '+', 0, 'each', green=False)
                   for k in range(driver_stages)]
        for a, b in zip(drivers, drivers[1:]):
            bp.connect(a, 3, b, 1)
        bp.reindex()
        input_token = ('grouped-video-packed', g)
        for k, m in enumerate(masks):
            corner = bp.point(gx+1, dy+2*k, 'red', input_token) if k != 1 else (shift, 3)
            if k != 1:
                bp.line((shift, 3), corner, 'red', input_token)
            bp.line(corner, (m, 1), 'red', input_token)
        sum_token = ('grouped-video-rgb', g)
        sums = []
        for k, m in enumerate(multipliers):
            p = bp.point(gx+10, dy+2*k, 'red', sum_token)
            bp.line((m, 3), p, 'red', sum_token)
            sums.append(p)
        for a, b in zip(sums, sums[1:]):
            bp.line(a, b, 'red', sum_token)
        bp.line(sums[1], (drivers[0], 1), 'red', sum_token)
        decode_input = bp.point(spine_x, dy+6, 'red', token)
        bp.line(spine[-1], decode_input, 'red', token)
        lead = bp.point(gx+1, dy+6, 'red', token)
        bp.line(decode_input, lead, 'red', token)
        bp.line(lead, (shift, 1), 'red', token)
        # Return through a free gutter below this ROM row, then vertically at
        # the left. Upper picture banks use farther-left return columns, which
        # keeps lower-bank vertical returns away from upper picture horizontals.
        out_token = ('grouped-video-return', g)
        out_y = gy + bank_height - columns - 2 + g % columns
        out_x = gx + bank_width + 6
        out_point = bp.point(out_x, dy+2, 'red', out_token)
        bp.line((drivers[-1], 3), out_point, 'red', out_token)
        corner = bp.point(out_x, out_y, 'red', out_token)
        bp.line(out_point, corner, 'red', out_token)
        picture_x = -24 - 2*(group_count-1-g)
        b = bp.point(picture_x, out_y, 'red', out_token)
        bp.line(corner, b, 'red', out_token)
        c = bp.point(picture_x, y0+.5, 'red', out_token)
        bp.line(b, c, 'red', out_token)
        for local_y in range(rows):
            yy = y0+local_y+.5
            p = bp.point(picture_x, yy, 'red', out_token)
            if local_y:
                bp.line(c, p, 'red', out_token)
            bp.line(p, (lamps[y0+local_y][0], 1), 'red', out_token)
        group_meta = dict(group=g, start_row=y0, rows=rows, gx=gx, gy=gy,
                          readers=readers, gates=gates, anchors=anchors,
                          decoder=shift, decode_out=drivers[-1], drivers=drivers,
                          packed12=True, delta=delta, channels=channels,
                          page_size=page_size)
        groups.append(group_meta)
        for y in range(y0, y0+rows):
            row_banks[y] = group_meta
        stats['readers'] += len(readers)
    bp.metadata['delta_video_groups'] = groups
    bp.metadata['delta_video_stats'] = stats
    bp.metadata['pixel_channels'] = [all_channels[(y%group_rows)*width:(y%group_rows+1)*width]
                                      for y in range(height)]
    bp.metadata['video_row_networks_shared'] = True
    bp.metadata['video_quality'] = 'RGB444'
    bp.metadata['video_frames_per_word'] = 2
    bp.reindex()
    return lamps, row_banks, top + math.ceil(group_count/columns)*bank_height
