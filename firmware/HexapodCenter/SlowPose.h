#pragma once
#include <math.h>
#include <string.h>
#include "RobotConfig.h"

// Tracks commanded positions only. An unpowered/manual pose is never inferred.
class SlowPose {
 public:
  static constexpr uint8_t count = 15;
  static constexpr uint32_t intervalMs = 40, durationMs = 4000;
  void clear() { known_ = active_ = expanded_ = false; }
  void pause() { active_ = false; }
  bool known() const { return known_; }
  bool active() const { return active_; }
  bool expanded() const { return expanded_; }
  bool allowExpandedRange() {
    if (!known_ || active_) return false;
    expanded_ = true; return true;
  }
  const uint16_t *current() const { return current_; }
  bool seed(const uint16_t *values) {
    if (!bounded(values, false)) return false;
    memcpy(current_, values, sizeof(current_));
    known_ = true; active_ = expanded_ = false; return true;
  }
  bool begin(const uint16_t *target, uint32_t now) {
    if (!known_ || active_ || !bounded(target, expanded_)) return false;
    memcpy(from_, current_, sizeof(from_));
    memcpy(target_, target, sizeof(target_));
    started_ = last_ = now; active_ = true; return true;
  }
  bool update(uint32_t now) {
    if (!active_ || uint32_t(now - last_) < intervalMs) return false;
    last_ = now;
    const uint32_t elapsed = now - started_;
    const float t = elapsed >= durationMs ? 1.0f : float(elapsed) / durationMs;
    const float eased = t * t * (3.0f - 2.0f * t);
    bool changed = false, reached = true;
    for (uint8_t i = 0; i < count; ++i) {
      const int desired = lroundf(from_[i] + (int(target_[i]) - from_[i]) * eased);
      // A delayed loop never catches up with one large step.
      if (int(current_[i]) < desired) { ++current_[i]; changed = true; }
      else if (int(current_[i]) > desired) { --current_[i]; changed = true; }
      if (current_[i] != target_[i]) reached = false;
    }
    if (elapsed >= durationMs && reached) active_ = false;
    return changed;
  }
 private:
  static bool bounded(const uint16_t *v, bool expanded) {
    for (uint8_t i = 0; i < count; ++i)
      if (!poseTickAllowed(i, v[i], expanded)) return false;
    return true;
  }
  bool known_ = false, active_ = false, expanded_ = false;
  uint32_t started_ = 0, last_ = 0;
  uint16_t current_[count] = {}, from_[count] = {}, target_[count] = {};
};
