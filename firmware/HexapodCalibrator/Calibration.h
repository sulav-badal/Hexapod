#pragma once
#include "RobotConfig.h"
#include <stddef.h>
struct Calibration {
  uint32_t magic, wiring, verifiedMask;
  uint16_t ticks[kServoCount];
  uint8_t automatic, reserved[3];
  uint32_t checksum;
};
inline uint32_t hashBytes(const void *bytes, size_t count) {
  auto p = static_cast<const uint8_t *>(bytes);
  uint32_t hash = 2166136261UL;
  for (size_t i = 0; i < count; ++i) hash = (hash ^ p[i]) * 16777619UL;
  return hash;
}
inline uint32_t wiringSignature() {
  uint8_t data[5 + kServoCount * 2] = {kBoardAddress[0], kBoardAddress[1],
      kActiveServos, uint8_t(kServoFrequencyHz), kExpectedPrescale};
  for (uint8_t i = 0; i < kServoCount; ++i) {
    data[5 + i * 2] = kServos[i].board; data[6 + i * 2] = kServos[i].channel;
  }
  return hashBytes(data, sizeof(data));
}
inline uint32_t activeMask() { return (1UL << kActiveServos) - 1; }
inline bool allVerified(const Calibration &c) {
  return (c.verifiedMask & activeMask()) == activeMask();
}
inline void sealCalibration(Calibration &c) {
  c.checksum = hashBytes(&c, offsetof(Calibration, checksum));
}
inline Calibration defaultCalibration() {
  Calibration c = {};
  c.magic = 0x48435831; c.wiring = wiringSignature();
  for (auto &ticks : c.ticks) ticks = kInitialCenterTicks;
  sealCalibration(c); return c;
}
inline bool validCalibration(const Calibration &c) {
  if (c.magic != 0x48435831 || c.wiring != wiringSignature() || c.automatic > 1 ||
      (c.verifiedMask & ~((1UL << kServoCount) - 1)) ||
      c.checksum != hashBytes(&c, offsetof(Calibration, checksum))) return false;
  for (auto ticks : c.ticks)
    if (ticks < kMinimumTicks || ticks > kMaximumTicks) return false;
  return !c.automatic || allVerified(c);
}
