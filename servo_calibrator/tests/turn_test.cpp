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

AppCalibration sixFixture() {
  auto c=fixture();c.count=18;
  c.joints[1]={312,152,397,-1,15};c.joints[7]={330,150,425,-1,15};
  c.joints[10]={260,150,400,-1,15};c.joints[9].direction=c.joints[12].direction=-1;
  c.joints[15]={365,245,465,-1,15};c.joints[16]={255,150,400,-1,15};
  c.joints[17]={450,220,500,1,15};sealApp(c);return c;
}
int main() {
  static_assert(TurnPreviewData::version==3 && TurnPreviewData::count==429,
                "Expected the higher-clearance maneuver profile");
  const auto c=sixFixture(), before=c;
  for(int direction:{1,-1,2,3,4})for(bool hold:{false,true})for(uint32_t origin:{0UL,0xfffff000UL}) {
    SupportedCycle m;assert(m.startTurn(c,origin,direction,hold));bool visited[TurnPreviewData::count]={};
    for(uint32_t t=0;m.active()&&t<35000;t+=50) {
      m.update(origin+t);
      if(m.active())visited[m.forwardFrame]=true;
      const auto &f=TurnPreviewData::frame(direction,m.forwardFrame);
      for(int i=0;i<18;++i) {
        assert(m.position[i]==c.joints[i].center+f.offsets[i]*c.joints[i].direction);
        assert(m.position[i]>=c.joints[i].low+5 && m.position[i]<=c.joints[i].high-5);
        if(m.forwardFrame) {
          const auto &previous=TurnPreviewData::frame(direction,m.forwardFrame-1);
          assert(std::abs(f.offsets[i]-previous.offsets[i])<=6);
        }
      }
    }
    assert(!m.active()&&!m.timedOut&&m.holdReady==hold);
    for(bool v:visited)assert(v);
    assert(!memcmp(&before,&c,sizeof(c)));
    m.stop();assert(!m.holdReady&&!m.turnDirection&&!m.turnHold);
  }
  for(int direction:{0,5,-2}) {SupportedCycle m;assert(!m.startTurn(c,0,direction,false));}
  SupportedCycle wrong;assert(!wrong.startTurn(fixture(),0,1,false));
  for(int i=0;i<18;++i) {
    auto bad=c;bad.joints[i].flags=7;sealApp(bad);assert(!SupportedCycle::turnPlan(bad,1));
    bad=c;bad.joints[i].low=bad.joints[i].center-1;sealApp(bad);assert(!SupportedCycle::turnPlan(bad,1));
  }
  for(int stopAt:{0,2000,10000,19000,22000}) {
    SupportedCycle m;assert(m.startTurn(c,0,1,true));
    for(int t=0;t<=stopAt;t+=50)m.update(t);
    m.stop();assert(!m.update(35000)&&!m.active()&&!m.holdReady&&!m.turnDirection&&!m.turnHold);
  }
  SupportedCycle delayed;assert(delayed.startTurn(c,0,-1,true));delayed.update(1000);
  delayed.update(2000);assert(delayed.forwardFrame==1);
  delayed.update(35000);assert(delayed.timedOut&&!delayed.active()&&!delayed.holdReady);
  puts("PASS: five maneuver modes, preview release, floor hold, limits, Stop, timeout and rollover");
}
