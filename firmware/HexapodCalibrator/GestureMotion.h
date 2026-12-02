#pragma once
#include <stdint.h>
#include <string.h>
#include "AppCalibration.h"
#include "GesturePoseData.h"

// Separate phone gestures: no calibration writes and no walking state.
// Every update emits at most one preflighted 20-ms frame, even after a delay.
class GestureMotion {
 public:
  enum Type : uint8_t { None, Hello, Crouch };
  enum Phase : uint8_t { Off, Lift, Wave, Lower, Rise, Hold, Return };
  static constexpr uint32_t intervalMs=20, holdRefreshMs=1000, watchdogMs=12000;
  static constexpr uint16_t maxTicks=7, margin=5;
  Type type=None;
  Phase phase=Off;
  uint16_t position[18]={};
  uint32_t id=0, lastHoldBeat=0, lastStep=0;
  bool holdRequested=false, holdReady=false, timedOut=false;

  bool active() const { return phase!=Off; }
  bool held() const { return active() && type==Crouch; }
  bool moving() const { return active() && phase!=Hold; }
  const char *typeName() const { return type==Hello?"hello":type==Crouch?"crouch":"none"; }
  const char *name() const {
    switch(phase) {
      case Lift:return "lift"; case Wave:return "wave"; case Lower:return "lower";
      case Rise:return "rise"; case Hold:return "hold"; case Return:return "return";
      default:return "off";
    }
  }
  uint16_t target(uint8_t joint) const {
    if(type==Crouch) return phase==Rise?pose(joint,GesturePoseData::riseCount-1):phase==Return?neutral_[joint]:position[joint];
    return active()?destination_[joint]:position[joint];
  }
  static bool fits(const AppCalibration &c,uint8_t joint,int offset) {
    const auto &j=c.joints[joint];
    const int value=int(j.center)+int(j.direction)*offset;
    return permitted(j,value,true) && value>=int(j.low)+margin && value<=int(j.high)-margin;
  }
  static bool ready(const AppCalibration &c) {
    if(c.count!=18 || !standingReady(c)) return false;
    for(uint8_t j=0;j<18;++j) if(!fits(c,j,0)) return false;
    return true;
  }
  static bool helloPlan(const AppCalibration &c) {
    const uint8_t hip=GesturePoseData::helloLeg*3;
    return ready(c) && fits(c,hip+1,GesturePoseData::helloThighTicks) &&
      fits(c,hip,GesturePoseData::helloHipTicks) && fits(c,hip,-GesturePoseData::helloHipTicks);
  }
  static bool crouchPlan(const AppCalibration &c) {
    if(!ready(c) || GesturePoseData::intervalMs!=intervalMs || GesturePoseData::riseCount<2) return false;
    for(uint16_t f=0;f<GesturePoseData::riseCount;++f) for(uint8_t j=0;j<18;++j) {
      const int value=GesturePoseData::riseFrames[f].offsets[j];
      if(!fits(c,j,value) || (!f && value)) return false;
      if(f) {
        const int delta=value-GesturePoseData::riseFrames[f-1].offsets[j];
        if(delta>maxTicks || delta<-int(maxTicks)) return false;
      }
    }
    return true;
  }
  bool startHello(const AppCalibration &c,uint32_t now,uint32_t startId) {
    if(active() || !startId || !helloPlan(c)) return false;
    begin(c,now,startId,Hello); helloStage_=0; prepareHello(now); return true;
  }
  bool startCrouch(const AppCalibration &c,uint32_t now,uint32_t startId,bool repeat=false) {
    if(active() || !startId || !crouchPlan(c)) return false;
    begin(c,now,startId,Crouch); holdRequested=true; repeat_=repeat; frame_=0; phase=Rise; return true;
  }
  void expireHold(uint32_t now) {
    if(held() && holdRequested && uint32_t(now-lastHoldBeat)>=holdRefreshMs) holdRequested=false;
  }
  bool refreshHold(uint32_t heldId,uint32_t now) {
    expireHold(now);
    if(!held() || !holdRequested || !heldId || heldId!=id) return false;
    lastHoldBeat=now; return true;
  }
  bool finishHold(uint32_t heldId) {
    if(!held() || !heldId || heldId!=id) return false;
    holdRequested=false; return true;
  }
  void stop() {
    type=None; phase=Off; id=0; holdRequested=holdReady=timedOut=false;
    repeat_=false; frame_=0;
  }
  bool update(uint32_t now) {
    if(!active()) return false;
    expireHold(now);
    if(type==Crouch && !holdRequested && phase!=Return) { phase=Return; phaseStarted_=now; }
    if((phase!=Hold || type==Hello) && uint32_t(now-phaseStarted_)>=watchdogMs) {
      stop(); timedOut=true; return false;
    }
    if((phase==Hold && type==Crouch) || uint32_t(now-lastStep)<intervalMs) return false;
    lastStep=now;
    uint16_t previous[18]; memcpy(previous,position,sizeof(position));
    if(type==Crouch) {
      if(phase==Rise) {
        if(frame_+1<GesturePoseData::riseCount) ++frame_;
        if(frame_+1==GesturePoseData::riseCount) { phase=repeat_?Return:Hold; phaseStarted_=now; }
      } else if(phase==Return) {
        if(frame_) --frame_;
      }
      for(uint8_t j=0;j<18;++j) position[j]=pose(j,frame_);
      if(phase==Return && !frame_) {
        if(holdRequested && repeat_) { phase=Rise; phaseStarted_=now; }
        else complete();
      }
    } else {
      ++step_;
      const int64_t n=steps_,t=step_;
      const int64_t numerator=t*t*(3*n-2*t),denominator=n*n*n;
      for(uint8_t j=0;j<18;++j) {
        const int64_t delta=int(destination_[j])-int(origin_[j]);
        const int64_t product=delta*numerator;
        position[j]=uint16_t(int(origin_[j])+(product>=0?(product+denominator/2)/denominator:(product-denominator/2)/denominator));
      }
      if(step_==steps_) {
        if(++helloStage_==helloCenterStage_+2) complete(); else prepareHello(now);
      }
    }
    return memcmp(previous,position,sizeof(position))!=0;
  }

 private:
  uint16_t neutral_[18]={},origin_[18]={},destination_[18]={};
  int8_t direction_[18]={};
  uint16_t frame_=0,step_=0,steps_=0;
  static constexpr uint8_t helloCenterStage_=2+2*GesturePoseData::helloWaves;
  uint8_t helloStage_=0;
  bool repeat_=false;
  uint32_t phaseStarted_=0;
  uint16_t pose(uint8_t joint,uint16_t frame) const {
    return uint16_t(int(neutral_[joint])+int(direction_[joint])*GesturePoseData::riseFrames[frame].offsets[joint]);
  }
  void begin(const AppCalibration &c,uint32_t now,uint32_t startId,Type kind) {
    stop(); type=kind; id=startId; lastStep=lastHoldBeat=phaseStarted_=now;
    for(uint8_t j=0;j<18;++j) { neutral_[j]=position[j]=c.joints[j].center; direction_[j]=c.joints[j].direction; }
  }
  void prepareHello(uint32_t now) {
    memcpy(origin_,position,sizeof(position)); memcpy(destination_,neutral_,sizeof(neutral_));
    const uint8_t hip=GesturePoseData::helloLeg*3,thigh=hip+1;
    if(helloStage_<=helloCenterStage_) destination_[thigh]=uint16_t(int(neutral_[thigh])+direction_[thigh]*GesturePoseData::helloThighTicks);
    if(helloStage_>=2 && helloStage_<helloCenterStage_)
      destination_[hip]=uint16_t(int(neutral_[hip])+direction_[hip]*(helloStage_%2?-GesturePoseData::helloHipTicks:GesturePoseData::helloHipTicks));
    phase=helloStage_==0?Lift:helloStage_==1?Hold:helloStage_==helloCenterStage_+1?Lower:Wave;
    // Lift 600 ms, raised pause 400 ms, three broad waves (500 ms per
    // endpoint), hip center 400 ms, then lower 600 ms: five seconds total.
    steps_=phase==Wave?(helloStage_==helloCenterStage_?20:25):phase==Hold?20:30;
    step_=0; phaseStarted_=now;
    // A smoothstep derivative peaks at 1.5; round conservatively so every
    // integer command remains bounded even if gesture amplitudes change.
    for(uint8_t j=0;j<18;++j) {
      const int delta=int(destination_[j])-int(origin_[j]);
      const unsigned distance=unsigned(delta<0?-delta:delta);
      const unsigned needed=(3*distance+2*(maxTicks-1)-1)/(2*(maxTicks-1));
      if(needed>steps_) steps_=uint16_t(needed);
    }
  }
  void complete() {
    type=None; phase=Off; id=0; holdRequested=false; holdReady=true;
  }
};
