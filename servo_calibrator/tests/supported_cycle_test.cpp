#include "../../firmware/HexapodCalibrator/SupportedCycle.h"
#include <cassert>
#include <cstring>
#include <cstdio>
#include <cstdlib>

AppCalibration fixture() {
  auto c=defaultApp();
  const uint16_t centers[15]={408,272,475,375,280,455,350,280,305,405,225,480,330,250,295};
  const uint16_t low[15]={278,150,150,285,150,150,197,150,150,235,150,150,156,150,150};
  const uint16_t high[15]={500,497,500,455,490,500,500,500,455,500,465,500,475,500,440};
  for(int i=0;i<15;i++)c.joints[i]={centers[i],low[i],high[i],int8_t(i%3==1?-1:1),15};
  sealApp(c);return c;
}
void exercise(const AppCalibration &c,uint32_t origin,uint32_t spacing,int leg=-1,bool larger=false) {
  SupportedCycle m;assert(m.start(c,origin,leg,larger));assert(m.leg==leg);assert(m.large==larger);assert(!m.start(c,origin));
  const auto before=c;bool sawBend=false,sawCrouch=false,sawReturn=false,sawFinish=false;
  uint32_t t=0;
  for(;m.active()&&t<(larger?32000u:24000u);t+=spacing) {
    uint16_t last[18];memcpy(last,m.position,sizeof(last));m.update(origin+t);
    for(int i=0;i<c.count;i++) {
      assert(permitted(c.joints[i],m.position[i],true));
      assert(abs(int(m.position[i])-last[i])<=1);
      if(i%3==0)assert(m.position[i]==c.joints[i].center);
      if(leg>=0&&i/3!=leg)assert(m.position[i]==c.joints[i].center);
    }
    for(int i=c.count;i<18;i++)assert(m.position[i]==0);
    if(m.phase==SupportedCycle::Bend)sawBend=true;
    if(m.phase==SupportedCycle::Crouch) {
      sawCrouch=true;for(int i=0;i<c.count;i++)assert(m.position[i]==m.bent[i]);
    }
    if(m.phase==SupportedCycle::Return)sawReturn=true;
    if(m.phase==SupportedCycle::Finish)sawFinish=true;
  }
  assert(!m.active()&&!m.timedOut&&m.leg==-1&&!m.large&&t>=(larger?21000u:14000u));
  assert(sawBend&&sawCrouch&&sawReturn&&sawFinish);
  for(int i=0;i<c.count;i++)assert(m.position[i]==c.joints[i].center);
  assert(!memcmp(&before,&c,sizeof(c)));
}
int main() {
  auto c=fixture();uint16_t plan[18]={};assert(SupportedCycle::plan(c,plan));
  assert(plan[1]==242&&plan[2]==490&&plan[11]==495);
  exercise(c,0,1);exercise(c,0xfffff000UL,7);exercise(c,0,73);
  for(int leg=0;leg<5;leg++) {
    exercise(c,0,1,leg);exercise(c,0xfffff000UL,73,leg);
    assert(SupportedCycle::plan(c,plan,leg));
    for(int i=0;i<15;i++) assert(plan[i]==c.joints[i].center+
      (i/3==leg?(i%3==1?30:(i%3==2?15:0))*c.joints[i].direction:0));
    exercise(c,0,1,leg,true);exercise(c,0xfffff000UL,73,leg,true);
    assert(SupportedCycle::plan(c,plan,leg,true));
    for(int i=0;i<15;i++) assert(plan[i]==c.joints[i].center+
      (i/3==leg?(i%3==1?60:(i%3==2?15:0))*c.joints[i].direction:0));
  }
  assert(!SupportedCycle::plan(c,plan,-1,true));
  assert(SupportedCycle::plan(c,plan,0,true));assert(plan[1]==212&&plan[2]==490);
  auto limited=c;limited.joints[1].low=230;sealApp(limited);
  assert(SupportedCycle::plan(limited,plan,0));assert(!SupportedCycle::plan(limited,plan,0,true));
  SupportedCycle large;
  assert(large.start(c,0,0,true));large.update(2000);large.update(2050);
  auto largeStep=large.step;large.update(2900);assert(large.step==largeStep+1);
  large.update(32000);assert(!large.active()&&large.timedOut&&!large.large);
  assert(large.start(c,0,0,true));large.stop();assert(!large.active()&&!large.large);
  const int invalidLegs[]={-2,5,6,999};
  for(int leg : invalidLegs)assert(!SupportedCycle::plan(c,plan,leg));
  SupportedCycle m;assert(m.start(c,0));m.update(1999);assert(m.phase==SupportedCycle::Neutral);
  m.update(2000);m.update(2050);const auto step=m.step;m.update(2900);
  assert(m.step==step+1); // Delayed loop advances just one interpolation frame.
  m.update(24000);assert(!m.active()&&m.timedOut);
  assert(m.start(c,25000));m.update(27000);m.update(27500);m.stop();
  auto position=m.position[1];assert(!m.update(50000)&&m.position[1]==position);
  for(int id=0;id<15;id++) {
    for(int flag=1;flag<=8;flag*=2) {
      auto bad=c;bad.joints[id].flags&=~flag;sealApp(bad);assert(!SupportedCycle::plan(bad,plan));
    }
    auto bad=c;bad.joints[id].direction=0;sealApp(bad);assert(!SupportedCycle::plan(bad,plan));
  }
  auto bad=c;bad.joints[11].high=499;sealApp(bad);assert(!SupportedCycle::plan(bad,plan));
  assert(!SupportedCycle::plan(bad,plan,3));assert(SupportedCycle::plan(bad,plan,0));
  bad=c;bad.joints[1].low=240;sealApp(bad);assert(!SupportedCycle::plan(bad,plan));
  bad=c;bad.joints[1].center=150;sealApp(bad);assert(!SupportedCycle::plan(bad,plan));
  c.count=18;sealApp(c);assert(!SupportedCycle::plan(c,plan));
  for(int i=15;i<18;i++)c.joints[i]={300,150,500,-1,15};
  sealApp(c);assert(SupportedCycle::plan(c,plan));assert(plan[16]==270&&plan[17]==285);
  exercise(c,0,1);
  exercise(c,0,1,5);
  assert(m.start(c,0,5));m.stop();c=fixture();assert(m.start(c,0,0));
  for(int i=15;i<18;i++)assert(m.position[i]==0);
  puts("PASS: supported cycle limits, directions, smoothing, stop, timeout, rollover and unchanged calibration");
}
