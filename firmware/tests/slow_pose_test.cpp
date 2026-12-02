#include <cassert>
#include <cstdint>
#include <cstring>
#include <iostream>
#include "../HexapodCenter/SlowPose.h"
#include "../HexapodCenter/SimultaneousNeutral.h"

void runTransition(uint32_t start, bool delayed) {
  uint16_t from[15], target[15];
  for (int i = 0; i < 15; ++i) {
    from[i] = i % 2 ? 350 : 400;
    target[i] = i % 2 ? 400 : 350;
  }
  // One unchanged joint must remain fixed throughout a mixed-direction move.
  from[3] = target[3] = 375;
  SlowPose pose;
  assert(!pose.begin(target, start)); // Must never infer an unpowered pose.
  assert(pose.seed(from));
  assert(pose.begin(target, start));
  assert(!pose.begin(from, start + 1)); // Do not replace an active trajectory.
  assert(!pose.update(start + 39));
  uint16_t previous[15]; memcpy(previous, from, sizeof(previous));
  uint32_t t = delayed ? 10000 : 40;
  for (; t < 16000 && pose.active(); t += 40) {
    pose.update(start + t);
    for (int i = 0; i < 15; ++i) {
      const int delta = int(pose.current()[i]) - previous[i];
      assert(delta >= -1 && delta <= 1);
      assert(pose.current()[i] >= 350 && pose.current()[i] <= 400);
      if (target[i] > from[i]) assert(delta >= 0);
      if (target[i] < from[i]) assert(delta <= 0);
      if (target[i] == from[i]) assert(delta == 0);
      previous[i] = pose.current()[i];
    }
    assert(!pose.update(start + t)); // No repeated updates in the same interval.
    if (t < SlowPose::durationMs) assert(pose.active());
  }
  assert(!pose.active() && pose.known());
  assert(memcmp(pose.current(), target, sizeof(target)) == 0);
  assert(pose.begin(from, start + t));
  pose.update(start + t + 1500);
  pose.pause(); memcpy(previous, pose.current(), sizeof(previous));
  assert(!pose.active() && pose.known());
  assert(!pose.update(start + t + 10000));
  assert(memcmp(pose.current(), previous, sizeof(previous)) == 0);
  assert(pose.begin(from, start + t + 11000)); // Resume from held commands.
  pose.clear();
  assert(!pose.known() && !pose.active());
  assert(!pose.begin(target, start + t + 12000));
}
void testExpandedRange() {
  SlowPose pose;
  uint16_t base[15], target[15], previous[15];
  for (auto &v : base) v = 375;
  memcpy(target, base, sizeof(base));
  assert(!pose.allowExpandedRange());
  assert(!nudgeDeltaAllowed(-15, false));
  assert(nudgeDeltaAllowed(5, false) && nudgeDeltaAllowed(-5, true));
  assert(nudgeDeltaAllowed(-15, true) && nudgeDeltaAllowed(15, true));
  assert(!nudgeDeltaAllowed(0, true) && !nudgeDeltaAllowed(20, true));
  assert(!poseTickAllowed(15, 375, true));
  assert(pose.seed(base) && !pose.expanded());
  target[1] = 300; target[2] = 450;
  assert(!pose.begin(target, 0));
  assert(pose.allowExpandedRange() && pose.expanded());
  // Expanded motion cannot change the saved-neutral calibration contract.
  auto c = defaultCalibration();
  c.verifiedMask = activeMask(); sealCalibration(c);
  const auto original = c;
  uint8_t frame[kNeutralFrameSize];
  assert(!buildPoseFrame(c, target, frame));
  assert(buildPoseFrame(c, target, frame, true));
  assert(memcmp(&original, &c, sizeof(c)) == 0);
  c.ticks[1] = 300; sealCalibration(c);
  assert(!validCalibration(c));
  c = original;
  for (const auto id : {0, 1, 2}) {
    for (const auto bad : {uint16_t(id == 0 ? 349 : 299),
                           uint16_t(id == 0 ? 401 : 451)}) {
      memcpy(target, base, sizeof(base)); target[id] = bad;
      memset(frame, 0xA5, sizeof(frame));
      assert(!buildPoseFrame(c, target, frame, true));
      for (auto b : frame) assert(b == 0xA5);
      assert(!pose.begin(target, 0) && !pose.active());
    }
  }
  target[0] = 375; target[1] = 300; target[2] = 450;
  assert(!pose.seed(target)); // Never enable expanded limits by reseeding.
  assert(pose.expanded() && pose.current()[1] == 375);
  for (int pass = 0; pass < 2; ++pass) {
    if (pass) { target[1] = 450; target[2] = 300; }
    memcpy(previous, pose.current(), sizeof(previous));
    const uint32_t start = pass * 20000;
    assert(pose.begin(target, start));
    assert(!pose.allowExpandedRange()); // Cannot alter mode during a move.
    for (uint32_t t = 40; t < 16000 && pose.active(); t += 40) {
      pose.update(start + t);
      for (int i = 0; i < 15; ++i) {
        const int delta = int(pose.current()[i]) - previous[i];
        assert(delta >= -1 && delta <= 1);
        assert(poseTickAllowed(i, pose.current()[i], true));
        if (i != 1 && i != 2) assert(pose.current()[i] == 375);
        previous[i] = pose.current()[i];
      }
    }
    assert(!pose.active() && memcmp(pose.current(), target, sizeof(target)) == 0);
  }
  pose.clear();
  assert(!pose.expanded() && !pose.known() && !pose.allowExpandedRange());
  assert(pose.seed(base) && !pose.expanded());
  assert(!pose.begin(target, 0));
}

int main() {
  testExpandedRange();
  runTransition(0, false);
  runTransition(UINT32_MAX - 2000, false);
  runTransition(100, true);
  auto calibration = defaultCalibration();
  calibration.verifiedMask = activeMask(); sealCalibration(calibration);
  uint16_t target[15];
  for (auto &v : target) v = 375;
  target[5] = 370; target[8] = 400;
  const auto original = calibration;
  uint8_t frame[kNeutralFrameSize];
  assert(buildPoseFrame(calibration, target, frame));
  assert(memcmp(&original, &calibration, sizeof(original)) == 0);
  assert(frame[1 + 5 * 4 + 2] == uint8_t(370));
  assert(frame[1 + 8 * 4 + 2] == uint8_t(400));
  for (uint16_t bad : {uint16_t(349), uint16_t(401), uint16_t(4096)}) {
    SlowPose pose;
    target[8] = 375; assert(pose.seed(target));
    target[8] = bad;
    assert(!pose.seed(target));
    assert(!pose.begin(target, 0));
    assert(pose.current()[8] == 375 && !pose.active());
    memset(frame, 0xA5, sizeof(frame));
    assert(!buildPoseFrame(calibration, target, frame));
    for (auto b : frame) assert(b == 0xA5);
  }
  std::cout << "Slow pose: known-start gate, mixed motion, bounded steps, pause/clear, delayed loops, rollover, frame guards, opt-in expanded limits and neutral preservation passed\n";
}
