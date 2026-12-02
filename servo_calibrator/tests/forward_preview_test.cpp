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

void exercise(const AppCalibration &c,uint32_t origin,uint32_t spacing) {
  SupportedCycle m;assert(m.startForward(c,origin));const auto before=c;
  assert(!m.startForward(c,origin)&&!m.startSequence(c,origin)&&!m.start(c,origin));
  bool visited[501]={};uint32_t elapsed=0;
  for(;m.active()&&elapsed<(c.count==18?45000:35000);elapsed+=spacing) {
    uint16_t last[18];memcpy(last,m.position,sizeof(last));m.update(origin+elapsed);
    visited[m.forwardFrame]=true;
    const auto *offsets=SupportedCycle::forwardOffsets(c.count,m.forwardFrame);
    for(int i=0;i<c.count;++i) {
      assert(m.position[i]==int(c.joints[i].center)+offsets[i]*c.joints[i].direction);
      assert(m.position[i]>=c.joints[i].low+5&&m.position[i]<=c.joints[i].high-5);
      assert(abs(int(m.position[i])-last[i])<=(c.count==18?9:5));
    }
    for(int i=c.count;i<18;++i)assert(m.position[i]==0);
  }
  assert(!m.active()&&!m.timedOut&&!m.forward);
  for(int i=0;i<SupportedCycle::forwardFrameCount(c.count);++i)assert(visited[i]);
  if(spacing==1)assert(elapsed==(c.count==18?27001:23001));
  for(int i=0;i<c.count;++i)assert(m.position[i]==c.joints[i].center);
  assert(!memcmp(&before,&c,sizeof(c)));
}

int main() {
  const auto c=fixture();assert(SupportedCycle::forwardPlan(c));
  exercise(c,0,1);exercise(c,0xfffff000UL,73);
  auto six=c;six.count=18;
  six.joints[1]={312,152,397,-1,15};
  six.joints[7]={330,150,425,-1,15};
  six.joints[10]={260,150,400,-1,15};
  six.joints[15]={365,245,465,1,15};
  six.joints[16]={255,150,400,-1,15};
  six.joints[17]={450,220,500,1,15};sealApp(six);
  exercise(six,0,1);exercise(six,0xfffff000UL,73);
  for(int i=0;i<18;++i) {
    auto invalid=six;invalid.joints[i].flags=7;sealApp(invalid);
    SupportedCycle check;assert(!check.startForward(invalid,0));
    invalid=six;invalid.joints[i].high=invalid.joints[i].center;sealApp(invalid);
    assert(!check.startForward(invalid,0));
  }
  SupportedCycle expired;assert(expired.startForward(six,0));expired.update(45000);
  assert(!expired.active()&&expired.timedOut);
  for(int i=0;i<15;++i) {
    auto bad=c;bad.joints[i].flags=7;sealApp(bad);
    SupportedCycle m;assert(!m.startForward(bad,0)&&!m.active());
    bad=c;bad.joints[i].direction=0;sealApp(bad);assert(!m.startForward(bad,0));
    bad=c;bad.joints[i].high=bad.joints[i].center;sealApp(bad);assert(!m.startForward(bad,0));
  }
  auto bad=c;bad.count=18;sealApp(bad);SupportedCycle m;assert(!m.startForward(bad,0));
  bad=c;bad.joints[0].center++;assert(!m.startForward(bad,0));
  assert(m.startForward(c,0));m.update(1000);m.update(1050);
  const auto frame=m.forwardFrame;m.update(2000);assert(m.forwardFrame==frame+1);
  m.update(35000);assert(!m.active()&&m.timedOut&&!m.forward);
  for(int stopAt:{0,2000,8000,17000,22500}) {
    SupportedCycle stopped;assert(stopped.startForward(c,0));
    for(int t=0;t<=stopAt;t+=50)stopped.update(t);
    uint16_t last[18];memcpy(last,stopped.position,sizeof(last));stopped.stop();
    assert(!stopped.update(40000)&&!stopped.active()&&!stopped.forward);
    assert(!memcmp(last,stopped.position,sizeof(last)));
  }
  puts("PASS: forward trajectory, saved-limit margins, no catchup, release, timeout, rollover and calibration preservation");
}
