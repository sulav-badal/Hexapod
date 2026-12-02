#include "../HexapodCenter/Calibration.h"
#include <cassert>
#include <cstdio>
int main() {
  Calibration c = defaultCalibration();
  assert(validCalibration(c) && !c.automatic && !allVerified(c));
  for (auto ticks : c.ticks) assert(ticks == 375);
  c.automatic = 1; sealCalibration(c);
  assert(!validCalibration(c)); // Refuse auto when any installed joint is unverified.
  c.verifiedMask = activeMask(); sealCalibration(c);
  assert(validCalibration(c) && allVerified(c));
  c.verifiedMask &= ~(1UL << (kActiveServos - 1)); sealCalibration(c);
  assert(!validCalibration(c)); // Last joint is also required (15- and 18-servo builds).
  c.verifiedMask = activeMask(); sealCalibration(c);
  auto good = c;
  c.ticks[0] = 349; sealCalibration(c); assert(!validCalibration(c));
  c = good; c.ticks[0] = 401; sealCalibration(c); assert(!validCalibration(c));
  c = good; c.ticks[0] = 350; sealCalibration(c); assert(validCalibration(c));
  c = good; c.ticks[17] = 400; sealCalibration(c); assert(validCalibration(c));
  c = good; c.ticks[0] ^= 1; assert(!validCalibration(c)); // Corrupted flash data.
  c = good; ++c.wiring; sealCalibration(c); assert(!validCalibration(c));
  c = good; ++c.magic; sealCalibration(c); assert(!validCalibration(c));
  c = good; c.verifiedMask |= (1UL << 24); sealCalibration(c); assert(!validCalibration(c));
  // Ensure planned joints never alias the same electrical output.
  for (uint8_t i=0;i<kServoCount;++i) for(uint8_t j=0;j<i;++j)
    assert(kServos[i].board != kServos[j].board || kServos[i].channel != kServos[j].channel);
  assert(kServos[14].board==0 && kServos[14].channel==14);
  assert(kServos[15].board==1 && kServos[15].channel==0);
  std::printf("PASS: %u-servo calibration integrity, bounds, startup guard and unique map\n", kActiveServos);
}
