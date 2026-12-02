#include "../../firmware/HexapodCalibrator/SupportedCycle.h"
#include <cassert>
#include <climits>
#include <cstdio>
#include <cstring>
#include <initializer_list>
#include <vector>

AppCalibration fixture() {
  auto c=defaultApp(); c.count=18;
  const uint16_t centers[18]={408,312,475,375,280,455,350,330,305,405,260,480,330,250,295,365,255,450};
  const uint16_t low[18]={278,152,150,285,150,150,197,150,150,235,150,150,156,150,150,245,150,220};
  const uint16_t high[18]={500,397,500,455,490,500,500,425,455,500,400,500,475,500,440,465,400,500};
  for(int i=0;i<18;++i)c.joints[i]={centers[i],low[i],high[i],int8_t(i%3==1?-1:1),15};
  c.joints[9].direction=c.joints[12].direction=c.joints[15].direction=-1;
  sealApp(c); return c;
}
struct GaitCase { int mode,gait; };
const GaitCase cases[]={{0,0},{1,0},{-1,0},{2,0},{3,0},{4,0},{0,1},{0,2},{1,2},{-1,2},{2,2},{3,2},{4,2}};
uint16_t frames(int mode,int gait=0) {
  return gait==2?CoordinatedPreviewData::count(mode):mode?TurnPreviewData::count:gait?OverlapForwardPreviewData::count:SixForwardPreviewData::count;
}
const int16_t *offsets(int mode,uint16_t frame,int gait=0) {
  return gait==2?CoordinatedPreviewData::frame(mode,frame).offsets:mode?TurnPreviewData::frame(mode,frame).offsets:SupportedCycle::forwardOffsets(18,frame,gait);
}
uint8_t phaseAt(int mode,uint16_t frame,int gait=0) {
  return gait==2?CoordinatedPreviewData::frame(mode,frame).phase:mode?TurnPreviewData::frame(mode,frame).phase:gait?OverlapForwardPreviewData::frames[frame].phase:SixForwardPreviewData::frames[frame].phase;
}
int8_t legAt(int mode,uint16_t frame,int gait=0) {
  return gait==2?CoordinatedPreviewData::frame(mode,frame).leg:mode?TurnPreviewData::frame(mode,frame).leg:gait?OverlapForwardPreviewData::frames[frame].leg:SixForwardPreviewData::frames[frame].leg;
}
// Independent schedule oracle: retain every run's first/last sample, and every
// other interior sample at Rapid pace. Older paces must retain EVERY sample.
std::vector<uint16_t> schedule(int mode,int pace,int gait=0) {
  std::vector<uint16_t> result;
  for(uint16_t begin=0;begin<frames(mode,gait);){
    uint16_t end=begin;
    while(end+1<frames(mode,gait)&&phaseAt(mode,end+1,gait)==phaseAt(mode,begin,gait)&&legAt(mode,end+1,gait)==legAt(mode,begin,gait))++end;
    result.push_back(begin);
    for(uint16_t f=begin;f<end;){
      const uint16_t advance=pace==3&&gait!=2?2:1;
      f=f+advance>end?end:f+advance;
      result.push_back(f);
    }
    begin=end+1;
  }
  return result;
}
bool neutralFrame(int mode,uint16_t frame,int gait=0) {
  const auto *point=offsets(mode,frame,gait);
  for(int i=0;i<18;++i)if(point[i])return false;
  return true;
}
struct RepeatBounds { size_t resume,end; };
// Inspect the scheduled pulse vectors, independently of the firmware's seam
// cache. Only a leading/trailing run of entirely neutral samples may be cut.
RepeatBounds repeatBounds(int mode,const std::vector<uint16_t> &expected,int gait=0) {
  size_t resume=0,end=expected.size()-1;
  assert(neutralFrame(mode,expected.front(),gait)&&neutralFrame(mode,expected.back(),gait));
  while(resume+1<expected.size()&&neutralFrame(mode,expected[resume+1],gait))++resume;
  assert(resume+1<expected.size());
  while(end>resume+1&&neutralFrame(mode,expected[end-1],gait))--end;
  assert(!neutralFrame(mode,expected[end-1],gait)&&neutralFrame(mode,expected[end],gait));
  return {resume,end};
}
void seamCadence(const SupportedCycle &seam,int mode,const std::vector<uint16_t> &expected,
                 RepeatBounds bounds,uint32_t now,uint32_t interval,int gait=0) {
  const auto next=expected[bounds.resume+1];
  assert(seam.forwardFrame==expected[bounds.resume]);
  assert(seam.phase==phaseAt(mode,next,gait)&&seam.leg==legAt(mode,next,gait));
  assert(seam.moving()&&!seam.holdReady&&seam.lastStep==now);
  auto timely=seam;
  assert(!timely.update(now)&&!timely.update(now));
  assert(!timely.update(now+interval-1)&&timely.forwardFrame==seam.forwardFrame);
  assert(timely.update(now+interval)&&timely.forwardFrame==next);
  assert(timely.repeatIndex==seam.repeatIndex);
  // A stalled loop advances one scheduled sample and starts a fresh cadence;
  // it must never burst through the prefix or extend the overall deadline.
  auto delayed=seam;
  const uint32_t late=now+interval+137;
  delayed.update(late);
  assert(delayed.forwardFrame==next&&delayed.repeatIndex==seam.repeatIndex);
  assert(delayed.started==seam.started);
  assert(!delayed.update(late)&&!delayed.update(late+interval-1));
  delayed.update(late+interval);
  assert(delayed.forwardFrame==expected[bounds.resume+2]);
}
void cleared(const SupportedCycle &m) {
  assert(!m.active()&&!m.cycleDrive&&!m.drivePace&&!m.driveHold&&!m.driveGait);
  assert(!m.repeatTotal&&!m.repeatIndex&&!m.turnDirection&&!m.turnHold);
  assert(m.frameInterval()==50);
}
void fullRun(int mode,int cycles,int pace,bool hold,uint32_t origin,int gait=0) {
  auto live=fixture(); const auto original=live;
  SupportedCycle m; AppMotion motion;
  assert(m.startDrive(live,origin,mode,cycles,pace,hold,gait));
  motion.arm(original.joints[0].center,origin);
  assert(m.cycleDrive&&m.drivePace==pace&&m.driveHold==hold&&m.driveGait==gait);
  assert(m.repeatTotal==cycles&&m.repeatIndex==1&&m.turnDirection==mode);
  assert(m.turnHold==(mode!=0&&hold));
  // A trajectory must use the snapshot taken at start, even if a caller edits
  // its calibration object later. Persistence is outside this motion class.
  for(auto &j:live.joints){++j.center;j.direction=-j.direction;} sealApp(live);
  const auto edited=live;
  const auto expected=schedule(mode,pace,gait);
  const auto bounds=repeatBounds(mode,expected,gait);
  const uint32_t interval=gait==2||pace>=2?20:pace==1?40:50;
  const size_t trimmed=expected.size()-1-bounds.end+bounds.resume;
  const size_t advances=cycles*(expected.size()-1)-(cycles-1)*trimmed;
  const uint32_t duration=2000+advances*interval;
  std::vector<std::vector<bool>> visited(cycles+1,std::vector<bool>(frames(mode,gait),false));
  unsigned lastRepeat=1,lastFrame=0,seams=0,sample=0,emitted=0;
  uint32_t completed=0;
  for(uint32_t t=0;t<=duration+10;t+=10) {
    motion.lastBeat=origin+t;
    const bool changed=m.update(origin+t);
    assert(!m.timedOut);
    if(!m.active()){completed=t;break;}
    assert(m.cycleDrive&&m.drivePace==pace&&m.driveHold==hold&&m.driveGait==gait&&motion.armed);
    assert(m.frameInterval()==interval&&m.repeatTotal==cycles);
    if(m.repeatIndex!=lastRepeat){
      assert(m.repeatIndex==lastRepeat+1&&sample+1==bounds.end);
      assert(lastFrame==expected[bounds.end-1]&&m.forwardFrame==expected[bounds.resume]);
      assert(changed&&t==1000+(++emitted)*interval);
      sample=bounds.resume;
      for(int i=0;i<18;++i)assert(m.position[i]==original.joints[i].center);
      seamCadence(m,mode,expected,bounds,origin+t,interval,gait);
      ++seams;
    }else if(m.forwardFrame!=lastFrame){
      assert(++sample<expected.size()&&m.forwardFrame==expected[sample]);
      assert(m.forwardFrame-lastFrame<=unsigned(pace==3?2:1));
      assert(t==1000+(++emitted)*interval);
    }
    visited[m.repeatIndex][m.forwardFrame]=true;
    const auto *point=offsets(mode,m.forwardFrame,gait);
    for(int i=0;i<18;++i){
      const auto &j=original.joints[i];
      assert(m.position[i]==j.center+point[i]*j.direction);
      assert(m.position[i]>=j.low+SupportedCycle::margin&&m.position[i]<=j.high-SupportedCycle::margin);
    }
    lastRepeat=m.repeatIndex;lastFrame=m.forwardFrame;
    // Stopping at every scheduled sample, pause and repeat seam must prevent
    // any future resume. Exercise copies so the full exact run also completes.
    auto stopped=m;auto stoppedMotion=motion;
    stopped.stop();stoppedMotion.stop();cleared(stopped);
    assert(!stopped.update(origin+t+1)&&!stopped.update(origin+t+40000));
    assert(!stopped.holdReady&&!stoppedMotion.armed);
  }
  assert(completed==duration&&seams==unsigned(cycles-1)&&emitted==advances);
  assert(!memcmp(&live,&edited,sizeof(live)));
  cleared(m); assert(m.holdReady==hold);
  std::vector<bool> wanted(frames(mode,gait),false);
  for(auto f:expected)wanted[f]=true;
  for(int r=1;r<=cycles;++r){
    std::vector<bool> retained(frames(mode,gait),false);
    const size_t begin=r==1?0:bounds.resume;
    // The endpoint pulse is applied atomically with the next repeat's resume
    // metadata, so its identical neutral output is observed under that repeat.
    const size_t end=r==cycles?expected.size():bounds.end;
    for(size_t s=begin;s<end;++s)retained[expected[s]]=true;
    for(int f=0;f<frames(mode,gait);++f){
      assert(visited[r][f]==retained[f]);
      if(wanted[f]&&!neutralFrame(mode,f,gait))assert(visited[r][f]);
    }
  }
  for(int f=1;f<frames(mode,gait);++f)if(phaseAt(mode,f,gait)!=phaseAt(mode,f-1,gait)||legAt(mode,f,gait)!=legAt(mode,f-1,gait))
    assert(wanted[f-1]&&wanted[f]);
  for(int i=0;i<18;++i)assert(m.position[i]==original.joints[i].center);
  if(hold){
    auto beat=motion.lastBeat;
    assert(motion.continueStanding(original.joints[0].center)&&motion.standActive);
    assert(motion.lastBeat==beat&&!motion.expired(beat+1499)&&motion.expired(beat+1500));
  }else motion.stop();
  m.stop();motion.stop();cleared(m);assert(!m.holdReady&&!motion.armed);
}
int main(){
  const auto c=fixture(),before=c;
  assert(SixForwardPreviewData::version==5&&SixForwardPreviewData::count==381);
  assert(OverlapForwardPreviewData::version==1&&OverlapForwardPreviewData::count==341);
  assert(SupportedCycle::forwardFrameCount(15)==421);
  assert(SupportedCycle::forwardFrameCount(18)==381&&SupportedCycle::forwardFrameCount(18,1)==341);
  assert(SupportedCycle::forwardPlan(c)==SupportedCycle::forwardPlan(c,0));
  for(uint16_t f=0;f<SixForwardPreviewData::count;++f){
    assert(!memcmp(SupportedCycle::forwardOffsets(18,f),SupportedCycle::forwardOffsets(18,f,0),18*sizeof(int16_t)));
    assert(SixForwardPreviewData::frames[f].phase!=8); // No six-leg zero-shift holds.
  }
  for(int gait:{0,1,2}){
    SupportedCycle m;assert(m.startForward(c,0,gait)&&m.driveGait==gait);
    m.update(1000);m.update(1050);
    for(int i=0;i<18;++i)assert(m.position[i]==c.joints[i].center+offsets(0,1,gait)[i]*c.joints[i].direction);
    m.stop();cleared(m);assert(!m.update(2000));
  }
  for(auto test:cases)for(int pace:{0,1,2,3})for(bool hold:{false,true})
    for(int cycles:{1,2,5})for(uint32_t origin:{0u,0xfffff000u})fullRun(test.mode,cycles,pace,hold,origin,test.gait);
  assert(!memcmp(&c,&before,sizeof(c)));
  // Validate wide input values before uint8_t/int8_t conversion can wrap.
  for(int field=0;field<5;++field)for(long bad:{LONG_MIN,LONG_MAX,256L,257L,-256L,-257L}){
    long args[5]={0,1,0,0,0};args[field]=bad;
    SupportedCycle m;for(auto &v:m.position)v=123;
    assert(!m.startDrive(c,0,args[0],args[1],args[2],args[3],args[4]));
    cleared(m);for(auto v:m.position)assert(v==123);
  }
  for(int bad:{-2,5})assert(!SupportedCycle::drivePlan(c,bad,1,0,0));
  for(int bad:{0,6})assert(!SupportedCycle::drivePlan(c,0,bad,0,0));
  for(int bad:{-1,4})assert(!SupportedCycle::drivePlan(c,0,1,bad,0));
  for(int bad:{-1,2})assert(!SupportedCycle::drivePlan(c,0,1,0,bad));
  for(int bad:{-1,3,255})assert(!SupportedCycle::drivePlan(c,0,1,0,0,bad));
  for(int mode:{-1,1,2,3,4})assert(!SupportedCycle::drivePlan(c,mode,1,0,0,1));
  auto five=c;five.count=15;sealApp(five);assert(!SupportedCycle::drivePlan(five,0,1,0,0));
  assert(!SupportedCycle::forwardPlan(five,1));
  SupportedCycle fiveOverlap;assert(!fiveOverlap.startForward(five,0,1));cleared(fiveOverlap);
  for(auto test:cases)for(int pace:{0,1,2,3})for(int id=0;id<18;++id){
    const auto mode=test.mode,gait=test.gait;
    auto bad=c;bad.joints[id].flags&=~kIdentity;sealApp(bad);
    SupportedCycle m;assert(!m.startDrive(bad,0,mode,1,pace,0,gait));cleared(m);
    // All neutral positions fit; a later planned point is deliberately denied.
    bad=c;bad.joints[id].low=bad.joints[id].center-1;
    bad.joints[id].high=bad.joints[id].center+1;sealApp(bad);
    for(auto &v:m.position)v=123;
    assert(!m.startDrive(bad,0,mode,1,pace,0,gait));
    for(auto v:m.position)assert(v==123);
  }
  for(auto test:cases)for(int pace:{0,1,2,3}){
    const auto mode=test.mode,gait=test.gait;
    SupportedCycle m;assert(m.startDrive(c,0,mode,2,pace,1,gait));
    const uint32_t iv=gait==2||pace>=2?20:pace==1?40:50;
    const auto expected=schedule(mode,pace,gait);
    m.update(999);assert(m.forwardFrame==0);
    m.update(1000);m.update(1000+iv-1);assert(m.forwardFrame==0);
    m.update(1000+iv);assert(m.forwardFrame==expected[1]);
    m.update(3000);assert(m.forwardFrame==expected[2]); // One scheduled advance, never a catch-up burst.
    m.update(3000);m.update(3000+iv-1);assert(m.forwardFrame==expected[2]);
    m.update(3000+iv);assert(m.forwardFrame==expected[3]);
    const auto frame=m.forwardFrame;const auto pulse=m.position[0];
    assert(!m.startDrive(c,4000,0,1,0,0)&&m.forwardFrame==frame&&m.position[0]==pulse);
    m.stop();cleared(m);assert(!m.update(100000)&&!m.holdReady);
    // Faster operation must not leak into any preexisting command.
    assert(m.startTurn(c,0,1,false)&&!m.cycleDrive&&m.frameInterval()==50);
    m.update(1000);m.update(1040);assert(!m.forwardFrame);
    m.update(1050);assert(m.forwardFrame==1);m.stop();
  }
  for(auto test:cases)for(int pace:{0,1,2,3})for(int cycles:{1,2,5})for(uint32_t origin:{0u,0xfffff000u}){
    const auto mode=test.mode,gait=test.gait;
    SupportedCycle m;assert(m.startDrive(c,origin,mode,cycles,pace,1,gait));
    const uint32_t deadline=(mode?35000:45000)*cycles;
    assert(!m.expired(origin+deadline-1)&&m.expired(origin+deadline));
    m.update(origin+deadline);assert(m.timedOut&&!m.holdReady);cleared(m);
    assert(!m.update(origin+deadline+1000));
  }
  // Firmware's Stop/fault/watchdog shutdown calls cycle.stop and motion.stop.
  // Exercise it in every phase and at repeated seams, including the hold lease.
  for(auto test:cases)for(int pace:{0,1,2,3})for(int stopAt:{0,1000,8000,20000,29000,45000}){
    const auto mode=test.mode,gait=test.gait;
    SupportedCycle m;AppMotion motion;assert(m.startDrive(c,0,mode,5,pace,1,gait));
    motion.arm(c.joints[0].center,0);
    for(int t=0;t<=stopAt;t+=20){m.update(t);motion.lastBeat=t;}
    assert(motion.expired(motion.lastBeat+1500));
    m.stop();motion.stop();cleared(m);assert(!m.holdReady&&!motion.armed);
    const auto frame=m.forwardFrame;assert(!m.update(stopAt+40000)&&m.forwardFrame==frame);
  }
  for(auto test:cases){
    const auto mode=test.mode,gait=test.gait;
    const auto rapid=schedule(mode,3,gait),quick=schedule(mode,2,gait);
    assert(quick.size()==frames(mode,gait));
    assert(rapid.size()-1==unsigned(gait==2?CoordinatedPreviewData::count(mode)-1:mode?233:gait?189:209));
    int maxDelta=0;
    for(size_t s=1;s<rapid.size();++s)for(int id=0;id<18;++id){
      int delta=offsets(mode,rapid[s],gait)[id]-offsets(mode,rapid[s-1],gait)[id];
      if(delta<0)delta=-delta;
      if(delta>maxDelta)maxDelta=delta;
      if(gait==2) {
        const auto &frame=CoordinatedPreviewData::frame(mode,rapid[s]);
        const int cap=mode==0?(frame.leg==0?15:12):10;
        assert(delta<=cap);
      }
    }
    assert(maxDelta<=(gait==2?(mode==0?15:10):mode?12:17));
  }
  puts("PASS: three gaits, all paces/modes/holds, continuous neutral seams and exact durations, retained moving frames, snapshots, delays, limits, lease, Stop and rollover");
}
