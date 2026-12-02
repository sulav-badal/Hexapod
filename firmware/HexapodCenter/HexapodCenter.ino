// First boot leaves servo signals OFF. Read ../README.md before applying power.
#include <Arduino.h>
#include <Wire.h>
#include <Adafruit_PWMServoDriver.h>
#include <Preferences.h>
#include <stdlib.h>
#include <string.h>
#include "Calibration.h"
#include "TimedLeftCheck.h"
#include "SimultaneousNeutral.h"
#include "SlowPose.h"
#include "FiveLegChecks.h"
#if !defined(CONFIG_IDF_TARGET_ESP32)
#error "This configuration targets classic ESP32 with GPIO21/22."
#endif

Adafruit_PWMServoDriver driver0(kBoardAddress[0]), driver1(kBoardAddress[1]);
Adafruit_PWMServoDriver *drivers[2] = {&driver0, &driver1};
Preferences preferences;
Calibration calibration;
TimedLeftCheck leftCheck;
NeutralHold neutralHold;
SlowPose slowPose;
uint16_t crouchTicks[15] = {};
bool crouchRecorded = false;
static_assert(I2C_BUFFER_LENGTH >= kNeutralFrameSize, "Neutral frame needs 61 I2C bytes");
bool boardReady[2] = {}, faulted = false, homing = false, singleActive = false;
bool preferencesReady = false, continuousNeutral = false;
uint8_t selected = 0, nextHome = 0;
uint16_t currentTicks = kInitialCenterTicks;
uint32_t lastHome = 0, homeDelay = 0, lastHealthCheck = 0;
char commandLine[40] = {};
uint8_t lineLength = 0;
bool overflowed = false;

bool responds(uint8_t address) {
  Wire.beginTransmission(address); return Wire.endTransmission() == 0;
}
bool writeRegister(uint8_t board, uint8_t reg, uint8_t value) {
  Wire.beginTransmission(kBoardAddress[board]); Wire.write(reg); Wire.write(value);
  return Wire.endTransmission() == 0;
}
bool readRegister(uint8_t board, uint8_t reg, uint8_t &value) {
  Wire.beginTransmission(kBoardAddress[board]); Wire.write(reg);
  if (Wire.endTransmission(false) != 0) return false;
  if (Wire.requestFrom(kBoardAddress[board], uint8_t(1)) != 1) return false;
  value = Wire.read(); return true;
}
bool allOff() {
  homing = false; singleActive = false;
  leftCheck.cancel();
  neutralHold.cancel();
  continuousNeutral = false;
  slowPose.clear(); crouchRecorded = false;
  bool ok = true;
  for (uint8_t b = 0; b < 2; ++b) {
    if (!boardReady[b]) continue;
    // ALL_LED_OFF_H is a write-only broadcast into the channel registers.
    // Verify the readable LEDn_OFF_H registers, not the ALL_LED address.
    if (!writeRegister(b, 0xFD, 0x10)) ok = false;
    for (uint8_t ch = 0; ch < 16; ++ch) {
      uint8_t value = 0;
      if (!readRegister(b, 0x09 + ch * 4, value) || !(value & 0x10)) ok = false;
    }
  }
  return ok;
}
void fail(const char *reason) {
  faulted = true; allOff();
  Serial.print("FAULT: "); Serial.println(reason);
  Serial.println("Disconnect servo power. OE is unwired; I2C failure can prevent shutdown.");
}
bool configurationValid() {
  if (kBoardAddress[0] == kBoardAddress[1]) return false;
  for (uint8_t i = 0; i < kServoCount; ++i) {
    if (kServos[i].board > 1 || kServos[i].channel > 15) return false;
    for (uint8_t j = 0; j < i; ++j)
      if (kServos[i].board == kServos[j].board &&
          kServos[i].channel == kServos[j].channel) return false;
  }
  return true;
}
bool prepareMotion() {
  if (faulted) { Serial.println("Correct fault and reset first."); return false; }
  if (!allOff()) { fail("Cannot disable outputs"); return false; }
  for (uint8_t b = 0; b < 2; ++b) {
    if (!boardReady[b]) continue;
    // Keep every unused channel FULL_OFF. setTarget clears only its own flag.
    for (uint8_t ch = 0; ch < 16; ++ch) {
      if (drivers[b]->setPWM(ch, 0, 4096)) { fail("Cannot clear channel"); return false; }
    }
  }
  return true;
}
bool verifyTarget(uint8_t id, uint16_t ticks) {
  if (id >= kActiveServos || ticks < kMinimumTicks || ticks > kMaximumTicks) return false;
  const auto &s = kServos[id];
  uint8_t values[4] = {};
  for (uint8_t i = 0; i < 4; ++i)
    if (!readRegister(s.board, 0x06 + s.channel * 4 + i, values[i])) {
      fail("Servo target readback"); return false;
    }
  if (values[0] || values[1] || (values[2] | uint16_t(values[3]) << 8) != ticks) {
    fail("Target register mismatch"); return false;
  }
  Serial.printf("ID %u %s -> 0x%02X CH%u = %u ticks (old scale %.1f)\n",
                id, s.name, kBoardAddress[s.board], s.channel, ticks,
                (ticks - 150) * 180.0 / 450.0);
  return true;
}
bool setTarget(uint8_t id, uint16_t ticks) {
  if (id >= kActiveServos || ticks < kMinimumTicks || ticks > kMaximumTicks) return false;
  const auto &s = kServos[id];
  if (!boardReady[s.board] || drivers[s.board]->setPWM(s.channel, 0, ticks)) {
    fail("Servo target write"); return false;
  }
  return verifyTarget(id, ticks);
}
bool saveCalibration() {
  sealCalibration(calibration);
  if (!preferencesReady ||
      preferences.putBytes("table", &calibration, sizeof(calibration)) != sizeof(calibration)) {
    calibration.automatic = 0; fail("Could not save calibration"); return false;
  }
  return true;
}
void status() {
  Serial.printf("Active servos=%u; auto startup=%s; fault=%s; selected=%u\n",
                kActiveServos, calibration.automatic ? "ON" : "OFF",
                faulted ? "YES" : "NO", selected);
  for (uint8_t i = 0; i < kServoCount; ++i) {
    const auto &s = kServos[i];
    Serial.printf("%2u %-19s 0x%02X CH%2u %3u ticks %s%s\n", i, s.name,
                  kBoardAddress[s.board], s.channel, calibration.ticks[i],
                  calibration.verifiedMask & (1UL << i) ? "SAVED" : "UNVERIFIED",
                  i >= kActiveServos ? " / NOT INSTALLED" : "");
  }
  Serial.println("No position or voltage feedback. Saved means user-confirmed.");
  Serial.printf("Timed left check=%s\n", leftCheck.active() ? "ACTIVE" : "OFF");
  Serial.printf("Simultaneous neutral=%s\n", neutralHold.active() ? "ACTIVE" : "OFF");
  Serial.printf("Continuous hold=%s; slow transition=%s; crouch reference=%s\n",
                continuousNeutral ? "ACTIVE" : "OFF", slowPose.active() ? "ACTIVE" : "OFF",
                crouchRecorded ? "RECORDED" : "NONE");
  Serial.printf("Expanded commissioning range=%s\n", slowPose.expanded() ? "ON" : "OFF");
  if (continuousNeutral && slowPose.known()) {
    Serial.print("Commanded ticks:");
    for (uint8_t i = 0; i < 15; ++i) Serial.printf(" %u", slowPose.current()[i]);
    Serial.println();
  }
}
bool writePose(const uint16_t *targets, bool announce) {
  uint8_t frame[kNeutralFrameSize] = {};
  if (!buildPoseFrame(calibration, targets, frame, slowPose.expanded())) {
    fail("Invalid pose frame"); return false;
  }
  uint8_t mode1 = 0, mode2 = 0, prescale = 0;
  if (!boardReady[0] || !readRegister(0, 0x00, mode1) ||
      !readRegister(0, 0x01, mode2) || !readRegister(0, 0xFE, prescale) ||
      (mode1 & 0x30) != 0x20 || (mode2 & 0x1C) != 0x04 ||
      prescale != kExpectedPrescale) {
    fail("Simultaneous mode verification"); return false;
  }
  // AI=1, SLEEP=0, OCH=0, INVRT=0, OUTDRV=1 verified above.
  // All fifteen targets commit at one STOP, not fifteen separate writes.
  Wire.beginTransmission(kBoardAddress[0]);
  const size_t queued = Wire.write(frame, sizeof(frame));
  if (queued != sizeof(frame)) {
    // Discard a partial transmit buffer without sending a partial servo frame.
    Wire.beginTransmission(kBoardAddress[0]);
    Wire.endTransmission();
    fail("Neutral frame buffer short write"); return false;
  }
  if (Wire.endTransmission() != 0) { fail("Neutral frame transmission"); return false; }
  // Read all sixty channel bytes in one transfer; no target is rewritten.
  Wire.beginTransmission(kBoardAddress[0]); Wire.write(uint8_t(0x06));
  if (Wire.endTransmission(false) != 0 ||
      Wire.requestFrom(kBoardAddress[0], uint8_t(60)) != 60) {
    while (Wire.available()) Wire.read();
    fail("Pose frame readback"); return false;
  }
  bool matches = true;
  for (size_t i = 1; i < sizeof(frame); ++i)
    if (Wire.read() != frame[i]) matches = false;
  if (!matches) { fail("Pose frame mismatch"); return false; }
  if (announce)
    for (uint8_t id = 0; id < 15; ++id)
      Serial.printf("ID %u %s -> 0x%02X CH%u = %u ticks\n",
                    id, kServos[id].name, kBoardAddress[0], id, targets[id]);
  return true;
}
void startSimultaneousNeutral(bool timed) {
  if (kActiveServos != 15 || !allVerified(calibration)) {
    Serial.println("Simultaneous check requires fifteen saved joints on board 0 CH0-14."); return;
  }
  if (!prepareMotion() || !writePose(calibration.ticks, true)) return;
  if (timed) neutralHold.start(millis());
  else {
    if (!slowPose.seed(calibration.ticks)) { fail("Cannot seed held pose"); return; }
    continuousNeutral = true;
  }
  if (timed)
    Serial.println("All fifteen neutral targets committed together; five-second hold. x = disable.");
  else
    Serial.println("All fifteen neutral targets committed together; continuous supervised hold. Support body before x or power-off.");
}
void handleSlowCommand(const char *line) {
  if (!continuousNeutral || !slowPose.known()) {
    Serial.println("Establish and check supported neutral with hold first. Unpowered angles are unknown."); return;
  }
  if (!strcmp(line, "pause")) {
    slowPose.pause();
    Serial.println("Transition paused; outputs still hold last commanded positions."); return;
  }
  if (slowPose.active()) { Serial.println("Transition active; pause or wait first."); return; }
  if (!strcmp(line, "range expand")) {
    if (!slowPose.allowExpandedRange()) { Serial.println("Cannot expand unknown or moving pose."); return; }
    crouchRecorded = false;
    Serial.println("Expanded unloaded commissioning enabled; thighs/knees 300..450 ticks, hips unchanged. Not measured travel limits. x clears mode and crouch.");
    return;
  }
  uint16_t target[15]; memcpy(target, slowPose.current(), sizeof(target));
  if (!strcmp(line, "hip probe +") || !strcmp(line, "hip probe -")) {
    if (!buildHipProbe(calibration, slowPose.current(), line[10] == '+' ? 1 : -1, target)) {
      Serial.println("Hip probe refused: requires fifteen verified joints at saved neutral and bounded hip travel. Use ease first."); return;
    }
    Serial.println("Supported hip direction probe: RF, RM, RR, LF, LR together. Observe forward/backward; other joints hold neutral.");
  } else if (!strcmp(line, "ease")) memcpy(target, calibration.ticks, sizeof(target));
  else if (!strcmp(line, "mark crouch")) {
    if (!memcmp(target, calibration.ticks, sizeof(target))) {
      Serial.println("Crouch must differ from neutral. Check the candidate pose first."); return;
    }
    memcpy(crouchTicks, target, sizeof(target)); crouchRecorded = true;
    Serial.println("Crouch reference recorded in RAM. Clearance is user-confirmed, not measured."); return;
  } else if (!strcmp(line, "crouch") || !strcmp(line, "rise")) {
    if (!crouchRecorded) { Serial.println("No checked crouch reference recorded."); return; }
    if (!strcmp(line, "rise")) {
      if (memcmp(target, crouchTicks, sizeof(target))) {
        Serial.println("Rise requires holding the recorded crouch first."); return;
      }
      memcpy(target, calibration.ticks, sizeof(target));
    } else memcpy(target, crouchTicks, sizeof(target));
  } else {
    long first = -1, end = 0, stride = 1, delta = 0; char extra = 0;
    if (sscanf(line, "nudge hip %ld %c", &delta, &extra) == 1) {
      first = 0; end = 15; stride = 3;
    } else if (sscanf(line, "nudge upper %ld %c", &delta, &extra) == 1) {
      first = 1; end = 15; stride = 3;
    } else if (sscanf(line, "nudge knee %ld %c", &delta, &extra) == 1) {
      first = 2; end = 15; stride = 3;
    } else if (sscanf(line, "nudge %ld %ld %c", &first, &delta, &extra) == 2 &&
               first >= 0 && first < 15) {
      end = first + 1;
    } else {
      Serial.println("Use nudge ID/hip/upper/knee +/-5; expanded mode also allows +/-15. Hips remain bounded 350..400."); return;
    }
    if (!nudgeDeltaAllowed(delta, slowPose.expanded())) {
      Serial.println("Nudge delta refused; use +/-5, or +/-15 only in expanded mode. Target unchanged."); return;
    }
    // Validate the whole group before beginning any transition.
    for (long id = first; id < end; id += stride) {
      const long value = long(target[id]) + delta;
      if (!poseTickAllowed(id, value, slowPose.expanded())) {
        Serial.println("Commissioning bound reached; target unchanged."); return;
      }
      target[id] = value;
    }
  }
  if (!slowPose.begin(target, millis())) { fail("Cannot begin gradual pose change"); return; }
  Serial.println("Gradual transition started; nominal four seconds. pause = hold here; x = signals off.");
}
void startLeftCheck() {
  for (uint8_t id = TimedLeftCheck::first; id < TimedLeftCheck::end; ++id) {
    if (id >= kActiveServos || calibration.ticks[id] < kMinimumTicks ||
        calibration.ticks[id] > kMaximumTicks) {
      fail("Invalid left-leg reference"); return;
    }
  }
  if (!prepareMotion()) return;
  leftCheck.start(millis());
  Serial.println("Left neutral check: channels 9-14, staggered start, five-second shared hold. x = disable.");
}
void startHome() {
  if (!allVerified(calibration)) {
    Serial.println("Verify each installed joint and save with w before home."); return;
  }
  if (!prepareMotion()) return;
  homing = true; nextHome = 0; lastHome = millis(); homeDelay = kStartupDelayMs;
  Serial.println("Saved centers start in 3 seconds, one joint every 500 ms. x = disable.");
}
void handleCommand(const char *line) {
  if (!strcmp(line, "x")) {
    if (!allOff()) fail("Disable command failed");
    Serial.println("Signals disabled. Holding torque may be lost. Auto setting unchanged."); return;
  }
  if (!strcmp(line, "p")) { status(); return; }
  if (!strcmp(line, "auto off")) {
    calibration.automatic = 0;
    if (!allOff()) fail("Disable command failed");
    if (saveCalibration()) Serial.println("Automatic startup disabled and saved.");
    return;
  }
  if (faulted) { Serial.println("Fault latched; correct cause and reset."); return; }
  if (!strcmp(line, "ease") || !strcmp(line, "pause") || !strcmp(line, "mark crouch") ||
      !strcmp(line, "crouch") || !strcmp(line, "rise") || !strcmp(line, "range expand") ||
      !strcmp(line, "hip probe +") || !strcmp(line, "hip probe -") ||
      !strncmp(line, "nudge ", 6)) {
    handleSlowCommand(line); return;
  }
  if (continuousNeutral && (!strcmp(line, "all") || !strcmp(line, "hold") ||
      !strcmp(line, "home") || !strcmp(line, "left") || !strcmp(line, "s"))) {
    Serial.println("Pose hold active. Use ease for gradual neutral, or support body and send x first."); return;
  }
  if (!strcmp(line, "auto on")) {
    if (!allVerified(calibration)) {
      Serial.println("Verify and save every installed joint before enabling auto startup."); return;
    }
    calibration.automatic = 1;
    if (saveCalibration()) Serial.println("Automatic saved-center startup enabled for next reset.");
    return;
  }
  if (!strcmp(line, "home")) { startHome(); return; }
  if (!strcmp(line, "left")) { startLeftCheck(); return; }
  if (!strcmp(line, "all")) { startSimultaneousNeutral(true); return; }
  if (!strcmp(line, "hold")) { startSimultaneousNeutral(false); return; }
  if (!strcmp(line, "s")) {
    if (prepareMotion() && setTarget(selected, currentTicks)) singleActive = true;
    return;
  }
  if (!strcmp(line, "+") || !strcmp(line, "-")) {
    if (!singleActive) { Serial.println("Select a joint and send s first."); return; }
    const int target = int(currentTicks) + (line[0] == '+' ? kStepTicks : -kStepTicks);
    if (target < kMinimumTicks || target > kMaximumTicks) {
      Serial.println("Commissioning bound reached. Inspect horn alignment; do not force travel."); return;
    }
    if (setTarget(selected, target)) currentTicks = target;
    return;
  }
  if (!strcmp(line, "w")) {
    if (!singleActive) { Serial.println("No active individual joint to save."); return; }
    calibration.ticks[selected] = currentTicks;
    calibration.verifiedMask |= 1UL << selected;
    calibration.automatic = 0;
    if (saveCalibration()) Serial.println("Center saved; joint identity and pose are user-confirmed.");
    return;
  }
  char *end = nullptr; long id = strtol(line, &end, 10);
  if (line[0] && end != line && !*end && id >= 0 && id < kActiveServos) {
    if (!allOff()) { fail("Cannot stop before selecting joint"); return; }
    selected = id; currentTicks = calibration.ticks[id];
    Serial.printf("Selected ID %u: %s. Send s to apply %u ticks.\n",
                  selected, kServos[selected].name, currentTicks); return;
  }
  Serial.printf("Commands (newline): ID 0-%u, s, +, -, w, x, p, left, all, hold, home, hip probe +/-, nudge ID/hip/upper/knee +/-5, range expand (unloaded, permits +/-15), ease, pause, mark crouch, crouch, rise, auto on, auto off\n",
                kActiveServos - 1);
}
void setup() {
  Serial.begin(115200); calibration = defaultCalibration();
  if (!configurationValid()) { fail("Invalid channel map"); return; }
  if (!Wire.begin(kSdaPin, kSclPin, 100000)) { fail("I2C initialization"); return; }
  Wire.setTimeOut(20);
  for (uint8_t b = 0; b < 2; ++b) boardReady[b] = responds(kBoardAddress[b]);
  // Silence every responding board BEFORE begin() changes its PWM frequency.
  if (!allOff()) { fail("Initial signal disable"); return; }
  if (!boardReady[0] || (kActiveServos == 18 && !boardReady[1])) {
    fail("Required PCA9685 not found"); return;
  }
  for (uint8_t b = 0; b < 2; ++b) {
    if (!boardReady[b]) continue;
    if (!drivers[b]->begin()) { fail("PCA9685 initialization"); return; }
    drivers[b]->setOscillatorFrequency(kOscillatorHz);
    drivers[b]->setPWMFreq(kServoFrequencyHz);
    uint8_t actual = 0;
    if (!readRegister(b, 0xFE, actual) || actual != kExpectedPrescale) {
      fail("PWM frequency verification"); return;
    }
  }
  if (!allOff()) { fail("Post-initialization signal disable"); return; }
  preferencesReady = preferences.begin("hexacenter1", false);
  if (!preferencesReady) { fail("Calibration storage unavailable"); return; }
  Calibration saved = {};
  if (preferences.getBytesLength("table") == sizeof(saved) &&
      preferences.getBytes("table", &saved, sizeof(saved)) == sizeof(saved) &&
      validCalibration(saved)) calibration = saved;
  else Serial.println("No matching valid calibration. Automatic startup remains OFF.");
  currentTicks = calibration.ticks[selected]; delay(1200);
  Serial.println("Hexapod centering. OE unwired; keep a physical power disconnect accessible.");
  Serial.println("Firmware: five-leg-commissioning v4; grouped hip direction probe; no walking or automatic gait enabled.");
  status(); lastHealthCheck = millis();
  if (calibration.automatic) startHome();
}
void loop() {
  for (uint8_t n = 0; n < 64 && Serial.available(); ++n) {
    const char c = Serial.read();
    if (c == '\r' || c == '\n') {
      commandLine[lineLength] = '\0';
      if (overflowed) Serial.println("Command too long; ignored.");
      else if (lineLength) handleCommand(commandLine);
      lineLength = 0; overflowed = false;
    } else if (lineLength + 1 < sizeof(commandLine)) commandLine[lineLength++] = c;
    else overflowed = true;
  }
  if (faulted) { delay(1); return; }
  const bool wasTransitioning = slowPose.active();
  if (slowPose.update(millis()) && !writePose(slowPose.current(), false)) return;
  if (wasTransitioning && !slowPose.active())
    Serial.println("Gradual transition complete; outputs remain holding. Physical pose not measured.");
  if (neutralHold.expired(millis())) {
    if (!allOff()) { fail("Simultaneous check could not disable outputs"); return; }
    Serial.println("Simultaneous neutral complete. Signals disabled.");
  }
  const uint32_t now = millis();
  if (now - lastHealthCheck >= 250) {
    lastHealthCheck = now;
    for (uint8_t b = 0; b < 2; ++b) {
      uint8_t actual = 0;
      if (boardReady[b] && (!readRegister(b, 0xFE, actual) || actual != kExpectedPrescale)) {
        fail("PCA9685 communication lost or board reset"); return;
      }
    }
  }
  if (homing && now - lastHome >= homeDelay) {
    if (!setTarget(nextHome, calibration.ticks[nextHome])) {
      fail("Saved-center command failed"); return;
    }
    ++nextHome; lastHome = now; homeDelay = kBetweenServosMs;
    if (nextHome == kActiveServos) {
      homing = false;
      Serial.println("All saved center commands sent. Physical position is not measured.");
    }
  }
  if (leftCheck.targetDue(now)) {
    const uint8_t id = leftCheck.nextId();
    if (!setTarget(id, calibration.ticks[id])) {
      fail("Left-leg reference command failed"); return;
    }
    leftCheck.accepted(millis());
    if (leftCheck.nextId() == TimedLeftCheck::end)
      Serial.println("Both left legs commanded; shared five-second hold. Position not measured.");
  }
  if (leftCheck.expired(millis())) {
    if (!allOff()) { fail("Timed left check could not disable outputs"); return; }
    Serial.println("Timed left check complete. Signals disabled.");
  }
  delay(1);
}
