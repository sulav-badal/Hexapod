#include <cassert>
#include <cstdint>
#include <cstring>
#include <iostream>
#include "../HexapodCenter/SimultaneousNeutral.h"

int main() {
  struct GuardedFrame { uint8_t before; uint8_t frame[kNeutralFrameSize]; uint8_t after; };
  GuardedFrame buffer;
  memset(&buffer, 0xA5, sizeof(buffer));
  auto c = defaultCalibration();
  c.verifiedMask = activeMask();
  c.ticks[5] = 370; c.ticks[8] = 400;
  sealCalibration(c);
  const auto original = c;
  assert(buildNeutralFrame(c, buffer.frame) == (kActiveServos == 15));
  assert(memcmp(&c, &original, sizeof(c)) == 0);
  assert(buffer.before == 0xA5 && buffer.after == 0xA5);
  if (kActiveServos == 15) {
    assert(sizeof(buffer.frame) == 61 && buffer.frame[0] == 0x06);
    for (uint8_t id = 0; id < 15; ++id) {
      const size_t i = 1 + 4 * id;
      assert(buffer.frame[i] == 0 && buffer.frame[i + 1] == 0);
      assert((buffer.frame[i + 2] | uint16_t(buffer.frame[i + 3]) << 8) == c.ticks[id]);
    }
    // Last byte addresses CH14_OFF_H; CH15 and ALL_LED registers are excluded.
    assert(buffer.frame[0] + sizeof(buffer.frame) - 2 == 0x41);
    for (uint8_t id = 0; id < 15; ++id) {
      auto missing = c; missing.verifiedMask &= ~(1UL << id); sealCalibration(missing);
      uint8_t rejected[kNeutralFrameSize]; memset(rejected, 0xA5, sizeof(rejected));
      assert(!buildNeutralFrame(missing, rejected));
      for (auto b : rejected) assert(b == 0xA5);
    }
    auto corrupted = c; corrupted.ticks[0] ^= 1;
    assert(!buildNeutralFrame(corrupted, buffer.frame));
    for (uint16_t invalid : {uint16_t(349), uint16_t(401), uint16_t(4096)}) {
      auto outOfRange = c; outOfRange.ticks[14] = invalid; sealCalibration(outOfRange);
      assert(!buildNeutralFrame(outOfRange, buffer.frame));
    }
  } else {
    for (auto b : buffer.frame) assert(b == 0xA5);  // Never silently omit sixth leg.
  }
  for (uint32_t start : {uint32_t(0), uint32_t(12345), UINT32_MAX - 1000}) {
    NeutralHold timer;
    assert(!timer.active() && !timer.expired(start));
    timer.start(start);
    assert(timer.active() && !timer.expired(start + 4999));
    assert(timer.expired(start + 5000));
    assert(timer.expired(start + 7000));
    timer.cancel();
    assert(!timer.active() && !timer.expired(start + 10000));
    timer.start(start + 11000);
    timer.cancel();  // Explicit stop/fault before expiry cannot reactivate later.
    assert(!timer.expired(start + 20000));
    timer.start(start + 21000);
    assert(!timer.expired(start + 25999) && timer.expired(start + 26000));
  }
  std::cout << "Simultaneous neutral: packet bounds, calibration guards, timeout/cancel/rollover passed; active="
            << unsigned(kActiveServos) << '\n';
}
