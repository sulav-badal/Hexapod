"""Offline paired-foot gait, with bounded adaptive timing and release landings.

The six legs move as three opposite pairs; this is actual concurrent foot
motion, not merely overlapping the last few samples of single-leg steps.
The geometry, angle-to-pulse slope and centered COM remain provisional. These
checks establish model properties, not real-world balance or motor capability.
No serial connection or calibration writes are made by this generator.
"""
import json
import math
from itertools import groupby
from pathlib import Path

from five_leg_plan import SIX_LEGS, fk, ik, lerp, margin
from generate_turn_preview import rotate

ROOT = Path(__file__).resolve().parents[2]
VERSION = 7
MODES = (0, 1, -1, 2, 3, 4)
LARGER_MANEUVERS = (1, -1, 3, 4)
GROUPS = (('RF', 'LR'), ('LF', 'RR'), ('RM', 'LM'))
THIGH_LIFT_DEGREES = {'RF': 36, 'LF': 28, 'RM': 24, 'LM': 24, 'RR': 28, 'LR': 28}
TRANSLATIONS = {0: (60., 0., 0.), 1: (0., 0., 0.), -1: (0., 0., 0.),
                2: (-10., 0., 0.), 3: (0., 15., 0.), 4: (0., -15., 0.)}
MIN_PHASE_SAMPLES = 4
MAX_PHASE_SAMPLES = 256
TURN_DEGREES = 20
FRAME_MS = 20
MAX_FRAME_TICKS = 10
FORWARD_MAX_FRAME_TICKS = 12
FORWARD_LEADING_PAIR_MAX_FRAME_TICKS = 15
FORWARD_RF_LIFT_DEGREES = 32
BODY_HEIGHT = 70.
TICKS_PER_DEGREE = 2.5
MINIMUM_SUPPORT_MARGIN = 8.
RECOVERY_STAGES = len(GROUPS) * 3
RECOVERY_STAGE_MS = 400
# The leading pair lands early in the body advance. This keeps the restrictive
# front-knee pulse envelopes valid without silently clipping any trajectory.
BODY_PROGRESS = (0., .18, .68, 1.)
# Only turns and sidesteps use this early body motion; preserve the final
# 75% for the six-foot push that produced useful physical steering.
MANEUVER_PROGRESS = (0., .10, .20, .25)
CALIBRATION_PATH = ROOT / 'servo_calibrator/tests/fixtures/calibration-planning.json'


def smooth(t):
    return t * t * (3 - 2 * t)


def frame_tick_limit(mode, selected_leg=None):
    # Only the leading forward pair gets shorter phases. A mode-only query
    # reports its largest ceiling; actual sampling checks the selected pair.
    if mode != 0:
        return MAX_FRAME_TICKS
    if selected_leg is None or selected_leg == 0:
        return FORWARD_LEADING_PAIR_MAX_FRAME_TICKS
    return FORWARD_MAX_FRAME_TICKS


def lift_degrees(mode, leg):
    # Forward-only adjustment. Other directions and release recovery retain
    # their checked clearance, including the original 36-degree RF lift.
    return FORWARD_RF_LIFT_DEGREES if mode == 0 and leg == 'RF' else THIGH_LIFT_DEGREES[leg]


def pulse_offsets(angles):
    result = []
    for leg in SIX_LEGS:
        hip, thigh, knee = map(math.degrees, angles[leg])
        for degrees in (hip * (1 if leg.startswith('R') else -1), -thigh, knee - 90):
            result.append(int(math.copysign(math.floor(abs(degrees) * TICKS_PER_DEGREE + .5), degrees)))
    return result


def check_limits(frames, joints):
    """Fail rather than clip any sample; firmware also checks current limits."""
    for index, frame in enumerate(frames):
        for joint, offset in zip(joints, frame['offsets']):
            pulse = joint['center'] + joint['direction'] * offset
            if not max(150, joint['low'] + 5) <= pulse <= min(500, joint['high'] - 5):
                raise ValueError(f"Frame {index}, joint {joint['id']}: {pulse} outside saved limits")


def generate(mode):
    if type(mode) is not int or mode not in MODES:
        raise ValueError('Unknown coordinated maneuver mode')
    translation = TRANSLATIONS[mode]
    yaw = math.radians(TURN_DEGREES) * mode if mode in (-1, 1) else 0.
    feet = {leg: (*fk(leg, (0., 0., math.pi / 2))[:2], 0.) for leg in SIX_LEGS}
    initial = dict(feet)
    targets = {leg: tuple(a + b for a, b in zip(rotate(p, yaw), translation)) for leg, p in initial.items()}
    frames, landings, model = [], [], []
    joints = json.loads(CALIBRATION_PATH.read_text())['calibration']['joints']

    def body(fraction):
        return tuple(v * fraction for v in translation), yaw * fraction

    def world(leg, angles, fraction):
        body_xy, body_yaw = body(fraction)
        p = fk(leg, angles)
        return tuple(a + b for a, b in zip(rotate((p[0], p[1], p[2] + BODY_HEIGHT), body_yaw), body_xy))

    def local(leg, point, fraction):
        body_xy, body_yaw = body(fraction)
        return ik(leg, rotate(tuple(a - b for a, b in zip(point, body_xy)), -body_yaw), (0., 0., BODY_HEIGHT))

    def append(fraction, phase, group=(), contact_progress=0.):
        body_xy, body_yaw = body(fraction)
        angles = {leg: local(leg, p, fraction) for leg, p in feet.items()}
        # Exclude the entire active pair for conservative support checks, even
        # on the touchdown sample when all six feet are geometrically grounded.
        support = margin(body_xy[:2], [p for leg, p in feet.items() if leg not in group])
        if support < MINIMUM_SUPPORT_MARGIN:
            raise ValueError('Coordinated pair leaves modeled support polygon')
        if min(p[2] for p in feet.values()) < -1e-8:
            raise ValueError('A foot crosses below the modeled floor')
        airborne = tuple(leg for leg in SIX_LEGS if feet[leg][2] > 1e-8)
        mask = sum(1 << SIX_LEGS.index(leg) for leg in airborne)
        offsets = pulse_offsets(angles)
        frames.append(dict(offsets=offsets, phase=phase,
                           leg=SIX_LEGS.index(group[0]) if group else -1, swingMask=mask))

        # On button release, freeze body advancement and all planted joints.
        # Land only the airborne pair at reachable points on its ground path.
        # Directly projecting its outward lift onto the floor can exceed reach.
        landing_feet = dict(feet)
        landing_angles = dict(angles)
        for leg in airborne:
            if mode in LARGER_MANEUVERS:
                # Ground anchors expressed in the moving body coordinate frame.
                low, high, swing_progress = contact_progress
                before_xy, before_yaw = body(low)
                after_xy, after_yaw = body(high)
                anchor_before = rotate(tuple(a - b for a, b in zip(initial[leg], before_xy)), -before_yaw)
                anchor_after = rotate(tuple(a - b for a, b in zip(targets[leg], after_xy)), -after_yaw)
                ground_local = lerp(anchor_before, anchor_after, swing_progress)
                landing_feet[leg] = tuple(a + b for a, b in zip(rotate(ground_local, body_yaw), body_xy))
            else:
                landing_feet[leg] = lerp(initial[leg], targets[leg], contact_progress)
            landing_angles[leg] = local(leg, landing_feet[leg], fraction)
        landing_offsets = pulse_offsets(landing_angles)
        for index, leg in enumerate(SIX_LEGS):
            if leg not in airborne:
                landing_offsets[index * 3:index * 3 + 3] = offsets[index * 3:index * 3 + 3]
        landings.append(dict(offsets=landing_offsets, phase=7, leg=frames[-1]['leg'], swingMask=mask))
        model.append(dict(feet=dict(feet), body=(*body_xy[:2], BODY_HEIGHT), yaw=body_yaw,
                          angles=angles, active=group, airborne=airborne, margin=support,
                          landing_feet=landing_feet, landing_angles=landing_angles,
                          fraction=fraction, phase=phase))

    def sample_phase(points_at, fraction_at, phase, group=(), contact_at=lambda p: 0.):
        """Shortest smooth phase at the existing cadence and pulse-step bound.

        Every candidate includes its incoming boundary; quantized commands for
        all eighteen joints determine its duration. Four samples retain a
        distinct eased trajectory even when a small movement needs fewer.
        """
        saved_feet = dict(feet)
        boundary = len(frames)
        for samples in range(MIN_PHASE_SAMPLES, MAX_PHASE_SAMPLES + 1):
            feet.clear()
            feet.update(saved_feet)
            del frames[boundary:]
            del landings[boundary:]
            del model[boundary:]
            for sample in range(1, samples + 1):
                progress = sample / samples
                feet.update(points_at(progress))
                append(fraction_at(progress), phase, group, contact_at(progress))
            if all(abs(a - b) <= frame_tick_limit(mode, SIX_LEGS.index(group[0]) if group else -1)
                   for left, right in zip(frames[boundary - 1:], frames[boundary:])
                   for a, b in zip(left['offsets'], right['offsets'])):
                check_limits(frames[boundary:], joints)
                check_limits(landings[boundary:], joints)
                return
        raise ValueError('Cannot sample coordinated phase within its pulse-step bound')

    append(0., 1)
    for group_index, group in enumerate(GROUPS):
        progression = (BODY_PROGRESS if mode == 0 else
                       MANEUVER_PROGRESS if mode in LARGER_MANEUVERS else (0., 0., 0., 0.))
        low, high = progression[group_index:group_index + 2]
        increment = (high - low) / 3
        for phase_index, phase in enumerate((2, 6, 7)):
            start_f = low + increment * phase_index
            end_f = start_f + increment
            start = {leg: local(leg, feet[leg], start_f) for leg in group}
            if phase == 2:
                # Preserve each knee's takeoff command while thighs rise.
                # That command need not be neutral after the body has advanced.
                end = {leg: (start[leg][0], math.radians(-lift_degrees(mode, leg)), start[leg][2]) for leg in group}
            elif phase == 6:
                grounded = {leg: local(leg, targets[leg], high) for leg in group}
                end = {leg: (grounded[leg][0], math.radians(-lift_degrees(mode, leg)), grounded[leg][2]) for leg in group}
            else:
                end = {leg: local(leg, targets[leg], end_f) for leg in group}
            def fraction_at(progress):
                return start_f + (end_f - start_f) * progress

            def points_at(progress):
                return {leg: world(leg, lerp(start[leg], end[leg], smooth(progress)), fraction_at(progress))
                        for leg in group}

            def contact_at(progress):
                # A lifted foot travels with the advancing body. Its release
                # landing must travel with it rather than pull it back to its
                # old world-space takeoff point. Blend the ground-relative
                # takeoff and touchdown positions during swing, then follow
                # the body until the final ground target is reached. In modes
                # with a stationary body this is the existing contact path.
                swing_progress = 0. if phase == 2 else (smooth(progress) if phase == 6 else 1.)
                if mode in LARGER_MANEUVERS:
                    return low, high, swing_progress
                return fraction_at(progress) - low + (1. - high + low) * swing_progress

            sample_phase(points_at, fraction_at, phase, group, contact_at)
        for leg in group:
            feet[leg] = targets[leg]
    if mode != 0:
        # Complete the remaining body movement only after all six target feet
        # are planted. Larger turns/sidesteps retain 75% of the full motion
        # for this supported push; backward retains its existing full push.
        push_start = MANEUVER_PROGRESS[-1] if mode in LARGER_MANEUVERS else 0.
        sample_phase(lambda progress: {}, lambda p: push_start + (1. - push_start) * smooth(p), 9)
    if any(frames[0]['offsets'] + frames[-1]['offsets']):
        raise ValueError('Coordinated cycle must begin and end at saved neutral')
    check_limits(frames, joints)
    check_limits(landings, joints)
    if any(abs(a - b) > frame_tick_limit(mode, right['leg']) for left, right in zip(frames, frames[1:])
           for a, b in zip(left['offsets'], right['offsets'])):
        raise ValueError('Coordinated movement exceeds its per-frame pulse bound')
    return frames, landings, model



def recovery(landing, stage):
    """Nine lift/swing/place targets, with body and every planted joint frozen.

    Targets are sparse waypoints. The controller interpolates each stage; these
    are never instantaneous servo commands. Recovery starts after landing.
    """
    if type(stage) is not int or not 0 <= stage < RECOVERY_STAGES:
        raise ValueError('Unknown recovery stage')
    group_index, part = divmod(stage, 3)
    offsets = list(landing['offsets'])
    for completed in GROUPS[:group_index]:
        for leg in completed:
            index = SIX_LEGS.index(leg) * 3
            offsets[index:index + 3] = [0, 0, 0]
    group = GROUPS[group_index]
    for leg in group:
        index = SIX_LEGS.index(leg) * 3
        offsets[index + 1] = round(THIGH_LIFT_DEGREES[leg] * TICKS_PER_DEGREE)
        if part >= 1:
            offsets[index] = offsets[index + 2] = 0
        if part == 2:
            offsets[index + 1] = 0
    return dict(offsets=offsets, phase=(2, 6, 7)[part], leg=SIX_LEGS.index(group[0]),
                swingMask=sum(1 << SIX_LEGS.index(leg) for leg in group) if part != 2 else 0)


def artifacts():
    generated = {mode: generate(mode) for mode in MODES}
    counts = {str(mode): len(data[0]) for mode, data in generated.items()}
    group_ends = {
        str(mode): [max(index for index, frame in enumerate(data[0])
                        if frame['phase'] == 7 and frame['leg'] == SIX_LEGS.index(group[0]))
                    for group in GROUPS]
        for mode, data in generated.items()
    }
    phase_samples = {
        str(mode): [len(list(samples)) for _, samples in groupby(data[0][1:],
                    key=lambda frame: (frame['phase'], frame['leg']))]
        for mode, data in generated.items()
    }
    payload = dict(version=VERSION, gait=2, counts=counts, interval_ms=FRAME_MS,
                   maximum_frame_ticks=max(frame_tick_limit(mode) for mode in MODES),
                   maximum_frame_ticks_by_mode={str(mode): frame_tick_limit(mode) for mode in MODES},
                   maximum_frame_ticks_by_group={str(mode): [frame_tick_limit(mode, SIX_LEGS.index(group[0])) for group in GROUPS] for mode in MODES},
                   thigh_lift_degrees_by_mode={str(mode): {leg: lift_degrees(mode, leg) for leg in SIX_LEGS} for mode in MODES},
                   minimum_phase_samples=MIN_PHASE_SAMPLES, phase_samples=phase_samples,
                   group_ends=group_ends, groups=[list(g) for g in GROUPS], nominal_ticks_per_degree=TICKS_PER_DEGREE,
                   forward_travel_mm=TRANSLATIONS[0][0], backward_travel_mm=-TRANSLATIONS[2][0],
                   sidestep_travel_mm=TRANSLATIONS[3][1], turn_degrees=TURN_DEGREES,
                   translation_mm_by_mode={str(mode): list(TRANSLATIONS[mode]) for mode in MODES},
                   body_progress_by_mode={str(mode): list(BODY_PROGRESS if mode == 0 else MANEUVER_PROGRESS
                       if mode in LARGER_MANEUVERS else (0., 0., 0., 0.)) for mode in MODES},
                   all_planted_turn_degrees=TURN_DEGREES * (1. - MANEUVER_PROGRESS[-1]),
                   all_planted_sidestep_mm=TRANSLATIONS[3][1] * (1. - MANEUVER_PROGRESS[-1]),
                   minimum_ground_contacts=4, maximum_concurrent_swing_feet=2,
                   minimum_support_margin_mm=min(m['margin'] for _, _, model in generated.values() for m in model),
                   release_behavior='Freeze body and stance joints; land airborne pair, then lift/swing/place three pairs to neutral.',
                   recovery_stages=RECOVERY_STAGES, recovery_stage_ms=RECOVERY_STAGE_MS,
                   recovery_thigh_offsets=[round(THIGH_LIFT_DEGREES[leg] * TICKS_PER_DEGREE) for leg in SIX_LEGS],
                   plans={str(mode): data[0] for mode, data in generated.items()},
                   landings={str(mode): data[1] for mode, data in generated.items()})
    joints = json.loads(CALIBRATION_PATH.read_text())['calibration']['joints']
    for _, landings, _ in generated.values():
        for landed in landings:
            check_limits([recovery(landed, stage) for stage in range(RECOVERY_STAGES)], joints)
    lines = ['#pragma once', '#include <stdint.h>',
             '// Generated offline by planning/generate_coordinated_preview.py.',
             '// Provisional geometry; no measured COM, torque or physical clearance guarantee.',
             '// swingMask uses SIX_LEGS ordering RF, RM, RR, LF, LR, LM.',
             'namespace CoordinatedPreviewData {',
             'struct Frame { int16_t offsets[18]; uint8_t phase; int8_t leg; uint8_t swingMask; };',
             f'static constexpr uint8_t version = {VERSION};',
             f'static constexpr uint16_t frameIntervalMs = {FRAME_MS};']
    names = ((0, 'forward'), (1, 'left'), (-1, 'right'), (2, 'backward'), (3, 'sideLeft'), (4, 'sideRight'))
    for mode, name in names:
        for suffix, data in (('', generated[mode][0]), ('Landing', generated[mode][1])):
            lines.append(f'static constexpr Frame {name}{suffix}[{counts[str(mode)]}] = {{')
            for f in data:
                lines.append('  {{' + ','.join(map(str, f['offsets'])) + '},' +
                             ','.join(str(f[k]) for k in ('phase', 'leg', 'swingMask')) + '},')
            lines.append('};')
    lines.append('inline bool validMode(int mode) { return mode >= -1 && mode <= 4; }')
    lines += ['inline uint16_t count(int mode) {', '  switch (mode) {']
    for mode, _ in names:
        lines.append(f'    case {mode}: return {counts[str(mode)]};')
    lines += [f'    default: return {counts["0"]};', '  }', '}']
    lines += ['inline uint16_t groupEnd(int mode, uint8_t group) {',
              '  if (group >= 3) return count(mode) - 1;', '  switch (mode) {']
    for mode, _ in names:
        ends = ','.join(map(str, group_ends[str(mode)]))
        lines.append(f'    case {mode}: {{ static constexpr uint16_t ends[3] = {{{ends}}}; return ends[group]; }}')
    lines += ['    default: return groupEnd(0, group);', '  }', '}',
              'inline uint16_t groupStart(int mode, uint8_t group) {',
              '  return group == 0 ? 0 : groupEnd(mode, group - 1);', '}']
    for function, suffix in (('frame', ''), ('landing', 'Landing')):
        lines += [f'inline const Frame &{function}(int mode, uint16_t index) {{',
                  '  if (index >= count(mode)) index = count(mode) - 1;', '  switch (mode) {']
        for mode, name in names:
            lines.append(f'    case {mode}: return {name}{suffix}[index];')
        lines += [f'    default: return forward{suffix}[0];', '  }', '}']
    lines += [f'static constexpr uint8_t recoveryStages = {RECOVERY_STAGES};',
              f'static constexpr uint16_t recoveryStageMs = {RECOVERY_STAGE_MS};',
              'inline uint8_t recoveryCount(int, uint16_t) { return recoveryStages; }',
              'inline Frame recovery(int mode, uint16_t sourceFrame, uint8_t stage) {',
              '  Frame result = landing(mode, sourceFrame);',
              '  static constexpr uint8_t pairs[3][2] = {{0,4},{3,2},{1,5}};',
              '  static constexpr int16_t lifts[6] = {' + ','.join(str(round(THIGH_LIFT_DEGREES[leg] * TICKS_PER_DEGREE)) for leg in SIX_LEGS) + '};',
              '  if (stage >= recoveryStages) stage = recoveryStages - 1;',
              '  const uint8_t group = stage / 3, part = stage % 3;',
              '  for (uint8_t p = 0; p < group; ++p)',
              '    for (uint8_t l = 0; l < 2; ++l)',
              '      for (uint8_t j = 0; j < 3; ++j) result.offsets[pairs[p][l] * 3 + j] = 0;',
              '  for (uint8_t l = 0; l < 2; ++l) {',
              '    const uint8_t leg = pairs[group][l], index = leg * 3;',
              '    result.offsets[index + 1] = lifts[leg];',
              '    if (part >= 1) result.offsets[index] = result.offsets[index + 2] = 0;',
              '    if (part == 2) result.offsets[index + 1] = 0;',
              '  }',
              '  result.phase = part == 0 ? 2 : (part == 1 ? 6 : 7);',
              '  result.leg = pairs[group][0];',
              '  result.swingMask = part == 2 ? 0 : ((1 << pairs[group][0]) | (1 << pairs[group][1]));',
              '  return result;', '}',
              'inline uint16_t endOfGroup(int mode, uint16_t index) {',
              '  if (index == 0) return 0;',
              '  for (uint8_t group = 0; group < 3; ++group)',
              '    if (index <= groupEnd(mode, group)) return groupEnd(mode, group);',
              '  return count(mode) - 1;', '}', '}']
    return payload, '\n'.join(lines) + '\n', generated


if __name__ == '__main__':
    payload, header, _ = artifacts()
    (ROOT / 'servo_calibrator/coordinated_preview.json').write_text(json.dumps(payload, separators=(',', ':')) + '\n')
    (ROOT / 'firmware/HexapodCalibrator/CoordinatedPreviewData.h').write_text(header)
    print('Generated six paired-foot plans and release landings; no hardware accessed.')
