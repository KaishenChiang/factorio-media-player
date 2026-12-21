"""Sparse RGB444 patch ROM with bounded temporal hold and native state.

Two13-bit patch fields fit in a positive26-bit word. A zero field retains the
previous pixel. A positive field writes RGB444+1, including1 for black.
Full keyframes bound the reconstruction required after a seek. The caller
must provide exactly one write pulse per selected frame after address settle.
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


def held_rgb444(video, *, deadband=1, keyframe_interval=60):
    """Bounded temporal hold relative to the last displayed RGB444 triplet."""
    if keyframe_interval is not None and keyframe_interval <= 0:
        raise ValueError('Keyframe interval must be positive or None')
    q=((video.astype(np.int32)+8)//17).clip(0,15)
    held=q.copy()
    for t in range(1,len(q)):
        if keyframe_interval is None or t % keyframe_interval:
            keep=np.all(np.abs(q[t]-held[t-1])<=deadband,axis=-1,keepdims=True)
            held[t]=np.where(keep,held[t-1],q[t])
    return held


def packed_patches(video, *, deadband=1, keyframe_interval=60):
    """Pack q12+1 writes in two13-bit fields, zero means retain prior state."""
    held=held_rgb444(video,deadband=deadband,keyframe_interval=keyframe_interval)
    q=(held[...,0]<<8)|(held[...,1]<<4)|held[...,2]
    patch=np.zeros_like(q)
    patch[1:]=np.where(q[1:]!=q[:-1],q[1:]+1,0)
    if keyframe_interval is None:
        patch[:1]=q[:1]+1
    else:
        patch[::keyframe_interval]=q[::keyframe_interval]+1
    words=patch[::2].copy()
    high=patch[1::2]
    words[:len(high)] |= high<<13
    return words.reshape(len(words),-1),held


def page_differences(words, page_size):
    """Exact signed integer differences with an absolute word per page."""
    data = words.copy()
    data[1:] = words[1:] - words[:-1]
    data[::page_size] = words[::page_size]
    return data


def add_stateful_video(bp, video, width, height, top, *, columns=4,
                    group_rows=2, page_size=64, driver_stages=1, delta=False,
                    pages_per_line=1, deadband=1, keyframe_interval=60,
                    pulse_signal='red'):
    """Add sparse patch ROM, feedback state and RGB444 picture rows.

    Common green address inputs are V for page,8 for one-based local slot,
    and S for0/13 bit selection. pulse_signal must be1 for exactly one tick
    after the selected patch reaches the write gate. It must be0 otherwise.
    The parent controller reconstructs seeks from the preceding full keyframe.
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
    bank_height = decoder_start + 24 + columns + 3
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
        words, held = packed_patches(video[:, y0:y0+rows], deadband=deadband, keyframe_interval=keyframe_interval)
        data = words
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
                    [condition('8', '=', slot+1)],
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
        # Unpack one13-bit patch, strobe it once per video frame, then apply
        # the validated five-entity sparse replacement cell. Memory stores q+1,
        # so writing black is represented by1 and does not disappear as zero.
        dy = gy + decoder_start
        shift=arith(bp,gx+1,dy+2,'each','>>','S','each',green=False)
        bp.entities[shift]['control_behavior']['arithmetic_conditions']['second_signal_networks']=dict(red=False,green=True)
        bp.bus(shift)
        bp.region(gx,gx+2,dy+1.5,dy+2.5,gx+1,dy-1)
        patchmask=arith(bp,gx+4,dy+2,'each','AND',8191,'each',green=False)
        write=decider(bp,gx+7,dy+2,[condition(pulse_signal,'=',1)],
                      [output('everything',copy=True,red=True,green=False)])
        bp.bus(write)
        bp.region(gx+6,gx+8,dy+1.5,dy+2.5,gx+7,dy-1)
        bp.connect(shift,3,patchmask,1);bp.connect(patchmask,3,write,1)
        hold=arith(bp,gx+10,dy+5,'each','+',0,'each',green=False)
        match=decider(bp,gx+13,dy+5,[condition('each','>',0,green=False)],
                      [output('each',copy=True,red=False,green=True)])
        neg=arith(bp,gx+16,dy+5,'each','*',-1,'each',green=False)
        p1=arith(bp,gx+10,dy+8,'each','+',0,'each',green=False)
        p2=arith(bp,gx+13,dy+8,'each','+',0,'each',green=False)
        bp.connect(write,3,match,1);bp.connect(write,3,p1,1)
        bp.connect(match,3,neg,1);bp.connect(p1,3,p2,1)
        for node in (hold,neg):
            bp.connect(node,3,hold,1);bp.connect(node,4,match,2)
        bp.connect(p2,4,match,2)
        # Both L-shaped bends from delayed patch to state are occupied by
        # p1 and match. Use an explicit three-sided return around the cell.
        bp.reindex()
        state_token=('sparse-state-return',g)
        sa=bp.point(gx+7,dy+8,'red',state_token)
        sb=bp.point(gx+7,dy+5,'red',state_token)
        bp.line((p2,3),sa,'red',state_token)
        bp.line(sa,sb,'red',state_token)
        bp.line(sb,(hold,1),'red',state_token)
        unbias=arith(bp,gx+19,dy+5,'each','-',1,'each',green=False)
        bp.connect(hold,3,unbias,1)
        masks=[];multipliers=[]
        for k,(mask,multiplier) in enumerate([(0xF00,0x1100),(0x0F0,0x110),(0x00F,0x11)]):
            yy=dy+12+2*k
            m=arith(bp,gx+22,yy,'each','AND',mask,'each',green=False)
            u=arith(bp,gx+25,yy,'each','*',multiplier,'each',green=False)
            bp.connect(unbias,3,m,1);bp.connect(m,3,u,1)
            masks.append(m);multipliers.append(u)
        drivers=[arith(bp,gx+31+3*k,dy+14,'each','+',0,'each',green=False)
                 for k in range(driver_stages)]
        for a,b in zip(drivers,drivers[1:]):bp.connect(a,3,b,1)
        # Same-path RGB outputs are summed passively before the driver.
        for u in multipliers:bp.connect(u,3,drivers[0],1)
        bp.reindex()
        decode_input=bp.point(spine_x,dy+20,'red',token)
        bp.line(spine[-1],decode_input,'red',token)
        lead=bp.point(gx+1,dy+20,'red',token)
        bp.line(decode_input,lead,'red',token)
        bp.line(lead,(shift,1),'red',token)
        # Return through a free gutter below this ROM row, then vertically at
        # the left. Upper picture banks use farther-left return columns, which
        # keeps lower-bank vertical returns away from upper picture horizontals.
        out_token = ('grouped-video-return', g)
        out_y = gy + bank_height - columns - 2 + g % columns
        out_x = gx + bank_width + 6
        out_point = bp.point(out_x, dy+14, 'red', out_token)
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
                          packed12=False, delta=True, stateful=True, channels=channels,
                          page_size=page_size,patch_shift=shift,patch_mask=patchmask,write_gate=write,
                          memory_hold=hold,memory_match=match,memory_neg=neg,memory_p1=p1,memory_p2=p2,
                          memory_unbias=unbias,keyframe_interval=keyframe_interval,deadband=deadband)
        groups.append(group_meta)
        for y in range(y0, y0+rows):
            row_banks[y] = group_meta
        stats['readers'] += len(readers)
    bp.metadata['delta_video_groups'] = groups
    bp.metadata['stateful_video_groups'] = groups
    bp.metadata['delta_video_stats'] = stats
    bp.metadata['pixel_channels'] = [all_channels[(y%group_rows)*width:(y%group_rows+1)*width]
                                      for y in range(height)]
    bp.metadata['video_row_networks_shared'] = True
    bp.metadata['video_quality'] = 'RGB444 temporal hold'
    bp.metadata['video_temporal_deadband'] = deadband
    bp.metadata['video_keyframe_interval'] = keyframe_interval
    bp.metadata['video_update_pulse_signal'] = pulse_signal
    bp.metadata['video_max_extra_channel_error'] = deadband*17
    bp.metadata['video_stateful'] = True
    bp.metadata['video_frames_per_word'] = 2
    bp.reindex()
    return lamps, row_banks, top + math.ceil(group_count/columns)*bank_height


def decode_patch_words(words, frame_count, height, width):
    """Reference-only sequential decoder for verifying encoder patch semantics."""
    state=np.ones(height*width,dtype=np.int32)
    frames=np.empty((frame_count,height,width),np.int32)
    values=np.asarray(words).reshape(len(words),height*width)
    for t in range(frame_count):
        patch=(values[t//2]>>(13*(t%2)))&8191
        state=np.where(patch>0,patch,state)
        frames[t]=(state-1).reshape(height,width)
    return frames
