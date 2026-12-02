"""Geometry consistency tests; do not validate a real robot's stability."""
import math
import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'planning'))
from five_leg_plan import LEGS, fk, ik, margin, build_cycle


class FiveLegPlanTests(unittest.TestCase):
    def test_inverse_forward_roundtrip(self):
        for leg in LEGS:
            for a in (-.2, 0, .2):
                for b in (-.3, 0, .3):
                    for c in (1.2, math.pi/2, 1.8):
                        angles = (a, b, c)
                        actual = ik(leg, fk(leg, angles), (0, 0, 0))
                        for wanted, got in zip(angles, actual):
                            self.assertAlmostEqual(wanted, got, places=10)

    def test_left_foot_requires_shift(self):
        feet = {leg: fk(leg, (0, 0, math.pi/2)) for leg in LEGS}
        for lifted in ('LF', 'LR'):
            self.assertAlmostEqual(margin((0, 0), [v for k, v in feet.items() if k != lifted]), 0, places=8)

    def test_cycle_preserves_contacts_and_margin(self):
        report = build_cycle()
        self.assertNotIn('LM', report['legs'])
        frames = report['frames']
        for previous, frame in zip(frames, frames[1:]):
            self.assertGreaterEqual(frame['support_margin_mm'], 12-1e-8)
            swing = frame['swing']
            self.assertLessEqual(sum(p[2] > 0 for p in frame['feet'].values()), 1)
            for leg in LEGS:
                if leg != swing:
                    self.assertEqual(frame['feet'][leg], previous['feet'][leg])
                    self.assertEqual(frame['feet'][leg][2], 0)
                relative = fk(leg, tuple(map(math.radians, frame['angles_degrees'][leg])))
                for axis in range(3):
                    self.assertAlmostEqual(relative[axis]+frame['body'][axis], frame['feet'][leg][axis])
        for leg in LEGS:
            self.assertAlmostEqual(frames[-1]['feet'][leg][0]-report['initial_feet'][leg][0], 6)
        self.assertEqual(frames[-1]['body'], (6, 0, 70))

    def test_rejections(self):
        with self.assertRaises(ValueError): ik('RF', (900, 900, 900), (0, 0, 70))
        with self.assertRaises(ValueError): ik('RF', (math.nan, 0, 0), (0, 0, 70))
        with self.assertRaises(ValueError): margin((0, 0), [(0, 0), (1, 1), (2, 2)])
        with self.assertRaises(ValueError): build_cycle(stride=100)


if __name__ == '__main__':
    unittest.main()
