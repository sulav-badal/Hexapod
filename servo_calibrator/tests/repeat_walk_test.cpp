#include "../../firmware/HexapodCalibrator/SupportedCycle.h"
#include <cassert>
#include <cstring>
#include <cstdio>
#include <cstdlib>
#include <initializer_list>
#include <vector>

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
  c.joints[10]={260,150,400,-1,15};c.joints[9].direction=-1;
  c.joints[15]={365,245,465,1,15};c.joints[16]={255,150,400,-1,15};
  c.joints[17]={450,220,500,1,15};sealApp(c);return c;
}
bool neutralFrame(uint16_t frame) {
  const auto *offsets=SupportedCycle::forwardOffsets(18,frame);
  for(int i=0;i<18;++i)if(offsets[i])return false;
  return true;
}
int main() {
  const auto c=sixFixture(),before=c;
  const uint16_t count=SixForwardPreviewData::count;
  // Legacy repeats retain every moving sample. Determine only the all-joint
  // neutral prefix/suffix from the trajectory, without using seam-cache code.
  uint16_t resume=0,end=count-1;
  while(resume+1<count&&neutralFrame(resume+1))++resume;
  while(end>resume+1&&neutralFrame(end-1))--end;
  assert(resume+1<count&&!neutralFrame(resume+1)&&neutralFrame(end));
  for(int total:{2,5})for(uint32_t origin:{0UL,0xfffff000UL}) {
    SupportedCycle m;AppMotion motion;motion.arm(c.joints[1].center,origin);
    assert(m.startRepeat(c,origin,total));
    std::vector<std::vector<bool>> visited(total+1,std::vector<bool>(count,false));
    const uint32_t advances=total*(count-1)-(total-1)*(count-1-end+resume);
    const uint32_t duration=2000+advances*50;
    uint32_t completed=0;unsigned lastRepeat=1,lastFrame=0,seams=0;
    for(uint32_t t=0;t<=duration+50;t+=50) {
      const uint32_t now=origin+t;
      motion.lastBeat=now;const bool changed=m.update(now);
      if(!m.active()){completed=t;break;}
      assert(!m.timedOut&&!m.holdReady&&m.repeatTotal==total);
      if(m.repeatIndex!=lastRepeat){
        assert(m.repeatIndex==lastRepeat+1&&lastFrame==unsigned(end-1));
        assert(changed&&m.forwardFrame==resume);
        assert(t==1000+end*50+seams*(end-resume)*50);
        for(int i=0;i<18;++i)assert(m.position[i]==c.joints[i].center);
        const auto &next=SixForwardPreviewData::frames[resume+1];
        assert(m.phase==next.phase&&m.leg==next.leg&&m.moving()&&m.lastStep==now);
        auto timely=m;
        assert(!timely.update(now)&&!timely.update(now+49));
        assert(timely.update(now+50)&&timely.forwardFrame==resume+1);
        assert(!timely.update(now+50));
        auto late=m;
        assert(late.update(now+173)&&late.forwardFrame==resume+1);
        assert(!late.update(now+173)&&!late.update(now+222));
        late.update(now+223);assert(late.forwardFrame==resume+2&&late.started==m.started);
        auto stopped=m;stopped.stop();
        assert(!stopped.update(now+50)&&!stopped.update(now+100000));
        assert(!stopped.active()&&!stopped.repeatIndex&&!stopped.holdReady);
        ++seams;
      }else if(m.forwardFrame!=lastFrame)assert(m.forwardFrame==lastFrame+1);
      visited[m.repeatIndex][m.forwardFrame]=true;
      const auto *offsets=SupportedCycle::forwardOffsets(18,m.forwardFrame);
      for(int i=0;i<18;++i)assert(m.position[i]==c.joints[i].center+offsets[i]*c.joints[i].direction);
      assert(motion.armed);
      lastRepeat=m.repeatIndex;lastFrame=m.forwardFrame;
    }
    assert(completed==duration&&seams==unsigned(total-1));
    assert(!m.active()&&!m.timedOut&&m.holdReady);
    for(int r=1;r<=total;++r)for(int f=0;f<count;++f){
      const bool retained=f>=(r==1?0:resume)&&f<(r==total?count:end);
      assert(visited[r][f]==retained);
      if(!neutralFrame(f))assert(visited[r][f]);
    }
    for(int i=0;i<18;++i)assert(m.position[i]==c.joints[i].center);
    const auto beat=motion.lastBeat;
    assert(motion.continueStanding(c.joints[1].center)&&motion.standActive&&!motion.moving());
    assert(motion.lastBeat==beat&&!motion.expired(beat+1499)&&motion.expired(beat+1500));
    m.stop();motion.stop();assert(!m.holdReady&&!motion.armed&&!motion.continueStanding(375));
    assert(!memcmp(&before,&c,sizeof(c)));
  }
  for(int total:{0,1,6,255}) {SupportedCycle m;assert(!m.startRepeat(c,0,total));}
  SupportedCycle wrong;assert(!wrong.startRepeat(fixture(),0,2));
  for(int stopAt:{0,2000,27000,40000,53000}) {
    SupportedCycle m;assert(m.startRepeat(c,0,2));
    for(int t=0;t<=stopAt;t+=50)m.update(t);
    m.stop();assert(!m.update(90000)&&!m.active()&&!m.holdReady&&!m.repeatTotal);
  }
  SupportedCycle delayed;assert(delayed.startRepeat(c,0,2));delayed.update(1000);
  delayed.update(2000);assert(delayed.forwardFrame==1);
  delayed.update(90000);assert(delayed.timedOut&&!delayed.holdReady&&!delayed.active());
  puts("PASS: bounded repeats, exact continuous seam cadence, retained moving frames, standing lease, Stop, timeout, calibration and rollover");
}
