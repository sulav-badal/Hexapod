import copy
import sys
import tempfile
import time
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import server as app

def calibrated(clock=lambda:0):
    d=app.DemoDevice(clock=clock)
    for i,j in enumerate(d.s['joints'][:15]):
        j.update(center=300,low=150,high=500,direction=-1 if i%3==1 else 1,flags=15)
    return d

class SupportedCycleTests(unittest.TestCase):
    def test_phase_sequence_limits_release_and_preservation(self):
        clock=[0.0];d=calibrated(lambda:clock[0]);d.request('select 1')
        before=copy.deepcopy(d.s['joints'])
        self.assertTrue(d.request('supported_cycle')['cycle_active'])
        expected={0:'neutral',2:'bend',6:'crouch',8:'return',12:'finish',14:'off'}
        last=300
        for frame in range(281):
            clock[0]=frame/20
            s=d.request('beat');app.validate_state(s,full=True)
            self.assertLessEqual(abs(s['current']-last),1);last=s['current']
            self.assertTrue(270<=last<=300)
            if clock[0] in expected:self.assertEqual(s['cycle_phase'],expected[clock[0]])
            if 6<=clock[0]<8:self.assertEqual(last,270)
        self.assertEqual(s['current'],300);self.assertFalse(s['armed']);self.assertTrue(s['off_confirmed'])
        self.assertEqual(d.s['joints'],before)
        self.assertFalse(d.request('status')['armed'])

    def test_guards_stop_and_lease(self):
        clock=[0.0];d=calibrated(lambda:clock[0]);d.s['joints'][11]['center']=480
        self.assertEqual(app.cycle_plan(d.s)[11],495)
        d.s['joints'][11]['high']=499
        self.assertFalse(d.request('supported_cycle')['ok']);self.assertFalse(d.s['armed'])
        d.s['joints'][11]['high']=500
        d.request('supported_cycle')
        for command in ('jog 5','record center','direction -1','center','extended 1','count 18','neutral_all','supported_cycle','arm'):
            self.assertFalse(d.request(command)['ok'],command)
        self.assertTrue(d.request('stop')['off_confirmed']);self.assertFalse(d.s['cycle_active'])
        d.request('supported_cycle');d.request('select 4');self.assertFalse(d.s['cycle_active'])
        d.request('supported_cycle');clock[0]=1.5
        self.assertTrue(d.request('beat')['off_confirmed']);self.assertFalse(d.s['cycle_active'])

    def test_uninstalled_leg_excluded_and_missing_calibration_refused(self):
        d=calibrated();self.assertEqual(len(app.cycle_plan(d.s)),15)
        d.s['count']=18
        self.assertFalse(d.request('supported_cycle')['ok'])
        for j in d.s['joints'][15:]:j.update(center=300,low=150,high=500,flags=15,direction=-1)
        self.assertEqual(app.cycle_plan(d.s)[17],285)
        d.s['boards'][1]=False;self.assertFalse(d.request('supported_cycle')['ok'])
        d.s['boards'][1]=True;d.s['joints'][0]['direction']=0
        self.assertFalse(d.request('supported_cycle')['ok'])

    def test_service_capability_support_stale_epoch_and_heartbeat(self):
        with tempfile.TemporaryDirectory() as folder:
            s=app.Service(folder);d=calibrated(time.monotonic);s.device=d;s.mode='hardware';s.accept(copy.deepcopy(d.s))
            def act(**kw):return s.action(dict(action='supported_cycle',epoch=s.epoch,**kw))
            with self.assertRaises(app.Rejected):act()
            with self.assertRaises(app.Rejected):act(supported=True)
            s.action({'action':'pulse'});s.state['cycle_supported']=False
            with self.assertRaises(app.Rejected):act(supported=True)
            s.state['cycle_supported']=True;old=s.epoch;s.stop()
            with self.assertRaises(app.Rejected):s.action(dict(action='supported_cycle',epoch=old,supported=True))
            self.assertTrue(act(supported=True)['state']['cycle_active'])
            s.ui_heartbeat=time.monotonic()-2;s.tick()
            self.assertTrue(s.state['off_confirmed']);self.assertFalse(s.state['cycle_active']);s.close_device()

    def test_telemetry_invariants_and_old_firmware(self):
        old=calibrated().s
        for k in ('cycle_supported','cycle_active','cycle_phase','front_lift_supported','cycle_front_lift'):old.pop(k)
        app.validate_state(old);self.assertFalse(old['cycle_supported'])
        for change in ({'cycle_active':True},{'cycle_supported':1},{'cycle_phase':'bend'},
                       {'cycle_active':True,'cycle_phase':'neutral','armed':True,'off_confirmed':False,'all_active':True},
                       {'cycle_active':True,'cycle_phase':'bend','armed':True,'off_confirmed':False,'moving':False}):
            s=calibrated().s;s.update(change)
            with self.assertRaises(ValueError):app.validate_state(s)
        s=calibrated().s;s.pop('cycle_active')
        with self.assertRaises(ValueError):app.validate_state(s)

if __name__=='__main__':unittest.main()
