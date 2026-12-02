#include <cassert>
#include <cstdint>
#include <iostream>
#include "../HexapodCenter/TimedLeftCheck.h"

void completeRun(uint32_t start) {
  TimedLeftCheck check;
  assert(!check.active() && !check.targetDue(start) && !check.expired(start));
  check.start(start);
  for (uint8_t expected = 9; expected <= 14; ++expected) {
    uint32_t now = start + uint32_t(expected - 9) * 200;
    assert(check.targetDue(now));
    assert(check.nextId() == expected);
    check.accepted(now);
    assert(!check.targetDue(now));
    assert(!check.targetDue(now + 199));
    assert(!check.expired(now));
  }
  assert(!check.targetDue(start + 6000));  // Never command channel 15.
  assert(!check.expired(start + 5999));
  assert(check.expired(start + 6000));   // Five seconds after final activation.
  check.cancel();
  assert(!check.active() && !check.targetDue(start + 9000) && !check.expired(start + 9000));
}
int main() {
  completeRun(0);
  completeRun(UINT32_MAX - 700);  // Activation and hold span timer rollover.
  for (int count = 0; count <= 6; ++count) {
    TimedLeftCheck check;
    check.start(100);
    for (int i = 0; i < count; ++i) check.accepted(100 + i * 200);
    check.cancel();  // x or fault during any stage cannot later resume motion.
    assert(!check.targetDue(20000) && !check.expired(20000));
    check.start(30000);
    assert(check.nextId() == 9 && check.targetDue(30000));
  }
  TimedLeftCheck delayed;
  delayed.start(0);
  assert(delayed.targetDue(10000));
  delayed.accepted(10000);
  assert(!delayed.targetDue(10001));  // Delayed loop must not burst remaining outputs.
  assert(delayed.targetDue(10200));
  std::cout << "Timed left check: group scope, shared timeout, cancellation, restart, rollover passed\n";
}
