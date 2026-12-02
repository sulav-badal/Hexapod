"""Offline body-height path and hello-gesture geometry checks.

The calibrated neutral is modeled at 70 mm, with feet fixed on a level floor.
The 95 mm target is bounded by current saved travel limits, not a measured
physical maximum. Geometry, COM and 2.5 ticks/degree are provisional. No serial,
network or calibration writes occur here.
"""
import json
import math
from pathlib import Path
from five_leg_plan import SIX_LEGS, fk, ik, margin

ROOT = Path(__file__).resolve().parents[2]
VERSION = 2
INTERVAL_MS = 20
RISE_SAMPLES = 50
NEUTRAL_HEIGHT_MM = 70.0
TARGET_HEIGHT_MM = 95.0
MAX_FRAME_TICKS = 7
HELLO_LEG = SIX_LEGS.index('LF')
HELLO_THIGH_TICKS = 95
HELLO_HIP_TICKS = 50
HELLO_WAVES = 3
CALIBRATION_PATH = ROOT / 'servo_calibrator/tests/fixtures/calibration-gestures.json'
OUTPUT = ROOT / 'firmware/HexapodCalibrator/GesturePoseData.h'
VALIDATION = ROOT / 'build/gesture-model'


def smooth(t):
    return t * t * (3 - 2 * t)


def round_ticks(value):
    return int(math.copysign(math.floor(abs(value) + .5), value))


def neutral_feet():
    return {leg: (*fk(leg, (0., 0., math.pi / 2))[:2], 0.) for leg in SIX_LEGS}


def offsets_at_height(height):
    offsets = []
    for leg, foot in neutral_feet().items():
        hip, thigh, knee = map(math.degrees, ik(leg, foot, (0., 0., height)))
        offsets.extend(round_ticks(value * 2.5) for value in
                       (hip * (1 if leg.startswith('R') else -1), -thigh, knee - 90))
    return offsets


def check_frame(offsets, joints):
    if len(offsets) != 18 or len(joints) != 18:
        raise ValueError('Gestures require 18 calibrated joints')
    margins = []
    for index, (offset, joint) in enumerate(zip(offsets, joints)):
        if joint['id'] != index or joint['flags'] != 15 or joint['direction'] not in (-1, 1):
            raise ValueError('Gestures require complete joint identities, limits and directions')
        value = joint['center'] + offset * joint['direction']
        clearance = min(value - max(150, joint['low'] + 5), min(500, joint['high'] - 5) - value)
        if clearance < 0:
            raise ValueError(f'Gesture joint {index}: {value} outside saved travel inset')
        margins.append(clearance)
    return min(margins)


def foot_from_offsets(leg, offsets, height):
    index = SIX_LEGS.index(leg) * 3
    h, t, k = offsets[index:index + 3]
    angles = (math.radians(h / 2.5) * (1 if leg.startswith('R') else -1),
              -math.radians(t / 2.5), math.radians(90 + k / 2.5))
    x, y, z = fk(leg, angles)
    return x, y, z + height


def hello_waypoints():
    """Lift, hold raised, wave three times, recenter while raised, then land."""
    # The repeated point represents the initial raised hold; timing belongs to
    # the motion engine. Every wave uses a raised thigh and neutral knee.
    points = [(0, 0), (0, HELLO_THIGH_TICKS), (0, HELLO_THIGH_TICKS)]
    for _ in range(HELLO_WAVES):
        points.extend([(HELLO_HIP_TICKS, HELLO_THIGH_TICKS),
                       (-HELLO_HIP_TICKS, HELLO_THIGH_TICKS)])
    return points + [(0, HELLO_THIGH_TICKS), (0, 0)]


def hello_samples(samples_per_segment=1000):
    points = hello_waypoints()
    for segment, (start, end) in enumerate(zip(points, points[1:])):
        for sample in range(samples_per_segment + 1):
            amount = smooth(sample / samples_per_segment)
            offsets = [0] * 18
            offsets[HELLO_LEG * 3] = round_ticks(start[0] + (end[0] - start[0]) * amount)
            offsets[HELLO_LEG * 3 + 1] = round_ticks(start[1] + (end[1] - start[1]) * amount)
            yield segment, offsets


def hello_report(joints):
    """Validate the entire dense raised path and the five fixed contacts."""
    feet = neutral_feet()
    points = hello_waypoints()
    min_margin, min_floor, raised_clearance = 10000, 10000., 10000.
    sample_count = 0
    for segment, offsets in hello_samples():
        sample_count += 1
        min_margin = min(min_margin, check_frame(offsets, joints))
        if any(value for index, value in enumerate(offsets) if index not in (9, 10)):
            raise ValueError('Hello may move only the LF hip and thigh')
        foot = foot_from_offsets('LF', offsets, NEUTRAL_HEIGHT_MM)
        min_floor = min(min_floor, foot[2])
        if 1 <= segment < len(points) - 2:
            raised_clearance = min(raised_clearance, foot[2])
    sweep = []
    for hip in (-HELLO_HIP_TICKS, HELLO_HIP_TICKS):
        offsets = [0] * 18
        offsets[9], offsets[10] = hip, HELLO_THIGH_TICKS
        sweep.append(foot_from_offsets('LF', offsets, NEUTRAL_HEIGHT_MM))
    return dict(leg='LF', thigh_ticks=HELLO_THIGH_TICKS, hip_wave_ticks=HELLO_HIP_TICKS,
                knee_ticks=0, waves=HELLO_WAVES, waypoints=points,
                dense_samples=sample_count, initial_raised_hold=True,
                other_joint_offsets_zero=True, modeled_wave_width_mm=math.dist(*sweep),
                minimum_margin_beyond_five_tick_inset=min_margin,
                minimum_foot_height_mm=min_floor, raised_foot_clearance_mm=raised_clearance,
                support_margin_mm=margin((0., 0.), [p for leg, p in feet.items() if leg != 'LF']),
                interpretation='Provisional foot-point geometry; printed-link clearance and balance require observation.')


def artifacts():
    saved = json.loads(CALIBRATION_PATH.read_text())
    if saved['count'] != 18:
        raise ValueError('Six legs required')
    joints = saved['joints']
    frames, heights = [], []
    for sample in range(RISE_SAMPLES + 1):
        height = NEUTRAL_HEIGHT_MM + (TARGET_HEIGHT_MM - NEUTRAL_HEIGHT_MM) * smooth(sample / RISE_SAMPLES)
        offsets = offsets_at_height(height)
        check_frame(offsets, joints)
        frames.append(offsets)
        heights.append(height)
    largest_step = max(abs(a - b) for left, right in zip(frames, frames[1:]) for a, b in zip(left, right))
    if largest_step > MAX_FRAME_TICKS or any(frames[0]):
        raise ValueError('Invalid gesture cadence or neutral origin')
    feet = neutral_feet()
    vertical_error = lateral_error = 0.
    for height, offsets in zip(heights, frames):
        for leg, target in feet.items():
            actual = foot_from_offsets(leg, offsets, height)
            vertical_error = max(vertical_error, abs(actual[2]))
            lateral_error = max(lateral_error, math.dist(actual[:2], target[:2]))
    payload = dict(version=VERSION, interval_ms=INTERVAL_MS, rise_count=len(frames),
                   neutral_height_mm=NEUTRAL_HEIGHT_MM, target_height_mm=TARGET_HEIGHT_MM,
                   rise_duration_ms=RISE_SAMPLES * INTERVAL_MS,
                   return_behavior='Traverse emitted rise frames in reverse to saved neutral.',
                   maximum_frame_ticks=largest_step,
                   minimum_margin_beyond_five_tick_inset=min(check_frame(f, joints) for f in frames),
                   modeled_support_margin_mm=margin((0., 0.), list(feet.values())),
                   maximum_quantized_foot_vertical_error_mm=vertical_error,
                   maximum_quantized_foot_lateral_error_mm=lateral_error,
                   model_only=True, physical_maximum_established=False,
                   heights_mm=heights, frames=frames, hello=hello_report(joints))
    lines = ['// Generated by planning/generate_gesture_poses.py; provisional geometry, not physical maximum.',
             '#pragma once', '#include <stdint.h>', 'namespace GesturePoseData {',
             f'  static constexpr uint8_t version = {VERSION};',
             f'  static constexpr uint16_t intervalMs = {INTERVAL_MS};',
             f'  static constexpr uint16_t riseCount = {len(frames)};',
             f'  static constexpr uint16_t neutralHeightMm = {int(NEUTRAL_HEIGHT_MM)};',
             f'  static constexpr uint16_t targetHeightMm = {int(TARGET_HEIGHT_MM)};',
             f'  static constexpr uint8_t helloLeg = {HELLO_LEG};',
             f'  static constexpr int16_t helloThighTicks = {HELLO_THIGH_TICKS};',
             f'  static constexpr int16_t helloHipTicks = {HELLO_HIP_TICKS};',
             f'  static constexpr uint8_t helloWaves = {HELLO_WAVES};',
             '  struct Frame { int16_t offsets[18]; };',
             '  // Hold at the last frame; return by reversing from the last emitted index.',
             '  const Frame riseFrames[riseCount] = {']
    lines += ['    {{' + ','.join(map(str, frame)) + '}},' for frame in frames]
    lines += ['  };', '}']
    return payload, '\n'.join(lines) + '\n'


if __name__ == '__main__':
    payload, header = artifacts()
    OUTPUT.write_text(header)
    VALIDATION.mkdir(parents=True, exist_ok=True)
    (VALIDATION / 'gesture-pose-model.json').write_text(json.dumps(payload, indent=2) + '\n')
    print(f'Generated {payload["rise_count"]} bounded rise frames and hello geometry report.')
