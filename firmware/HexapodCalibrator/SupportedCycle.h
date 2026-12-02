#pragma once
#include "AppCalibration.h"
#include "ForwardPreviewData.h"
#include "SixForwardPreviewData.h"
#include "OverlapForwardPreviewData.h"
#include "TurnPreviewData.h"
#include "CoordinatedPreviewData.h"

// Commissioning motion only: pulse offsets are not measured joint angles or IK.
// The body must be supported. A first engagement establishes known neutral.
class SupportedCycle {
 public:
  enum Phase : uint8_t { Off, Neutral, Bend, Crouch, Return, Finish, Swing, Lower, WeightShift, Advance };
  static constexpr uint16_t thighTicks = 30, kneeTicks = 15, margin = 5;
  static constexpr uint16_t steps = 80;
  static constexpr uint32_t intervalMs = 50, pauseMs = 2000, timeoutMs = 24000;
  static constexpr uint16_t largeThighTicks = 60, largeSteps = 120;
  static constexpr uint16_t frontThighTicks = 70;
  static constexpr uint32_t largePauseMs = 5000, largeTimeoutMs = 32000;
  Phase phase = Off;
  uint8_t count = 0;
  int8_t leg = -1; // -1 = all legs; otherwise only this leg bends.
  bool large = false;
  bool stepping = false, quick = false;
  bool sequence = false;
  bool forward = false;
  bool frontLift = false;
  uint8_t repeatTotal = 0;
  uint32_t repeatIndex = 0;
  static constexpr uint32_t holdRefreshMs = 1000;
  bool continuous = false, holdRequested = false;
  uint32_t holdId = 0, lastHoldBeat = 0;
  bool holdReady = false;
  int8_t turnDirection = 0;
  bool turnHold = false;
  bool cycleDrive = false, driveHold = false;
  uint8_t drivePace = 0, driveGait = 0;
  uint16_t forwardFrame = 0;
  uint16_t repeatResume = 0, repeatEnd = 0;
  int8_t forwardDirections[18] = {};
  // Release freezes body advancement, lands the airborne pair, then repositions
  // each pair with its feet raised. No planted-joint interpolation to neutral.
  bool recovering = false, recoveryDone = false;
  uint16_t recoverySource = 0, recoveryStep = 0, recoverySteps = 0;
  int8_t recoveryStage = -1;
  uint16_t recoveryFrom[18] = {}, recoveryTo[18] = {};
  uint32_t recoveryStarted = 0;
  static constexpr uint16_t recoveryMaxTicks = 7;
  static constexpr uint32_t recoveryTimeoutMs = 12000;
  static constexpr uint8_t sequenceOrder[5] = {0,4,1,3,2};
  uint16_t sequencePoints[17][18] = {};
  uint8_t sequenceDest = 0;
  static constexpr uint16_t hipTicks = 30;
  uint16_t waypoints[5][18] = {};
  uint16_t step = 0, position[18] = {}, center[18] = {}, bent[18] = {};
  uint32_t started = 0, phaseStarted = 0, lastStep = 0;
  bool timedOut = false;

  void resetDrive() {
    cycleDrive=false; drivePace=0; driveGait=0; driveHold=false; repeatResume=repeatEnd=0;
    continuous=holdRequested=false; holdId=lastHoldBeat=0;
    recovering=recoveryDone=false; recoverySource=recoveryStep=recoverySteps=0;
    recoveryStage=-1; recoveryStarted=0;
  }
  uint32_t frameInterval() const {
    if (driveGait==2) return CoordinatedPreviewData::frameIntervalMs;
    if (!cycleDrive) return intervalMs;
    return drivePace>=2 ? 20 : drivePace==1 ? 40 : intervalMs;
  }
  bool active() const { return phase != Off; }
  bool holdActive() const { return active() && continuous; }
  void expireHold(uint32_t now) {
    // An expired press requests the same controlled settling as finger release.
    // The independent ownership lease still disables outputs on connection loss.
    if (holdActive() && holdRequested && uint32_t(now-lastHoldBeat)>=holdRefreshMs) holdRequested=false;
  }
  bool refreshHold(uint32_t id, uint32_t now) {
    expireHold(now);
    if (!holdActive() || !holdRequested || !id || id!=holdId) return false;
    lastHoldBeat=now; return true;
  }
  bool finishHold(uint32_t id) {
    if (!holdActive() || !id || id!=holdId) return false;
    holdRequested=false; return true;
  }
  bool moving() const { return phase == Bend || phase == Return || phase == Swing || phase == Lower || phase == WeightShift || phase == Advance; }
  const char *name() const {
    switch (phase) {
      case Neutral: return "neutral";
      case Bend: return stepping || sequence || forward ? "lift" : "bend";
      case WeightShift: return "weight_shift";
      case Advance: return "advance";
      case Swing: return "swing";
      case Lower: return "lower";
      case Crouch: return "crouch";
      case Return: return "return";
      case Finish: return "finish";
      default: return "off";
    }
  }
  static bool plan(const AppCalibration &c, uint16_t out[18], int selectedLeg = -1, bool larger = false) {
    if (!validApp(c) || selectedLeg < -1 || selectedLeg >= c.count/3 || (larger && selectedLeg<0)) return false;
    for (uint8_t i=0;i<c.count;++i) {
      const auto &j=c.joints[i];
      if (j.flags!=15 || !j.direction) return false;
      int v=j.center;
      const bool bends=selectedLeg==-1 || i/3==selectedLeg;
      if (bends && i%3==1) v+=(larger?largeThighTicks:thighTicks)*j.direction; // Positive semantic direction = thigh up.
      if (bends && i%3==2) v+=kneeTicks*j.direction;  // Positive semantic direction = foot inward.
      if (!permitted(j,v,true)) return false;
      // No automatic clamping: refuse a whole plan that cannot fit its margin.
      if (bends && i%3 && (v<int(j.low)+margin || v>int(j.high)-margin)) return false;
      out[i]=v;
    }
    return true;
  }
  bool start(const AppCalibration &c, uint32_t now, int selectedLeg = -1, bool larger = false) {
    uint16_t candidate[18] = {};
    if (active() || !plan(c,candidate,selectedLeg,larger)) return false;
    count=c.count; leg=selectedLeg; large=larger; stepping=quick=sequence=forward=frontLift=false;
    for(uint8_t i=0;i<18;++i) position[i]=center[i]=bent[i]=0;
    for(uint8_t i=0;i<count;++i) {
      position[i]=center[i]=c.joints[i].center; bent[i]=candidate[i];
    }
    repeatTotal=repeatIndex=0; holdReady=false; turnDirection=0; turnHold=false; resetDrive();
    phase=Neutral; step=0; started=phaseStarted=lastStep=now; timedOut=false;
    return true;
  }
  // Isolate thigh lift: RF/LF thighs move; every knee and other joint stays neutral.
  static bool frontLiftPlan(const AppCalibration &c, uint16_t out[18]) {
    if (!validApp(c)) return false;
    for (uint8_t i=0;i<c.count;++i) {
      const auto &j=c.joints[i];
      if (j.flags!=15 || (j.direction!=1 && j.direction!=-1)) return false;
      const bool lifts=i==1 || i==10;
      const int v=int(j.center)+(lifts?frontThighTicks*j.direction:0);
      if (!permitted(j,v,true) || (lifts && (v<int(j.low)+margin || v>int(j.high)-margin))) return false;
      out[i]=v;
    }
    return true;
  }
  bool startFrontLift(const AppCalibration &c, uint32_t now) {
    uint16_t candidate[18]={};
    if (active() || !frontLiftPlan(c,candidate)) return false;
    count=c.count; leg=-1; large=stepping=quick=sequence=forward=false; frontLift=true;
    for (uint8_t i=0;i<18;++i) position[i]=center[i]=bent[i]=0;
    for (uint8_t i=0;i<count;++i) {
      position[i]=center[i]=c.joints[i].center; bent[i]=candidate[i];
    }
    repeatTotal=repeatIndex=0; holdReady=false; turnDirection=0; turnHold=false; resetDrive();
    phase=Neutral; step=0; started=phaseStarted=lastStep=now; timedOut=false;
    return true;
  }
  // Unloaded joint-space stroke only; this is not a weight-bearing gait or IK.
  static bool stepPlan(const AppCalibration &c, uint16_t out[5][18], int selectedLeg) {
    if (selectedLeg<0 || !plan(c,out[1],selectedLeg,true)) return false;
    const uint8_t hip=selectedLeg*3;
    const auto &j=c.joints[hip];
    const int forward=j.center+hipTicks*j.direction;
    if (!permitted(j,forward,true) || forward<int(j.low)+margin || forward>int(j.high)-margin) return false;
    for(uint8_t i=0;i<c.count;++i) {
      out[0][i]=out[3][i]=out[4][i]=c.joints[i].center;
      out[2][i]=out[1][i];
    }
    out[2][hip]=out[3][hip]=forward;
    return true;
  }
  bool startStep(const AppCalibration &c, uint32_t now, int selectedLeg, bool quicker) {
    if (active() || !stepPlan(c,waypoints,selectedLeg)) return false;
    if (!start(c,now,selectedLeg,true)) return false;
    stepping=true; quick=quicker; large=false;
    return true;
  }
  // Finite unloaded rehearsal. Feet must stay clear: this plan has no body
  // shift, contact sensing or support-polygon guarantee for floor walking.
  static bool sequencePlan(const AppCalibration &c, uint16_t out[17][18]) {
    if (c.count!=15 || !validApp(c)) return false;
    for(uint8_t p=0;p<17;++p) for(uint8_t i=0;i<18;++i) out[p][i]=0;
    for(uint8_t i=0;i<c.count;++i) out[0][i]=out[16][i]=c.joints[i].center;
    for(uint8_t l=0;l<5;++l) {
      uint16_t stroke[5][18]={};
      const uint8_t hip=sequenceOrder[l]*3;
      if (!stepPlan(c,stroke,sequenceOrder[l])) return false;
      for(uint8_t p=1;p<=3;++p) {
        const uint8_t dest=l*3+p;
        for(uint8_t i=0;i<c.count;++i) out[dest][i]=out[dest-1][i];
        for(uint8_t i=hip;i<hip+3;++i) out[dest][i]=stroke[p][i];
      }
    }
    return true;
  }
  bool startSequence(const AppCalibration &c, uint32_t now) {
    if (active() || !sequencePlan(c,sequencePoints)) return false;
    count=c.count; leg=-1; large=stepping=quick=forward=frontLift=false; sequence=true; sequenceDest=0;
    for(uint8_t i=0;i<18;++i) position[i]=center[i]=sequencePoints[0][i];
    repeatTotal=repeatIndex=0; holdReady=false; turnDirection=0; turnHold=false; resetDrive();
    phase=Neutral; step=0; started=phaseStarted=lastStep=now; timedOut=false;
    return true;
  }
  void sequencePhase() {
    if(sequenceDest==16) { phase=Return; leg=-1; }
    else {
      const uint8_t segment=(sequenceDest-1)%3;
      phase=segment==0?Bend:segment==1?Swing:Lower;
      leg=sequenceOrder[(sequenceDest-1)/3];
    }
  }
  bool updateSequence(uint32_t now) {
    if (!moving()) {
      if (uint32_t(now-phaseStarted)<1000) return false;
      if (phase==Finish) { stop(); return false; }
      sequenceDest=1; sequencePhase(); step=0; lastStep=now; return false;
    }
    if(uint32_t(now-lastStep)<intervalMs) return false;
    lastStep=now; ++step;
    const int32_t n=sequenceDest==16?60:30, s=step;
    const int32_t numerator=s*s*(3*n-2*s), denominator=n*n*n;
    bool changed=false;
    for(uint8_t i=0;i<count;++i) {
      const int from=sequencePoints[sequenceDest-1][i], to=sequencePoints[sequenceDest][i];
      const int32_t delta=(to-from)*numerator;
      const uint16_t value=from+(delta>=0?(delta+denominator/2)/denominator:-((-delta+denominator/2)/denominator));
      changed|=value!=position[i]; position[i]=value;
    }
    if(step==n) {
      if(sequenceDest==16) { phase=Finish; leg=-1; }
      else { ++sequenceDest; sequencePhase(); }
      step=0; phaseStarted=lastStep=now;
    }
    return changed;
  }
  uint8_t waypoint() const {
    switch(phase) { case Bend:return 1; case Swing:return 2; case Lower:return 3;
      case Return:case Finish:return 4; default:return 0; }
  }
  static uint16_t forwardFrameCount(uint8_t n, uint8_t gait = 0) {
    return n==18 ? (gait==2 ? CoordinatedPreviewData::count(0) : gait==1 ? OverlapForwardPreviewData::count : SixForwardPreviewData::count) : ForwardPreviewData::count;
  }
  static const int16_t *forwardOffsets(uint8_t n, uint16_t f, uint8_t gait = 0) {
    return n==18 ? (gait==2 ? CoordinatedPreviewData::frame(0,f).offsets : gait==1 ? OverlapForwardPreviewData::frames[f].offsets : SixForwardPreviewData::frames[f].offsets) : ForwardPreviewData::frames[f].offsets;
  }
  // Validate the entire trajectory before engaging any joint. Never clamp.
  static bool forwardPlan(const AppCalibration &c, uint8_t gait = 0) {
    if (gait==2) return coordinatedPlan(c,0);
    if (gait>1 || (gait==1 && c.count!=18) || (c.count!=15 && c.count!=18) || !validApp(c)) return false;
    for (uint8_t i=0;i<c.count;++i) {
      const auto &j=c.joints[i];
      if (j.flags!=15 || (j.direction!=1 && j.direction!=-1)) return false;
      for (uint16_t f=0;f<forwardFrameCount(c.count,gait);++f) {
        const int v=int(j.center)+forwardOffsets(c.count,f,gait)[i]*j.direction;
        if (!permitted(j,v,true) || v<int(j.low)+margin || v>int(j.high)-margin) return false;
      }
    }
    return true;
  }
  bool startForward(const AppCalibration &c, uint32_t now, uint8_t gait = 0) {
    if (active() || !forwardPlan(c,gait)) return false;
    count=c.count; leg=-1; large=stepping=quick=sequence=frontLift=false; forward=true; forwardFrame=0;
    for(uint8_t i=0;i<18;++i) position[i]=center[i]=0;
    for(uint8_t i=0;i<count;++i) {
      position[i]=center[i]=c.joints[i].center; forwardDirections[i]=c.joints[i].direction;
    }
    repeatTotal=repeatIndex=0; holdReady=false; turnDirection=0; turnHold=false; resetDrive(); driveGait=gait;
    phase=Neutral; started=phaseStarted=lastStep=now; timedOut=false;
    return true;
  }
  static bool coordinatedOffsetsFit(const AppCalibration &c, const int16_t *offsets) {
    for (uint8_t i=0;i<18;++i) {
      const auto &j=c.joints[i];
      if (j.flags!=15 || (j.direction!=1 && j.direction!=-1)) return false;
      const int v=int(j.center)+offsets[i]*j.direction;
      if (!permitted(j,v,true) || v<int(j.low)+margin || v>int(j.high)-margin) return false;
    }
    return true;
  }
  static bool coordinatedPlan(const AppCalibration &c, int mode) {
    if (c.count!=18 || !validApp(c) || !CoordinatedPreviewData::validMode(mode)) return false;
    // Every possible release path is validated before motion. Interpolated
    // pulses stay between checked endpoints, so no clamping is necessary.
    for (uint16_t f=0;f<CoordinatedPreviewData::count(mode);++f) {
      if (!coordinatedOffsetsFit(c,CoordinatedPreviewData::frame(mode,f).offsets) ||
          !coordinatedOffsetsFit(c,CoordinatedPreviewData::landing(mode,f).offsets)) return false;
      for (uint8_t r=0;r<CoordinatedPreviewData::recoveryCount(mode,f);++r) {
        const auto target=CoordinatedPreviewData::recovery(mode,f,r);
        if (!coordinatedOffsetsFit(c,target.offsets)) return false;
      }
    }
    return true;
  }
  bool startCoordinated(const AppCalibration &c, uint32_t now, int mode, bool hold) {
    if (active() || !coordinatedPlan(c,mode)) return false;
    count=18; leg=-1; large=stepping=quick=sequence=frontLift=false;
    forward=true; forwardFrame=0; turnDirection=mode; turnHold=mode!=0 && hold;
    for (uint8_t i=0;i<18;++i) {
      position[i]=center[i]=c.joints[i].center; forwardDirections[i]=c.joints[i].direction;
    }
    repeatTotal=repeatIndex=0; holdReady=false; resetDrive(); driveGait=2;
    phase=Neutral; started=phaseStarted=lastStep=now; timedOut=false;
    return true;
  }
  uint16_t trajectoryFrameCount() const {
    return driveGait==2 ? CoordinatedPreviewData::count(turnDirection) : turnDirection ? TurnPreviewData::count : forwardFrameCount(count,driveGait);
  }
  const int16_t *trajectoryOffsets(uint16_t f) const {
    return driveGait==2 ? CoordinatedPreviewData::frame(turnDirection,f).offsets : turnDirection ? TurnPreviewData::frame(turnDirection,f).offsets : forwardOffsets(count,f,driveGait);
  }
  static bool turnPlan(const AppCalibration &c, int direction) {
    if (c.count!=18 || !TurnPreviewData::validMode(direction) || !validApp(c)) return false;
    for (uint8_t i=0;i<18;++i) {
      const auto &j=c.joints[i];
      if (j.flags!=15 || (j.direction!=1 && j.direction!=-1)) return false;
      for (uint16_t f=0;f<TurnPreviewData::count;++f) {
        const int v=int(j.center)+TurnPreviewData::frame(direction,f).offsets[i]*j.direction;
        if (!permitted(j,v,true) || v<int(j.low)+margin || v>int(j.high)-margin) return false;
      }
    }
    return true;
  }
  bool startTurn(const AppCalibration &c, uint32_t now, int direction, bool hold) {
    if (active() || !turnPlan(c,direction)) return false;
    count=18; leg=-1; large=stepping=quick=sequence=frontLift=false;
    forward=true; forwardFrame=0; turnDirection=direction; turnHold=hold;
    for (uint8_t i=0;i<18;++i) {
      position[i]=center[i]=c.joints[i].center; forwardDirections[i]=c.joints[i].direction;
    }
    repeatTotal=repeatIndex=0; holdReady=false; resetDrive();
    phase=Neutral; started=phaseStarted=lastStep=now; timedOut=false;
    return true;
  }
  bool startRepeat(const AppCalibration &c, uint32_t now, uint8_t cycles) {
    if (c.count!=18 || cycles<2 || cycles>5 || !startForward(c,now)) return false;
    repeatTotal=cycles; repeatIndex=1;
    prepareRepeatBounds();
    return true;
  }
  // Raw serial values are validated before conversion to small state fields.
  static bool validDriveArguments(long mode, long cycles, long pace, long hold, long gait = 0) {
    return (mode==0 || mode==1 || mode==-1 || mode==2 || mode==3 || mode==4) &&
      cycles>=1 && cycles<=5 && pace>=0 && pace<=3 && (hold==0 || hold==1) && (gait==0 || gait==1 || gait==2) && (gait!=1 || mode==0);
  }
  static bool drivePlan(const AppCalibration &c, long mode, long cycles, long pace, long hold, long gait = 0) {
    return c.count==18 && validDriveArguments(mode,cycles,pace,hold,gait) &&
      (gait==2 ? coordinatedPlan(c,int(mode)) : mode==0 ? forwardPlan(c,uint8_t(gait)) : turnPlan(c,int(mode)));
  }
  bool startDrive(const AppCalibration &c, uint32_t now, long mode, long cycles, long pace, long hold, long gait = 0) {
    if (active() || c.count!=18 || !validDriveArguments(mode,cycles,pace,hold,gait)) return false;
    // Each public start validates its complete plan once before taking a
    // calibration snapshot. Avoid repeating the coordinated recovery preflight.
    if (!(gait==2 ? startCoordinated(c,now,int(mode),hold==1) : mode==0 ? startForward(c,now,uint8_t(gait)) : startTurn(c,now,int(mode),hold==1))) return false;
    cycleDrive=true; drivePace=uint8_t(pace); driveHold=hold==1;
    repeatTotal=uint8_t(cycles); repeatIndex=1;
    prepareRepeatBounds();
    return true;
  }
  bool startHold(const AppCalibration &c, uint32_t now, uint32_t id, long mode, long pace, long gait = 0) {
    if (!id || !startDrive(c,now,mode,1,pace,1,gait)) return false;
    continuous=holdRequested=true; holdId=id; lastHoldBeat=now;
    repeatTotal=0; // Open-ended only while this exact press keeps refreshing.
    return true;
  }
  uint8_t forwardPhaseAt(uint16_t frame) const {
    return driveGait==2 ? CoordinatedPreviewData::frame(turnDirection,frame).phase : turnDirection ? TurnPreviewData::frame(turnDirection,frame).phase : count==18 ? (driveGait==1 ? OverlapForwardPreviewData::frames[frame].phase : SixForwardPreviewData::frames[frame].phase) : ForwardPreviewData::frames[frame].phase;
  }
  int8_t forwardLegAt(uint16_t frame) const {
    return driveGait==2 ? CoordinatedPreviewData::frame(turnDirection,frame).leg : turnDirection ? TurnPreviewData::frame(turnDirection,frame).leg : count==18 ? (driveGait==1 ? OverlapForwardPreviewData::frames[frame].leg : SixForwardPreviewData::frames[frame].leg) : ForwardPreviewData::frames[frame].leg;
  }
  uint16_t nextForwardFrameAt(uint16_t current) const {
    const uint16_t next=current+1;
    const uint16_t total=trajectoryFrameCount();
    // Rapid keeps the 50-Hz command cadence, taking two samples within a phase.
    // Preserve the last and first sample on BOTH sides of every phase/leg seam.
    if (driveGait!=2 && cycleDrive && drivePace==3 && next+1<total &&
        forwardPhaseAt(current)==forwardPhaseAt(next) &&
        forwardPhaseAt(next)==forwardPhaseAt(next+1) &&
        forwardLegAt(current)==forwardLegAt(next) &&
        forwardLegAt(next)==forwardLegAt(next+1)) return next+1;
    return next;
  }
  uint16_t nextForwardFrame() const { return nextForwardFrameAt(forwardFrame); }
  void prepareRepeatBounds() {
    // Trim only whole-pose neutral padding at repeat seams. Keep every moving
    // sample from the selected pace, including its phase/leg boundaries.
    const uint16_t total=trajectoryFrameCount();
    repeatResume=0; repeatEnd=total-1;
    bool seenMotion=false, needsEndpoint=false;
    for (uint16_t f=0;f<total;f=nextForwardFrameAt(f)) {
      const auto *offsets=trajectoryOffsets(f);
      bool neutral=true;
      for (uint8_t i=0;i<count;++i) neutral &= offsets[i]==0;
      if (!neutral) { seenMotion=true; needsEndpoint=true; }
      else {
        if (!seenMotion) repeatResume=f;
        if (needsEndpoint) { repeatEnd=f; needsEndpoint=false; }
      }
    }
  }
  bool updateForward(uint32_t now) {
    if(phase==Neutral || phase==Finish) {
      if(uint32_t(now-phaseStarted)<1000) return false;
      if(phase==Finish) {
        const bool keepHolding=cycleDrive ? driveHold : repeatTotal>0 || turnHold;
        stop(); holdReady=keepHolding;
        return false;
      }
      phase=static_cast<Phase>(forwardPhaseAt(1));
      leg=forwardLegAt(1);
      lastStep=now; return false;
    }
    if(uint32_t(now-lastStep)<frameInterval()) return false;
    lastStep=now; forwardFrame=nextForwardFrame(); // One scheduled advance; never catch up after delays.
    const auto *offsets=trajectoryOffsets(forwardFrame);
    bool changed=false;
    for(uint8_t i=0;i<count;++i) {
      const uint16_t v=int(center[i])+offsets[i]*forwardDirections[i];
      changed|=v!=position[i]; position[i]=v;
    }
    phase=static_cast<Phase>(forwardPhaseAt(forwardFrame));
    leg=forwardLegAt(forwardFrame);
    if (repeatIndex && (continuous ? holdRequested : repeatIndex<repeatTotal) && forwardFrame==repeatEnd) {
      // This update still emits the neutral endpoint. Resume movement on the
      // next scheduled tick, without a dwell or elapsed-time catch-up.
      if (repeatIndex<UINT32_MAX) ++repeatIndex;
      if (continuous) started=now; // Each held cycle has its own bounded watchdog.
      forwardFrame=repeatResume;
      const uint16_t next=nextForwardFrame();
      phase=static_cast<Phase>(forwardPhaseAt(next)); leg=forwardLegAt(next);
    } else if(forwardFrame==trajectoryFrameCount()-1) {
      phase=Finish; leg=-1; phaseStarted=now;
    }
    return changed;
  }
  void setRecoveryTarget(const CoordinatedPreviewData::Frame &target, uint32_t now, uint16_t minimumMs) {
    uint16_t largest=0;
    for (uint8_t i=0;i<count;++i) {
      recoveryFrom[i]=position[i];
      recoveryTo[i]=int(center[i])+target.offsets[i]*forwardDirections[i];
      const int delta=int(recoveryTo[i])-int(recoveryFrom[i]);
      const uint16_t distance=delta<0 ? -delta : delta;
      if (distance>largest) largest=distance;
    }
    // Smoothstep's maximum slope is 1.5. Bound each emitted increment even
    // after a delayed loop: one interpolation sample, never wall-time catch-up.
    recoverySteps=(3*largest+2*recoveryMaxTicks-1)/(2*recoveryMaxTicks);
    const uint16_t minimumSteps=minimumMs/CoordinatedPreviewData::frameIntervalMs;
    if (recoverySteps<minimumSteps) recoverySteps=minimumSteps;
    if (!recoverySteps) recoverySteps=1;
    recoveryStep=0; phase=static_cast<Phase>(target.phase); leg=target.leg; lastStep=now;
  }
  void beginRecovery(uint32_t now) {
    recovering=true; recoveryStarted=now; recoverySource=forwardFrame; recoveryStage=-1;
    bool neutral=true;
    for (uint8_t i=0;i<count;++i) neutral &= position[i]==center[i];
    if (neutral) { recoveryDone=true; return; }
    setRecoveryTarget(CoordinatedPreviewData::landing(turnDirection,recoverySource),now,200);
  }
  bool updateRecovery(uint32_t now) {
    if (recoveryDone) { stop(); holdReady=true; return false; }
    if (uint32_t(now-lastStep)<CoordinatedPreviewData::frameIntervalMs) return false;
    lastStep=now; ++recoveryStep;
    const int32_t n=recoverySteps, s=recoveryStep;
    const int32_t numerator=s*s*(3*n-2*s), denominator=n*n*n;
    bool changed=false;
    for (uint8_t i=0;i<count;++i) {
      const int32_t delta=(int(recoveryTo[i])-int(recoveryFrom[i]))*numerator;
      const uint16_t value=int(recoveryFrom[i])+(delta>=0 ? (delta+denominator/2)/denominator : -((-delta+denominator/2)/denominator));
      changed |= position[i]!=value; position[i]=value;
    }
    if (recoveryStep==recoverySteps) {
      ++recoveryStage;
      if (recoveryStage>=CoordinatedPreviewData::recoveryCount(turnDirection,recoverySource)) recoveryDone=true;
      else {
        const auto target=CoordinatedPreviewData::recovery(turnDirection,recoverySource,recoveryStage);
        setRecoveryTarget(target,now,CoordinatedPreviewData::recoveryStageMs);
      }
    }
    // Emit the last neutral positions while still active. The next tick hands
    // them to standing hold, preventing a skipped final hardware write.
    return changed;
  }
  void stop() { phase=Off; leg=-1; large=stepping=quick=sequence=forward=frontLift=false; repeatTotal=repeatIndex=0; holdReady=false; turnDirection=0; turnHold=false; resetDrive(); }
  uint16_t target(uint8_t i) const {
    if (forward) return position[i];
    if (sequence) return sequencePoints[sequenceDest][i];
    return stepping ? waypoints[waypoint()][i] : (phase==Bend || phase==Crouch ? bent[i] : center[i]);
  }
  bool expired(uint32_t now) const {
    if (recovering) return uint32_t(now-recoveryStarted)>=recoveryTimeoutMs;
    const uint32_t limit=turnDirection?uint32_t(35000)*(repeatTotal?repeatTotal:1):forward?uint32_t(count==18?45000:35000)*(repeatTotal?repeatTotal:1):sequence?45000:stepping ? (quick?16000:22000) : (large?largeTimeoutMs:timeoutMs);
    return active() && uint32_t(now-started)>=limit;
  }
  bool updateStep(uint32_t now) {
    if (!moving()) {
      if (uint32_t(now-phaseStarted)<1000) return false;
      if (phase==Finish) { stop(); return false; }
      phase=Bend; step=0; lastStep=now; return false;
    }
    if (uint32_t(now-lastStep)<intervalMs) return false;
    lastStep=now; ++step;
    const int32_t n=quick?30:50, s=step, numerator=s*s*(3*n-2*s), denominator=n*n*n;
    const uint8_t dest=waypoint();
    bool changed=false;
    for(uint8_t i=0;i<count;++i) {
      const int from=waypoints[dest-1][i], to=waypoints[dest][i];
      const int32_t delta=(to-from)*numerator;
      const uint16_t value=from+(delta>=0 ? (delta+denominator/2)/denominator : -((-delta+denominator/2)/denominator));
      changed|=value!=position[i]; position[i]=value;
    }
    if (step==n) {
      phase=phase==Bend?Swing:phase==Swing?Lower:phase==Lower?Return:Finish;
      phaseStarted=lastStep=now; step=0;
    }
    return changed;
  }
  // Returns true only when output positions change. No catch-up after delays.
  bool update(uint32_t now) {
    if (!active()) return false;
    expireHold(now);
    if (expired(now)) { timedOut=true; stop(); return false; }
    if (continuous && !holdRequested && driveGait==2 && !recovering) beginRecovery(now);
    if (recovering) return updateRecovery(now);
    if (forward) return updateForward(now);
    if (sequence) return updateSequence(now);
    if (stepping) return updateStep(now);
    if (!moving()) {
      if (uint32_t(now-phaseStarted)<((large || frontLift) && phase==Crouch?largePauseMs:pauseMs)) return false;
      if (phase==Finish) { stop(); return false; }
      phase=phase==Neutral ? Bend : Return; step=0; lastStep=now;
      return false;
    }
    if (uint32_t(now-lastStep)<intervalMs) return false;
    lastStep=now; ++step;
    // Cubic smoothstep; front-thigh check moves at most two ticks per 50-ms frame.
    const int32_t n=large?largeSteps:steps, s=step, numerator=s*s*(3*n-2*s), denominator=n*n*n;
    bool changed=false;
    for(uint8_t i=0;i<count;++i) {
      const int from=phase==Bend ? center[i] : bent[i];
      const int to=phase==Bend ? bent[i] : center[i];
      const int32_t delta=(to-from)*numerator;
      const uint16_t value=from+(delta>=0 ? (delta+denominator/2)/denominator : -((-delta+denominator/2)/denominator));
      changed|=value!=position[i]; position[i]=value;
    }
    if (step==n) { phase=phase==Bend ? Crouch : Finish; phaseStarted=now; }
    return changed;
  }
};
