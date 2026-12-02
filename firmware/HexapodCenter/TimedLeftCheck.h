#pragma once
#include <stdint.h>

// Activation is staggered; all six outputs then hold together for five seconds.
// Cancellation and elapsed-time comparisons also work across millis() rollover.
class TimedLeftCheck {
 public:
  static constexpr uint8_t first = 9, end = 15;
  static constexpr uint32_t intervalMs = 200, holdMs = 5000;
  void start(uint32_t now) {
    active_ = true; next_ = first; last_ = now - intervalMs;
  }
  void cancel() { active_ = false; }
  bool active() const { return active_; }
  bool targetDue(uint32_t now) const {
    return active_ && next_ < end && uint32_t(now - last_) >= intervalMs;
  }
  uint8_t nextId() const { return next_; }
  void accepted(uint32_t now) { ++next_; last_ = now; }
  bool expired(uint32_t now) const {
    return active_ && next_ == end && uint32_t(now - last_) >= holdMs;
  }
 private:
  bool active_ = false;
  uint8_t next_ = first;
  uint32_t last_ = 0;
};
