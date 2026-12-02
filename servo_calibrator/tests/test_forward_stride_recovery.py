"""Run every coordinated-mode release through the real firmware interpolator.

This is an offline pulse and provisional-geometry check. It does not open a
serial connection or establish physical balance, clearance, or motor torque.
"""
import json
import math
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'firmware/planning'))
from five_leg_plan import SIX_LEGS, fk, margin
from generate_turn_preview import rotate
import generate_coordinated_preview as generator

CALIBRATION = ROOT / 'servo_calibrator/tests/fixtures/calibration-v1.json'

FIRMWARE_PROBE = r'''
#include <cassert>
#include <iostream>
#include "SupportedCycle.h"

int main() {
  AppCalibration calibration = defaultApp();
  calibration.count = 18;
  for (auto &joint : calibration.joints) {
    int direction, flags;
    std::cin >> joint.center >> joint.low >> joint.high >> direction >> flags;
    joint.direction = direction;
    joint.flags = flags;
  }
  assert(std::cin);
  sealApp(calibration);
  std::cout << "parameters " << SupportedCycle::recoveryMaxTicks << ' '
            << SupportedCycle::recoveryTimeoutMs << '\n';
  for (int mode : {0, 1, -1, 2, 3, 4}) {
    SupportedCycle initial;
    assert(initial.startCoordinated(calibration, 0, mode, false));
    for (uint16_t source = 0; source < CoordinatedPreviewData::count(mode); ++source) {
      auto motion = initial;
      motion.forwardFrame = source;
      const auto &frame = CoordinatedPreviewData::frame(mode, source);
      for (int joint = 0; joint < 18; ++joint)
        motion.position[joint] = calibration.joints[joint].center
          + calibration.joints[joint].direction * frame.offsets[joint];
      motion.beginRecovery(0);
      uint32_t now = 0;
      while (!motion.recoveryDone) {
        const int stage = motion.recoveryStage;
        now += CoordinatedPreviewData::frameIntervalMs;
        assert(!motion.expired(now));
        motion.updateRecovery(now);
        std::cout << mode << ' ' << source << ' ' << stage << ' ' << now;
        for (int joint = 0; joint < 18; ++joint)
          std::cout << ' ' << (int(motion.position[joint])
            - calibration.joints[joint].center) * calibration.joints[joint].direction;
        std::cout << '\n';
      }
      for (int joint = 0; joint < 18; ++joint)
        assert(motion.position[joint] == calibration.joints[joint].center);
    }
  }
}
'''


def world_points(offsets, model):
    """Decode emitted pulses using the same provisional 2.5 ticks/degree model."""
    result = {}
    for index, leg in enumerate(SIX_LEGS):
        hip, thigh, knee = offsets[index * 3:index * 3 + 3]
        angles = tuple(map(math.radians, (
            hip / 2.5 * (1 if leg.startswith('R') else -1),
            -thigh / 2.5, 90 + knee / 2.5)))
        point = fk(leg, angles)
        point = rotate((point[0], point[1], point[2] + generator.BODY_HEIGHT), model['yaw'])
        result[leg] = (point[0] + model['body'][0], point[1] + model['body'][1], point[2])
    return result


class ForwardStrideRecoveryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.plans = {mode: generator.generate(mode) for mode in generator.MODES}
        cls.frames, cls.landings, cls.model = cls.plans[0]

    def test_release_ground_anchors_follow_body_during_lift_and_placement(self):
        initial_feet = self.model[0]['feet']
        final_feet = self.model[-1]['feet']
        for model in self.model:
            if model['phase'] not in (2, 7) or not model['airborne']:
                continue
            group = generator.GROUPS.index(model['active'])
            boundary = generator.BODY_PROGRESS[group + (model['phase'] == 7)]
            anchor = initial_feet if model['phase'] == 2 else final_feet
            # During lift the ground anchor retains its takeoff position in
            # body coordinates. During placement it retains the final touchdown
            # position in body coordinates, reaching that world target at high.
            for leg in model['airborne']:
                for axis in (0, 1):
                    actual = model['landing_feet'][leg][axis] - model['body'][axis]
                    expected = anchor[leg][axis] - generator.TRANSLATIONS[0][axis] * boundary
                    self.assertAlmostEqual(actual, expected)
                self.assertAlmostEqual(model['landing_feet'][leg][2], 0.)

    def test_every_release_and_recovery_uses_bounded_firmware_commands(self):
        joints = json.loads(CALIBRATION.read_text())['joints']
        compiler = shutil.which('clang++') or shutil.which('g++')
        self.assertIsNotNone(compiler, 'A C++ compiler is required for the firmware probe')
        calibration_input = '\n'.join(' '.join(str(joint[key]) for key in
            ('center', 'low', 'high', 'direction', 'flags')) for joint in joints)
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / 'coordinated_recovery.cpp'
            executable = Path(directory) / 'coordinated_recovery'
            source.write_text(FIRMWARE_PROBE)
            subprocess.run([compiler, '-std=c++17', '-Wall', '-Wextra', '-Werror',
                '-I', str(ROOT / 'firmware/HexapodCalibrator'), str(source), '-o',
                str(executable)], check=True, capture_output=True, text=True)
            result = subprocess.run([str(executable)], input=calibration_input,
                check=True, capture_output=True, text=True)

        lines = result.stdout.splitlines()
        label, pulse_cap, timeout = lines[0].split()
        self.assertEqual(label, 'parameters')
        self.assertLessEqual(int(pulse_cap), generator.MAX_FRAME_TICKS)
        previous = {(mode, index): frame['offsets'] for mode, (frames, _, _) in self.plans.items()
                    for index, frame in enumerate(frames)}
        elapsed = dict.fromkeys(previous, 0)
        visited = set()
        stages = {}
        for line in lines[1:]:
            mode, source, stage, now, *offsets = map(int, line.split())
            key = mode, source
            self.assertEqual(len(offsets), 18)
            self.assertEqual(now - elapsed[key], generator.FRAME_MS)
            self.assertLess(now, int(timeout))
            self.assertLessEqual(max(abs(a - b) for a, b in zip(previous[key], offsets)), int(pulse_cap))
            generator.check_limits([{'offsets': offsets}], joints)
            model = self.plans[mode][2][source]
            active = model['airborne'] if stage == -1 else generator.GROUPS[stage // 3]
            for index, leg in enumerate(SIX_LEGS):
                if leg not in active:
                    self.assertEqual(offsets[index * 3:index * 3 + 3], previous[key][index * 3:index * 3 + 3])
            points = world_points(offsets, model)
            self.assertGreaterEqual(min(point[2] for point in points.values()), -.6)
            if stage >= 0:
                contacts = [point for leg, point in points.items() if leg not in active]
                # Larger turns were independently checked at >29.4mm through
                # actual interpolation. Keep the existing >34mm forward/back
                # bound and the stronger >48mm bound for larger sidesteps.
                bound = 29. if mode in (-1, 1) else 48. if mode in (3, 4) else 34.
                self.assertGreater(margin(model['body'][:2], contacts), bound)
            previous[key] = offsets
            elapsed[key] = now
            visited.add(key)
            stages[mode, source, stage] = offsets

        self.assertEqual(visited, {(mode, index) for mode, (frames, _, _) in self.plans.items()
                                   for index, frame in enumerate(frames) if any(frame['offsets'])})
        for mode, source in visited:
            landed = self.plans[mode][1][source]
            self.assertEqual(stages[mode, source, -1], landed['offsets'])
            for stage in range(generator.RECOVERY_STAGES):
                self.assertEqual(stages[mode, source, stage], generator.recovery(landed, stage)['offsets'])
            self.assertFalse(any(previous[mode, source]))


if __name__ == '__main__':
    unittest.main()
