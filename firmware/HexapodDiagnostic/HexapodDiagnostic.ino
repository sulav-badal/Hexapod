// First upload while external servo power is DISCONNECTED.
// No centering or movement commands. Keeps PCA9685 global FULL_OFF asserted.
// Uses only the ESP32 core's Wire library. Classic ESP32 GPIO21/22.
#include <Arduino.h>
#include <Wire.h>

#if !defined(CONFIG_IDF_TARGET_ESP32)
#error "Confirm GPIO21/22/23 before using a different ESP32 variant."
#endif

constexpr int kSda = 21;
constexpr int kScl = 22;
constexpr uint8_t kAddresses[] = {0x40, 0x60};
constexpr uint8_t kAllLedOffHigh = 0xFD;
bool busReady = false;
uint32_t lastOffRefresh = 0;

bool responds(uint8_t address) {
  Wire.beginTransmission(address);
  return Wire.endTransmission() == 0;
}

bool readRegister(uint8_t address, uint8_t reg, uint8_t &value) {
  Wire.beginTransmission(address);
  Wire.write(reg);
  if (Wire.endTransmission(false) != 0) return false;
  if (Wire.requestFrom(address, uint8_t(1)) != 1) return false;
  value = Wire.read();
  return true;
}

bool fullOff(uint8_t address) {
  Wire.beginTransmission(address);
  Wire.write(kAllLedOffHigh);
  Wire.write(uint8_t(0x10));  // Broadcast FULL_OFF into every channel's OFF_H.
  if (Wire.endTransmission() != 0) return false;
  // ALL_LED registers read as zero; verify actual per-channel registers.
  for (uint8_t ch = 0; ch < 16; ++ch) {
    uint8_t result = 0;
    if (!readRegister(address, 0x09 + ch * 4, result) || !(result & 0x10)) return false;
  }
  return true;
}

void silenceKnownBoards() {
  for (uint8_t address : kAddresses) {
    if (responds(address) && !fullOff(address)) {
      Serial.printf("ERROR: 0x%02X FULL_OFF not confirmed. Keep servo power off.\n",
                    address);
    }
  }
}

void report() {
  if (!busReady) {
    Serial.println("I2C failed to initialize. Keep servo power disconnected.");
    return;
  }
  silenceKnownBoards();
  Serial.println("\nHEXAPOD DIAGNOSTIC -- NO MOTION COMMANDS");
  Serial.println("GPIO21=SDA; GPIO22=SCL; OE is not connected.");
  Serial.println("Keep battery/UBEC disconnected during this diagnostic.");
  Serial.println("I2C addresses responding:");
  uint8_t count = 0;
  for (uint8_t address = 0x08; address <= 0x77; ++address) {
    if (responds(address)) {
      Serial.printf("  0x%02X%s\n", address,
                    address == 0x70 ? " (may be PCA9685 ALLCALL, not another board)" : "");
      ++count;
    }
  }
  if (!count) Serial.println("  None. Check 3V3, GND, SDA and SCL.");
  for (uint8_t address : kAddresses) {
    if (!responds(address)) {
      Serial.printf("Expected 0x%02X: NOT FOUND\n", address);
      continue;
    }
    uint8_t mode1 = 0, mode2 = 0, prescale = 0;
    bool ok = readRegister(address, 0x00, mode1) &&
              readRegister(address, 0x01, mode2) &&
              readRegister(address, 0xFE, prescale);
    if (!ok) {
      Serial.printf("0x%02X: register read FAILED\n", address);
      continue;
    }
    Serial.printf("0x%02X: MODE1=0x%02X MODE2=0x%02X PRESCALE=%u FULL_OFF=%s\n",
                  address, mode1, mode2, prescale, fullOff(address) ? "YES" : "NO");
    Serial.println("  Per-channel registers AFTER disable (not original target angles):");
    for (uint8_t ch = 0; ch < 16; ++ch) {
      uint8_t bytes[4] = {};
      bool valid = true;
      for (uint8_t n = 0; n < 4; ++n)
        if (!readRegister(address, 0x06 + ch * 4 + n, bytes[n])) valid = false;
      if (valid) Serial.printf("  ch%02u ON=%u OFF=%u\n", ch,
                             bytes[0] | uint16_t(bytes[1]) << 8,
                             bytes[2] | uint16_t(bytes[3]) << 8);
    }
  }
  Serial.println("A scan cannot distinguish two boards sharing 0x40.");
  Serial.println("A scan cannot measure servo voltage, motor current or shaft angle.");
  Serial.println("Send s to repeat this report. No command enables motion.");
}

void setup() {
  Serial.begin(115200);
  busReady = Wire.begin(kSda, kScl, 100000);
  Wire.setTimeOut(20);
  if (busReady) silenceKnownBoards();
  delay(1200);
  report();
  lastOffRefresh = millis();
}

void loop() {
  if (busReady && millis() - lastOffRefresh >= 100) {
    lastOffRefresh = millis();
    silenceKnownBoards();
  }
  for (uint8_t n = 0; n < 32 && Serial.available(); ++n) {
    char c = Serial.read();
    if (c == 's' || c == 'S') report();
  }
  delay(5);
}
