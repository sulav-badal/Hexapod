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
  SupportedCycle m;assert(m.startSequence(c,origin));const auto before=c;
  assert(!m.startSequence(c,origin)&&!m.startStep(c,origin,0,true)&&!m.start(c,origin));
  bool visited[17]={};uint32_t elapsed=0;
  for(;m.active()&&elapsed<45000;elapsed+=spacing) {
    const uint8_t dest=m.sequenceDest;
    uint16_t last[18];memcpy(last,m.position,sizeof(last));m.update(origin+elapsed);
    visited[m.sequenceDest]=true;
    for(int i=0;i<15;++i) {
      assert(permitted(c.joints[i],m.position[i],true));
      assert(abs(int(m.position[i])-last[i])<=(dest==16?1:3));
      if(dest>0&&dest<16&&i/3!=SupportedCycle::sequenceOrder[(dest-1)/3])assert(m.position[i]==last[i]);
      if(dest==16&&i%3)assert(m.position[i]==c.joints[i].center);
    }
    for(int i=15;i<18;++i)assert(m.position[i]==0);
  }
  assert(!m.active()&&!m.timedOut&&!m.sequence);
  for(bool seen:visited)assert(seen);
  if(spacing==1)assert(elapsed==27501);
  for(int i=0;i<15;++i)assert(m.position[i]==c.joints[i].center);
  assert(!memcmp(&before,&c,sizeof(c)));
}

int main() {
  const auto c=fixture();uint16_t points[17][18];
  assert(SupportedCycle::sequencePlan(c,points));
  for(int p=0;p<17;++p)for(int i=15;i<18;++i)assert(points[p][i]==0);
  for(int l=0;l<5;++l) {
    const int hip=SupportedCycle::sequenceOrder[l]*3;
    for(int p=1;p<=3;++p)for(int i=0;i<15;++i) {
      const int dest=l*3+p;
      if(i/3!=hip/3)assert(points[dest][i]==points[dest-1][i]);
      else {
        const int offset=i%3==0?(p>=2?30:0):p==3?0:i%3==1?60:15;
        assert(points[dest][i]==c.joints[i].center+offset*c.joints[i].direction);
      }
    }
  }
  exercise(c,0,1);exercise(c,0xfffff000UL,73);
  for(int i=0;i<15;++i) {
    auto bad=c;bad.joints[i].flags=7;sealApp(bad);
    SupportedCycle m;assert(!m.startSequence(bad,0)&&!m.active());
    bad=c;bad.joints[i].direction=0;sealApp(bad);assert(!m.startSequence(bad,0));
    bad=c;
    if(i%3==1)bad.joints[i].low=bad.joints[i].center-64;
    else bad.joints[i].high=bad.joints[i].center+(i%3==0?34:19);
    sealApp(bad);assert(!m.startSequence(bad,0));
  }
  auto bad=c;bad.count=18;sealApp(bad);SupportedCycle m;assert(!m.startSequence(bad,0));
  bad=c;bad.joints[0].center++;assert(!m.startSequence(bad,0));
  assert(m.startSequence(c,0));m.update(1000);m.update(1050);
  const auto step=m.step;m.update(2000);assert(m.step==step+1);
  m.update(45000);assert(!m.active()&&m.timedOut&&!m.sequence);
  for(int stopAt:{0,2000,8000,24000,27000}) {
    SupportedCycle stopped;assert(stopped.startSequence(c,0));
    for(int t=0;t<=stopAt;t+=50)stopped.update(t);
    uint16_t last[18];memcpy(last,stopped.position,sizeof(last));stopped.stop();
    assert(!stopped.update(40000)&&!stopped.active()&&!stopped.sequence);
    assert(!memcmp(last,stopped.position,sizeof(last)));
  }
  puts("PASS: five-leg sequence order, complete-plan guards, frame limits, timing, stop, timeout, rollover and calibration preservation");
}
