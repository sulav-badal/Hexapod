#include <cassert>
#include <cstdint>
#include <cstdio>
#include "../../firmware/HexapodCalibrator/PhoneControl.h"

namespace {
constexpr char owner[] = "0123456789abcdef0123456789abcdef";
constexpr char other[] = "fedcba9876543210fedcba9876543210";

void claimValidation() {
  PhoneControl p;
  assert(!p.claimed());
  assert(!p.matches(owner));
  assert(!p.matches(nullptr));
  assert(!p.beat(owner, 0));
  assert(!p.command(owner, 1, 0));
  const char *invalid[] = {nullptr, "", "0123", "0123456789abcdef0123456789abcde",
      "0123456789abcdef0123456789abcdef0", "0123456789abcdef0123456789abcdeg",
      "0123456789abcdef0123456789abcdeF", "0123456789abcdef0123456789abcde "};
  for (const char *token : invalid) {
    assert(!p.claim(token, 100, true, false, false));
    assert(!p.claimed());
  }
  // Every unsafe combination is refused without installing ownership.
  for (int off=0; off<2; ++off) for (int armed=0; armed<2; ++armed)
    for (int fault=0; fault<2; ++fault) {
      if (off && !armed && !fault) continue;
      assert(!p.claim(owner, 100, off, armed, fault));
      assert(!p.claimed());
    }
  assert(p.claim(owner, 100, true, false, false));
  assert(p.claimed());
  assert(p.matches(owner));
  assert(!p.matches(other));
  assert(!p.claim(other, 101, true, false, false));
  assert(p.lastBeat()==100);
  assert(p.matches(owner));
}

void rejectedRequestsCannotExtendLease() {
  PhoneControl p;
  assert(p.claim(owner, 100, true, false, false));
  assert(p.command(owner, 5, 200));
  for (uint32_t now=201; now<1700; ++now) {
    assert(!p.beat(other, now));
    assert(!p.command(other, now, now));
    assert(!p.command(owner, 0, now));
    assert(!p.command(owner, 5, now));
    assert(!p.command(owner, 4, now));
    assert(p.lastBeat()==200);
    assert(!p.expire(now));
  }
  // A late heartbeat cannot resurrect an expired lease, even before the loop
  // calls expire(). The same rule protects a queued drive request.
  assert(!p.beat(owner, 1700));
  assert(!p.command(owner, 6, 1700));
  assert(p.lastBeat()==200);
  assert(p.expire(1700));
  assert(!p.claimed());
  assert(!p.expire(1701));
}

void heartbeatAndCommandsRenewCorrectly() {
  PhoneControl p;
  assert(p.claim(owner, 0, true, false, false));
  for (uint32_t now=400; now<=40000; now+=400) {
    assert(!p.expire(now));
    assert(p.beat(owner, now));
    assert(p.lastBeat()==now);
  }
  assert(p.command(owner, 1, 40300));
  assert(p.command(owner, 3, 40700)); // Loss of sequence 2 is fine.
  assert(!p.command(owner, 2, 40800)); // Out-of-order start cannot follow stop.
  assert(!p.command(owner, 3, 40800));
  assert(p.lastBeat()==40700);
  assert(!p.expire(42199));
  assert(p.expire(42200));
}

void stopInvalidatesQueuedStarts() {
  PhoneControl p;
  assert(p.claim(owner, 20, true, false, false));
  assert(p.command(owner, 3, 30));
  p.revoke(); // The transport revokes ownership on any accepted Stop.
  assert(!p.claimed());
  assert(!p.matches(owner));
  assert(!p.command(owner, 4, 31));
  assert(!p.beat(owner, 31));
  assert(p.claim(other, 40, true, false, false));
  assert(!p.command(owner, 100, 41));
  assert(!p.beat(owner, 42));
  assert(p.lastBeat()==40);
  assert(p.command(other, 1, 43)); // New owner has its own sequence.
  p.revoke();
  p.revoke();
  assert(!p.claimed());
}

void monotonicSequenceDoesNotWrap() {
  PhoneControl p;
  assert(p.claim(owner, 10, true, false, false));
  assert(p.command(owner, UINT32_MAX-1, 20));
  assert(p.command(owner, UINT32_MAX, 30));
  assert(!p.command(owner, 0, 40));
  assert(!p.command(owner, 1, 40));
  assert(!p.command(owner, UINT32_MAX, 40));
  assert(p.lastBeat()==30);
  assert(p.beat(owner, 50)); // Heartbeats are independent of action sequence.
}

void millisWraparound() {
  // Exercise expiry immediately before, at, and after uint32 millis rollover.
  const uint32_t starts[] = {0, 1, UINT32_MAX-2000, UINT32_MAX-1499,
      UINT32_MAX-1498, UINT32_MAX-700, UINT32_MAX};
  for (uint32_t start : starts) {
    PhoneControl p;
    assert(p.claim(owner, start, true, false, false));
    assert(!p.expire(uint32_t(start+1499)));
    assert(!p.command(owner, 1, uint32_t(start+1500)));
    assert(!p.beat(owner, uint32_t(start+1500)));
    assert(p.expire(uint32_t(start+1500)));

    assert(p.claim(other, start, true, false, false));
    assert(p.beat(other, uint32_t(start+1499)));
    assert(!p.expire(uint32_t(start+2998)));
    assert(p.expire(uint32_t(start+2999)));
  }
}

void sessionsDoNotShareState() {
  PhoneControl a, b;
  assert(a.claim(owner, 10, true, false, false));
  assert(b.claim(other, 20, true, false, false));
  assert(!a.command(other, 1, 30));
  assert(!b.command(owner, 1, 30));
  assert(a.command(owner, 1, 30));
  assert(b.command(other, 1, 30));
  a.revoke();
  assert(b.claimed());
  assert(b.command(other, 2, 40));
}
} // namespace

int main() {
  claimValidation();
  rejectedRequestsCannotExtendLease();
  heartbeatAndCommandsRenewCorrectly();
  stopInvalidatesQueuedStarts();
  monotonicSequenceDoesNotWrap();
  millisWraparound();
  sessionsDoNotShareState();
  std::puts("Phone ownership, replay, expiry and rollover checks passed");
}
