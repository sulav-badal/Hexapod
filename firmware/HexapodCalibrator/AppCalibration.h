#pragma once
#include <stdint.h>
#include <stddef.h>
#include "Calibration.h"

constexpr uint16_t kAppMin = 150, kAppMax = 500;
constexpr uint8_t kIdentity = 1, kCenter = 2, kLow = 4, kHigh = 8;
struct JointCalibration {
  uint16_t center, low, high;
  int8_t direction;
  uint8_t flags;
};
struct AppCalibration {
  uint32_t magic;
  uint8_t count, reserved[3];
  JointCalibration joints[18];
  uint32_t checksum;
};
inline void sealApp(AppCalibration &c) {
  c.checksum = hashBytes(&c, offsetof(AppCalibration, checksum));
}
inline AppCalibration defaultApp() {
  AppCalibration c = {};
  c.magic = 0x48434131; c.count = 15;
  for (auto &j : c.joints) { j.center = 375; j.low = 350; j.high = 400; }
  sealApp(c); return c;
}
inline bool validApp(const AppCalibration &c) {
  if (c.magic != 0x48434131 || (c.count != 15 && c.count != 18) ||
      c.checksum != hashBytes(&c, offsetof(AppCalibration, checksum))) return false;
  for (auto j : c.joints) {
    if (j.flags & ~15 || j.direction < -1 || j.direction > 1 ||
        j.center < kAppMin || j.center > kAppMax ||
        j.low < kAppMin || j.low > kAppMax || j.high < kAppMin || j.high > kAppMax ||
        ((j.flags & kLow) && j.low >= j.center) ||
        ((j.flags & kHigh) && j.high <= j.center)) return false;
  }
  return true;
}
inline bool importLegacy(const Calibration &old, AppCalibration &c) {
  if (!validCalibration(old)) return false;
  c = defaultApp();
  for (uint8_t i = 0; i < 18; ++i) {
    c.joints[i].center = old.ticks[i];
    if (old.verifiedMask & (1UL << i)) c.joints[i].flags |= kCenter;
  }
  sealApp(c); return true; // Original hexacenter1 NVS is never written.
}
inline uint16_t windowLow(const JointCalibration &j, bool extended) {
  return extended ? kAppMin : (j.center < 350 ? j.center : 350);
}
inline uint16_t windowHigh(const JointCalibration &j, bool extended) {
  return extended ? kAppMax : (j.center > 400 ? j.center : 400);
}
inline bool permitted(const JointCalibration &j, int target, bool extended) {
  return target >= windowLow(j, extended) && target <= windowHigh(j, extended) &&
    (!(j.flags & kLow) || target >= j.low) && (!(j.flags & kHigh) || target <= j.high);
}
inline bool allCentersReady(const AppCalibration &c) {
  if (!validApp(c)) return false;
  for (uint8_t i = 0; i < c.count; ++i)
    if ((c.joints[i].flags & (kIdentity | kCenter)) != (kIdentity | kCenter)) return false;
  return true;
}
inline bool standingReady(const AppCalibration &c) {
  if (!validApp(c)) return false;
  for (uint8_t i = 0; i < c.count; ++i)
    if (c.joints[i].flags != 15 || !c.joints[i].direction) return false;
  return true;
}

class AppMotion {
 public:
  static constexpr uint32_t leaseMs = 1500, intervalMs = 25;
  static constexpr uint32_t allHoldMs = 5000;
  bool armed = false, extended = false, allActive = false, standActive = false;
  uint16_t current = 375, target = 375;
  uint32_t lastBeat = 0, lastStep = 0, allStarted = 0;
  void stop() { armed = extended = allActive = standActive = false; target = current; }
  void arm(uint16_t center, uint32_t now) {
    current = target = center; armed = true; extended = allActive = standActive = false;
    lastBeat = lastStep = now;
  }
  void armAll(uint16_t selectedCenter, uint32_t now) {
    arm(selectedCenter, now); allActive = true; allStarted = now;
  }
  void armStand(uint16_t selectedCenter, uint32_t now) {
    arm(selectedCenter, now); standActive = true;
  }
  bool continueStanding(uint16_t selectedCenter) {
    if (!armed) return false;
    current=target=selectedCenter; extended=allActive=false; standActive=true;
    return true; // Preserve lastBeat: completion never renews the control lease.
  }
  bool allFinished(uint32_t now) const { return allActive && uint32_t(now-allStarted) >= allHoldMs; }
  bool expired(uint32_t now) const { return armed && uint32_t(now-lastBeat) >= leaseMs; }
  bool moving() const { return armed && !allActive && !standActive && current != target; }
  bool update(uint32_t now) {
    if (!moving() || uint32_t(now-lastStep) < intervalMs) return false;
    lastStep = now;
    if (current < target) ++current; else --current;
    return true; // At most one tick; no catch-up jump after a delayed loop.
  }
};
