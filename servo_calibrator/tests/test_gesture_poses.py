"""Independent geometry checks for bounded height and front-left hello poses."""
import importlib.util
import json
import math
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[2]
PLANNING = ROOT / 'firmware/planning'
if str(PLANNING) not in sys.path:
    sys.path.insert(0, str(PLANNING))
spec = importlib.util.spec_from_file_location('gesture_pose_generator', PLANNING / 'generate_gesture_poses.py')
poses = importlib.util.module_from_spec(spec)
spec.loader.exec_module(poses)
from five_leg_plan import SIX_LEGS, fk, margin


class GesturePoseTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.payload, cls.header = poses.artifacts()
        cls.joints = json.loads(poses.CALIBRATION_PATH.read_text())['joints']

    def test_generated_header_and_timing_match(self):
        self.assertEqual(poses.OUTPUT.read_text(), self.header)
        self.assertEqual(self.payload['version'], 2)
        self.assertEqual(self.payload['rise_duration_ms'], 1000)
        self.assertEqual(len(self.payload['frames']), 51)
        self.assertFalse(any(self.payload['frames'][0]))
        self.assertEqual(self.payload['frames'][-1], [0, -76, -90] * 6)
        self.assertTrue(self.payload['model_only'])
        self.assertFalse(self.payload['physical_maximum_established'])

    def test_body_height_frames_are_unchanged_from_first_gesture_revision(self):
        previous = json.loads((ROOT / 'servo_calibrator/tests/fixtures/gesture-pose-v1.json').read_text())
        self.assertEqual(previous['version'], 1)
        for key in ('frames', 'heights_mm', 'interval_ms', 'rise_duration_ms',
                    'neutral_height_mm', 'target_height_mm', 'maximum_frame_ticks'):
            self.assertEqual(self.payload[key], previous[key], key)

    def test_quantized_feet_stay_near_their_neutral_contacts_and_supported(self):
        initial = {leg: fk(leg, (0., 0., math.pi / 2))[:2] for leg in SIX_LEGS}
        for height, frame in zip(self.payload['heights_mm'], self.payload['frames']):
            contacts = []
            for index, leg in enumerate(SIX_LEGS):
                hip, thigh, knee = frame[index * 3:index * 3 + 3]
                angles = (math.radians(hip / 2.5) * (1 if leg.startswith('R') else -1),
                          -math.radians(thigh / 2.5), math.radians(knee / 2.5 + 90))
                foot = fk(leg, angles)
                self.assertLessEqual(abs(height + foot[2]), .2)
                self.assertLessEqual(math.dist(initial[leg], foot[:2]), .45)
                contacts.append(foot[:2])
            self.assertGreaterEqual(margin((0., 0.), contacts), 96.)

    def test_dense_height_path_fits_every_recorded_limit(self):
        for step in range(1001):
            frame = poses.offsets_at_height(70. + 25. * step / 1000.)
            for offset, joint in zip(frame, self.joints):
                pulse = joint['center'] + joint['direction'] * offset
                self.assertGreaterEqual(pulse, max(150, joint['low'] + 5))
                self.assertLessEqual(pulse, min(500, joint['high'] - 5))
        # This is deliberately bounded below the model's current upper limit.
        with self.assertRaises(ValueError):
            poses.check_frame(poses.offsets_at_height(97.), self.joints)

    def test_release_from_every_emitted_height_reverses_to_neutral_without_jump(self):
        frames = self.payload['frames']
        for release in range(len(frames)):
            previous = frames[release]
            for next_frame in reversed(frames[:release]):
                self.assertLessEqual(max(abs(a - b) for a, b in zip(previous, next_frame)), 3)
                poses.check_frame(next_frame, self.joints)
                previous = next_frame
            self.assertEqual(previous, [0] * 18)

    def test_hello_has_five_fixed_contacts_and_clear_lifted_foot(self):
        info = self.payload['hello']
        self.assertEqual(info['leg'], 'LF')
        self.assertEqual(info['waves'], 3)
        self.assertEqual((info['thigh_ticks'], info['hip_wave_ticks'], info['knee_ticks']), (95, 50, 0))
        self.assertGreaterEqual(info['support_margin_mm'], 52.)
        self.assertGreaterEqual(info['raised_foot_clearance_mm'], 45.6)
        self.assertGreaterEqual(info['modeled_wave_width_mm'], 71.4)
        self.assertGreaterEqual(info['minimum_foot_height_mm'], -1e-8)
        for hip in range(-50, 51):
            frame = [0] * 18
            frame[9], frame[10] = hip, 95
            poses.check_frame(frame, self.joints)
            for index, leg in enumerate(SIX_LEGS):
                foot = poses.foot_from_offsets(leg, frame, 70.)
                if leg == 'LF':
                    self.assertGreater(foot[2], 45.6)
                else:
                    self.assertAlmostEqual(foot[2], 0., places=8)
                    self.assertEqual(frame[index * 3:index * 3 + 3], [0, 0, 0])

    def test_dense_hello_completes_lift_before_waving_and_recenters_before_landing(self):
        points = poses.hello_waypoints()
        self.assertEqual(points, [(0, 0), (0, 95), (0, 95),
                                 (50, 95), (-50, 95), (50, 95), (-50, 95),
                                 (50, 95), (-50, 95), (0, 95), (0, 0)])
        neutral = poses.neutral_feet()
        samples = 0
        for segment, frame in poses.hello_samples():
            samples += 1
            poses.check_frame(frame, self.joints)
            self.assertTrue(all(value == 0 for i, value in enumerate(frame) if i not in (9, 10)))
            if segment in (0, len(points) - 2):
                self.assertEqual(frame[9], 0)
            else:
                self.assertEqual(frame[10], 95)
            for index, leg in enumerate(SIX_LEGS):
                foot = poses.foot_from_offsets(leg, frame, 70.)
                if leg == 'LF':
                    self.assertGreaterEqual(foot[2], -1e-8)
                    if 1 <= segment < len(points) - 2:
                        self.assertGreaterEqual(foot[2], 45.6)
                else:
                    self.assertLessEqual(math.dist(foot, neutral[leg]), 1e-8)
        self.assertEqual(samples, 10010)

    def test_incomplete_or_changed_calibration_cannot_silently_clip(self):
        invalid = json.loads(json.dumps(self.joints))
        invalid[1]['high'] = 380
        with self.assertRaises(ValueError):
            poses.check_frame(self.payload['frames'][-1], invalid)
        invalid = json.loads(json.dumps(self.joints))
        invalid[10]['flags'] = 3
        with self.assertRaises(ValueError):
            poses.check_frame([0] * 18, invalid)
        invalid = json.loads(json.dumps(self.joints))
        invalid[10]['low'] = 161
        with self.assertRaises(ValueError):
            poses.hello_report(invalid)


if __name__ == '__main__':
    unittest.main()
