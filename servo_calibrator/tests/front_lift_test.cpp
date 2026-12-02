#include "../../firmware/HexapodCalibrator/SupportedCycle.h"
#include <cassert>
#include <cstring>
#include <cstdlib>
#include <cstdio>

AppCalibration fixture(uint8_t count) {
  auto c=defaultApp();c.count=count;
  for(int i=0;i<count;i++)c.joints[i]={300,150,500,int8_t(i%3==1?-1:1),15};
  c.joints[1]={312,152,397,-1,15};c.joints[10]={260,150,400,-1,15};
  // Stationary knees need no extra movement margin.
  c.joints[2]={499,150,500,1,15};sealApp(c);return c;
}
void exercise(uint8_t count,uint32_t origin) {
  auto c=fixture(count);const auto before=c;SupportedCycle m;
  assert(m.startFrontLift(c,origin));assert(!m.startFrontLift(c,origin));
  assert(m.bent[1]==242&&m.bent[10]==190);
  for(uint32_t t=0;t<=17000;t+=50) {
    uint16_t prev[18];memcpy(prev,m.position,sizeof(prev));m.update(origin+t);
    for(int i=0;i<count;i++) {
      assert(permitted(c.joints[i],m.position[i],true));
      assert(abs(int(m.position[i])-prev[i])<=2);
      if(i!=1&&i!=10)assert(m.position[i]==c.joints[i].center);
    }
    for(int i=count;i<18;i++)assert(m.position[i]==0);
    if(t<2000)assert(m.phase==SupportedCycle::Neutral);
    if(t>=6000&&t<11000) {
      assert(m.phase==SupportedCycle::Crouch);
      assert(m.position[1]==242&&m.position[10]==190);
    }
    if(t>=15000)for(int i=0;i<count;i++)assert(m.position[i]==c.joints[i].center);
  }
  assert(!m.active()&&!m.frontLift&&!m.timedOut);
  assert(!memcmp(&c,&before,sizeof(c)));
}
int main() {
  exercise(15,0);exercise(18,0);exercise(18,0xfffff000UL);
  auto c=fixture(18);uint16_t out[18]={};assert(SupportedCycle::frontLiftPlan(c,out));
  for(int i=0;i<18;i++) {
    auto bad=c;bad.joints[i].flags=7;sealApp(bad);
    assert(!SupportedCycle::frontLiftPlan(bad,out));
    bad=c;bad.joints[i].direction=0;sealApp(bad);
    assert(!SupportedCycle::frontLiftPlan(bad,out));
  }
  auto limited=c;limited.joints[10].low=186;sealApp(limited);
  assert(!SupportedCycle::frontLiftPlan(limited,out));
  limited.joints[10].low=185;sealApp(limited);
  assert(SupportedCycle::frontLiftPlan(limited,out));
  auto reverse=c;reverse.joints[10].direction=1;sealApp(reverse);
  assert(SupportedCycle::frontLiftPlan(reverse,out)&&out[10]==330);
  SupportedCycle m;assert(m.startFrontLift(c,0));m.update(2000);m.update(2050);
  auto step=m.step;m.update(5000);assert(m.step==step+1);
  m.update(24000);assert(!m.active()&&!m.frontLift&&m.timedOut);
  assert(m.startFrontLift(c,25000));m.stop();assert(!m.frontLift);
  auto before=m.position[1];assert(!m.update(40000)&&before==m.position[1]);
  c.joints[2].center=300;sealApp(c);assert(m.start(c,41000));assert(!m.frontLift);
  puts("PASS: front lift isolates two thighs, preserves calibration, respects limits, timing, stop and rollover");
}
