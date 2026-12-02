import copy
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from test_six_forward_preview import six, app, ROOT


def fixture(clock=lambda:0):
    d=six(clock)
    d.s['joints'][0]['direction']=1
    d.s['joints'][9]['direction']=-1
    return d


class RepeatWalkTests(unittest.TestCase):
    def test_cycles_keep_power_and_finish_in_hold_without_changing_calibration(self):
        for total in (2,5):
            now=[0.0];d=fixture(lambda:now[0]);d.request('select 1')
            before=copy.deepcopy(d.s['joints']);plan=app.forward_plan(d.s)
            data=app.forward_data(d.s);frames=data['frames']
            self.assertEqual((data['version'],len(frames)),(5,381))
            moving=[f for f in range(len(frames)) if any(frames[f]['offsets'])]
            resume,end=moving[0]-1,moving[-1]+1
            self.assertEqual((resume,end),(0,380))
            expected=[(1,0)]
            for repeat in range(1,total+1):
                start=0 if repeat==1 else resume
                stop=len(frames)-1 if repeat==total else end
                expected.extend((repeat+1,resume) if repeat<total and f==end else (repeat,f)
                                for f in range(start+1,stop+1))
            expected_ms=2000+total*380*50
            self.assertEqual(expected_ms,2000+(len(expected)-1)*50)
            self.assertTrue(d.request(f'repeat_walk {total}')['ok'])
            now[0]=.5;self.assertEqual(d.request('beat')['cycle_phase'],'neutral')
            now[0]=1.0;d.request('beat')
            seen=[(1,0)]
            for update,position in enumerate(expected[1:],1):
                ms=1000+update*50
                now[0]=(ms-1)/1000;s=d.request('beat')
                self.assertEqual((s['repeat_index'],d.forward_frame),seen[-1])
                now[0]=ms/1000;s=d.request('beat');app.validate_state(s,full=True)
                self.assertTrue(s['armed']);self.assertFalse(s['off_confirmed'])
                self.assertTrue(s['cycle_repeat'])
                self.assertEqual((s['repeat_index'],d.forward_frame),position)
                self.assertEqual(s['current'],plan[d.forward_frame][1])
                if s['repeat_index']!=seen[-1][0]:
                    self.assertEqual(s['current'],before[1]['center'])
                    self.assertEqual(s['cycle_phase'],app.FORWARD_PHASES[frames[resume+1]['phase']])
                    self.assertEqual(s['cycle_leg'],frames[resume+1]['leg'])
                    self.assertAlmostEqual(d.forward_last,now[0])
                    self.assertTrue(s['moving'])
                seen.append(position)
            for repeat in range(1,total+1):
                self.assertEqual([f for r,f in seen if r==repeat and any(frames[f]['offsets'])],moving)
            self.assertEqual(s['cycle_phase'],'finish')
            self.assertEqual(d.forward_frame,len(frames)-1)
            now[0]=(expected_ms-500)/1000;self.assertTrue(d.request('beat')['cycle_repeat'])
            now[0]=(expected_ms-1)/1000;self.assertTrue(d.request('beat')['cycle_repeat'])
            now[0]=expected_ms/1000;s=d.request('beat')
            self.assertTrue(s['stand_active']);self.assertFalse(s['moving']);self.assertFalse(s['cycle_active'])
            self.assertEqual(s['current'],before[1]['center']);self.assertEqual(s['joints'],before)
            for _ in range(20):
                now[0]+=.1;self.assertTrue(d.request('beat')['stand_active'])
            now[0]+=1.5
            self.assertTrue(d.request('beat')['off_confirmed'])
            self.assertFalse(d.s['stand_active'])

    def test_stop_lease_and_timeout_never_resume(self):
        # Cover both sides of the 20-second repeat seam, the final frame,
        # and the transition to standing hold after the final one-second pause.
        for stop_at in (0,10,19.95,20,20.05,39,40):
            now=[0.0];d=fixture(lambda:now[0]);d.request('repeat_walk 2')
            for f in range(1,int(stop_at*20)+1):now[0]=f/20;d.request('beat')
            s=d.request('stop');self.assertTrue(s['off_confirmed'])
            for f in range(20):
                now[0]+=.05;s=d.request('beat')
                self.assertFalse(s['armed']);self.assertFalse(s['cycle_repeat'])
                self.assertEqual((s['repeat_index'],s['repeat_total']),(0,0))
        now=[0.0];d=fixture(lambda:now[0]);d.request('repeat_walk 2');now[0]=1.5
        self.assertTrue(d.request('beat')['off_confirmed'])
        now=[0.0];d=fixture(lambda:now[0]);d.request('repeat_walk 2')
        # Delayed frames with valid heartbeats may not extend the global deadline.
        for t in range(1,91):now[0]=t;s=d.request('beat')
        self.assertTrue(s['off_confirmed']);self.assertIn('timed out',s['message'])

    def test_legacy_repeat_seam_delay_and_lease(self):
        for expire in (False,True):
            now=[0.0];d=fixture(lambda:now[0]);before=copy.deepcopy(d.s['joints'])
            d.request('repeat_walk 2')
            # One initial second, then 380 frames at 50 ms: repeat two starts
            # at 20 seconds, directly at frame zero without another pause.
            for step in range(1,401):
                now[0]=step/20;s=d.request('beat')
            self.assertEqual((s['repeat_index'],d.forward_frame),(2,0))
            start=d.cycle_started
            now[0]+=1.5 if expire else .2;s=d.request('beat')
            if expire:
                self.assertTrue(s['off_confirmed']);self.assertFalse(s['cycle_repeat'])
            else:
                self.assertEqual((s['repeat_index'],d.forward_frame),(2,1))
                self.assertEqual(d.cycle_started,start)
                self.assertAlmostEqual(d.forward_last,now[0])
                now[0]+=.049;d.request('beat');self.assertEqual(d.forward_frame,1)
                self.assertTrue(d.request('stop')['off_confirmed'])
            for _ in range(10):
                now[0]+=.1;s=d.request('beat')
                self.assertTrue(s['off_confirmed']);self.assertFalse(s['cycle_repeat'])
            self.assertEqual(s['joints'],before)

    def test_guards_and_telemetry(self):
        for cmd in ('repeat_walk','repeat_walk 0','repeat_walk 1','repeat_walk 6','repeat_walk 2.0','repeat_walk 2 3'):
            d=fixture();self.assertFalse(d.request(cmd)['ok']);self.assertTrue(d.s['off_confirmed'])
        for field,value in (('count',15),('repeat_supported',False),('stand_supported',False),('boards',[True,False])):
            d=fixture();d.s[field]=value
            self.assertFalse(d.request('repeat_walk 2')['ok']);self.assertFalse(d.s['armed'])
        for i in range(18):
            d=fixture();d.s['joints'][i]['flags']=7
            self.assertFalse(d.request('repeat_walk 2')['ok'])
        d=fixture();active=d.request('repeat_walk 2')
        for change in ({'repeat_total':6},{'repeat_index':0},{'repeat_index':3},{'cycle_repeat':False},{'repeat_supported':False},{'stand_supported':False}):
            s=copy.deepcopy(active);s.update(change)
            with self.assertRaises(ValueError):app.validate_state(s,full=True)
        old=fixture().s
        for k in ('repeat_supported','cycle_repeat','repeat_index','repeat_total'):old.pop(k)
        app.validate_state(old,full=True);self.assertFalse(old['repeat_supported'])
        old.pop('repeat_index')
        with self.assertRaises(ValueError):app.validate_state(old,full=True)

    def test_service_requires_acknowledgments_fresh_epoch_and_heartbeat(self):
        with tempfile.TemporaryDirectory() as folder:
            service=app.Service(folder);d=fixture(time.monotonic)
            service.device=d;service.mode='hardware';service.accept(copy.deepcopy(d.s))
            service.ui_heartbeat=time.monotonic()-2
            def act(**kw):
                p=dict(action='repeat_walk',epoch=service.epoch,cycles=2,floor_checked=True,catch_ready=True)
                p.update(kw);return service.action(p)
            with self.assertRaises(app.Rejected):act()
            service.action({'action':'pulse'})
            for kw in ({'floor_checked':False},{'catch_ready':False},{'cycles':1},{'cycles':6},{'cycles':True},{'cycles':'2'}):
                with self.assertRaises((app.Rejected,ValueError)):act(**kw)
                self.assertTrue(service.state['off_confirmed'])
            old=service.epoch;service.stop()
            with self.assertRaises(app.Rejected):act(epoch=old)
            self.assertTrue(act()['state']['cycle_repeat'])
            service.ui_heartbeat=time.monotonic()-2;service.tick()
            self.assertTrue(service.state['off_confirmed']);self.assertFalse(service.state['cycle_repeat'])
            service.close_device()

    def test_firmware_state_machine(self):
        with tempfile.TemporaryDirectory() as folder:
            binary=Path(folder)/'repeat_test'
            subprocess.run(['clang++','-std=c++17','-Wall','-Wextra','-Werror',str(Path(__file__).with_name('repeat_walk_test.cpp')),'-o',str(binary)],check=True)
            subprocess.run([str(binary)],check=True)


if __name__=='__main__':unittest.main()
