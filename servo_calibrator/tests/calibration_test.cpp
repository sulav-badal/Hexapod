#include "../../firmware/HexapodCalibrator/AppCalibration.h"
#include <cassert>
#include <cstring>
#include <cstdio>
#include <initializer_list>
int main() {
 auto c=defaultApp();assert(validApp(c));
 auto old=defaultCalibration();old.ticks[5]=370;old.ticks[8]=400;old.verifiedMask=activeMask();old.automatic=1;sealCalibration(old);
 const auto backup=old;assert(importLegacy(old,c));assert(!memcmp(&old,&backup,sizeof(old)));
 assert(c.joints[5].center==370&&c.joints[8].center==400&&c.count==15);
 assert(c.joints[0].flags==kCenter&&c.joints[0].direction==0);
 c.joints[0].center^=1;assert(!validApp(c));
 assert(importLegacy(old,c));c.joints[0].low=375;c.joints[0].flags|=kLow;sealApp(c);assert(!validApp(c));
 c=defaultApp();c.joints[0].direction=2;sealApp(c);assert(!validApp(c));
 c=defaultApp();auto &j=c.joints[0];
 assert(permitted(j,350,false)&&permitted(j,400,false));
 assert(!permitted(j,349,false)&&!permitted(j,401,false));
 assert(permitted(j,150,true)&&permitted(j,500,true));assert(!permitted(j,149,true)&&!permitted(j,501,true));
 j.low=360;j.high=390;j.flags=kLow|kHigh;
 assert(permitted(j,360,true)&&permitted(j,390,true));assert(!permitted(j,359,true)&&!permitted(j,391,true));
 AppMotion m;assert(!m.armed);m.arm(375,0);m.target=380;assert(!m.update(24));assert(m.update(25)&&m.current==376);
 assert(m.update(1000)&&m.current==377); // Delay cannot create a jump.
 assert(!m.expired(1499));assert(m.expired(1500));m.extended=true;m.stop();assert(!m.armed&&!m.extended&&!m.moving());
 m.arm(375,0xffffff00UL);assert(!m.expired(0x100));assert(m.expired(0x600)); // Millis wraps.
 m.arm(375,0);m.target=370;assert(m.update(25)&&m.current==374);
 // Every joint accepts the extended window; saved limits still take priority.
 for(int i=0;i<18;i++) {
   auto table=defaultApp();auto &joint=table.joints[i];
   for(int tick=150;tick<=500;tick++)assert(permitted(joint,tick,true));
   assert(!permitted(joint,149,true)&&!permitted(joint,501,true));
   joint.low=150;joint.high=500;joint.flags=kLow|kHigh;sealApp(table);assert(validApp(table));
   for(int center:{150,500}) {
     joint.center=center;joint.flags=kCenter;sealApp(table);assert(validApp(table));
     assert(permitted(joint,center,false));
   }
   joint.center=501;sealApp(table);assert(!validApp(table));
   joint.center=149;sealApp(table);assert(!validApp(table));
 }
 m.arm(150,0);m.extended=true;m.target=500;
 for(uint32_t t=25;t<=8750;t+=25) {auto before=m.current;assert(m.update(t));assert(m.current==before+1);}
 assert(m.current==500&&!m.moving());m.stop();assert(!m.armed&&!m.extended);
 for(int i=0;i<18;i++)for(int j=0;j<i;j++)assert(kServos[i].board!=kServos[j].board||kServos[i].channel!=kServos[j].channel);
 // Group neutral uses confirmed centers for installed joints only. Endpoint
 // and direction calibration are not prerequisites for returning to center.
 c=defaultApp();assert(!allCentersReady(c));
 for(int i=0;i<15;i++){c.joints[i].flags=kIdentity|kCenter;c.joints[i].center=150+i*25;}
 sealApp(c);assert(allCentersReady(c));const auto saved=c;
 m.armAll(c.joints[2].center,100);assert(m.armed&&m.allActive&&!m.extended&&!m.moving());
 assert(!m.update(200)&&m.current==200);assert(!m.allFinished(5099)&&m.allFinished(5100));
 m.lastBeat=5099;assert(!m.expired(5100)&&m.allFinished(5100)); // Heartbeats cannot extend the hold.
 m.stop();assert(!m.armed&&!m.allActive&&!m.allFinished(9000));
 m.armAll(500,0xffffff00UL);assert(!m.allFinished(0x100));assert(m.allFinished(0x1288));
 m.arm(375,0);assert(!m.allActive);assert(!memcmp(&c,&saved,sizeof(c)));
 c.count=18;sealApp(c);assert(!allCentersReady(c));
 for(int i=15;i<18;i++)c.joints[i].flags=kIdentity|kCenter;
 sealApp(c);assert(allCentersReady(c));c.joints[17].flags=kIdentity;sealApp(c);assert(!allCentersReady(c));
 // Standing keeps all centers engaged past the old timer, but never past a
 // missed heartbeat; it cannot be confused with a timed check or calibration.
 c=defaultApp();assert(!standingReady(c));
 for(int i=0;i<15;++i){c.joints[i].flags=15;c.joints[i].direction=i%3==1?-1:1;}
 sealApp(c);assert(standingReady(c));const auto standSaved=c;
 m.armStand(375,100);assert(m.armed&&m.standActive&&!m.allActive&&!m.moving());
 for(uint32_t t=100;t<60000;t+=100){m.lastBeat=t;assert(!m.allFinished(t)&&!m.expired(t)&&!m.update(t));}
 assert(m.expired(m.lastBeat+1500));m.stop();assert(!m.standActive&&!m.armed);
 m.armStand(375,0xffffff00UL);assert(!m.expired(0x100)&&m.expired(0x600));
 m.armAll(375,0);assert(!m.standActive&&m.allActive&&m.allFinished(5000));
 m.armStand(375,0);m.arm(375,0);assert(!m.standActive&&!m.allActive);
 assert(!memcmp(&c,&standSaved,sizeof(c)));
 c.count=18;sealApp(c);assert(!standingReady(c));
 for(int i=15;i<18;++i){c.joints[i].flags=15;c.joints[i].direction=1;}
 sealApp(c);assert(standingReady(c));c.joints[17].direction=0;sealApp(c);assert(!standingReady(c));
 puts("PASS: legacy preservation, corruption checks, endpoint enforcement, nonblocking motion, watchdog rollover and channel map");
}
