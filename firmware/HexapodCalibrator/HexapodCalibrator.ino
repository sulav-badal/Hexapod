// Companion to Hexa Calibrate. Individual calibration and supervised group checks.
// Never auto-arms on boot; calibration storage format is unchanged.
#include <Arduino.h>
#include <Wire.h>
#include <Preferences.h>
#include <Adafruit_PWMServoDriver.h>
#include "AppCalibration.h"
#include "SupportedCycle.h"
#include "GestureMotion.h"
#include "PhoneControl.h"
#include "PhoneNetwork.h"
#if !defined(CONFIG_IDF_TARGET_ESP32)
#error "Select classic ESP32 Dev Module (GPIO21 SDA / GPIO22 SCL)."
#endif

Adafruit_PWMServoDriver pca0(0x40), pca1(0x60);
Adafruit_PWMServoDriver *pca[2] = {&pca0, &pca1};
Preferences prefs;
AppCalibration data;
AppMotion motion;
SupportedCycle cycle;
GestureMotion gesture;
PhoneControl phoneControl;
PhoneNetwork phoneNetwork;
bool present[2] = {}, faulted = false, offConfirmed = false, storageReady = false;
uint8_t selected = 0;
uint32_t lastHealth = 0;
const char *message = "Ready; outputs disabled";
char line[80]; uint8_t length = 0; bool overflow = false;

bool readReg(uint8_t b, uint8_t reg, uint8_t &v) {
  Wire.beginTransmission(kBoardAddress[b]); Wire.write(reg);
  if (Wire.endTransmission(false) || Wire.requestFrom(kBoardAddress[b], uint8_t(1)) != 1) return false;
  v = Wire.read(); return true;
}
bool outputsOff() {
  if (cycle.active()) motion.current=cycle.position[selected];
  if (gesture.active()) motion.current=gesture.position[selected];
  cycle.stop();
  gesture.stop();
  motion.stop(); bool ok = true;
  for (uint8_t b = 0; b < 2; ++b) if (present[b]) {
    Wire.beginTransmission(kBoardAddress[b]); Wire.write(uint8_t(0xFD)); Wire.write(uint8_t(0x10));
    if (Wire.endTransmission()) ok = false;
    for (uint8_t ch = 0; ch < 16; ++ch) {
      uint8_t v = 0;
      if (!readReg(b, uint8_t(0x09+4*ch), v) || !(v & 0x10)) ok = false;
    }
  }
  offConfirmed = ok && present[0]; return offConfirmed;
}
void fault(const char *why) {
  phoneControl.revoke(); faulted = true; message = why; outputsOff();
}
bool writeJoint(uint8_t id, uint16_t value) {
  const auto &s = kServos[id];
  if (!present[s.board] || pca[s.board]->setPWM(s.channel, 0, value)) {
    fault("Servo write failed; disconnect servo battery"); return false;
  }
  offConfirmed = false; return true;
}
bool verifyJoint(uint8_t id, uint16_t value) {
  const auto &s = kServos[id];
  uint8_t v[4] = {};
  // Adafruit setPWMFreq enables MODE1 auto-increment. Read one contiguous
  // channel block rather than four pointer-write/read transactions per joint.
  Wire.beginTransmission(kBoardAddress[s.board]); Wire.write(uint8_t(0x06+4*s.channel));
  if (Wire.endTransmission(false) || Wire.requestFrom(kBoardAddress[s.board], uint8_t(4)) != 4) {
    fault("Servo readback failed; disconnect servo battery"); return false;
  }
  for (uint8_t i = 0; i < 4; ++i) {
    const int byte = Wire.read();
    if (byte < 0) { fault("Servo readback failed; disconnect servo battery"); return false; }
    v[i] = uint8_t(byte);
  }
  if (v[0] || v[1] || (v[2] | uint16_t(v[3]) << 8) != value) {
    fault("Servo target mismatch; disconnect servo battery"); return false;
  }
  offConfirmed = false; return true;
}
bool targetWrite(uint16_t value) {
  return writeJoint(selected,value) && verifyJoint(selected,value);
}
bool persist(const AppCalibration &candidate) {
  auto save = candidate; sealApp(save);
  if (!storageReady || !validApp(save) || prefs.putBytes("table", &save, sizeof(save)) != sizeof(save)) {
    fault("Calibration could not be saved"); return false;
  }
  AppCalibration readback = {};
  if (prefs.getBytes("table", &readback, sizeof(readback)) != sizeof(readback) ||
      !validApp(readback) || memcmp(&save, &readback, sizeof(save))) {
    fault("Saved calibration verification failed"); return false;
  }
  data = save; return true;
}
void reply(unsigned long seq, bool ok, bool full = true) {
  Serial.printf("{\"protocol\":\"HEXACAL1\",\"seq\":%lu,\"ok\":%s,\"armed\":%s,\"off_confirmed\":%s,\"fault\":%s,\"selected\":%u,\"current\":%u,\"target\":%u,\"moving\":%s,\"extended\":%s,\"message\":\"%s\"",
    seq,ok?"true":"false",motion.armed?"true":"false",offConfirmed?"true":"false",faulted?"true":"false",
    selected,gesture.active()?gesture.position[selected]:cycle.active()?cycle.position[selected]:motion.current,
    gesture.active()?gesture.target(selected):cycle.active()?cycle.target(selected):motion.target,
    (gesture.moving()||cycle.moving()||motion.moving())?"true":"false",motion.extended?"true":"false",message);
  Serial.printf(",\"range_min\":%u,\"range_max\":%u", kAppMin, kAppMax);
  Serial.printf(",\"neutral_all_supported\":true,\"all_active\":%s", motion.allActive?"true":"false");
  Serial.printf(",\"cycle_supported\":true,\"cycle_active\":%s,\"cycle_phase\":\"%s\"",cycle.active()?"true":"false",cycle.name());
  Serial.printf(",\"foot_cycle_supported\":true,\"cycle_leg\":%d",cycle.leg);
  Serial.printf(",\"foot_cycle_large_supported\":true,\"cycle_large\":%s",cycle.large?"true":"false");
  Serial.printf(",\"front_lift_supported\":true,\"cycle_front_lift\":%s",cycle.frontLift?"true":"false");
  Serial.printf(",\"step_cycle_supported\":true,\"cycle_step\":%s,\"cycle_quick\":%s",cycle.stepping?"true":"false",cycle.quick?"true":"false");
  Serial.printf(",\"sequence_supported\":true,\"cycle_sequence\":%s",cycle.sequence?"true":"false");
  Serial.printf(",\"forward_supported\":true,\"forward_six_supported\":true,\"cycle_forward\":%s",cycle.forward?"true":"false");
  Serial.printf(",\"forward_six_version\":%u",SixForwardPreviewData::version);
  Serial.printf(",\"turn_supported\":true,\"turn_version\":%u,\"cycle_turn\":%d,\"turn_hold\":%s",TurnPreviewData::version,cycle.turnDirection,cycle.turnHold?"true":"false");
  Serial.printf(",\"stand_supported\":true,\"stand_active\":%s",motion.standActive?"true":"false");
  Serial.printf(",\"repeat_supported\":true,\"cycle_repeat\":%s,\"repeat_index\":%lu,\"repeat_total\":%u",(cycle.repeatTotal||cycle.continuous)?"true":"false",static_cast<unsigned long>(cycle.repeatIndex),cycle.repeatTotal);
  Serial.printf(",\"drive_supported\":true,\"drive_version\":12,\"cycle_drive\":%s,\"drive_pace\":%u,\"drive_gait\":%u,\"drive_hold\":%s",cycle.cycleDrive?"true":"false",cycle.drivePace,cycle.driveGait,cycle.driveHold?"true":"false");
  Serial.printf(",\"gesture_pose_version\":%u",GesturePoseData::version);
  Serial.printf(",\"gesture_version\":1,\"gesture_active\":%s,\"gesture_type\":\"%s\",\"gesture_phase\":\"%s\",\"gesture_id\":%lu,\"gesture_held\":%s,\"gesture_requested\":%s",gesture.active()?"true":"false",gesture.typeName(),gesture.name(),static_cast<unsigned long>(gesture.id),gesture.held()?"true":"false",gesture.holdRequested?"true":"false");
  Serial.printf(",\"phone_supported\":true,\"phone_version\":1,\"phone_ready\":%s,\"control_owner\":\"%s\"",phoneNetwork.ready()?"true":"false",phoneControl.claimed()?"phone":motion.armed?"usb":"none");
  Serial.printf(",\"hold_version\":2,\"hold_active\":%s,\"hold_requested\":%s,\"hold_id\":%lu,\"hold_recovering\":%s",cycle.holdActive()?"true":"false",cycle.holdRequested?"true":"false",static_cast<unsigned long>(cycle.holdId),cycle.recovering?"true":"false");
  if (full) {
    Serial.printf(",\"count\":%u,\"boards\":[%s,%s],\"joints\":[",data.count,present[0]?"true":"false",present[1]?"true":"false");
    for (uint8_t i = 0; i < 18; ++i) {
      const auto &j = data.joints[i];
      Serial.printf("%s{\"id\":%u,\"center\":%u,\"low\":%u,\"high\":%u,\"direction\":%d,\"flags\":%u}",i?",":"",i,j.center,j.low,j.high,j.direction,j.flags);
    }
    Serial.print("]");
  }
  Serial.println("}");
}
bool number(const char *s, long &n) {
  if (!s || !*s) return false;
  char *end; n = strtol(s, &end, 10); return !*end;
}
void handle(char *text) {
  if (!strcmp(text,"x")) { phoneControl.revoke(); if (!outputsOff()) fault("Stop unconfirmed; disconnect servo battery"); else message="Outputs disabled"; reply(0,!faulted); return; }
  char *save = nullptr; char *tokens[8] = {}; int count = 0;
  for (char *t = strtok_r(text," ",&save); t && count < 8; t = strtok_r(nullptr," ",&save)) tokens[count++]=t;
  long seq = 0, arg = 0, profile = 0, driveMode = 0, driveCycles = 0, drivePace = 0, driveHold = 0, driveGait = 0;
  if (count < 2 || !number(tokens[0],seq) || seq < 1 || seq > 1000000000L) { message="Malformed request"; reply(0,false); return; }
  const char *cmd = tokens[1];
  auto reject = [&](const char *why) { message=why; reply(seq,false); };
  if (!strcmp(cmd,"stop") && count==2) {
    phoneControl.revoke();
    if (!outputsOff()) fault("Stop unconfirmed; disconnect servo battery"); else message="Outputs disabled";
    reply(seq,!faulted); return;
  }
  if (!strcmp(cmd,"usb_stop") && count==2) {
    // Desktop cleanup/watchdogs may release only their own outputs. Explicit
    // stop/x remains global; an idle USB app cannot interrupt the phone owner.
    if (!phoneControl.claimed()) {
      if (!outputsOff()) fault("Stop unconfirmed; disconnect servo battery"); else message="Outputs disabled";
    }
    reply(seq,!faulted); return;
  }
  if ((!strcmp(cmd,"hello") || !strcmp(cmd,"status")) && count==2) { reply(seq,true); return; }
  if (!strcmp(cmd,"phone_info") && count==2) {
    // The AP password is disclosed only by this explicit USB request.
    Serial.printf("{\"protocol\":\"HEXACAL1\",\"seq\":%ld,\"ok\":%s,\"phone_version\":1,\"ssid\":\"%s\",\"password\":\"%s\",\"url\":\"http://192.168.4.1/\"}\n",seq,phoneNetwork.ready()?"true":"false",phoneNetwork.ssid().c_str(),phoneNetwork.password().c_str());
    return;
  }
  // A desktop heartbeat must never extend a phone-owned movement lease.
  if (phoneControl.claimed()) { reject("Phone has control; Stop is available from either controller"); return; }
  if (faulted) { reject("Controller fault; disconnect servo battery and check wiring"); return; }
  if (!strcmp(cmd,"beat") && count==2) { motion.lastBeat=millis(); reply(seq,true,false); return; }
  if (!strcmp(cmd,"select") && count==3 && number(tokens[2],arg) && arg>=0 && arg<data.count) {
    if (!outputsOff()) { fault("Cannot stop before selection"); reply(seq,false); return; }
    selected=arg; motion.current=motion.target=data.joints[selected].center; message="Joint selected; outputs disabled"; reply(seq,true); return;
  }
  if (!strcmp(cmd,"count") && count==3 && number(tokens[2],arg) && (arg==15 || arg==18)) {
    if (motion.armed) { reject("Stop the joint before changing installed legs"); return; }
    if (arg==18 && !present[1]) { reject("Second board at 0x60 not detected"); return; }
    auto next=data; next.count=arg; if (selected>=arg) selected=0;
    bool ok=persist(next); if(ok) message="Installed leg count saved"; reply(seq,ok); return;
  }
  const bool stepCommand=!strcmp(cmd,"step_cycle");
  const bool sequenceCommand=!strcmp(cmd,"supported_sequence");
  const bool forwardCommand=!strcmp(cmd,"forward_preview");
  const bool turnFloorCommand=!strcmp(cmd,"turn_floor");
  const bool turnCommand=turnFloorCommand || !strcmp(cmd,"turn_preview");
  const bool repeatCommand=!strcmp(cmd,"repeat_walk");
  const bool frontLiftCommand=!strcmp(cmd,"front_lift");
  const bool driveCommand=!strcmp(cmd,"drive");
  if (driveCommand && !((count==6 || count==7) && number(tokens[2],driveMode) && number(tokens[3],driveCycles) &&
      number(tokens[4],drivePace) && number(tokens[5],driveHold) &&
      (count==6 || number(tokens[6],driveGait)) &&
      SupportedCycle::validDriveArguments(driveMode,driveCycles,drivePace,driveHold,driveGait) && data.count==18)) {
    reject("Drive needs six legs, mode -1..4, cycles 1..5, pace 0..3, hold 0..1 and gait 0..2; legacy overlap is forward only"); return;
  }
  if ((stepCommand && count==4 && number(tokens[2],arg) && arg>=0 && arg<data.count/3 && number(tokens[3],profile) && (profile==0 || profile==1)) ||
      (sequenceCommand && count==2) ||
      (forwardCommand && count==2) ||
      (turnCommand && count==3 && number(tokens[2],arg) && TurnPreviewData::validMode(arg) && data.count==18) ||
      (repeatCommand && count==3 && number(tokens[2],arg) && arg>=2 && arg<=5 && data.count==18) ||
      driveCommand ||
      (frontLiftCommand && count==2) ||
      (!strcmp(cmd,"supported_cycle") && count==2) ||
      (!strcmp(cmd,"foot_cycle") && (count==3 || (count==4 && number(tokens[3],profile) && (profile==0 || profile==1))) && number(tokens[2],arg) && arg>=0 && arg<data.count/3)) {
    const int leg=stepCommand || !strcmp(cmd,"foot_cycle") ? int(arg) : -1;
    const bool larger=!stepCommand && leg>=0 && profile==1;
    if (motion.armed) { reject("Stop active outputs before the supported cycle"); return; }
    uint16_t targets[18]={};
    uint16_t stroke[5][18]={};
    uint16_t sequenceTargets[17][18]={};
    if (!(driveCommand?SupportedCycle::drivePlan(data,driveMode,driveCycles,drivePace,driveHold,driveGait):turnCommand?SupportedCycle::turnPlan(data,arg):frontLiftCommand?SupportedCycle::frontLiftPlan(data,targets):(forwardCommand||repeatCommand)?SupportedCycle::forwardPlan(data):sequenceCommand?SupportedCycle::sequencePlan(data,sequenceTargets):stepCommand?SupportedCycle::stepPlan(data,stroke,leg):SupportedCycle::plan(data,targets,leg,larger))) { reject("Cycle needs complete calibration and clearance inside saved limits; sequence requires five legs"); return; }
    if (!present[0] || (data.count==18 && !present[1])) { reject("An installed servo board is missing"); return; }
    if (!outputsOff()) { fault("Cannot disable unused channels"); reply(seq,false); return; }
    if (!(driveCommand?cycle.startDrive(data,millis(),driveMode,driveCycles,drivePace,driveHold,driveGait):turnCommand?cycle.startTurn(data,millis(),arg,turnFloorCommand):repeatCommand?cycle.startRepeat(data,millis(),arg):frontLiftCommand?cycle.startFrontLift(data,millis()):forwardCommand?cycle.startForward(data,millis()):sequenceCommand?cycle.startSequence(data,millis()):stepCommand?cycle.startStep(data,millis(),leg,profile==1):cycle.start(data,millis(),leg,larger))) { reject("Cannot prepare supported cycle"); return; }
    motion.arm(data.joints[selected].center,millis());
    for (uint8_t i=0;i<data.count;++i) if (!writeJoint(i,cycle.position[i])) { reply(seq,false); return; }
    for (uint8_t i=0;i<data.count;++i) if (!verifyJoint(i,cycle.position[i])) { reply(seq,false); return; }
    message=driveCommand?(driveHold?"Drive started; finishes in standing hold until Stop":"Supported drive started; automatic release"):turnCommand?(turnFloorCommand?"Maneuver started; finishes in standing hold until Stop":"Supported maneuver started; automatic release"):repeatCommand?"Repeated crawl started; finishes in standing hold until Stop":frontLiftCommand?"Front thighs lift only; other joints hold neutral; automatic release":forwardCommand?"Forward preview started; body supported, feet clear; automatic release":sequenceCommand?"Five-leg supported sequence started; feet clear; automatic release":stepCommand?"Supported step started; lift, swing, lower and return; automatic release":leg<0?"Supported cycle started; neutral first, then slow bend and return":"One-leg cycle started; other joints hold neutral; support body until release";
    reply(seq,true); return;
  }
  if ((!strcmp(cmd,"neutral_all") || !strcmp(cmd,"stand_hold")) && count==2) {
    const bool standing=!strcmp(cmd,"stand_hold");
    if (motion.armed) { reject("Stop active outputs before starting the all-neutral check"); return; }
    if (!allCentersReady(data)) { reject("Confirm identity and save center for every installed joint first"); return; }
    if (standing && !standingReady(data)) { reject("Standing hold needs complete calibration for all installed joints"); return; }
    if (!present[0] || (data.count==18 && !present[1])) { reject("An installed servo board is missing"); return; }
    if (!outputsOff()) { fault("Cannot disable unused channels"); reply(seq,false); return; }
    if (standing) motion.armStand(data.joints[selected].center,millis());
    else motion.armAll(data.joints[selected].center,millis());
    // One batch without staging delays. All active channels keep their signals
    // during the hold; unused channels remain off. Verify after the batch.
    for (uint8_t i=0;i<data.count;++i) if (!writeJoint(i,data.joints[i].center)) { reply(seq,false); return; }
    for (uint8_t i=0;i<data.count;++i) if (!verifyJoint(i,data.joints[i].center)) { reply(seq,false); return; }
    message=standing?"Standing neutral holding; Stop or lost control link releases all joints":"All installed joints at saved centers; automatic release after five seconds";
    reply(seq,true); return;
  }
  if (!strcmp(cmd,"arm") && count==2) {
    if (motion.armed) { reject("Joint is already active"); return; }
    if (!outputsOff()) { fault("Cannot disable unused channels"); reply(seq,false); return; }
    motion.arm(data.joints[selected].center,millis());
    bool ok=targetWrite(motion.current); if(ok) message="Selected joint active at saved center; other channels disabled";
    reply(seq,ok); return;
  }
  if (!motion.armed) { reject("Start the selected joint first"); return; }
  if (cycle.active()) { reject("Supported cycle active; stop before calibration"); return; }
  if (gesture.active()) { reject("Phone gesture active; stop before calibration"); return; }
  if (motion.standActive) { reject("Standing hold active; stop before calibration"); return; }
  if (motion.allActive) { reject("All-neutral check active; stop before individual calibration"); return; }
  if (motion.moving()) { reject("Wait for movement to finish, or stop"); return; }
  auto &j = data.joints[selected];
  if (!strcmp(cmd,"jog") && count==3 && number(tokens[2],arg) && (arg==-5 || arg==-1 || arg==1 || arg==5)) {
    int target=int(motion.current)+arg;
    if (!permitted(j,target,motion.extended)) { reject("Calibration boundary reached; target unchanged"); return; }
    motion.target=target; message="Moving selected joint"; reply(seq,true); return;
  }
  if (!strcmp(cmd,"center") && count==2) { motion.target=j.center; message="Returning selected joint to saved center"; reply(seq,true); return; }
  if (!strcmp(cmd,"extended") && count==3 && number(tokens[2],arg) && (arg==0 || arg==1)) {
    if (!arg && !permitted(j,motion.current,false)) { reject("Return to center before narrowing the test range"); return; }
    motion.extended=arg; message=arg?"Extended test window enabled; endpoints are not proven safe":"Normal test window enabled"; reply(seq,true); return;
  }
  auto next=data; auto &edit=next.joints[selected];
  bool valid=false;
  if (!strcmp(cmd,"record") && count==3) {
    if (!strcmp(tokens[2],"center")) { edit.center=motion.current; edit.flags=(edit.flags|kCenter)&~(kLow|kHigh); valid=true; }
    if (!strcmp(tokens[2],"low") && motion.current<j.center) { edit.low=motion.current; edit.flags|=kLow; valid=true; }
    if (!strcmp(tokens[2],"high") && motion.current>j.center) { edit.high=motion.current; edit.flags|=kHigh; valid=true; }
    if (!strcmp(tokens[2],"identity")) { edit.flags|=kIdentity; valid=true; }
    if (!strcmp(tokens[2],"clear_limits")) { edit.flags&=~(kLow|kHigh); valid=true; }
  } else if (!strcmp(cmd,"direction") && count==3 && number(tokens[2],arg) && arg>=-1 && arg<=1) {
    edit.direction=arg; valid=true;
  }
  if (!valid) { reject("Invalid command or endpoint; lower must be below center and upper above center"); return; }
  bool ok=persist(next); if(ok) message="Calibration saved and read back from ESP32"; reply(seq,ok);
}

// Phone transport deliberately exposes no calibration/storage writes. Its lease
// is independent of desktop heartbeats, including when the page holds standing.
void expirePhone() {
  cycle.expireHold(millis()); // A late held heartbeat cannot revive an expired press.
  gesture.expireHold(millis());
  if(phoneControl.expire(millis())) {
    if(!outputsOff()) fault("Phone link timed out; stop unconfirmed");
    else message="Phone link timed out; outputs disabled";
  }
}
String jsonString(const String &value) {
  String result="\"";
  for(size_t i=0;i<value.length();++i) {
    const unsigned char c=value[i];
    if(c=='\"' || c=='\\') { result+='\\';result+=char(c); }
    else if(c<32) result+=' ';
    else result+=char(c);
  }
  return result+'\"';
}
bool phoneReady() { return !faulted && data.count==18 && present[0] && present[1] && standingReady(data); }
String phoneState(const String &token, bool ok, const char *notice=nullptr, const char *grant=nullptr) {
  char fields[1024];
  snprintf(fields,sizeof(fields),
    "{\"ok\":%s,\"phone_version\":1,\"drive_version\":12,\"uptime_ms\":%lu,\"owner\":\"%s\",\"claimed\":%s,\"armed\":%s,\"stand_active\":%s,\"cycle_active\":%s,\"phase\":\"%s\",\"cycle_index\":%lu,\"cycle_total\":%u,\"boards\":[%s,%s],\"count\":%u,\"ready\":%s,\"fault\":%s,\"off_confirmed\":%s,\"pace\":%u,\"gait\":%u,\"direction\":%d,\"hold_version\":2,\"hold_active\":%s,\"hold_requested\":%s,\"hold_id\":%lu,\"ssid\":",
    ok?"true":"false",static_cast<unsigned long>(millis()),
    phoneControl.claimed()?"phone":motion.armed?"usb":"none",phoneControl.matches(token.c_str())?"true":"false",
    motion.armed?"true":"false",motion.standActive?"true":"false",cycle.active()?"true":"false",cycle.name(),
    static_cast<unsigned long>(cycle.repeatIndex),cycle.repeatTotal,present[0]?"true":"false",present[1]?"true":"false",data.count,
    phoneReady()?"true":"false",faulted?"true":"false",offConfirmed?"true":"false",cycle.drivePace,cycle.driveGait,cycle.turnDirection,
    cycle.holdActive()?"true":"false",cycle.holdRequested?"true":"false",static_cast<unsigned long>(cycle.holdId));
  String result=String(fields)+jsonString(phoneNetwork.ssid())+",\"message\":"+jsonString(notice?notice:message);
  result+=",\"gesture_pose_version\":"; result+=String(GesturePoseData::version);
  char gestureFields[256];
  snprintf(gestureFields,sizeof(gestureFields),",\"gesture_version\":1,\"gesture_active\":%s,\"gesture_type\":\"%s\",\"gesture_phase\":\"%s\",\"gesture_id\":%lu,\"gesture_held\":%s,\"gesture_requested\":%s",gesture.active()?"true":"false",gesture.typeName(),gesture.name(),static_cast<unsigned long>(gesture.id),gesture.held()?"true":"false",gesture.holdRequested?"true":"false");
  result+=gestureFields;
  if(grant) result+=",\"token\":"+jsonString(grant);
  return result+'}';
}
bool phoneUnsigned(const String &text, uint32_t &value) {
  if(!text.length() || text.length()>10) return false;
  value=0;
  for(size_t i=0;i<text.length();++i) {
    if(text[i]<'0' || text[i]>'9') return false;
    const uint32_t digit=text[i]-'0';
    if(value>(UINT32_MAX-digit)/10) return false;
    value=value*10+digit;
  }
  return true;
}
String handlePhone(const PhoneRequest &request, int &status) {
  expirePhone(); // Expired sessions cannot revive through a late HTTP request.
  status=200;
  const String token=request.method=="GET"?request.token:request.field("token");
  auto reject=[&](int code,const char *why) { status=code;return phoneState(token,false,why); };
  if(request.path=="/api/phone/state" && request.method=="GET") return phoneState(token,true);
  if(request.method!="POST") return reject(404,"Unknown route");
  const String action=request.field("action");
  if(request.path=="/api/phone/action" && action=="stop") {
    // Stop is available to either controller, even with an expired session.
    // Revocation occurs before shutdown, so previously queued starts cannot run.
    phoneControl.revoke();
    if(!outputsOff()) fault("Stop unconfirmed; disconnect servo battery"); else message="Outputs disabled; take control to start again";
    return phoneState(token,offConfirmed);
  }
  if(request.path=="/api/phone/claim") {
    char generated[33];PhoneNetwork::randomHex(generated,16);
    if(!phoneControl.claim(generated,millis(),offConfirmed,motion.armed||cycle.active()||gesture.active(),faulted))
      return reject(409,"Control unavailable; stop active outputs first");
    message="Phone has control; outputs disabled";
    return phoneState(generated,true,nullptr,generated);
  }
  if(request.path=="/api/phone/beat") {
    uint32_t heldId=0;
    const String heldValue=request.field("held_id");
    if(heldValue.length() && (!phoneUnsigned(heldValue,heldId) || !heldId)) return reject(400,"Invalid held run identifier");
    if(!phoneControl.beat(token.c_str(),millis())) return reject(403,"Phone control expired; take control again");
    if(heldId) { cycle.refreshHold(heldId,millis()); gesture.refreshHold(heldId,millis()); }
    if(motion.armed) motion.lastBeat=millis();
    return phoneState(token,true);
  }
  if(request.path!="/api/phone/action" && request.path!="/api/phone/release") return reject(404,"Unknown route");
  uint32_t sequence=0;
  if(!phoneUnsigned(request.field("seq"),sequence) || !sequence) return reject(400,"Invalid sequence");
  if(!phoneControl.command(token.c_str(),sequence,millis())) return reject(403,"Expired or stale command; take control again");
  if(motion.armed) motion.lastBeat=millis();
  if(request.path=="/api/phone/release") {
    phoneControl.revoke();
    if(!outputsOff()) fault("Release unconfirmed; disconnect servo battery"); else message="Phone released control; outputs disabled";
    return phoneState(token,offConfirmed);
  }
  if(action=="finish") {
    uint32_t heldId=0;
    if(!phoneUnsigned(request.field("held_id"),heldId) || !heldId) return reject(400,"Invalid held run identifier");
    // Sequence is already consumed, even if the matching start is in transit.
    // A reordered start can never run after this release.
    if(cycle.finishHold(heldId)) message=cycle.driveGait==2?"Forward progress stopped; settling to standing neutral":"Finishing this cycle, then standing hold";
    if(gesture.finishHold(heldId)) message="Returning from the current pose to standing neutral";
    return phoneState(token,true);
  }
  if(!phoneReady()) return reject(409,"Both boards and all 18 complete calibrations are required");
  if(cycle.active() || gesture.active() || (motion.armed && !motion.standActive)) return reject(409,"Movement already active; wait or Stop");
  if(action=="hello" || action=="crouch") {
    const bool hello=action=="hello";
    if(!(hello?GestureMotion::helloPlan(data):GestureMotion::crouchPlan(data))) return reject(409,"Gesture exceeds saved travel limits or its five-tick clearance");
    if(!motion.armed && !outputsOff()) { fault("Cannot disable unused channels");return phoneState(token,false); }
    cycle.stop();
    if(!(hello?gesture.startHello(data,millis(),sequence):gesture.startCrouch(data,millis(),sequence,true))) return reject(409,"Cannot prepare gesture");
    motion.arm(data.joints[selected].center,millis());
    for(uint8_t i=0;i<data.count;++i) if(!writeJoint(i,gesture.position[i])) return phoneState(token,false);
    for(uint8_t i=0;i<data.count;++i) if(!verifyJoint(i,gesture.position[i])) return phoneState(token,false);
    message=hello?"Left front leg waving; finishes standing":"Rising and lowering while held; release returns to standing";
    return phoneState(token,true);
  }
  if(action=="stand") {
    if(motion.standActive) return phoneState(token,true);
    if(!outputsOff()) { fault("Cannot disable unused channels");return phoneState(token,false); }
    motion.armStand(data.joints[selected].center,millis());
    for(uint8_t i=0;i<data.count;++i) if(!writeJoint(i,data.joints[i].center)) return phoneState(token,false);
    for(uint8_t i=0;i<data.count;++i) if(!verifyJoint(i,data.joints[i].center)) return phoneState(token,false);
    message="Standing neutral held; Stop or lost phone link releases all joints";
    return phoneState(token,true);
  }
  if(action!="drive" && action!="preview" && action!="hold") return reject(400,"Unknown action");
  const bool continuous=action=="hold";
  uint32_t mode=0,pace=0,cycles=1,gait=0;
  const String gaitValue=request.field("gait");
  const String direction=request.field("direction");
  const bool rightTurn=direction=="-1";
  if((!rightTurn && !phoneUnsigned(direction,mode)) || mode>4 ||
     !phoneUnsigned(request.field("pace"),pace) || pace>3 ||
     (!continuous && (!phoneUnsigned(request.field("cycles"),cycles) || cycles<1 || cycles>5)) ||
     (action=="preview" && cycles!=1) ||
     (gaitValue.length() && !phoneUnsigned(gaitValue,gait)) || gait>2) return reject(400,"Invalid direction, pace, cycle count or gait");
  const int movement=rightTurn?-1:int(mode),hold=action=="preview"?0:1;
  if(gait==1 && movement!=0) return reject(400,"Overlapping steps are forward only");
  if(gait==1 && hold && request.field("pace_checked")!="true") return reject(400,"Confirm the supported overlap preview first");
  if(!SupportedCycle::drivePlan(data,movement,cycles,pace,hold,gait)) return reject(409,"Planned movement exceeds saved travel limits");
  // A new walk can follow standing hold without releasing the legs.
  if(!motion.armed && !outputsOff()) { fault("Cannot disable unused channels");return phoneState(token,false); }
  if(!(continuous?cycle.startHold(data,millis(),sequence,movement,pace,gait):cycle.startDrive(data,millis(),movement,cycles,pace,hold,gait))) return reject(409,"Cannot prepare movement");
  motion.arm(data.joints[selected].center,millis());
  for(uint8_t i=0;i<data.count;++i) if(!writeJoint(i,cycle.position[i])) return phoneState(token,false);
  for(uint8_t i=0;i<data.count;++i) if(!verifyJoint(i,cycle.position[i])) return phoneState(token,false);
  message=continuous?(gait==2?"Walking while held; release settles to standing neutral":"Walking while held; release finishes this cycle and stands"):hold?"Walking; finishes in standing hold":"Supported preview; automatic release afterward";
  return phoneState(token,true);
}

void setup() {
  // Buffer complete replies so 115200-baud telemetry drains in the UART ISR
  // instead of blocking the gait loop for about 90 ms on each desktop beat.
  // ESP32 requires TX buffer configuration before begin().
  Serial.setTxBufferSize(4096);
  Serial.begin(115200); data=defaultApp();
  Wire.begin(21,22,100000); Wire.setTimeOut(20);
  for(uint8_t b=0;b<2;++b) { Wire.beginTransmission(kBoardAddress[b]); present[b]=Wire.endTransmission()==0; }
  if (!outputsOff()) fault("PCA9685 not responding; check logic power and wiring");
  for(uint8_t b=0;b<2;++b) if(present[b]) {
    if(!pca[b]->begin()) { fault("PCA initialization failed"); continue; }
    pca[b]->setOscillatorFrequency(25000000); pca[b]->setPWMFreq(50);
  }
  if(!outputsOff()) fault("Startup shutdown unconfirmed");
  storageReady=prefs.begin("hexacalapp",false);
  AppCalibration saved={};
  if(storageReady && prefs.isKey("table")) {
    if(prefs.getBytesLength("table")==sizeof(saved) &&
       prefs.getBytes("table",&saved,sizeof(saved))==sizeof(saved) && validApp(saved)) data=saved;
    else fault("Saved app calibration is invalid; do not move servos");
  } else {
    Preferences legacy; Calibration old={};
    if(legacy.begin("hexacenter1",true)) {
      if(legacy.getBytesLength("table")==sizeof(old) && legacy.getBytes("table",&old,sizeof(old))==sizeof(old)) importLegacy(old,data);
      legacy.end();
    }
    if(storageReady) persist(data); else fault("Calibration storage unavailable");
  }
  // Deliberately no auto-start, even if legacy automatic flag was set.
  phoneNetwork.begin(handlePhone);
  motion.current=motion.target=data.joints[selected].center; reply(0,true);
}
void loop() {
  expirePhone();
  uint32_t now=millis();
  if(motion.allFinished(now)) {
    if(!outputsOff()) fault("All-neutral check ended; stop unconfirmed"); else message="All-neutral check finished; outputs disabled";
    reply(0,!faulted);
  }
  if(motion.expired(now)) {
    phoneControl.revoke();
    if(!outputsOff()) fault("Control link timed out; stop unconfirmed"); else message="Control link timed out; outputs disabled";
    reply(0,!faulted);
  }
  for(uint8_t i=0;i<64 && Serial.available();++i) {
    char c=Serial.read();
    if(c=='\n' || c=='\r') {
      line[length]=0;
      if(overflow) {
        phoneControl.revoke();
        if(!outputsOff()) fault("Overlong request; stop unconfirmed"); else message="Overlong request; outputs disabled";
        reply(0,false);
      }
      else if(length) handle(line);
      length=0;overflow=false;
    } else if(length<sizeof(line)-1)line[length++]=c;else overflow=true;
  }
  phoneNetwork.poll();
  expirePhone();
  if(!faulted && motion.update(millis())) targetWrite(motion.current);
  if(!faulted && gesture.active()) {
    uint16_t previous[18]; memcpy(previous,gesture.position,sizeof(previous));
    const bool changed=gesture.update(millis());
    if(!gesture.active()) {
      const bool timedOut=gesture.timedOut;
      motion.current=gesture.position[selected];
      if(gesture.holdReady && !timedOut) {
        gesture.holdReady=false;
        for(uint8_t i=0;i<data.count && !faulted;++i) if(previous[i]!=gesture.position[i]) writeJoint(i,gesture.position[i]);
        for(uint8_t i=0;i<data.count && !faulted;++i) verifyJoint(i,gesture.position[i]);
        if(!faulted && motion.continueStanding(gesture.position[selected])) message="Gesture finished; standing neutral held until Stop or lost control link";
        else if(!faulted) fault("Cannot hold after gesture");
      } else {
        if(!outputsOff()) fault("Gesture ended; stop unconfirmed");
        else message="Gesture timed out; outputs disabled";
      }
      reply(0,!faulted);
    } else if(changed) {
      for(uint8_t i=0;i<data.count && !faulted;++i) if(previous[i]!=gesture.position[i]) writeJoint(i,gesture.position[i]);
      for(uint8_t i=0;i<data.count && !faulted;++i) if(previous[i]!=gesture.position[i]) verifyJoint(i,gesture.position[i]);
    }
  }
  if(!faulted && cycle.active()) {
    uint16_t previous[18]; memcpy(previous,cycle.position,sizeof(previous));
    const bool changed=cycle.update(millis());
    if (!cycle.active()) {
      const bool timedOut=cycle.timedOut;
      motion.current=cycle.position[selected];
      if(cycle.holdReady && !timedOut) {
        cycle.holdReady=false;
        // The final recovery frame can change targets on the same update that
        // completes the cycle. Apply it before checking and entering hold.
        for(uint8_t i=0;i<data.count && !faulted;++i) if(previous[i]!=cycle.position[i]) writeJoint(i,cycle.position[i]);
        for(uint8_t i=0;i<data.count && !faulted;++i) verifyJoint(i,cycle.position[i]);
        if(!faulted && motion.continueStanding(cycle.position[selected]))
          message="Motion finished; standing neutral held until Stop or lost control link";
        else if(!faulted) fault("Cannot hold after repeated crawl");
      } else {
        if(!outputsOff()) fault("Supported cycle ended; stop unconfirmed");
        else message=timedOut?"Supported cycle timed out; outputs disabled":"Supported cycle finished at neutral; outputs disabled";
      }
      reply(0,!faulted);
    } else if (changed) {
      for(uint8_t i=0;i<data.count && !faulted;++i) if(previous[i]!=cycle.position[i]) writeJoint(i,cycle.position[i]);
      for(uint8_t i=0;i<data.count && !faulted;++i) if(previous[i]!=cycle.position[i]) verifyJoint(i,cycle.position[i]);
    }
  }
  if(!faulted && uint32_t(now-lastHealth)>=250) {
    lastHealth=now;
    for(uint8_t b=0;b<2;++b) if(present[b]) {
      uint8_t pre=0,mode=0;
      if(!readReg(b,0xFE,pre)||pre!=121||!readReg(b,0,mode)||(mode&0x10)) fault("Servo board communication fault or reset; disconnect servo battery");
    }
  }
  delay(1);
}
