import copy
import tempfile
import time
import unittest
from test_supported_cycle import calibrated, app


class FootCycleTests(unittest.TestCase):
    def test_only_selected_leg_bends_and_returns(self):
        for leg in range(5):
            clock=[0.0]; d=calibrated(lambda:clock[0]); d.request(f'select {leg*3+1}')
            before=copy.deepcopy(d.s['joints'])
            self.assertTrue(d.request(f'foot_cycle {leg}')['ok'])
            self.assertEqual(d.s['cycle_leg'],leg)
            for i,target in enumerate(d.cycle_targets):
                self.assertEqual(target,300+((0,-30,15)[i%3] if i//3==leg else 0))
            last=300
            for frame in range(281):
                clock[0]=frame/20; s=d.request('beat'); app.validate_state(s,full=True)
                self.assertLessEqual(abs(s['current']-last),1); last=s['current']
                if 6<=clock[0]<8:self.assertEqual(last,270)
            self.assertFalse(s['armed']); self.assertTrue(s['off_confirmed'])
            self.assertEqual(s['cycle_leg'],-1); self.assertEqual(last,300)
            self.assertEqual(before,s['joints'])

    def test_limits_and_uninstalled_leg(self):
        d=calibrated(); d.s['joints'][11].update(center=480,high=499)
        self.assertFalse(d.request('foot_cycle 3')['ok']); self.assertFalse(d.s['armed'])
        self.assertTrue(d.request('foot_cycle 0')['ok']); d.request('stop')
        for command in ('foot_cycle -1','foot_cycle 5','foot_cycle 99','foot_cycle nope','foot_cycle'):
            self.assertFalse(d.request(command)['ok'],command); self.assertFalse(d.s['armed'])
        d.s['count']=18
        self.assertFalse(d.request('foot_cycle 5')['ok'])
        for j in d.s['joints'][15:]:j.update(center=300,low=150,high=500,flags=15,direction=-1)
        d.s['boards'][1]=False
        self.assertFalse(d.request('foot_cycle 5')['ok'])
        d.s['boards'][1]=True
        self.assertTrue(d.request('foot_cycle 5')['ok'])
        self.assertEqual(d.cycle_targets[16:],[270,285])

    def test_stop_lease_selection_and_reboot(self):
        clock=[0.0]; d=calibrated(lambda:clock[0])
        d.request('foot_cycle 2')
        for command in ('arm','stand_hold','neutral_all','supported_cycle','foot_cycle 0',
                        'jog 5','record center','direction -1','count 18','extended 1'):
            self.assertFalse(d.request(command)['ok'],command)
        s=d.request('stop'); self.assertTrue(s['off_confirmed']); self.assertEqual(s['cycle_leg'],-1)
        d.request('foot_cycle 2'); d.request('select 4'); self.assertFalse(d.s['armed'])
        d.request('foot_cycle 1'); clock[0]=1.5
        self.assertTrue(d.request('beat')['off_confirmed']); self.assertEqual(d.s['cycle_leg'],-1)
        d.request('foot_cycle 1'); reboot=app.DemoDevice(d.s)
        self.assertFalse(reboot.s['armed']); self.assertEqual(reboot.s['cycle_leg'],-1)

    def test_service_guards_and_exact_target(self):
        with tempfile.TemporaryDirectory() as folder:
            s=app.Service(folder); d=calibrated(time.monotonic)
            s.device=d; s.mode='hardware'; s.accept(copy.deepcopy(d.s))
            def act(**kw):return s.action(dict(action='foot_cycle',epoch=s.epoch,leg=4,**kw))
            with self.assertRaises(app.Rejected):act()
            s.ui_heartbeat=time.monotonic()-2
            with self.assertRaises(app.Rejected):act(supported=True)
            s.action({'action':'pulse'}); s.state['foot_cycle_supported']=False
            with self.assertRaises(app.Rejected):act(supported=True)
            s.state['foot_cycle_supported']=True
            for leg in (None,True,-1,5,99,'0'):
                with self.assertRaises(app.Rejected):
                    s.action(dict(action='foot_cycle',epoch=s.epoch,leg=leg,supported=True))
            old=s.epoch; s.stop()
            with self.assertRaises(app.Rejected):
                s.action(dict(action='foot_cycle',epoch=old,leg=0,supported=True))
            self.assertEqual(act(supported=True)['state']['cycle_leg'],4)
            s.ui_heartbeat=time.monotonic()-2; s.tick()
            self.assertTrue(s.state['off_confirmed']); self.assertEqual(s.state['cycle_leg'],-1)
            s.close_device()

    def test_old_firmware_and_invalid_telemetry(self):
        old=calibrated().s
        for k in ('foot_cycle_supported','cycle_leg','foot_cycle_large_supported','cycle_large'):old.pop(k)
        app.validate_state(old); self.assertFalse(old['foot_cycle_supported'])
        self.assertEqual(old['cycle_leg'],-1)
        for changes in ({'foot_cycle_supported':1},{'cycle_leg':True},{'cycle_leg':6},
                        {'cycle_leg':0},{'cycle_leg':-2}):
            s=calibrated().s; s.update(changes)
            with self.assertRaises(ValueError):app.validate_state(s,full=True)
        d=calibrated(); s=d.request('foot_cycle 0'); s['cycle_leg']=5
        with self.assertRaises(ValueError):app.validate_state(s,full=True)
        s=d.request('status'); s['foot_cycle_supported']=False
        with self.assertRaises(ValueError):app.validate_state(s)
        s=calibrated().s; s.pop('cycle_leg')
        with self.assertRaises(ValueError):app.validate_state(s)

    def test_clearer_profile_timing_target_and_release(self):
        clock=[0.0]; d=calibrated(lambda:clock[0]); d.request('select 1')
        before=copy.deepcopy(d.s['joints'])
        s=d.request('foot_cycle 0 1'); self.assertTrue(s['ok']); self.assertTrue(s['cycle_large'])
        self.assertEqual(d.cycle_targets,[300,240,315]+[300]*12)
        expected={0:'neutral',2:'bend',8:'crouch',13:'return',19:'finish',21:'off'}
        last=300
        for frame in range(421):
            clock[0]=frame/20; s=d.request('beat'); app.validate_state(s,full=True)
            self.assertLessEqual(abs(s['current']-last),1); last=s['current']
            self.assertTrue(240<=last<=300)
            if clock[0] in expected:self.assertEqual(s['cycle_phase'],expected[clock[0]])
            if 8<=clock[0]<13:self.assertEqual(last,240)
        self.assertFalse(s['armed']); self.assertTrue(s['off_confirmed']); self.assertFalse(s['cycle_large'])
        self.assertEqual(last,300); self.assertEqual(before,s['joints'])

    def test_clearer_profile_refuses_out_of_range_and_malformed_commands(self):
        d=calibrated(); d.s['joints'][1]['low']=245
        self.assertTrue(d.request('foot_cycle 0')['ok']); d.request('stop')
        self.assertFalse(d.request('foot_cycle 0 1')['ok']); self.assertFalse(d.s['armed'])
        for command in ('foot_cycle 0 2','foot_cycle 0 -1','foot_cycle 0 true','foot_cycle 0 1 extra','supported_cycle 1'):
            self.assertFalse(d.request(command)['ok'],command); self.assertFalse(d.s['armed'])
        with self.assertRaises(app.Rejected):app.cycle_plan(d.s,-1,True)
        d.s['joints'][1].update(center=272,low=150,high=497)
        d.s['joints'][2].update(center=475,high=500)
        self.assertEqual(app.cycle_plan(d.s,0,True)[1:3],[212,490])

    def test_clearer_profile_stop_lease_and_reboot(self):
        clock=[0.0]; d=calibrated(lambda:clock[0])
        for command in ('stop','select 4'):
            self.assertTrue(d.request('foot_cycle 1 1')['cycle_large'])
            s=d.request(command); self.assertTrue(s['off_confirmed']); self.assertFalse(s['cycle_large'])
        d.request('foot_cycle 1 1'); clock[0]=1.5
        s=d.request('beat'); self.assertTrue(s['off_confirmed']); self.assertFalse(s['cycle_large'])
        d.request('foot_cycle 1 1'); reboot=app.DemoDevice(d.s)
        self.assertFalse(reboot.s['armed']); self.assertFalse(reboot.s['cycle_large'])

    def test_clearer_service_capability_validation_and_command(self):
        with tempfile.TemporaryDirectory() as folder:
            s=app.Service(folder); d=calibrated(time.monotonic)
            s.device=d; s.mode='hardware'; s.accept(copy.deepcopy(d.s)); s.action({'action':'pulse'})
            def act(**kw):return s.action(dict(action='foot_cycle',epoch=s.epoch,leg=0,supported=True,**kw))
            for malformed in (None,1,'true',[]):
                with self.assertRaises(app.Rejected):act(larger=malformed)
            s.state['foot_cycle_large_supported']=False
            with self.assertRaises(app.Rejected):act(larger=True)
            self.assertFalse(act()['state']['cycle_large']); s.stop()
            s.state['foot_cycle_large_supported']=True
            self.assertTrue(act(larger=True)['state']['cycle_large'])
            self.assertEqual(d.cycle_targets[1:3],[240,315]); s.stop(); s.close_device()

    def test_clearer_telemetry_invariants_and_old_profile_fallback(self):
        old=calibrated().s
        for k in ('foot_cycle_large_supported','cycle_large'):old.pop(k)
        app.validate_state(old); self.assertFalse(old['foot_cycle_large_supported']); self.assertFalse(old['cycle_large'])
        for change in ({'cycle_large':True},{'cycle_large':1},{'foot_cycle_large_supported':1},
                       {'foot_cycle_supported':False}):
            s=calibrated().s; s.update(change)
            with self.assertRaises(ValueError):app.validate_state(s,full=True)
        s=calibrated().s; s.pop('cycle_large')
        with self.assertRaises(ValueError):app.validate_state(s)


if __name__=='__main__':unittest.main()
