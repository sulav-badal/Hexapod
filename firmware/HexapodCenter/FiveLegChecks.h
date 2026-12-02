#pragma once
#include <string.h>
#include "Calibration.h"

// Direction observation only. Positive ticks are not assumed to mean forward.
// A probe starts at the saved neutral, changes only the five installed hips,
// and cannot increase the existing hip envelope or affect the missing sixth leg.
inline bool buildHipProbe(const Calibration &c, const uint16_t *current,
                          int direction, uint16_t (&target)[15]) {
  if (kActiveServos != 15 || !validCalibration(c) || !allVerified(c) ||
      (direction != 1 && direction != -1) ||
      memcmp(current, c.ticks, sizeof(target))) return false;
  uint16_t candidate[15];
  memcpy(candidate, current, sizeof(candidate));
  for (uint8_t id = 0; id < 15; id += 3) {
    const long value = long(c.ticks[id]) + direction * 15;
    if (!poseTickAllowed(id, value, false)) return false;
    candidate[id] = value;
  }
  memcpy(target, candidate, sizeof(candidate));
  return true;
}
