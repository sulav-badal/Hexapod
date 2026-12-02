#pragma once
#include <stdint.h>

// User's wiring: classic ESP32 Dev Module, SDA21/SCL22; OE NOT connected.
constexpr int kSdaPin = 21, kSclPin = 22;
constexpr uint8_t kBoardAddress[2] = {0x40, 0x60};
constexpr uint32_t kOscillatorHz = 25000000;  // Nominal, not measured.
constexpr uint16_t kServoFrequencyHz = 50;
constexpr uint8_t kExpectedPrescale = 121;
constexpr uint32_t kStartupDelayMs = 3000, kBetweenServosMs = 500;
// Preserve earlier map(angle,0,180,150,600): 90 -> 375 ticks, NOT 1500 us.
constexpr uint16_t kInitialCenterTicks = 375;
constexpr uint16_t kMinimumTicks = 350, kMaximumTicks = 400, kStepTicks = 5;
// Bounds correspond to old commands 80..100; not verified mechanical limits.
// Wider envelope is opt-in for unloaded gradual commissioning only. These are
// software caps, NOT validated mechanical endpoints or servo angle feedback.
constexpr uint16_t kExpandedMinimumTicks = 300, kExpandedMaximumTicks = 450;
inline bool poseTickAllowed(uint8_t id, long ticks, bool expanded = false) {
  if (id >= 15) return false;
  const bool wide = expanded && id % 3 != 0;
  return ticks >= (wide ? kExpandedMinimumTicks : kMinimumTicks) &&
         ticks <= (wide ? kExpandedMaximumTicks : kMaximumTicks);
}
inline bool nudgeDeltaAllowed(long delta, bool expanded) {
  return delta == -5 || delta == 5 || (expanded && (delta == -15 || delta == 15));
}
struct ServoConfig { const char *name; uint8_t board; uint8_t channel; };
constexpr ServoConfig kServos[] = {
    {"Right front hip", 0, 0}, {"Right front upper", 0, 1}, {"Right front knee", 0, 2},
    {"Right middle hip", 0, 3}, {"Right middle upper", 0, 4}, {"Right middle knee", 0, 5},
    {"Right rear hip", 0, 6}, {"Right rear upper", 0, 7}, {"Right rear knee", 0, 8},
    {"Left front hip", 0, 9}, {"Left front upper", 0, 10}, {"Left front knee", 0, 11},
    {"Left rear hip", 0, 12}, {"Left rear upper", 0, 13}, {"Left rear knee", 0, 14},
    {"Left middle hip", 1, 0}, {"Left middle upper", 1, 1}, {"Left middle knee", 1, 2},
};
constexpr uint8_t kServoCount = sizeof(kServos) / sizeof(kServos[0]);
#ifndef HEXAPOD_ACTIVE_SERVOS
#define HEXAPOD_ACTIVE_SERVOS 15
#endif
constexpr uint8_t kActiveServos = HEXAPOD_ACTIVE_SERVOS;
static_assert(kActiveServos == 15 || kActiveServos == 18,
              "Use 15 now; 18 after adding left middle");
