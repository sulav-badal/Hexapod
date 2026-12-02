"""Offline model checks for genuine paired-leg gait and release recovery.

No test opens USB, sends a pulse, or changes saved calibration. Geometry and
angle-to-pulse slope are provisional; passing is not physical gait validation.
"""
import copy
import hashlib
import json
import math
import shutil
import subprocess
import sys
import tempfile
import unittest
from itertools import groupby
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'firmware/planning'))
from five_leg_plan import SIX_LEGS, fk, lerp, margin
from generate_turn_preview import generate as legacy_maneuver, rotate
import generate_coordinated_preview as generator
from generate_coordinated_preview import (
    BODY_HEIGHT, CALIBRATION_PATH, FRAME_MS, GROUPS, MODES,
    MAX_FRAME_TICKS, MIN_PHASE_SAMPLES, RECOVERY_STAGES, RECOVERY_STAGE_MS,
    THIGH_LIFT_DEGREES, TRANSLATIONS, TURN_DEGREES, artifacts, check_limits, generate, recovery,
)

HARDWARE_CALIBRATION_PATH = ROOT / 'servo_calibrator/tests/fixtures/calibration-v1.json'
PREVIOUS_PATH = ROOT / 'servo_calibrator/tests/fixtures/coordinated-before-timing.json'
BASELINE_PATH = ROOT / 'servo_calibrator/tests/fixtures/coordinated-before-maneuvers.json'

# Offline 20-degree turning narrows the conservative four-foot polygon to
# 29.65mm. Preserve the previous forward/backward thresholds and use the
# independently checked 29mm bound only for turns; sidesteps remain above 50mm.
SUPPORT_BOUNDS = {0: 32, 1: 29, -1: 29, 2: 35, 3: 50, 4: 50}
RECOVERY_SUPPORT_BOUNDS = {0: 34, 1: 29, -1: 29, 2: 34, 3: 48, 4: 48}


def phase_segments(frames):
    """Derive phase boundaries from commands, independent of sample counts."""
    return [(key, [index for index, _ in items])
            for key, items in groupby(enumerate(frames),
                                      key=lambda item: (item[1]['phase'], item[1]['leg']))]


def offset_angles(offsets):
    return {leg: tuple(math.radians(v) for v in (
        offsets[i * 3] / 2.5 * (1 if leg.startswith('R') else -1),
        -offsets[i * 3 + 1] / 2.5, 90 + offsets[i * 3 + 2] / 2.5))
        for i, leg in enumerate(SIX_LEGS)}


def world_points(angles, model):
    points = {}
    for leg, a in angles.items():
        p = fk(leg, a)
        p = rotate((p[0], p[1], p[2] + BODY_HEIGHT), model['yaw'])
        points[leg] = (p[0] + model['body'][0], p[1] + model['body'][1], p[2])
    return points


class CoordinatedPreviewTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.calibration_bytes = CALIBRATION_PATH.read_bytes()
        cls.joints = json.loads(cls.calibration_bytes)['calibration']['joints']
        cls.hardware_calibration_bytes = HARDWARE_CALIBRATION_PATH.read_bytes()
        cls.hardware_joints = json.loads(cls.hardware_calibration_bytes)['joints']
        cls.baseline = json.loads(BASELINE_PATH.read_text())
        cls.previous = json.loads(PREVIOUS_PATH.read_text())
        cls.payload, cls.header, cls.plans = artifacts()

    def test_generated_artifacts_and_fixed_cadence(self):
        self.assertEqual(self.payload, json.loads((ROOT / 'servo_calibrator/coordinated_preview.json').read_text()))
        self.assertEqual(self.header, (ROOT / 'firmware/HexapodCalibrator/CoordinatedPreviewData.h').read_text())
        self.assertEqual((self.payload['version'], self.payload['gait'], FRAME_MS), (7, 2, 20))
        for mode, (frames, _, _) in self.plans.items():
            self.assertEqual(self.payload['counts'][str(mode)], len(frames))
            # Every maneuver completes sooner than the prior 2.88-second
            # trajectory while retaining the same per-frame pulse ceiling.
            self.assertLess((len(frames) - 1) * FRAME_MS, 2880)
            segments = phase_segments(frames)[1:]
            lengths = [len(indices) for _, indices in segments]
            self.assertEqual(self.payload['phase_samples'][str(mode)], lengths)
            self.assertTrue(all(length >= MIN_PHASE_SAMPLES for length in lengths))
            self.assertGreater(len(set(lengths)), 1)
            ends = [indices[-1] for (phase, _), indices in segments if phase == 7]
            self.assertEqual(self.payload['group_ends'][str(mode)], ends)
        self.assertEqual(self.payload['maximum_frame_ticks'], 15)
        self.assertEqual(self.payload['maximum_frame_ticks_by_mode'],
                         {str(mode): 15 if mode == 0 else 10 for mode in MODES})
        self.assertEqual(RECOVERY_STAGES, 9)
        self.assertEqual(RECOVERY_STAGE_MS, 400)
        self.assertIn('inline Frame recovery(', self.header)
        self.assertIn('inline const Frame &landing(', self.header)
        self.assertEqual(CALIBRATION_PATH.read_bytes(), self.calibration_bytes)

    def test_actual_simultaneous_foot_motion_is_substantial_for_every_direction(self):
        for mode, (frames, _, model) in self.plans.items():
            with self.subTest(mode=mode):
                # Exclude the intentional all-planted push from the airborne
                # denominator. Most of every placement must still lift both
                # feet substantially, rather than overlap metadata alone.
                active = [m for m in model if m['active']]
                substantial = sum(sum(p[2] > 5 for p in m['feet'].values()) == 2 for m in active)
                self.assertGreaterEqual(substantial / len(active), .70)
                for group in GROUPS:
                    segment = [m for m in model if m['active'] == group]
                    self.assertTrue(segment)
                    for leg in group:
                        self.assertGreater(max(m['feet'][leg][2] for m in segment), 25)
                    concurrent_motion = sum(all(math.dist(a['feet'][leg], b['feet'][leg]) > 1e-6 for leg in group)
                                            for a, b in zip(segment, segment[1:]))
                    self.assertGreaterEqual(concurrent_motion / (len(segment) - 1), .95)
                for f, m in zip(frames, model):
                    actual = tuple(leg for leg in SIX_LEGS if m['feet'][leg][2] > 1e-8)
                    self.assertEqual(m['airborne'], actual)
                    self.assertEqual(f['swingMask'], sum(1 << SIX_LEGS.index(leg) for leg in actual))
                    self.assertLessEqual(len(actual), 2)

    def test_stance_feet_do_not_slide_and_model_has_four_contacts(self):
        for mode, (_, _, model) in self.plans.items():
            previous = model[0]
            for m in model:
                contacts = [p for leg, p in m['feet'].items() if leg not in m['active']]
                self.assertGreaterEqual(len(contacts), 4)
                self.assertGreater(min(p[2] for p in m['feet'].values()), -1e-8)
                self.assertGreater(margin(m['body'][:2], contacts), SUPPORT_BOUNDS[mode])
                for leg in SIX_LEGS:
                    if leg not in m['active']:
                        self.assertLess(math.dist(m['feet'][leg], previous['feet'][leg]), 1e-8)
                previous = m
        self.assertGreater(self.payload['minimum_support_margin_mm'], 29)

    def test_maneuvers_plant_full_footprint_before_six_foot_body_push(self):
        for mode, (frames, _, model) in self.plans.items():
            with self.subTest(mode=mode):
                if mode == 0:
                    self.assertTrue(all(b['fraction'] > a['fraction'] for a, b in zip(model, model[1:])))
                    self.assertEqual(set(f['phase'] for f in frames), {1, 2, 6, 7})
                else:
                    push_start = next(i for i, f in enumerate(frames) if f['phase'] == 9)
                    expected_push_start = .25 if mode in generator.LARGER_MANEUVERS else 0.
                    self.assertAlmostEqual(model[push_start - 1]['fraction'], expected_push_start)
                    if mode == 2:
                        self.assertTrue(all(m['fraction'] == 0 for m in model[:push_start]))
                    else:
                        self.assertTrue(all(b['fraction'] > a['fraction']
                                            for a, b in zip(model[:push_start], model[1:push_start])))
                    self.assertEqual(set(f['phase'] for f in frames), {1, 2, 6, 7, 9})
                    for m in model[push_start - 1:]:
                        self.assertFalse(m['airborne'])
                        for leg in SIX_LEGS:
                            self.assertLess(math.dist(m['feet'][leg], model[-1]['feet'][leg]), 1e-8)
                    for m in model[push_start:]:
                        self.assertFalse(m['active'])
                    self.assertTrue(all(b['fraction'] > a['fraction']
                                        for a, b in zip(model[push_start - 1:], model[push_start:])))
            self.assertEqual(model[0]['fraction'], 0)
            self.assertAlmostEqual(model[-1]['fraction'], 1)
            self.assertLess(math.dist(model[-1]['body'][:2], TRANSLATIONS[mode][:2]), 1e-8)
            expected_yaw = math.radians(TURN_DEGREES) * mode if mode in (-1, 1) else 0
            self.assertAlmostEqual(model[-1]['yaw'], expected_yaw)
            for leg in SIX_LEGS:
                target = tuple(a + b for a, b in zip(rotate(model[0]['feet'][leg], expected_yaw), TRANSLATIONS[mode]))
                self.assertLess(math.dist(model[-1]['feet'][leg], target), 1e-8)
            self.assertFalse(any(frames[0]['offsets'] + frames[-1]['offsets']))
            # Cycle boundaries share exact pulse state. Next cycle's first
            # movement can proceed directly without a neutral dwell.
            self.assertEqual(frames[-1]['offsets'], frames[0]['offsets'])

    def test_every_leg_contributes_stronger_maneuver_stroke_than_legacy(self):
        self.assertEqual(TURN_DEGREES, 20)
        self.assertEqual({mode: TRANSLATIONS[mode] for mode in (2, 3, 4)},
                         {2: (-10., 0., 0.), 3: (0., 15., 0.), 4: (0., -15., 0.)})
        for mode in (1, -1, 2, 3, 4):
            frames = self.plans[mode][0]
            planted = frames[next(i for i, f in enumerate(frames) if f['phase'] == 9) - 1]
            old_frames, _ = legacy_maneuver(mode)
            old_planted = old_frames[next(i for i, f in enumerate(old_frames) if f['phase'] == 9) - 1]
            for index, leg in enumerate(SIX_LEGS):
                with self.subTest(mode=mode, leg=leg):
                    start = index * 3
                    current = planted['offsets'][start:start + 3]
                    previous = old_planted['offsets'][start:start + 3]
                    self.assertGreater(math.hypot(*current), math.hypot(*previous))
                    if mode in (-1, 1):
                        self.assertGreaterEqual(abs(current[0]), 1.4 * abs(previous[0]))
                        self.assertGreater(current[0] * previous[0], 0)

    def test_takeoff_keeps_knee_fixed_until_both_thighs_are_raised(self):
        for mode, (frames, _, model) in self.plans.items():
            for (phase, selected_leg), indices in phase_segments(frames):
                if phase != 2:
                    continue
                group = next(group for group in GROUPS if SIX_LEGS.index(group[0]) == selected_leg)
                start = indices[0] - 1
                for leg in group:
                    takeoff = model[start]['angles'][leg]
                    segment = [model[index] for index in indices]
                    for m in segment:
                        self.assertAlmostEqual(m['angles'][leg][2], takeoff[2])
                    self.assertAlmostEqual(math.degrees(segment[-1]['angles'][leg][1]), -generator.lift_degrees(mode, leg))

    def test_faster_forward_lowers_only_rf_lift_without_changing_stride_endpoints(self):
        frames, _, model = self.plans[0]
        self.assertLess((len(frames) - 1) * FRAME_MS, 2240)
        endpoints = [copy.deepcopy(frames[indices[-1]]) for _, indices in phase_segments(frames)]
        for frame in endpoints:
            if frame['leg'] == 0 and frame['phase'] in (2, 6):
                self.assertEqual(frame['offsets'][1], 80)  # 32 nominal degrees, previously 90 ticks.
                frame['offsets'][1] = 0
        # All other phase endpoints are frozen from the working 60mm path.
        encoded = json.dumps(endpoints, separators=(',', ':'), sort_keys=True).encode()
        self.assertEqual(hashlib.sha256(encoded).hexdigest(),
                         '28659c5275572b09ca4d3ab2654699c8c65db5c28698a00f0aae4049b8a8c3c8')
        rf_swing = [m['feet']['RF'][2] for m in model if m['phase'] == 6 and 'RF' in m['active']]
        self.assertGreater(min(rf_swing), 37)
        # Release recovery retains its existing taller clearance in all modes.
        self.assertEqual(self.payload['recovery_thigh_offsets'][0], 90)

    def test_longer_forward_increases_stride_and_preserves_backward(self):
        self.assertEqual(self.payload['forward_travel_mm'], 60)
        frames, _, model = self.plans[0]
        self.assertAlmostEqual(model[-1]['body'][0] - model[0]['body'][0], 60)
        # Hip command excursions measured from the installed 35mm plan.
        prior_ranges = (31, 46, 26, 23, 54, 46)
        for i, prior in enumerate(prior_ranges):
            values = [frame['offsets'][i * 3] for frame in frames]
            self.assertGreater(max(values) - min(values), prior)
        for mode in (2,):
            self.assertEqual(self.plans[mode][0], self.baseline['plans'][str(mode)])
            self.assertEqual(self.plans[mode][1], self.baseline['landings'][str(mode)])
            self.assertEqual(self.payload['phase_samples'][str(mode)], self.baseline['phase_samples'][str(mode)])

    def test_leading_forward_pair_is_twenty_percent_shorter_without_path_changes(self):
        frames, landings, _ = self.plans[0]
        previous = self.previous['plans']['0']
        prior_landings = self.previous['landings']['0']
        lengths = self.payload['phase_samples']['0']
        old_lengths = self.previous['phase_samples']['0']
        self.assertEqual(lengths[:3], [8, 14, 12])
        self.assertEqual(old_lengths[:3], [10, 17, 15])
        duration, old_duration = sum(lengths[:3]) * FRAME_MS, sum(old_lengths[:3]) * FRAME_MS
        self.assertEqual((duration, old_duration), (680, 840))
        self.assertLessEqual(abs(duration - .8 * old_duration), FRAME_MS)
        self.assertEqual(lengths[3:], old_lengths[3:])
        for (_, indices), (_, old_indices) in zip(phase_segments(frames), phase_segments(previous)):
            self.assertEqual(frames[indices[-1]], previous[old_indices[-1]])
            self.assertEqual(landings[indices[-1]], prior_landings[old_indices[-1]])
        # Reverting only the leading-pair time ceiling regenerates the complete
        # old path. No geometry, body progression, lift or recovery was changed.
        with patch.object(generator, 'FORWARD_LEADING_PAIR_MAX_FRAME_TICKS', 12):
            old_frames, old_landings, _ = generate(0)
        self.assertEqual(old_frames, previous)
        self.assertEqual(old_landings, prior_landings)
        end, old_end = sum(lengths[:3]), sum(old_lengths[:3])
        self.assertEqual(frames[end:], previous[old_end:])
        self.assertEqual(landings[end:], prior_landings[old_end:])
        self.assertEqual(self.payload['thigh_lift_degrees_by_mode'], self.previous['thigh_lift_degrees_by_mode'])
        self.assertEqual(self.payload['recovery_thigh_offsets'], self.previous['recovery_thigh_offsets'])

    def test_speed_ceiling_is_localized_and_all_other_modes_are_identical(self):
        self.assertEqual(self.payload['maximum_frame_ticks_by_group'],
            {str(mode): [15, 12, 12] if mode == 0 else [10, 10, 10] for mode in MODES})
        for mode, (frames, landings, _) in self.plans.items():
            for previous, frame in zip(frames, frames[1:]):
                ceiling = 15 if mode == 0 and frame['leg'] == 0 else 12 if mode == 0 else 10
                self.assertEqual(generator.frame_tick_limit(mode, frame['leg']), ceiling)
                self.assertLessEqual(max(abs(a - b) for a, b in zip(previous['offsets'], frame['offsets'])), ceiling)
            if mode != 0:
                self.assertEqual(frames, self.previous['plans'][str(mode)])
                self.assertEqual(landings, self.previous['landings'][str(mode)])
                self.assertEqual(self.payload['phase_samples'][str(mode)], self.previous['phase_samples'][str(mode)])

    def test_larger_maneuvers_preserve_proven_turn_push_and_increase_side_push(self):
        self.assertEqual(generator.MANEUVER_PROGRESS, (0., .10, .20, .25))
        self.assertEqual(self.payload['backward_travel_mm'], 10)
        self.assertEqual(self.payload['sidestep_travel_mm'], 15)
        self.assertEqual(self.payload['all_planted_turn_degrees'], 15)
        self.assertEqual(self.payload['all_planted_sidestep_mm'], 11.25)
        for mode in (1, -1):
            frames, landings, model = self.plans[mode]
            indices = [i for i, frame in enumerate(frames) if frame['phase'] == 9]
            prior = self.baseline['plans'][str(mode)]
            self.assertEqual([frames[i] for i in indices], [frame for frame in prior if frame['phase'] == 9])
            self.assertEqual([landings[i] for i in indices],
                             [landed for frame, landed in zip(prior, self.baseline['landings'][str(mode)])
                              if frame['phase'] == 9])
            self.assertAlmostEqual(math.degrees(model[-1]['yaw'] - model[indices[0] - 1]['yaw']), mode * 15)
        for mode in (3, 4):
            frames, _, model = self.plans[mode]
            push_start = next(i for i, frame in enumerate(frames) if frame['phase'] == 9)
            push_distance = abs(model[-1]['body'][1] - model[push_start - 1]['body'][1])
            self.assertAlmostEqual(push_distance, 11.25)
            self.assertGreater(push_distance, 10.)

    def test_release_ground_anchors_follow_body_translation_and_rotation(self):
        for mode in (0, 1, -1, 3, 4):
            frames, _, model = self.plans[mode]
            for (phase, _), indices in phase_segments(frames):
                if phase not in (2, 7):
                    continue
                reference = model[indices[0] - 1] if phase == 2 else model[indices[-1]]
                for index in indices:
                    m = model[index]
                    for leg in m['active']:
                        expected = rotate(tuple(a - b for a, b in zip(reference['feet'][leg], reference['body'])),
                                          -reference['yaw'])
                        actual = rotate(tuple(a - b for a, b in zip(m['landing_feet'][leg], m['body'])), -m['yaw'])
                        # Release holds the ground anchor in body coordinates,
                        # including yaw, while lift/place follows body motion.
                        self.assertLess(math.dist(actual, expected), 1e-8)

    def test_ik_fk_and_quantized_pulses_match_real_trajectory_data(self):
        for frames, landings, model in self.plans.values():
            for frame, landed, m in zip(frames, landings, model):
                for angles, expected in ((m['angles'], m['feet']), (m['landing_angles'], m['landing_feet'])):
                    points = world_points(angles, m)
                    for leg in SIX_LEGS:
                        self.assertLess(math.dist(points[leg], expected[leg]), 1e-8)
                for source, expected in ((frame, m['feet']), (landed, m['landing_feet'])):
                    points = world_points(offset_angles(source['offsets']), m)
                    for leg in SIX_LEGS:
                        self.assertLess(math.dist(points[leg], expected[leg]), 1)

    def test_plan_landing_and_recovery_preserve_saved_limits(self):
        for mode, (frames, landings, _) in self.plans.items():
            for joints in (self.joints, self.hardware_joints):
                check_limits(frames, joints)
                check_limits(landings, joints)
            maximum = max(abs(a - b) for left, right in zip(frames, frames[1:])
                          for a, b in zip(left['offsets'], right['offsets']))
            self.assertEqual(MAX_FRAME_TICKS, 10)
            self.assertLessEqual(maximum, generator.frame_tick_limit(mode))
            for landed in landings:
                targets = [recovery(landed, stage) for stage in range(RECOVERY_STAGES)]
                for joints in (self.joints, self.hardware_joints):
                    check_limits(targets, joints)
        self.assertEqual(CALIBRATION_PATH.read_bytes(), self.calibration_bytes)
        self.assertEqual(HARDWARE_CALIBRATION_PATH.read_bytes(), self.hardware_calibration_bytes)
        narrowed = copy.deepcopy(self.joints)
        narrowed[0]['low'] = narrowed[0]['high'] = narrowed[0]['center']
        with self.assertRaises(ValueError):
            check_limits(self.plans[0][0], narrowed)
        # Four samples cannot safely perform the large thigh lift. The bounded
        # search must reject a phase if its allowed duration is insufficient.
        with patch.object(generator, 'MAX_PHASE_SAMPLES', 4), self.assertRaisesRegex(ValueError, 'pulse-step bound'):
            generate(0)

    def test_dense_paths_do_not_hide_limit_or_floor_violations_between_commands(self):
        # Sample the same continuous curves densely to catch overshoots that
        # the shortened command sequence could otherwise skip over.
        with patch.object(generator, 'MIN_PHASE_SAMPLES', 64), patch.object(generator, 'MAX_PHASE_SAMPLES', 64):
            for mode in MODES:
                with self.subTest(mode=mode):
                    frames, landings, model = generate(mode)
                    for joints in (self.joints, self.hardware_joints):
                        check_limits(frames, joints)
                        check_limits(landings, joints)
                        for landed in landings:
                            check_limits([recovery(landed, stage) for stage in range(RECOVERY_STAGES)], joints)
                    for m in model:
                        contacts = [p for leg, p in m['feet'].items() if leg not in m['active']]
                        self.assertGreaterEqual(len(contacts), 4)
                        self.assertGreater(margin(m['body'][:2], contacts), SUPPORT_BOUNDS[mode])
                        self.assertGreater(min(p[2] for p in m['feet'].values()), -1e-8)
                    self.assertEqual(frames[-1]['offsets'], self.plans[mode][0][-1]['offsets'])

    def test_release_lands_only_airborne_pair_with_body_frozen(self):
        for frames, landings, model in self.plans.values():
            for source, landed, m in zip(frames, landings, model):
                self.assertEqual(landed['swingMask'], source['swingMask'])
                for index, leg in enumerate(SIX_LEGS):
                    if leg not in m['airborne']:
                        self.assertEqual(landed['offsets'][index * 3:index * 3 + 3], source['offsets'][index * 3:index * 3 + 3])
                    self.assertAlmostEqual(m['landing_feet'][leg][2], 0)
                # The controller interpolates pulses at fixed body pose.
                for sample in range(11):
                    points = world_points(offset_angles(lerp(source['offsets'], landed['offsets'], sample / 10)), m)
                    self.assertGreater(min(p[2] for p in points.values()), -.6)

    def test_release_recovery_lifts_then_repositions_without_dragging_stance(self):
        for mode, (_, landings, model) in self.plans.items():
            for landed, m in zip(landings, model):
                before = landed['offsets']
                for stage in range(RECOVERY_STAGES):
                    result = recovery(landed, stage)
                    group = GROUPS[stage // 3]
                    after = result['offsets']
                    for index, leg in enumerate(SIX_LEGS):
                        if leg not in group:
                            self.assertEqual(before[index * 3:index * 3 + 3], after[index * 3:index * 3 + 3])
                        elif stage % 3 == 0:
                            self.assertEqual(before[index * 3], after[index * 3])
                            self.assertEqual(before[index * 3 + 2], after[index * 3 + 2])
                    for sample in range(11):
                        points = world_points(offset_angles(lerp(before, after, sample / 10)), m)
                        contacts = [p for leg, p in points.items() if leg not in group]
                        self.assertGreater(margin(m['body'][:2], contacts), RECOVERY_SUPPORT_BOUNDS[mode])
                        self.assertGreater(min(p[2] for p in points.values()), -.6)
                    before = after
                self.assertFalse(any(before))

    def test_unknown_modes_and_recovery_stages_fail_without_mutating_inputs(self):
        for mode in (True, False, 0., -2, 5, None, '0'):
            with self.assertRaises(ValueError):
                generate(mode)
        landed = self.plans[0][1][50]
        snapshot = copy.deepcopy(landed)
        for stage in (True, 0., -1, 9, None):
            with self.assertRaises(ValueError):
                recovery(landed, stage)
        for stage in range(9):
            recovery(landed, stage)
        self.assertEqual(landed, snapshot)

    def test_compiled_header_matches_every_generated_frame_and_recovery_target(self):
        compiler = shutil.which('clang++') or shutil.which('g++')
        self.assertIsNotNone(compiler, 'A C++ compiler is required to verify the firmware artifact')
        header = ROOT / 'firmware/HexapodCalibrator/CoordinatedPreviewData.h'
        source = r'''
#include <iostream>
#include "CoordinatedPreviewData.h"
void emit(const CoordinatedPreviewData::Frame &f) {
    for (int value : f.offsets) std::cout << value << ' ';
    std::cout << int(f.phase) << ' ' << int(f.leg) << ' ' << int(f.swingMask) << '\n';
}
int main() {
    const int modes[] = {0, 1, -1, 2, 3, 4};
    for (int mode : modes) {
        if (!CoordinatedPreviewData::validMode(mode)) return 1;
        for (unsigned i = 0; i < CoordinatedPreviewData::count(mode); ++i) {
            emit(CoordinatedPreviewData::frame(mode, i));
            emit(CoordinatedPreviewData::landing(mode, i));
            for (unsigned stage = 0; stage < CoordinatedPreviewData::recoveryCount(mode, i); ++stage)
                emit(CoordinatedPreviewData::recovery(mode, i, stage));
        }
    }
    if (CoordinatedPreviewData::validMode(-2) || CoordinatedPreviewData::validMode(5)) return 2;
}
'''
        with tempfile.TemporaryDirectory() as directory:
            cpp, exe = Path(directory) / 'check.cpp', Path(directory) / 'check'
            cpp.write_text(source)
            subprocess.run([compiler, '-std=c++11', '-Wall', '-Wextra', '-Werror',
                            '-I', str(header.parent), str(cpp), '-o', str(exe)], check=True,
                           capture_output=True, text=True)
            actual = subprocess.run([str(exe)], check=True, capture_output=True, text=True).stdout.splitlines()
        expected = []
        for mode in MODES:
            frames, landings, _ = self.plans[mode]
            for frame, landed in zip(frames, landings):
                for item in (frame, landed, *(recovery(landed, s) for s in range(RECOVERY_STAGES))):
                    expected.append(item['offsets'] + [item['phase'], item['leg'], item['swingMask']])
        self.assertEqual([list(map(int, line.split())) for line in actual], expected)


if __name__ == '__main__':
    unittest.main()
