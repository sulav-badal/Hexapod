"""Offline six-leg forward preview with bounded overlap at leg handoff.

Only the tail of placement and the next leg's initial lift overlap. Each leg
keeps the checked forward path and its sample spacing; the body-advance path
is unchanged. Modeled support margin does not establish physical stability.
No serial, network, calibration writes, or hardware access occurs here.
"""
import copy
import json
import math
from five_leg_plan import SIX_LEGS, ik, margin
from generate_forward_preview import ROOT, PHASES, generate as sequential

MAX_OVERLAP_FRAMES = 8
REQUIRED_MARGIN_MM = 8.0


def active_legs(frame):
    return tuple(frame.get('swing_legs', (frame['swing'],) if frame['swing'] else ()))


def merge_handoff(previous, incoming, required_margin=REQUIRED_MARGIN_MM):
    """Merge two equal-length placement/lift tails, or reject this candidate.

    Both feet are conservatively excluded from support even at touchdown. The
    other four contacts and the body must coincide in both original sequences.
    """
    if not previous or len(previous) != len(incoming):
        raise ValueError('Handoff needs equally sized nonempty tails')
    departing, arriving = previous[0]['swing'], incoming[0]['swing']
    if not departing or not arriving or departing == arriving:
        raise ValueError('Handoff requires two distinct swinging legs')
    merged = []
    for old, new in zip(previous, incoming):
        if (old['phase'] != 'place' or new['phase'] != 'lift' or
                active_legs(old) != (departing,) or active_legs(new) != (arriving,) or
                math.dist(old['body'], new['body']) > 1e-9):
            raise ValueError('Only one placement tail and the next lift may overlap')
        for leg in SIX_LEGS:
            if leg not in (departing, arriving) and math.dist(old['feet'][leg], new['feet'][leg]) > 1e-9:
                raise ValueError('Overlap would move a stationary contact')
        frame = copy.deepcopy(new)
        frame['feet'] = dict(old['feet'])
        frame['feet'][arriving] = new['feet'][arriving]
        frame['swing_legs'] = (departing, arriving)
        contacts = [frame['feet'][leg] for leg in SIX_LEGS if leg not in frame['swing_legs']]
        support_margin = margin(frame['body'], contacts)
        if support_margin < required_margin-1e-8:
            raise ValueError('Overlap loses required four-contact support margin')
        frame['support_margin_mm'] = support_margin
        frame['angles_degrees'] = {
            leg: list(map(math.degrees, ik(leg, frame['feet'][leg], frame['body'])))
            for leg in SIX_LEGS}
        merged.append(frame)
    return merged


def overlap_model(model, max_overlap=MAX_OVERLAP_FRAMES, required_margin=REQUIRED_MARGIN_MM):
    if tuple(model['legs']) != SIX_LEGS:
        raise ValueError('Overlap is available only for all six legs')
    if type(max_overlap) is not int or not 0 <= max_overlap <= MAX_OVERLAP_FRAMES:
        raise ValueError('Overlap exceeds the bounded commissioning window')
    if not math.isfinite(required_margin) or required_margin < REQUIRED_MARGIN_MM:
        raise ValueError('Overlap requires at least 8 mm modeled support margin')
    source = [copy.deepcopy(f) for f in model['frames'] if f['phase'] != 'all feet down']
    result, handoffs = [], []
    index = 0
    while index < len(source):
        frame = source[index]
        if frame['phase'] != 'lift' or (index and source[index-1]['swing'] == frame['swing']):
            result.append(frame)
            index += 1
            continue
        leg = frame['swing']
        end = index
        while end < len(source) and source[end]['swing'] == leg:
            end += 1
        block = source[index:end]
        used, merged = 0, []
        prior_leg = result[-1]['swing'] if result else None
        if prior_leg and result[-1]['phase'] == 'place':
            for candidate in range(min(max_overlap, len(result), len(block)), 0, -1):
                try:
                    merged = merge_handoff(result[-candidate:], block[:candidate], required_margin)
                except ValueError:
                    continue
                used = candidate
                break
            handoffs.append(dict(from_leg=prior_leg, to_leg=leg, overlap_frames=used,
                                 minimum_margin_mm=min((f['support_margin_mm'] for f in merged), default=None)))
        if used:
            result[-used:] = merged
        result.extend(block[used:])
        index = end
    out = copy.deepcopy(model)
    out['frames'] = result
    out['handoffs'] = handoffs
    out['max_overlap_frames'] = max_overlap
    out['overlap_margin_mm'] = required_margin
    return out


def generate():
    base, _, source = sequential(six=True)
    model = overlap_model(source)
    frames = []
    for f in model['frames']:
        offsets = []
        for leg in SIX_LEGS:
            yaw, thigh, knee = f['angles_degrees'][leg]
            semantic = (yaw*(1 if leg.startswith('R') else -1), -thigh, knee-90)
            offsets.extend(int(math.copysign(math.floor(abs(a)*2.5+.5), a)) for a in semantic)
        frames.append(dict(offsets=offsets, phase=PHASES[f['phase']],
                           leg=SIX_LEGS.index(f['swing']) if f['swing'] else -1))
    expected = len(base['frames'])-sum(h['overlap_frames'] for h in model['handoffs'])
    if len(frames) != expected or any(frames[0]['offsets']+frames[-1]['offsets']):
        raise ValueError('Unexpected overlap timing or neutral endpoints')
    payload = {key: value for key, value in base.items() if key not in ('frames', 'version')}
    payload.update(version=1, source_forward_version=base['version'], gait='overlap_forward',
                   frames=frames, maximum_swing_feet=2, overlap_frames=MAX_OVERLAP_FRAMES,
                   required_support_margin_mm=REQUIRED_MARGIN_MM,
                   minimum_support_margin_mm=min(f['support_margin_mm'] for f in model['frames']),
                   handoffs=model['handoffs'], initial_frame=0,
                   repeat_begin_frame=0, body_advance_begin_frame=len(frames)-20,
                   repeat_end_frame=len(frames)-1,
                   model_assumptions=source['assumptions'])
    lines = ['#pragma once', '#include <stdint.h>',
             '// Generated by planning/generate_overlap_forward_preview.py; SUPPORTED ONLY.',
             '// Provisional geometry and support polygon; physical stability not verified.',
             'namespace OverlapForwardPreviewData {',
             'struct Frame { int16_t offsets[18]; uint8_t phase; int8_t leg; };',
             'static constexpr uint16_t count = '+str(len(frames))+';',
             'static constexpr uint8_t version = 1;',
             'static constexpr Frame frames[count] = {']
    lines.extend('  {{'+','.join(map(str,f['offsets']))+'},'+str(f['phase'])+','+str(f['leg'])+'},'
                 for f in frames)
    lines.extend(['};', '}'])
    return payload, '\n'.join(lines)+'\n', model


if __name__ == '__main__':
    payload, header, _ = generate()
    (ROOT/'firmware/HexapodCalibrator/OverlapForwardPreviewData.h').write_text(header)
    (ROOT/'servo_calibrator/overlap_forward_preview.json').write_text(json.dumps(payload, separators=(',', ':'))+'\n')
    print('Generated six-leg overlap preview; no hardware accessed.')
