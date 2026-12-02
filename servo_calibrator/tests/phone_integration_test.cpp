// Run the real .ino handlers and main loop against memory-only hardware mocks.
// No serial port, Wi-Fi interface, NVS device or physical servo is accessed.
#include <cassert>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <deque>
#include <map>
#include <string>
#include <vector>
#include <algorithm>
#include <type_traits>

class String {
 public:
  std::string value;
  String() = default;
  String(const char *v) : value(v ? v : "") {}
  String(std::string v) : value(std::move(v)) {}
  String(char v) : value(1,v) {}
  template<class T, typename std::enable_if<std::is_arithmetic<T>::value,int>::type=0>
  String(T v) : value(std::to_string(v)) {}
  const char *c_str() const { return value.c_str(); }
  size_t length() const { return value.length(); }
  char operator[](size_t i) const { return value[i]; }
  void reserve(size_t n) { value.reserve(n); }
  String &operator+=(const String &other) { value+=other.value;return *this; }
  friend String operator+(const String &a,const String &b) { return a.value+b.value; }
  friend bool operator==(const String &a,const String &b) { return a.value==b.value; }
  friend bool operator!=(const String &a,const String &b) { return !(a==b); }
};
static uint32_t fakeNow=100;
uint32_t millis() { return fakeNow; }
void delay(unsigned long ms) { fakeNow+=ms; }
struct SerialMock {
  std::deque<char> input;
  std::string output;
  bool started=false;
  size_t txBufferSize=0;
  int baud=0;
  // Match the real ESP32 API's order constraint: after begin(), resizing
  // returns zero and leaves the current buffer unchanged. This mock verifies
  // configuration and reply-size budgets, not physical UART timing.
  size_t setTxBufferSize(size_t size) {
    if(started)return 0;
    txBufferSize=size;return size;
  }
  void begin(int value) { started=true;baud=value; }
  template<class... T> void printf(const char *format,T... values) {
    const int count=snprintf(nullptr,0,format,values...);assert(count>=0);
    std::vector<char> buffer(size_t(count)+1);
    snprintf(buffer.data(),buffer.size(),format,values...);output.append(buffer.data(),size_t(count));
  }
  template<class T> void print(T value) { output+=String(value).value; }
  template<class T> void println(T value) { print(value);output+='\n'; }
  bool available() const { return !input.empty(); }
  char read() { const auto c=input.front();input.pop_front();return c; }
  void feed(const std::string &s) { input.insert(input.end(),s.begin(),s.end()); }
} Serial;
struct WireMock {
  uint8_t reg[2][256]={},address=0x40,pointer=0;
  std::vector<uint8_t> tx;
  struct ReadRequest { uint8_t address,pointer,count; };
  std::vector<ReadRequest> reads;
  std::deque<uint8_t> rx;
  int nextBurstCount=-1,nextBurstAvailable=-1;
  bool failNextPointerWrite=false;
  void begin(int,int,int) {}
  void setTimeOut(int) {}
  void beginTransmission(uint8_t addr) { address=addr;tx.clear(); }
  void write(uint8_t v) { tx.push_back(v); }
  int endTransmission(bool=true) {
    if(address!=0x40 && address!=0x60)return 2;
    if(tx.size()==1 && failNextPointerWrite) { failNextPointerWrite=false;return 2; }
    const int b=address==0x60;
    if(!tx.empty())pointer=tx[0];
    for(size_t i=1;i<tx.size();++i)reg[b][uint8_t(pointer+i-1)]=tx[i];
    if(tx.size()>1 && tx[0]==0xFD && (tx[1]&0x10))
      for(int ch=0;ch<16;++ch)reg[b][9+4*ch]|=0x10;
    return 0;
  }
  uint8_t requestFrom(uint8_t addr,uint8_t n) {
    address=addr;reads.push_back({addr,pointer,n});rx.clear();
    const uint8_t count=n>1 && nextBurstCount>=0?uint8_t(nextBurstCount):n;
    const uint8_t available=n>1 && nextBurstAvailable>=0?uint8_t(nextBurstAvailable):count;
    if(n>1)nextBurstCount=nextBurstAvailable=-1;
    const int b=address==0x60;
    for(uint8_t i=0;i<available;++i) {
      rx.push_back(reg[b][pointer]);
      if(reg[b][0]&0x20)++pointer;
    }
    return count;
  }
  int read() { if(rx.empty())return -1;const auto v=rx.front();rx.pop_front();return v; }
} Wire;
struct PwmWrite { uint8_t address,channel;uint16_t on,off; };
static std::vector<PwmWrite> pwmWrites;
struct Adafruit_PWMServoDriver {
  uint8_t address;
  static bool failWrite;
  explicit Adafruit_PWMServoDriver(uint8_t a) : address(a) {}
  bool begin() { return true; }
  void setOscillatorFrequency(int) {}
  void setPWMFreq(int) { Wire.reg[address==0x60][0xFE]=121;Wire.reg[address==0x60][0]|=0x20; }
  int setPWM(uint8_t channel,uint16_t on,uint16_t off) {
    if(failWrite)return 1;
    pwmWrites.push_back({address,channel,on,off});
    auto *r=&Wire.reg[address==0x60][6+4*channel];
    r[0]=on&255;r[1]=on>>8;r[2]=off&255;r[3]=off>>8;return 0;
  }
};
bool Adafruit_PWMServoDriver::failWrite=false;
struct Preferences {
  static std::map<std::string,std::vector<uint8_t>> values;
  static size_t writes;
  std::string space;
  bool begin(const char *s,bool) { space=s;return true; }
  void end() {}
  std::string key(const char *k)const { return space+"/"+k; }
  bool isKey(const char *k)const { return values.count(key(k)); }
  size_t getBytesLength(const char *k)const { auto it=values.find(key(k));return it==values.end()?0:it->second.size(); }
  size_t getBytes(const char *k,void *out,size_t n)const {
    auto it=values.find(key(k));if(it==values.end())return 0;
    n=std::min(n,it->second.size());memcpy(out,it->second.data(),n);return n;
  }
  size_t putBytes(const char *k,const void *in,size_t n) {
    const auto *p=static_cast<const uint8_t *>(in);values[key(k)]={p,p+n};++writes;return n;
  }
};
std::map<std::string,std::vector<uint8_t>> Preferences::values;
size_t Preferences::writes=0;
struct PhoneRequest {
  String method="POST",path,token;
  std::map<std::string,String> fields;
  String field(const char *name)const { auto it=fields.find(name);return it==fields.end()?String():it->second; }
};
struct PhoneNetwork {
  template<class F> void begin(F) {}
  bool ready()const { return true; }
  String ssid()const { return "HexaBot-test"; }
  String password()const { return "private-test-password"; }
  void poll() {}
  static void randomHex(char *out,size_t) {
    static unsigned serial=0;snprintf(out,33,"%032x",++serial);
  }
};
#define CONFIG_IDF_TARGET_ESP32 1
#include "HexapodCalibrator.ino"

AppCalibration fixture() {
  auto c=defaultApp();c.count=18;
  const uint16_t centers[18]={408,312,475,375,280,455,350,330,305,405,260,480,330,250,295,365,255,450};
  const uint16_t low[18]={278,152,150,285,150,150,197,150,150,235,150,150,156,150,150,245,150,220};
  const uint16_t high[18]={500,397,500,455,490,500,500,425,455,500,400,500,475,500,440,465,400,500};
  for(int i=0;i<18;++i)c.joints[i]={centers[i],low[i],high[i],int8_t(i%3==1?-1:1),15};
  c.joints[9].direction=c.joints[12].direction=c.joints[15].direction=-1;
  sealApp(c);return c;
}
String request(const char *path,const String &token={},const char *action="",uint32_t seq=0,
               const char *mode="0",const char *pace="3",const char *cycles="1",int expected=200,
               const char *gait=nullptr,bool paceChecked=false,const char *heldId=nullptr) {
  PhoneRequest r;r.path=path;r.fields={{"token",token},{"action",action},{"seq",String(seq)},
    {"direction",mode},{"pace",pace},{"cycles",cycles}};
  if(gait)r.fields["gait"]=gait;
  if(paceChecked)r.fields["pace_checked"]="true";
  if(heldId)r.fields["held_id"]=heldId;
  int code=0;auto out=handlePhone(r,code);assert(code==expected);return out;
}
String claim() {
  const auto result=request("/api/phone/claim");
  const auto start=result.value.find("\"token\":\"");assert(start!=std::string::npos);
  return result.value.substr(start+9,32);
}
void serialCommand(const char *cmd) {
  Serial.output.clear();char b[100];snprintf(b,sizeof(b),"%s",cmd);handle(b);
}
void serialTelemetryBudgetTests() {
  // setup() is the production initialization path. These checks fail if the
  // buffer is removed, moved after begin(), shrunk below the real reply burst,
  // or baud is changed. The real ESP32 core is also compiled by the firmware
  // build; see Espressif UART docs for asynchronous TX-ring semantics.
  assert(Serial.started && Serial.baud==115200 && Serial.txBufferSize==4096);
  serialCommand("1000000000 hello");
  const size_t fullBytes=Serial.output.size();
  assert(Serial.output.find("\"drive_version\":12")!=std::string::npos);
  assert(Serial.output.find("\"joints\":[")!=std::string::npos);
  serialCommand("1000000000 beat");
  const size_t beatBytes=Serial.output.size();
  assert(Serial.output.find("\"joints\":[")==std::string::npos);
  assert(Serial.output.find("\"drive_version\":12")!=std::string::npos);
  assert(fullBytes>2000 && beatBytes>1000);
  assert(fullBytes+beatBytes<=Serial.txBufferSize);
  // Wire-time estimate only: the previous unbuffered reply exceeds three
  // 20-ms gait intervals even after allowing the 128-byte hardware FIFO.
  assert((beatBytes-128)*10*1000/unsigned(Serial.baud)>60);
  assert(!motion.armed && !cycle.active() && offConfirmed);
}
void assertGaitTelemetry(unsigned gait) {
  PhoneRequest state;state.method="GET";state.path="/api/phone/state";int code=0;
  const auto response=handlePhone(state,code).value;
  assert(code==200 && response.find("\"gait\":"+std::to_string(gait))!=std::string::npos);
}
void assertOff() {
  assert(!motion.armed && !cycle.active() && offConfirmed);
  for(int b=0;b<2;++b)for(int ch=0;ch<16;++ch)assert(Wire.reg[b][9+4*ch]&0x10);
}
void stop() { request("/api/phone/action",{},"stop");assertOff();assert(!phoneControl.claimed()); }
void jointReadbackTests() {
  // Cover both PCA addresses, first/last installed channels, and pulse high bits.
  // Success must cost one four-byte read, not four single-register reads.
  for(uint8_t id:{0,14,15,17}) {
    const auto &servo=kServos[id];const uint16_t value=uint16_t(300+id*7);
    assert(writeJoint(id,value));Wire.reads.clear();
    assert(verifyJoint(id,value) && !faulted && !offConfirmed);
    assert(Wire.reads.size()==1);
    const auto &r=Wire.reads[0];
    assert(r.address==kBoardAddress[servo.board] && r.pointer==6+4*servo.channel && r.count==4);
    assert(Wire.rx.empty());assert(outputsOff());
  }
  const auto reset=[]() { faulted=false;message="Ready; outputs disabled";assertOff(); };
  const auto expectFault=[](const char *why) {
    assert(faulted && strcmp(message,why)==0);assertOff();assert(!phoneControl.claimed());
  };
  // Corruption of any ON/OFF byte, including the full-off flag, still shuts down
  // both boards and revokes the current phone owner.
  for(uint8_t index=0;index<4;++index) {
    const auto token=claim();request("/api/phone/action",token,"stand",1);
    Wire.reg[1][6+4*2+index]^=index==3?0x10:1;
    assert(!verifyJoint(17,data.joints[17].center));
    expectFault("Servo target mismatch; disconnect servo battery");reset();
  }
  // Every truncated transfer is a read failure even if its received prefix
  // matches. Check actual buffer underruns independently of requestFrom count.
  for(int count=0;count<4;++count) {
    const auto token=claim();request("/api/phone/action",token,"stand",1);
    Wire.nextBurstCount=count;
    assert(!verifyJoint(0,data.joints[0].center));
    expectFault("Servo readback failed; disconnect servo battery");reset();
    const auto next=claim();request("/api/phone/action",next,"stand",1);
    Wire.nextBurstAvailable=count;
    assert(!verifyJoint(17,data.joints[17].center));
    expectFault("Servo readback failed; disconnect servo battery");reset();
  }
  auto token=claim();request("/api/phone/action",token,"stand",1);
  Wire.failNextPointerWrite=true;
  assert(!verifyJoint(0,data.joints[0].center));
  expectFault("Servo readback failed; disconnect servo battery");reset();
  // A lost auto-increment bit cannot silently validate a stale target.
  token=claim();request("/api/phone/action",token,"stand",1);
  Wire.reg[1][0]&=uint8_t(~0x20);
  assert(!verifyJoint(17,data.joints[17].center));
  expectFault("Servo target mismatch; disconnect servo battery");
  Wire.reg[1][0]|=0x20;reset();
}
void finishCycle(const String &token) {
  const uint32_t started=fakeNow;
  while(cycle.active() && uint32_t(fakeNow-started)<120000) {
    fakeNow+=25;
    if(uint32_t(fakeNow-phoneControl.lastBeat())>=400)request("/api/phone/beat",token);
    loop();
  }
  assert(!cycle.active() && !faulted);
}
void heldBeat(const String &token,const char *id) {
  request("/api/phone/beat",token,"",0,"0","3","1",200,nullptr,false,id);
}
void finishHold(const String &token,uint32_t seq,const char *id,int expected=200) {
  request("/api/phone/action",token,"finish",seq,"0","3","1",expected,nullptr,false,id);
}
void holdState(bool active,bool requested,uint32_t id) {
  PhoneRequest r;r.method="GET";r.path="/api/phone/state";int code=0;
  const auto s=handlePhone(r,code).value;assert(code==200);
  assert(s.find("\"drive_version\":12")!=std::string::npos);
  assert(s.find("\"hold_version\":2")!=std::string::npos);
  assert(s.find(std::string("\"hold_active\":")+(active?"true":"false"))!=std::string::npos);
  assert(s.find(std::string("\"hold_requested\":")+(requested?"true":"false"))!=std::string::npos);
  assert(s.find("\"hold_id\":"+std::to_string(id))!=std::string::npos);
}
void heldTick(const String &token,const char *id) {
  fakeNow+=25;
  if(uint32_t(fakeNow-phoneControl.lastBeat())>=400)heldBeat(token,id);
  loop();
}
uint16_t pwmTicks(uint8_t id) {
  const auto &servo=kServos[id];
  const auto *r=&Wire.reg[servo.board][6+4*servo.channel];
  // Inspect the command actually sent to the PCA mock, including enable bits;
  // checking only the trajectory's swingMask would miss serial execution.
  assert(r[0]==0 && r[1]==0 && !(r[3]&0x10));
  const uint16_t ticks=uint16_t(r[2])|(uint16_t(r[3])<<8);
  assert(ticks>=data.joints[id].low && ticks<=data.joints[id].high);
  return ticks;
}
bool wroteJoint(uint8_t id) {
  const auto &servo=kServos[id];
  return std::any_of(pwmWrites.begin(),pwmWrites.end(),[&](const auto &w) {
    return w.address==kBoardAddress[servo.board] && w.channel==servo.channel && w.on==0 && w.off==pwmTicks(id);
  });
}
void assertPwmTargets() {
  assert(!faulted && motion.armed);
  for(uint8_t id=0;id<18;++id)
    assert(pwmTicks(id)==(cycle.active()?cycle.position[id]:data.joints[id].center));
}
void assertSerialHoldState(bool active,bool requested,uint32_t id,bool recovering) {
  assert(Serial.output.find("\"hold_version\":2")!=std::string::npos);
  assert(Serial.output.find(std::string("\"hold_active\":")+(active?"true":"false"))!=std::string::npos);
  assert(Serial.output.find(std::string("\"hold_requested\":")+(requested?"true":"false"))!=std::string::npos);
  assert(Serial.output.find("\"hold_id\":"+std::to_string(id))!=std::string::npos);
  assert(Serial.output.find(std::string("\"hold_recovering\":")+(recovering?"true":"false"))!=std::string::npos);
}
void serialOwnerProtectionTests() {
  const auto token=claim();
  request("/api/phone/action",token,"stand",1);
  serialCommand("201 usb_stop");
  assert(motion.armed && motion.standActive && phoneControl.matches(token.c_str()));assertPwmTargets();
  assert(Serial.output.find("\"control_owner\":\"phone\"")!=std::string::npos);
  assertSerialHoldState(false,false,0,false);

  request("/api/phone/action",token,"hold",2,"0","3","1",200,"2");
  const auto began=fakeNow;
  while(cycle.active() && cycle.forwardFrame<5 && uint32_t(fakeNow-began)<10000)heldTick(token,"2");
  assert(cycle.active() && cycle.forwardFrame>=5);
  uint16_t previous[18];memcpy(previous,cycle.position,sizeof(previous));
  const auto beat=motion.lastBeat,phoneBeat=phoneControl.lastBeat();
  serialCommand("202 usb_stop");
  assert(cycle.active() && cycle.holdRequested && cycle.holdId==2 && phoneControl.matches(token.c_str()));
  assert(motion.lastBeat==beat && phoneControl.lastBeat()==phoneBeat);
  assert(memcmp(previous,cycle.position,sizeof(previous))==0);assertPwmTargets();
  assertSerialHoldState(true,true,2,false);

  finishHold(token,3,"2");heldTick(token,nullptr);
  assert(cycle.active() && cycle.recovering && !cycle.holdRequested);
  serialCommand("203 usb_stop");
  assert(cycle.active() && cycle.recovering && phoneControl.matches(token.c_str()));
  assertSerialHoldState(true,false,2,true);
  finishCycle(token);assert(motion.standActive);assertPwmTargets();
  serialCommand("204 usb_stop");
  assert(motion.armed && motion.standActive && phoneControl.matches(token.c_str()));
  assertSerialHoldState(false,false,0,false);
  serialCommand("205 stop");assertOff();assert(!phoneControl.claimed());
  assertSerialHoldState(false,false,0,false);

  const auto fresh=claim();request("/api/phone/action",fresh,"hold",1,"0","3","1",200,"2");
  serialCommand("x");assertOff();assert(!phoneControl.claimed());
  serialCommand("206 stand_hold");assert(motion.armed && motion.standActive);
  serialCommand("207 usb_stop");assertOff();assert(!phoneControl.claimed());
}
void coordinatedPhoneTests() {
  const uint8_t thighs[3][2]={{1,13},{10,7},{4,16}}; // RF/LR, LF/RR, RM/LM
  const char *modes[]={"0","1","-1","2","3","4"};
  for(const auto *mode:modes) {
    auto token=claim();
    request("/api/phone/action",token,"preview",1,mode,"3","1",200,"2");
    assert(cycle.active() && cycle.driveGait==2);assertGaitTelemetry(2);assertPwmTargets();
    unsigned concurrentRise[3]={},concurrentHigh[3]={};
    const auto started=fakeNow;
    while(cycle.active() && uint32_t(fakeNow-started)<15000) {
      uint16_t before[18];for(uint8_t id=0;id<18;++id)before[id]=pwmTicks(id);
      pwmWrites.clear();heldTick(token,nullptr);
      if(!cycle.active())break;
      assertPwmTargets();
      for(unsigned pair=0;pair<3;++pair) {
        const auto a=thighs[pair][0],b=thighs[pair][1];
        const int riseA=(int(pwmTicks(a))-int(before[a]))*data.joints[a].direction;
        const int riseB=(int(pwmTicks(b))-int(before[b]))*data.joints[b].direction;
        if(riseA>0 && riseB>0) {
          // Both commands must be emitted in this same main-loop update.
          assert(wroteJoint(a) && wroteJoint(b));++concurrentRise[pair];
        }
        const int liftA=(int(pwmTicks(a))-data.joints[a].center)*data.joints[a].direction;
        const int liftB=(int(pwmTicks(b))-data.joints[b].center)*data.joints[b].direction;
        if(liftA>=50 && liftB>=50)++concurrentHigh[pair];
      }
    }
    assertOff();
    for(unsigned pair=0;pair<3;++pair) {
      // A sequential gait or a cosmetic two-leg mask cannot satisfy these
      // sustained, substantial simultaneous lifts in the emitted PWM stream.
      const int direction=std::atoi(mode);
      const unsigned begin=CoordinatedPreviewData::groupStart(direction,pair);
      const unsigned end=CoordinatedPreviewData::groupEnd(direction,pair);
      unsigned liftSamples=0;
      for(unsigned f=begin+1;f<=end;++f)
        liftSamples+=CoordinatedPreviewData::frame(direction,f).phase==2;
      assert(liftSamples>=4);
      assert(concurrentRise[pair]>=liftSamples*5/8);
      assert(concurrentHigh[pair]>=(end-begin)*5/18);
    }
    stop();

    // Release each of the three airborne pairs in every direction. The actual
    // HTTP finish must freeze forward progression, land smoothly, and finally
    // keep all 18 outputs enabled at saved neutral (rather than hard-off).
    for(unsigned pair=0;pair<(std::atoi(mode)==0?3u:4u);++pair) {
      token=claim();
      request("/api/phone/action",token,"hold",1,mode,"3","1",200,"2");
      holdState(true,true,1);
      const auto began=fakeNow;
      const int direction=std::atoi(mode);
      unsigned releaseFrame=0;
      if(pair==3) {
        // Also release in the new all-planted steering push.
        releaseFrame=CoordinatedPreviewData::groupEnd(direction,2)+1;
        assert(CoordinatedPreviewData::frame(direction,releaseFrame).phase==9);
      } else {
        const unsigned begin=CoordinatedPreviewData::groupStart(direction,pair);
        const unsigned end=CoordinatedPreviewData::groupEnd(direction,pair);
        for(unsigned f=begin+1;f<=end;++f) {
          if(CoordinatedPreviewData::frame(direction,f).phase==6) {releaseFrame=f;break;}
        }
        assert(releaseFrame>begin);
      }
      const auto releasedMask=CoordinatedPreviewData::frame(direction,releaseFrame).swingMask;
      while(cycle.forwardFrame<releaseFrame && uint32_t(fakeNow-began)<12000)heldTick(token,"1");
      assert(cycle.active() && cycle.forwardFrame==releaseFrame);assertPwmTargets();
      uint16_t released[18];for(uint8_t id=0;id<18;++id)released[id]=pwmTicks(id);
      finishHold(token,2,"1");holdState(true,false,1);
      const auto releasedAt=fakeNow;
      while(cycle.active() && uint32_t(fakeNow-releasedAt)<SupportedCycle::recoveryTimeoutMs) {
        uint16_t before[18];for(uint8_t id=0;id<18;++id)before[id]=pwmTicks(id);
        const bool landing=!cycle.recovering || cycle.recoveryStage<0;
        pwmWrites.clear();heldTick(token,"1");
        assertPwmTargets();
        if(cycle.active())assert(cycle.forwardFrame==releaseFrame && !cycle.holdRequested);
        for(uint8_t id=0;id<18;++id) {
          assert(std::abs(int(pwmTicks(id))-int(before[id]))<=SupportedCycle::recoveryMaxTicks);
          if(landing && !(releasedMask & (1 << (id/3))))
            assert(pwmTicks(id)==released[id]); // planted legs stay fixed during landing
        }
      }
      assert(!cycle.active() && motion.standActive && motion.armed && !offConfirmed);
      holdState(false,false,0);assertPwmTargets();stop();
    }
  }
}
void coordinatedPhoneLongHoldTests() {
  const char *modes[]={"0","1","-1","2","3","4"};
  for(unsigned directionIndex=0;directionIndex<6;++directionIndex) {
    const auto *mode=modes[directionIndex];
    const int direction=std::atoi(mode);
    const auto token=claim();
    request("/api/phone/action",token,"hold",1,mode,"3","1",200,"2");
    holdState(true,true,1);assert(cycle.continuous && cycle.repeatTotal==0);
    const auto began=fakeNow;unsigned boundaries=0;
    // Exercise the actual phone gait through the real HTTP handler and loop,
    // with phone heartbeats only. A run must exceed BOTH five cycles and the
    // longest former whole-run watchdog, with no finite restart commands.
    while(cycle.active() && (cycle.repeatIndex<16 || uint32_t(fakeNow-began)<=45000) &&
          uint32_t(fakeNow-began)<300000) {
      const auto before=cycle.repeatIndex;
      heldTick(token,"1");assertPwmTargets();
      assert(cycle.active() && cycle.continuous && cycle.holdRequested && cycle.holdId==1);
      assert(cycle.repeatTotal==0 && cycle.driveGait==2 && cycle.turnDirection==direction);
      if(cycle.repeatIndex!=before) {
        ++boundaries;assert(cycle.repeatIndex==before+1);
        assert(cycle.phase!=SupportedCycle::Neutral && cycle.phase!=SupportedCycle::Finish);
      }
    }
    assert(cycle.active() && cycle.repeatIndex>=16 && boundaries>=15);
    assert(uint32_t(fakeNow-began)>45000 && uint32_t(fakeNow-began)<300000);

    // Release an airborne pair after the long run. The forward frame must
    // freeze immediately, planted feet stay fixed while the pair lands, and
    // recovery must emit bounded PWM changes before standing at saved neutral.
    const unsigned pair=directionIndex%3;
    const unsigned begin=CoordinatedPreviewData::groupStart(direction,pair);
    const unsigned end=CoordinatedPreviewData::groupEnd(direction,pair);
    unsigned releaseFrame=0;
    for(unsigned frame=begin+1;frame<=end;++frame)
      if(CoordinatedPreviewData::frame(direction,frame).phase==6) {releaseFrame=frame;break;}
    assert(releaseFrame>begin);
    const auto seekStarted=fakeNow;
    while(cycle.active() && cycle.forwardFrame!=releaseFrame && uint32_t(fakeNow-seekStarted)<20000)
      heldTick(token,"1");
    assert(cycle.active() && cycle.forwardFrame==releaseFrame);assertPwmTargets();
    const auto releasedMask=CoordinatedPreviewData::frame(direction,releaseFrame).swingMask;
    const auto releasedIndex=cycle.repeatIndex;
    uint16_t released[18];for(uint8_t id=0;id<18;++id)released[id]=pwmTicks(id);
    finishHold(token,2,"1");holdState(true,false,1);
    heldBeat(token,"1");assert(!cycle.holdRequested); // A delayed beat cannot undo release.
    const auto releasedAt=fakeNow;
    while(cycle.active() && uint32_t(fakeNow-releasedAt)<SupportedCycle::recoveryTimeoutMs) {
      uint16_t before[18];for(uint8_t id=0;id<18;++id)before[id]=pwmTicks(id);
      const bool landing=!cycle.recovering || cycle.recoveryStage<0;
      heldTick(token,nullptr);assertPwmTargets();
      if(cycle.active())assert(cycle.forwardFrame==releaseFrame && cycle.repeatIndex==releasedIndex && !cycle.holdRequested);
      for(uint8_t id=0;id<18;++id) {
        assert(std::abs(int(pwmTicks(id))-int(before[id]))<=SupportedCycle::recoveryMaxTicks);
        if(landing && !(releasedMask & (1 << (id/3))))assert(pwmTicks(id)==released[id]);
      }
    }
    assert(!cycle.active() && motion.standActive && motion.armed && !offConfirmed);
    assert(phoneControl.matches(token.c_str()));holdState(false,false,0);assertPwmTargets();

    // The next press starts directly from standing. Old release/heartbeat
    // packets cannot finish or refresh it, and a missing current held-ID must
    // settle the robot despite a live page lease. No USB or new claim is needed.
    request("/api/phone/action",token,"hold",3,mode,"3","1",200,"2");holdState(true,true,3);
    const auto lastHeldBeat=cycle.lastHoldBeat;
    finishHold(token,4,"1");heldBeat(token,"1");
    assert(cycle.holdRequested && cycle.lastHoldBeat==lastHeldBeat);
    const auto repressStarted=fakeNow;
    while(cycle.active() && cycle.forwardFrame!=releaseFrame && uint32_t(fakeNow-repressStarted)<20000)
      heldTick(token,"3");
    assert(cycle.active() && cycle.forwardFrame==releaseFrame && cycle.holdRequested);
    const auto expiredAt=fakeNow;
    while(cycle.holdRequested && uint32_t(fakeNow-expiredAt)<SupportedCycle::holdRefreshMs+100)
      heldTick(token,"1");
    assert(!cycle.holdRequested && phoneControl.matches(token.c_str()));
    heldBeat(token,"3");assert(!cycle.holdRequested);
    finishCycle(token);assert(motion.standActive && motion.armed && !offConfirmed);
    assertPwmTargets();stop();
  }
}
void phoneHoldTests() {
  // Real HTTP handler, real cycle runner and real main loop: an exact held run
  // can exceed the former five-cycle cap and the former whole-run watchdog.
  auto token=claim();
  request("/api/phone/action",token,"hold",1);holdState(true,true,1);
  assert(cycle.continuous && cycle.repeatTotal==0);
  const auto began=fakeNow;unsigned boundaries=0;
  while(cycle.active() && cycle.repeatIndex<16 && uint32_t(fakeNow-began)<180000) {
    const auto before=cycle.repeatIndex;
    heldTick(token,"1");
    if(cycle.repeatIndex!=before) {
      ++boundaries;
      assert(cycle.phase!=SupportedCycle::Phase::Neutral && cycle.phase!=SupportedCycle::Phase::Finish);
      const auto frame=cycle.forwardFrame;
      heldTick(token,"1");
      assert(cycle.forwardFrame!=frame); // next frame, without a dwell
    }
  }
  assert(cycle.active() && cycle.repeatIndex==16 && boundaries==15);
  assert(uint32_t(fakeNow-began)>45000); // watchdog renewed only on completed cycles
  const auto finishingIndex=cycle.repeatIndex;
  finishHold(token,2,"1");holdState(true,false,1);
  heldBeat(token,"1");assert(!cycle.holdRequested); // delayed beat cannot revive release
  while(cycle.active()) {
    heldTick(token,"1");
    if(cycle.active())assert(cycle.repeatIndex==finishingIndex);
  }
  assert(motion.standActive && motion.armed && !faulted);holdState(false,false,0);stop();

  // A release can beat its delayed start over HTTP. Consuming its higher
  // sequence makes the eventual start a replay, even though no run existed.
  token=claim();finishHold(token,2,"1");assertOff();
  request("/api/phone/action",token,"hold",1,"0","3","1",403);assertOff();
  request("/api/phone/action",token,"hold",3);holdState(true,true,3);
  finishHold(token,4,"1");assert(cycle.holdRequested); // old identity cannot stop new press
  heldBeat(token,"1");assert(cycle.holdRequested);
  for(int i=0;i<40;++i)heldTick(token,"1");
  holdState(true,false,3); // old-ID beats maintain page lease, not current press
  heldBeat(token,"3");assert(!cycle.holdRequested);
  finishCycle(token);assert(motion.standActive);stop();

  // Missing held_id is a valid page heartbeat, but the button expires after
  // one second. An exact-ID heartbeat arriving at the deadline also cannot
  // revive the request, because expiration happens before refresh.
  token=claim();request("/api/phone/action",token,"hold",1);
  for(int i=0;i<40;++i)heldTick(token,nullptr);
  holdState(true,false,1);finishCycle(token);assert(motion.standActive);stop();
  token=claim();request("/api/phone/action",token,"hold",1);
  fakeNow+=SupportedCycle::holdRefreshMs;
  heldBeat(token,"1");holdState(true,false,1);finishCycle(token);stop();

  // Hold retains the same explicit gait acknowledgment and strict input
  // checks as finite driving. The finite API still rejects six cycles.
  token=claim();
  request("/api/phone/action",token,"hold",1,"0","3","1",400,"1");assertOff();
  request("/api/phone/action",token,"drive",2,"0","3","6",400);assertOff();
  request("/api/phone/action",token,"hold",3,"0","3","1",200,"1",true);
  assert(cycle.driveGait==1);holdState(true,true,3);
  for(const auto *bad:{"0","-1","nope","4294967296"}) {
    request("/api/phone/beat",token,"",0,"0","3","1",400,nullptr,false,bad);
    assert(cycle.holdRequested);
  }
  finishHold(token,4,"3");finishCycle(token);assert(motion.standActive);stop();

  // Stop is immediate and invalidates ownership, unlike graceful finish.
  token=claim();request("/api/phone/action",token,"hold",1);stop();
  request("/api/phone/beat",token,"",0,"0","3","1",403,nullptr,false,"1");
  request("/api/phone/action",token,"hold",2,"0","3","1",403);assertOff();
  token=claim();request("/api/phone/action",token,"hold",1);
  fakeNow+=PhoneControl::leaseMs;loop();assertOff();assert(!phoneControl.claimed());

  // A live press cannot defeat a stalled scheduler's bounded cycle watchdog.
  token=claim();request("/api/phone/action",token,"hold",1);
  const auto stalledAt=fakeNow;
  while(uint32_t(fakeNow-stalledAt)<45200) {fakeNow+=400;heldBeat(token,"1");}
  assert(cycle.holdRequested);loop();assertOff();stop();

  // Millis rollover and a saturated cycle count do not accidentally stop or
  // create an enormous whole-run timeout. Release still reaches standing.
  fakeNow=0xfffff000U;token=claim();request("/api/phone/action",token,"hold",1);
  cycle.repeatIndex=UINT32_MAX;
  const auto oldStarted=cycle.started;
  unsigned ticks=0;
  while(cycle.active() && cycle.started==oldStarted && ticks++<2000)heldTick(token,"1");
  assert(cycle.active() && cycle.started!=oldStarted && cycle.repeatIndex==UINT32_MAX);
  assert(fakeNow<0xfffff000U);
  finishHold(token,2,"1");finishCycle(token);assert(motion.standActive);stop();
}
#ifndef PHONE_INTEGRATION_NO_MAIN
int main() {
  const auto original=fixture();assert(validApp(original));
  Preferences seed;seed.begin("hexacalapp",false);seed.putBytes("table",&original,sizeof(original));
  const auto saved=Preferences::values;const auto writes=Preferences::writes;
  setup();assertOff();assert(phoneReady() && !faulted);assert(memcmp(&data,&original,sizeof(data))==0);
  serialTelemetryBudgetTests();
  jointReadbackTests();

  auto token=claim();assertOff();assert(phoneControl.matches(token.c_str()));
  request("/api/phone/claim",{},"",0,"0","3","1",409);
  PhoneRequest state;state.method="GET";state.path="/api/phone/state";int status=0;
  auto visible=handlePhone(state,status).value;
  assert(status==200 && visible.find(token.value)==std::string::npos && visible.find("password")==std::string::npos);

  request("/api/phone/action",token,"stand",1);assert(motion.standActive && motion.armed);
  auto beat=motion.lastBeat;fakeNow+=100;serialCommand("1 beat");assert(motion.lastBeat==beat);
  serialCommand("2 count 15");assert(data.count==18 && phoneControl.claimed());
  serialCommand("3 stop");assertOff();assert(!phoneControl.claimed());
  request("/api/phone/action",token,"stand",2,"0","3","1",403);assertOff();

  token=claim();request("/api/phone/action",token,"stand",1);
  fakeNow+=PhoneControl::leaseMs;
  request("/api/phone/action",token,"stand",2,"0","3","1",403);assertOff();assert(!phoneControl.claimed());

  token=claim();request("/api/phone/action",token,"stand",1);stop();
  const auto fresh=claim();assert(fresh!=token);
  request("/api/phone/action",token,"drive",UINT32_MAX,"0","3","1",403);assertOff();
  request("/api/phone/release",fresh,"",1);assertOff();assert(!phoneControl.claimed());

  token=claim();request("/api/phone/action",token,"stand",1);
  Serial.feed(std::string(100,'a')+"\n");loop();loop();
  assertOff();assert(!phoneControl.claimed());
  request("/api/phone/action",token,"drive",2,"0","3","1",403);assertOff();

  serialCommand("4 stand_hold");assert(motion.armed);
  request("/api/phone/claim",{},"",0,"0","3","1",409);stop();
  token=claim();request("/api/phone/action",token,"preview",1);
  assert(cycle.active() && cycle.driveGait==0);assertGaitTelemetry(0);finishCycle(token);assertOff();
  request("/api/phone/action",token,"drive",2);finishCycle(token);assert(motion.standActive && motion.armed);
  // Completion must not turn an old phone heartbeat into an indefinite hold.
  fakeNow=phoneControl.lastBeat()+PhoneControl::leaseMs;loop();assertOff();assert(!phoneControl.claimed());

  // Existing six-token USB clients keep the standard gait; the optional seventh
  // token chooses overlap. Read-back identifies exactly which schedule is active.
  serialCommand("10 drive 0 1 3 0");
  assert(cycle.active() && cycle.driveGait==0);
  assert(Serial.output.find("\"drive_gait\":0")!=std::string::npos);stop();
  serialCommand("11 drive 0 1 3 0 0");assert(cycle.active() && cycle.driveGait==0);stop();
  serialCommand("12 drive 0 1 3 0 1");assert(cycle.active() && cycle.driveGait==1);
  assert(Serial.output.find("\"drive_gait\":1")!=std::string::npos);assertGaitTelemetry(1);stop();
  const char *badSerial[]={
    "13 drive 0 1 3 0 -1", "14 drive 0 1 3 0 3", "15 drive 0 1 3 0 256",
    "16 drive 0 1 3 0 nope", "17 drive 0 1 3 0 999999999999999999999",
    "18 drive 0 1 3 0 1 ignored", "19 drive 1 1 3 0 1", "20 drive -1 1 3 0 1"
  };
  for(const auto *command:badSerial) {
    serialCommand(command);assertOff();assert(cycle.driveGait==0);
    assert(Serial.output.find("\"ok\":false")!=std::string::npos);
  }

  // A fresh overlap preview does not need a floor-test acknowledgment. A floor
  // run does, at every pace, and changing gait never edits the calibration table.
  token=claim();
  request("/api/phone/action",token,"preview",1,"0","3","1",200,"1");
  assert(cycle.active() && cycle.driveGait==1);assertGaitTelemetry(1);
  finishCycle(token);assertOff();assertGaitTelemetry(0);
  request("/api/phone/action",token,"drive",2,"0","0","1",400,"1");assertOff();
  request("/api/phone/action",token,"drive",3,"0","3","1",400,"1");assertOff();
  request("/api/phone/action",token,"drive",4,"0","3","2",200,"1",true);
  assert(cycle.driveGait==1 && cycle.repeatTotal==2);finishCycle(token);
  assert(motion.standActive && motion.armed);stop();

  token=claim();uint32_t badSequence=0;
  for(const auto *bad:{"-1","3","256","nope","4294967296","999999999999999999999"}) {
    request("/api/phone/action",token,"preview",++badSequence,"0","3","1",400,bad);
    assertOff();assert(cycle.driveGait==0);
  }
  for(const auto *mode:{"-1","1","2","3","4"}) {
    request("/api/phone/action",token,"preview",++badSequence,mode,"3","1",400,"1");assertOff();
  }
  // Rejected starts still consume their sequence; neither replay nor queued
  // movement may restart a stopped robot, even with a previously valid token.
  request("/api/phone/action",token,"preview",badSequence,"0","3","1",403,"1");
  assertOff();
  request("/api/phone/action",token,"preview",++badSequence,"0","3","1",200,"1");
  fakeNow+=1000;request("/api/phone/beat",token);loop();assert(cycle.active());stop();
  request("/api/phone/action",token,"drive",++badSequence,"0","3","1",403,"1",true);
  assertOff();

  // Phone leases, scheduler deadlines and release also cross millis rollover.
  fakeNow=0xfffff000U;token=claim();
  request("/api/phone/action",token,"preview",1,"0","3","1",200,"1");
  finishCycle(token);assert(fakeNow<0xfffff000U);assertOff();stop();

  serialOwnerProtectionTests();coordinatedPhoneTests();coordinatedPhoneLongHoldTests();phoneHoldTests();

  token=claim();Adafruit_PWMServoDriver::failWrite=true;
  request("/api/phone/action",token,"stand",1);assert(faulted);assertOff();assert(!phoneControl.claimed());
  assert(memcmp(&data,&original,sizeof(data))==0);
  assert(Preferences::values==saved && Preferences::writes==writes);
  puts("Phone handler integration: bounded TX ring configured before begin and real reply burst fits; USB cleanup preserves phone ownership while explicit Stop remains global; all six directions emit simultaneous paired PWM, hold beyond 15 cycles and 45 seconds, release to neutral and restart from standing; legacy continuous hold, release/races, exact-ID timeout, per-cycle watchdog, finite/legacy regression, Stop/lease, rollover and calibration invariance passed");
}

#endif
