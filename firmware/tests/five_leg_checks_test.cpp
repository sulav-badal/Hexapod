#include <cassert>
#include <cstring>
#include <iostream>
#include "../HexapodCenter/FiveLegChecks.h"
#include "../HexapodCenter/SlowPose.h"
#include "../HexapodCenter/SimultaneousNeutral.h"

int main() {
  auto c = defaultCalibration();
  c.verifiedMask = activeMask();
  c.ticks[5] = 370; c.ticks[8] = 400; sealCalibration(c);
  const auto original = c;
  uint16_t target[15], sentinel[15];
  for (auto &v : sentinel) v = 0xA5A5;
  for (int direction : {-1, 1}) {
    memcpy(target, sentinel, sizeof(target));
    if (kActiveServos != 15) {
      assert(!buildHipProbe(c, c.ticks, direction, target));
      assert(!memcmp(target, sentinel, sizeof(target))); continue;
    }
    assert(buildHipProbe(c, c.ticks, direction, target));
    for (int id = 0; id < 15; ++id)
      assert(target[id] == c.ticks[id] + (id % 3 == 0 ? direction * 15 : 0));
    uint8_t frame[kNeutralFrameSize];
    assert(buildPoseFrame(c, target, frame));
    SlowPose motion; assert(motion.seed(c.ticks));
    assert(motion.begin(target, 0));
    uint16_t previous[15]; memcpy(previous, c.ticks, sizeof(previous));
    for (unsigned t = 40; t <= 6000 && motion.active(); t += 40) {
      motion.update(t);
      for (int id = 0; id < 15; ++id) {
        const int step = int(motion.current()[id]) - previous[id];
        assert(step >= -1 && step <= 1);
        if (id % 3) assert(motion.current()[id] == c.ticks[id]);
        previous[id] = motion.current()[id];
      }
    }
    assert(!motion.active() && !memcmp(motion.current(), target, sizeof(target)));
    assert(!buildHipProbe(c, motion.current(), direction, target));
    motion.clear(); assert(!motion.known() && !motion.active());
  }
  assert(!memcmp(&c, &original, sizeof(c))); // Never changes saved neutrals.
  for (int direction : {-2, 0, 2}) {
    memcpy(target, sentinel, sizeof(target));
    assert(!buildHipProbe(c, c.ticks, direction, target));
    assert(!memcmp(target, sentinel, sizeof(target)));
  }
  // Last hip out of range must reject the ENTIRE group without partial target.
  c.ticks[12] = 400; sealCalibration(c);
  memcpy(target, sentinel, sizeof(target));
  assert(!buildHipProbe(c, c.ticks, 1, target));
  assert(!memcmp(target, sentinel, sizeof(target)));
  c = original; c.verifiedMask &= ~(1u << 12); sealCalibration(c);
  assert(!buildHipProbe(c, c.ticks, 1, target));
  c = original; ++c.checksum;
  assert(!buildHipProbe(c, c.ticks, 1, target));
  std::cout << "Five-leg hip checks: neutral precondition, atomic bounds, saved trims, slow motion, cancellation, missing-leg exclusion passed\n";
}
