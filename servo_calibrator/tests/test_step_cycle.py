import copy
import tempfile
import time
import unittest
from test_supported_cycle import calibrated, app


class StepCycleTests(unittest.TestCase):
    def test_all_legs_both_paces_waypoints_and_release(self):
        for leg in range(5):
            for quick in (False, True):
                for selected in range(15):
                    clock=[0.0]; d=calibrated(lambda:clock[0]); d.request(f'select {selected}')
                    before=copy.deepcopy(d.s['joints'])
                    self.assertTrue(d.request(f'step_cycle {leg} {int(quick)}')['ok'])
                    travel=1.5 if quick else 2.5
                    expected={0:'neutral',1:'lift',1+travel:'swing',1+2*travel:'lower',
                              1+3*travel:'return',1+4*travel:'finish',2+4*travel:'off'}
                    last=300
                    for frame in range(int((2+4*travel)*20)+1):
                        clock[0]=frame/20; s=d.request('beat'); app.validate_state(s,full=True)
                        self.assertLessEqual(abs(s['current']-last),3 if quick else 2)
                        last=s['current']
                        if selected//3!=leg:self.assertEqual(last,300)
                        if clock[0] in expected:self.assertEqual(s['cycle_phase'],expected[clock[0]])
                    self.assertEqual(last,300); self.assertTrue(s['off_confirmed'])
                    self.assertFalse(s['armed']); self.assertFalse(s['cycle_step']); self.assertFalse(s['cycle_quick'])
                    self.assertEqual(before,s['joints'])
                    waypoints=d.cycle_waypoints
                    self.assertEqual(waypoints[1][leg*3:leg*3+3],[300,240,315])
                    self.assertEqual(waypoints[2][leg*3:leg*3+3],[330,240,315])
                    self.assertEqual(waypoints[3][leg*3:leg*3+3],[330,300,300])

    def test_saved_boundaries_and_uninstalled_leg_refused(self):
        for joint,changes in ((0,{'high':334}),(1,{'low':236}),(2,{'high':319}),(4,{'flags':7})):
            d=calibrated(); d.s['joints'][joint].update(changes)
            self.assertFalse(d.request('step_cycle 0 1')['ok']); self.assertFalse(d.s['armed'])
        d=calibrated()
        for command in ('step_cycle','step_cycle 0','step_cycle 0 2','step_cycle -1 1',
                        'step_cycle 5 1','step_cycle 0 true','step_cycle 0 1 extra'):
            self.assertFalse(d.request(command)['ok'],command); self.assertFalse(d.s['armed'])
        d.s['count']=18
        self.assertFalse(d.request('step_cycle 5 1')['ok'])
        for j in d.s['joints'][15:]:j.update(center=300,low=150,high=500,flags=15,direction=-1)
        d.s['boards'][1]=False
        self.assertFalse(d.request('step_cycle 5 1')['ok'])
        d.s['boards'][1]=True
        self.assertTrue(d.request('step_cycle 5 1')['ok'])
        self.assertEqual(d.cycle_waypoints[2][15:],[270,240,285])

    def test_stop_lease_mutation_and_reboot(self):
        clock=[0.0]; d=calibrated(lambda:clock[0]); before=copy.deepcopy(d.s['joints'])
        d.request('step_cycle 2 1')
        for command in ('step_cycle 0 1','foot_cycle 0','stand_hold','neutral_all','arm',
                        'record center','direction -1','jog 5','count 18','extended 1'):
            self.assertFalse(d.request(command)['ok'],command)
        d.request('stop'); self.assertTrue(d.s['off_confirmed']); self.assertFalse(d.s['cycle_step'])
        d.request('step_cycle 2 1'); d.request('select 4'); self.assertFalse(d.s['armed'])
        d.request('step_cycle 2 1'); clock[0]=1.5
        self.assertTrue(d.request('beat')['off_confirmed']); self.assertFalse(d.s['cycle_step'])
        d.request('step_cycle 2 1'); reboot=app.DemoDevice(d.s)
        self.assertFalse(reboot.s['armed']); self.assertFalse(reboot.s['cycle_step'])
        self.assertEqual(before,reboot.s['joints'])

    def test_service_support_capability_epoch_pace_and_heartbeat(self):
        with tempfile.TemporaryDirectory() as folder:
            s=app.Service(folder); d=calibrated(time.monotonic)
            s.device=d; s.mode='hardware'; s.accept(copy.deepcopy(d.s))
            def act(**kw):return s.action(dict(action='step_cycle',epoch=s.epoch,leg=3,**kw))
            with self.assertRaises(app.Rejected):act()
            with self.assertRaises(app.Rejected):act(supported=True)
            s.action({'action':'pulse'}); s.state['step_cycle_supported']=False
            with self.assertRaises(app.Rejected):act(supported=True)
            s.state['step_cycle_supported']=True
            for bad in (None,1,'true',[]):
                with self.assertRaises(app.Rejected):act(supported=True,quick=bad)
            for bad in (None,True,-1,5,'0'):
                with self.assertRaises(app.Rejected):s.action(dict(action='step_cycle',epoch=s.epoch,leg=bad,supported=True))
            old=s.epoch; s.stop()
            with self.assertRaises(app.Rejected):s.action(dict(action='step_cycle',epoch=old,leg=3,supported=True))
            self.assertTrue(act(supported=True)['state']['cycle_quick']); s.stop()
            self.assertFalse(act(supported=True,quick=False)['state']['cycle_quick'])
            s.ui_heartbeat=time.monotonic()-2; s.tick()
            self.assertTrue(s.state['off_confirmed']); self.assertFalse(s.state['cycle_step']); s.close_device()

    def test_telemetry_and_old_firmware(self):
        old=calibrated().s
        for k in ('step_cycle_supported','cycle_step','cycle_quick'):old.pop(k)
        app.validate_state(old); self.assertFalse(old['step_cycle_supported'])
        for changes in ({'cycle_step':True},{'cycle_quick':True},{'cycle_step':1},
                        {'step_cycle_supported':1},{'cycle_phase':'swing'}):
            s=calibrated().s; s.update(changes)
            with self.assertRaises(ValueError):app.validate_state(s,full=True)
        for changes in ({'cycle_large':True},{'cycle_leg':-1},{'cycle_phase':'crouch'},
                        {'step_cycle_supported':False}):
            d=calibrated(); s=d.request('step_cycle 0 1'); s.update(changes)
            with self.assertRaises(ValueError):app.validate_state(s,full=True)
        s=calibrated().s; s.pop('cycle_quick')
        with self.assertRaises(ValueError):app.validate_state(s)


if __name__=='__main__':unittest.main()
