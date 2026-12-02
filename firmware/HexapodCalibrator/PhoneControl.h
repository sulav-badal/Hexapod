#pragma once
#include <stdint.h>
#include <string.h>

// Transport-independent ownership. No calibration or motor state is stored here.
class PhoneControl {
 public:
  static constexpr uint32_t leaseMs = 1500;
  bool claimed() const { return token_[0] != 0; }
  bool matches(const char *token) const {
    if (!claimed() || !token || strlen(token) != 32) return false;
    uint8_t difference = 0;
    for (uint8_t i = 0; i < 32; ++i) difference |= uint8_t(token_[i] ^ token[i]);
    return difference == 0;
  }
  bool claim(const char *token, uint32_t now, bool outputsOff, bool armed, bool faulted) {
    if (claimed() || !outputsOff || armed || faulted || !token || strlen(token) != 32) return false;
    for (uint8_t i=0;i<32;++i) if (!((token[i]>='0'&&token[i]<='9')||(token[i]>='a'&&token[i]<='f'))) return false;
    memcpy(token_, token, 33); lastBeat_ = now; sequence_ = 0; return true;
  }
  bool beat(const char *token, uint32_t now) {
    if (!live(now) || !matches(token)) return false;
    lastBeat_ = now; return true;
  }
  bool command(const char *token, uint32_t seq, uint32_t now) {
    if (!live(now) || !matches(token) || !seq || seq <= sequence_) return false;
    sequence_ = seq; lastBeat_ = now; return true;
  }
  bool expire(uint32_t now) {
    if (!claimed() || live(now)) return false;
    revoke(); return true;
  }
  void revoke() { memset(token_,0,sizeof(token_)); sequence_=0; lastBeat_=0; }
  uint32_t lastBeat() const { return lastBeat_; }
 private:
  bool live(uint32_t now) const { return claimed() && uint32_t(now-lastBeat_) < leaseMs; }
  char token_[33] = {};
  uint32_t lastBeat_ = 0, sequence_ = 0;
};
