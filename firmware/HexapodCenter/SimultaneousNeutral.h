#pragma once
#include "Calibration.h"

// Only the installed fifteen-channel, single-board configuration is supported.
// One register pointer followed by CH0..14's four PWM bytes; CH15 is untouched.
constexpr size_t kNeutralFrameSize = 1 + 15 * 4;
inline bool buildPoseFrame(const Calibration &c, const uint16_t *targets,
                           uint8_t (&frame)[kNeutralFrameSize], bool expanded = false) {
  if (kActiveServos != 15 || !validCalibration(c) || !allVerified(c)) return false;
  for (uint8_t id = 0; id < 15; ++id)
    if (kServos[id].board != 0 || kServos[id].channel != id ||
        !poseTickAllowed(id, targets[id], expanded)) return false;
  frame[0] = 0x06;
  for (uint8_t id = 0; id < 15; ++id) {
    const size_t offset = 1 + 4 * id;
    frame[offset] = 0;
    frame[offset + 1] = 0;
    frame[offset + 2] = uint8_t(targets[id]);
    frame[offset + 3] = uint8_t(targets[id] >> 8);
  }
  return true;
}
inline bool buildNeutralFrame(const Calibration &c,
                             uint8_t (&frame)[kNeutralFrameSize]) {
  return buildPoseFrame(c, c.ticks, frame);
}

class NeutralHold {
 public:
  static constexpr uint32_t holdMs = 5000;
  void start(uint32_t now) { started_ = now; active_ = true; }
  void cancel() { active_ = false; }
  bool active() const { return active_; }
  bool expired(uint32_t now) const {
    return active_ && uint32_t(now - started_) >= holdMs;
  }
 private:
  uint32_t started_ = 0;
  bool active_ = false;
};
