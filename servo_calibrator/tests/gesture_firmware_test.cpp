// Real gesture engine, handlers and loop with memory-only hardware mocks.
#define PHONE_INTEGRATION_NO_MAIN
#include "phone_integration_test.cpp"

void assertGestureBounds(const GestureMotion &g,const uint16_t previous[18],const AppCalibration &c) {
  for(unsigned j=0;j<18;++j) {
    assert(std::abs(int(g.position[j])-int(previous[j]))<=7);
    assert(g.position[j]>=c.joints[j].low+5 && g.position[j]<=c.joints[j].high-5);
  }
}
void assertPose(const GestureMotion &g,const AppCalibration &c,unsigned frame) {
  for(unsigned j=0;j<18;++j)
    assert(g.position[j]==int(c.joints[j].center)+c.joints[j].direction*GesturePoseData::riseFrames[frame].offsets[j]);
}
void gestureEngineTests() {
  const auto c=fixture();assert(GestureMotion::helloPlan(c) && GestureMotion::crouchPlan(c));
  // Preflight checks actual saved limits, including neutral joints, before any
  // actuator write. It covers both wave extrema and every generated rise frame.
  for(unsigned joint=0;joint<18;++joint) {
    auto bad=c;bad.joints[joint].low=bad.joints[joint].center-4;sealApp(bad);
    assert(!GestureMotion::helloPlan(bad) && !GestureMotion::crouchPlan(bad));
    bad=c;bad.joints[joint].flags=14;sealApp(bad);
    assert(!GestureMotion::helloPlan(bad) && !GestureMotion::crouchPlan(bad));
  }
  auto bad=c;bad.count=15;sealApp(bad);assert(!GestureMotion::helloPlan(bad));
  bad=c;bad.joints[10].low=161;sealApp(bad);assert(!GestureMotion::helloPlan(bad));
  bad.joints[10].low=160;sealApp(bad);assert(GestureMotion::helloPlan(bad));
  bad=c;bad.joints[9].high=459;sealApp(bad);assert(!GestureMotion::helloPlan(bad));
  bad.joints[9].high=460;sealApp(bad);assert(GestureMotion::helloPlan(bad));
  bad=c;bad.joints[9].low=351;sealApp(bad);assert(!GestureMotion::helloPlan(bad));
  bad.joints[9].low=350;sealApp(bad);assert(GestureMotion::helloPlan(bad));
  bad=c;bad.joints[1].high=392;sealApp(bad);assert(!GestureMotion::crouchPlan(bad));
  GestureMotion g;
  assert(!g.startHello(c,0,0) && !g.startCrouch(c,0,0,true));
  assert(g.startHello(c,0,1));assert(!g.startCrouch(c,0,2,true));
  assert(GesturePoseData::helloThighTicks==95 && GesturePoseData::helloHipTicks==50 && GesturePoseData::helloWaves==3);
  std::vector<int> waveEnds;unsigned priorPhase=g.phase,raisedHoldFrames=0;bool sawLower=false;uint32_t completedAt=0;
  for(uint32_t now=20;g.active();now+=20) {
    uint16_t previous[18];memcpy(previous,g.position,sizeof(previous));
    const bool changed=g.update(now);assertGestureBounds(g,previous,c);
    for(unsigned j=0;j<18;++j) if(j!=9 && j!=10) assert(g.position[j]==c.joints[j].center);
    if(priorPhase==GestureMotion::Hold) {
      ++raisedHoldFrames;assert(!changed && memcmp(previous,g.position,sizeof(previous))==0);
      assert(g.position[10]==165 && g.position[9]==405 && now<=1000);
    }
    if(g.phase==GestureMotion::Hold) assert(!g.moving() && !g.held() && !g.holdRequested);
    if(g.position[9]!=405) assert(g.position[10]==165 && now>1000);
    if(g.position[9]!=previous[9] && (g.position[9]==355 || g.position[9]==455)) waveEnds.push_back(g.position[9]);
    if(g.phase==GestureMotion::Lower || priorPhase==GestureMotion::Lower) {
      assert(g.position[9]==c.joints[9].center);
      if(priorPhase!=GestureMotion::Lower) assert(g.position[10]==165);
      sawLower=true;
    }
    priorPhase=g.phase;completedAt=now;assert(now<=5000);
  }
  assert((waveEnds==std::vector<int>{355,455,355,455,355,455}));
  assert(raisedHoldFrames==20 && completedAt==5000);
  assert(sawLower && g.holdReady && !g.id && !g.held());
  assertPose(g,c,0);
  // Every partial ascent returns by exact reverse table indices; no new rise
  // frame is emitted after release, and wrong IDs cannot finish or refresh it.
  for(unsigned releaseFrame=0;releaseFrame<GesturePoseData::riseCount;++releaseFrame) {
    g.stop();uint32_t now=100;assert(g.startCrouch(c,now,7,true));
    for(unsigned f=1;f<=releaseFrame;++f) { now+=20;assert(g.refreshHold(7,now));g.update(now);assertPose(g,c,f); }
    assert(!g.finishHold(6) && !g.refreshHold(6,now));assert(g.holdRequested);
    assert(g.finishHold(7) && !g.refreshHold(7,now));
    for(unsigned f=releaseFrame;g.active();) {
      const uint16_t prior=g.position[1];now+=20;g.update(now);if(f)--f;assertPose(g,c,f);
      assert(g.position[1]<=prior);assert(now<4000);
    }
    assert(g.holdReady && !g.holdRequested);
  }
  // Repetition has no artificial endpoint dwell; release while descending
  // continues that path and never starts another ascent.
  g.stop();uint32_t now=0;assert(g.startCrouch(c,now,8,true));
  for(unsigned t=1;t<=135;++t) {
    now+=20;assert(g.refreshHold(8,now));uint16_t previous[18];memcpy(previous,g.position,sizeof(previous));g.update(now);
    const unsigned phase=t%100,frame=phase<=50?phase:100-phase;assertPose(g,c,frame);assertGestureBounds(g,previous,c);
  }
  for(unsigned t=136;t<=165;++t) { now+=20;g.refreshHold(8,now);g.update(now); }
  assert(g.finishHold(8));
  for(unsigned f=35;g.active();) { now+=20;g.update(now);if(f)--f;assertPose(g,c,f); }
  assert(g.holdReady);
  // The new finite Hello pause must not turn Crouch's optional endpoint hold
  // into a timed transition. It still stays fixed until release or expiry.
  g.stop();now=0;assert(g.startCrouch(c,now,8,false));
  for(unsigned f=1;f<GesturePoseData::riseCount;++f) { now+=20;g.refreshHold(8,now);g.update(now);assertPose(g,c,f); }
  assert(g.phase==GestureMotion::Hold);
  for(unsigned t=0;t<60;++t) { now+=20;g.refreshHold(8,now);assert(!g.update(now));assert(g.phase==GestureMotion::Hold);assertPose(g,c,50); }
  assert(g.finishHold(8));
  for(unsigned f=50;g.active();) { now+=20;g.update(now);if(f)--f;assertPose(g,c,f); }
  assert(g.holdReady);
  // Deadline is exact and late refresh cannot revive the held request.
  g.stop();assert(g.startCrouch(c,100,9,true));g.update(120);
  assert(g.refreshHold(9,1099));g.expireHold(2098);assert(g.holdRequested);
  assert(!g.refreshHold(9,2099) && !g.holdRequested);g.update(2099);assert(!g.active());
  // A delayed scheduler emits one bounded frame, never catches up. A stall
  // beyond the phase watchdog ends the engine for the firmware to release.
  g.stop();assert(g.startHello(c,0,10));uint16_t before[18];memcpy(before,g.position,sizeof(before));g.update(1000);assertGestureBounds(g,before,c);
  g.update(12000);assert(!g.active() && g.timedOut && !g.holdReady);
  g.stop();assert(g.startHello(c,0,10));for(uint32_t now=20;now<=600;now+=20) g.update(now);
  assert(g.phase==GestureMotion::Hold);g.update(12600);assert(!g.active() && g.timedOut && !g.holdReady);
  g.stop();assert(g.startCrouch(c,0xfffffff0U,11,true));assert(g.refreshHold(11,4));g.update(4);assert(g.active());
  g.finishHold(11);g.update(24);assert(!g.active() && g.holdReady);
}
void gestureTick(const String &token,const char *heldId=nullptr) {
  fakeNow+=20;request("/api/phone/beat",token,"",0,"0","3","1",200,nullptr,false,heldId);loop();
}
void finishGesture(const String &token) {
  unsigned frames=0;while(gesture.active() && frames++<300) gestureTick(token);
  assert(!gesture.active() && motion.standActive && motion.armed && !cycle.active() && !offConfirmed);
}
void gestureProtocolTests() {
  const auto original=data;const auto saved=Preferences::values;const auto writes=Preferences::writes;
  auto token=claim();request("/api/phone/action",token,"hello",1);
  assert(gesture.active() && gesture.type==GestureMotion::Hello && !cycle.active() && !motion.standActive);
  assert(!offConfirmed && !gesture.held() && !gesture.holdRequested);
  const auto startedId=gesture.id;
  request("/api/phone/action",token,"crouch",2,"0","3","1",409);
  request("/api/phone/action",token,"hold",3,"0","3","1",409,"2");assert(gesture.id==startedId);
  serialCommand("100 usb_stop");assert(gesture.active() && phoneControl.claimed());
  const auto heartbeat=motion.lastBeat;serialCommand("101 beat");assert(motion.lastBeat==heartbeat);
  selected=10;gestureTick(token);
  serialCommand("102 status");
  assert(Serial.output.find("\"current\":"+std::to_string(gesture.position[10]))!=std::string::npos);
  assert(Serial.output.find("\"target\":165")!=std::string::npos);
  assert(Serial.output.find("\"gesture_type\":\"hello\"")!=std::string::npos);
  assert(Serial.output.find("\"gesture_pose_version\":2")!=std::string::npos);
  assert(Serial.output.find("\"cycle_active\":false")!=std::string::npos);
  finishGesture(token);selected=0;
  request("/api/phone/action",token,"crouch",4);
  assert(gesture.held() && gesture.holdRequested && !cycle.active() && !motion.standActive);
  for(unsigned i=0;i<125;++i) gestureTick(token,"4");
  assert(gesture.active() && gesture.holdRequested);
  request("/api/phone/action",token,"finish",5,"0","3","1",200,nullptr,false,"3");assert(gesture.holdRequested);
  request("/api/phone/action",token,"finish",6,"0","3","1",200,nullptr,false,"4");assert(!gesture.holdRequested);
  request("/api/phone/beat",token,"",0,"0","3","1",200,nullptr,false,"4");assert(!gesture.holdRequested);
  finishGesture(token);
  // Finish consumes its sequence even before the matching start arrives.
  request("/api/phone/action",token,"finish",8,"0","3","1",200,nullptr,false,"7");
  request("/api/phone/action",token,"crouch",7,"0","3","1",403);assert(!gesture.active());
  request("/api/phone/action",token,"crouch",9);
  for(unsigned i=0;i<20;++i) gestureTick(token,"9");
  for(unsigned i=0;i<50;++i) gestureTick(token,"8");
  assert(!gesture.holdRequested);finishGesture(token);stop();assert(!gesture.active());
  token=claim();request("/api/phone/action",token,"crouch",1);gestureTick(token,"1");
  serialCommand("103 stop");assertOff();assert(!gesture.active() && !phoneControl.claimed());
  request("/api/phone/action",token,"hello",2,"0","3","1",403);
  token=claim();request("/api/phone/action",token,"hello",1);fakeNow+=1500;loop();assertOff();assert(!gesture.active());
  // A stalled engine with a live session still hits the gesture watchdog.
  token=claim();request("/api/phone/action",token,"hello",1);
  for(unsigned i=0;i<30;++i) { fakeNow+=400;request("/api/phone/beat",token); }
  loop();assertOff();assert(!gesture.active());stop();
  // Preflight rejection has no PWM side effects and never edits calibration.
  token=claim();data.joints[10].low=191;sealApp(data);const auto pwmCount=pwmWrites.size();
  request("/api/phone/action",token,"hello",1,"0","3","1",409);assert(pwmWrites.size()==pwmCount);assertOff();data=original;stop();
  token=claim();Adafruit_PWMServoDriver::failWrite=true;request("/api/phone/action",token,"crouch",1);
  assert(faulted && !gesture.active() && !phoneControl.claimed());assertOff();Adafruit_PWMServoDriver::failWrite=false;faulted=false;
  assert(memcmp(&data,&original,sizeof(data))==0 && Preferences::values==saved && Preferences::writes==writes);
}
int main() {
  gestureEngineTests();const auto initial=fixture();Preferences seed;seed.begin("hexacalapp",false);seed.putBytes("table",&initial,sizeof(initial));
  setup();assertOff();serialTelemetryBudgetTests();gestureProtocolTests();
  puts("Gestures: exact planted-foot repeat/reverse, every partial release, smooth bounded LF wave, saved-limit preflight, exclusive execution, exact IDs/replay, deadlines, Stop/USB ownership, fault shutdown, telemetry and calibration invariance passed");
}
