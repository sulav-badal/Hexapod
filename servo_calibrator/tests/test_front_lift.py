import copy
import tempfile
import time
import unittest
from test_supported_cycle import calibrated, app


def fixture(clock=lambda: 0, count=18):
    d = calibrated(clock)
    d.s['count'] = count
    for i, j in enumerate(d.s['joints'][15:], 15):
        j.update(center=300, low=150, high=500, direction=-1 if i%3==1 else 1, flags=15)
    d.s['joints'][1].update(center=312, low=152, high=397)
    d.s['joints'][10].update(center=260, low=150, high=400)
    d.s['joints'][2].update(center=499)
    return d


class FrontLiftTests(unittest.TestCase):
    def test_only_front_thighs_timing_release_and_preservation(self):
        for count in (15, 18):
            for selected in range(count):
                clock=[0.0];d=fixture(lambda:clock[0],count)
                d.request(f'select {selected}')
                before=copy.deepcopy(d.s['joints'])
                plan=app.front_lift_plan(d.s)
                self.assertEqual(plan[1],242);self.assertEqual(plan[10],190)
                self.assertTrue(d.request('front_lift')['cycle_front_lift'])
                last=before[selected]['center']
                expected={0:'neutral',2:'bend',6:'crouch',11:'return',15:'finish',17:'off'}
                for frame in range(341):
                    clock[0]=frame/20;s=d.request('beat');app.validate_state(s,full=True)
                    self.assertLessEqual(abs(s['current']-last),2);last=s['current']
                    if selected not in (1,10):self.assertEqual(last,before[selected]['center'])
                    if 6<=clock[0]<11:self.assertEqual(last,plan[selected])
                    if clock[0] in expected:self.assertEqual(s['cycle_phase'],expected[clock[0]])
                self.assertEqual(last,before[selected]['center'])
                self.assertFalse(s['armed']);self.assertFalse(s['cycle_front_lift'])
                self.assertTrue(s['off_confirmed']);self.assertEqual(s['joints'],before)

    def test_limits_direction_missing_calibration_and_board(self):
        d=fixture();d.s['joints'][10]['low']=186
        self.assertFalse(d.request('front_lift')['ok']);self.assertFalse(d.s['armed'])
        d.s['joints'][10]['low']=185;self.assertEqual(app.front_lift_plan(d.s)[10],190)
        d.s['joints'][10]['direction']=1;self.assertEqual(app.front_lift_plan(d.s)[10],330)
        for i in range(18):
            for change in ({'flags':7},{'direction':0}):
                bad=fixture();bad.s['joints'][i].update(change)
                self.assertFalse(bad.request('front_lift')['ok'])
                self.assertFalse(bad.s['armed'])
        d=fixture();d.s['boards'][1]=False;self.assertFalse(d.request('front_lift')['ok'])
        self.assertFalse(fixture().request('front_lift 1')['ok'])

    def test_stop_select_lease_and_no_automatic_restart(self):
        for command in ('stop','select 4'):
            d=fixture();d.request('front_lift');s=d.request(command)
            self.assertTrue(s['off_confirmed']);self.assertFalse(s['cycle_front_lift'])
            self.assertFalse(d.request('status')['armed'])
        clock=[0.0];d=fixture(lambda:clock[0]);d.request('front_lift');clock[0]=1.5
        self.assertTrue(d.request('beat')['off_confirmed']);self.assertFalse(d.s['cycle_front_lift'])
        d=fixture();d.request('front_lift')
        for command in ('front_lift','record center','jog 5','neutral_all','forward_preview'):
            self.assertFalse(d.request(command)['ok'])

    def test_service_guards_and_heartbeat_release(self):
        with tempfile.TemporaryDirectory() as folder:
            s=app.Service(folder);d=fixture(time.monotonic)
            s.device=d;s.mode='hardware';s.accept(copy.deepcopy(d.s))
            def act(**kw):return s.action(dict(action='front_lift',epoch=s.epoch,**kw))
            with self.assertRaises(app.Rejected):act()
            with self.assertRaises(app.Rejected):act(supported=True)
            s.action({'action':'pulse'});s.state['front_lift_supported']=False
            with self.assertRaises(app.Rejected):act(supported=True)
            s.state['front_lift_supported']=True;old=s.epoch;s.stop()
            with self.assertRaises(app.Rejected):s.action(dict(action='front_lift',epoch=old,supported=True))
            self.assertTrue(act(supported=True)['state']['cycle_front_lift'])
            s.ui_heartbeat=time.monotonic()-2;s.tick()
            self.assertTrue(s.state['off_confirmed']);self.assertFalse(s.state['cycle_front_lift'])
            s.close_device()

    def test_telemetry_and_old_firmware(self):
        old=fixture().s
        for key in ('front_lift_supported','cycle_front_lift'):old.pop(key)
        app.validate_state(old);self.assertFalse(old['front_lift_supported'])
        for change in ({'front_lift_supported':1},{'cycle_front_lift':True}):
            s=fixture().s;s.update(change)
            with self.assertRaises(ValueError):app.validate_state(s)
        d=fixture();active=d.request('front_lift')
        for change in ({'cycle_leg':0},{'cycle_large':True},{'front_lift_supported':False}):
            s=copy.deepcopy(active);s.update(change)
            with self.assertRaises(ValueError):app.validate_state(s)


if __name__=='__main__':unittest.main()
