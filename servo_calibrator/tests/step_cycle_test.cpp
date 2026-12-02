#include "../../firmware/HexapodCalibrator/SupportedCycle.h"
#include <cassert>
#include <cstring>
#include <cstdio>
#include <cstdlib>
#include <initializer_list>

AppCalibration fixture() {
  auto c=defaultApp();
  const uint16_t centers[15]={408,272,475,375,280,455,350,280,305,405,225,480,330,250,295};
  const uint16_t low[15]={278,150,150,285,150,150,197,150,150,235,150,150,156,150,150};
  const uint16_t high[15]={500,497,500,455,490,500,500,500,455,500,465,500,475,500,440};
  for(int i=0;i<15;i++)c.joints[i]={centers[i],low[i],high[i],int8_t(i%3==1?-1:1),15};
  sealApp(c);return c;
}

void stepExercise(const AppCalibration &c,int leg,bool quick,uint32_t origin,uint32_t spacing) {
  SupportedCycle m;assert(m.startStep(c,origin,leg,quick));
  assert(!m.startStep(c,origin,leg,quick));assert(!m.start(c,origin));
  const auto before=c;bool phases[8]={};uint32_t elapsed=0;
  for(;m.active()&&elapsed<22000;elapsed+=spacing) {
    uint16_t last[18];memcpy(last,m.position,sizeof(last));m.update(origin+elapsed);
    phases[m.phase]=true;
    for(int i=0;i<c.count;i++) {
      assert(permitted(c.joints[i],m.position[i],true));
      assert(abs(int(m.position[i])-last[i])<=(quick?3:2));
      if(i/3!=leg)assert(m.position[i]==c.joints[i].center);
    }
    for(int i=c.count;i<18;i++)assert(m.position[i]==0);
    if(m.phase==SupportedCycle::Swing)assert(m.position[leg*3+1]==c.joints[leg*3+1].center+60*c.joints[leg*3+1].direction);
    if(m.phase==SupportedCycle::Lower)assert(m.position[leg*3]==c.joints[leg*3].center+30*c.joints[leg*3].direction);
    if(m.phase==SupportedCycle::Return)assert(m.position[leg*3+1]==c.joints[leg*3+1].center);
  }
  assert(!m.active()&&!m.timedOut&&!m.stepping&&!m.quick);
  for(int phase:{1,2,4,5,6,7})assert(phases[phase]);
  assert(elapsed>=uint32_t(quick?8000:12000));
  if(spacing==1)assert(elapsed==uint32_t(quick?8001:12001));
  for(int i=0;i<c.count;i++)assert(m.position[i]==c.joints[i].center);
  assert(!memcmp(&before,&c,sizeof(c)));
}
int main() {
  auto c=fixture();uint16_t points[5][18]={};
  for(int leg=0;leg<5;leg++)for(bool quick:{false,true}) {
    stepExercise(c,leg,quick,0,1);stepExercise(c,leg,quick,0xfffff000UL,73);
  }
  for(int leg:{-1,5,6,999})assert(!SupportedCycle::stepPlan(c,points,leg));
  auto bad=c;bad.joints[0].high=442;sealApp(bad);assert(!SupportedCycle::stepPlan(bad,points,0));
  bad=c;bad.joints[1].low=208;sealApp(bad);assert(!SupportedCycle::stepPlan(bad,points,0));
  bad=c;bad.joints[2].high=494;sealApp(bad);assert(!SupportedCycle::stepPlan(bad,points,0));
  for(bool quick:{false,true}) {
    SupportedCycle m;assert(m.startStep(c,0,0,quick));m.update(1000);m.update(1050);
    const auto step=m.step;m.update(1800);assert(m.step==step+1);
    m.update(quick?16000:22000);assert(!m.active()&&m.timedOut);
    assert(m.startStep(c,0,0,quick));m.update(1000);m.update(1500);m.stop();
    const auto pos=m.position[1];assert(!m.update(5000)&&m.position[1]==pos&&!m.stepping);
  }
  c.count=18;sealApp(c);assert(!SupportedCycle::stepPlan(c,points,5));
  for(int i=15;i<18;i++) { c.joints[i]={300,150,500,-1,15}; }
  sealApp(c);
  stepExercise(c,5,true,0,1);
  puts("PASS: supported step timing, all legs, waypoints, bounds, stop, delay, rollover and calibration preservation");
}
