import copy
import json
import math
import sys
import tempfile
import time
import unittest
from pathlib import Path
from test_supported_cycle import calibrated, app

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT/'firmware/planning'))
from generate_forward_preview import generate
from five_leg_plan import LEGS, fk

CENTERS = [408,272,475,375,280,455,350,280,305,405,225,480,330,250,295]
LOW = [278,150,150,285,150,150,197,150,150,235,150,150,156,150,150]
HIGH = [500,497,500,455,490,500,500,500,455,500,465,500,475,500,440]

def actual(clock=lambda: 0):
    d = calibrated(clock)
    for i, j in enumerate(d.s['joints'][:15]):
        j.update(center=CENTERS[i], low=LOW[i], high=HIGH[i])
    d.s.update(current=CENTERS[0], target=CENTERS[0])
    return d


class ForwardPreviewTests(unittest.TestCase):
    def test_geometry_contacts_and_generated_artifacts(self):
        data, header, model = generate()
        self.assertEqual(data, json.loads((ROOT/'servo_calibrator/forward_preview.json').read_text()))
        self.assertEqual(header, (ROOT/'firmware/HexapodCalibrator/ForwardPreviewData.h').read_text())
        frames = [f for f in model['frames'] if f['phase'] != 'all feet down']
        previous = frames[0]
        order = []
        for f, pulse in zip(frames, data['frames']):
            self.assertGreaterEqual(f['support_margin_mm']+1e-8, 8)
            self.assertLessEqual(sum(p[2]>1e-8 for p in f['feet'].values()), 1)
            if f['phase'] == 'lift' and (not order or order[-1] != f['swing']):
                order.append(f['swing'])
            for i, leg in enumerate(LEGS):
                if leg != f['swing']:
                    self.assertEqual(f['feet'][leg], previous['feet'][leg])
                angles = [math.radians(a) for a in f['angles_degrees'][leg]]
                world = [a+b for a,b in zip(fk(leg, angles), f['body'])]
                self.assertLess(math.dist(world, f['feet'][leg]), 1e-8)
                yaw, up, knee = [v/2.5 for v in pulse['offsets'][3*i:3*i+3]]
                quantized = [math.radians(a) for a in
                             (yaw*(1 if leg.startswith('R') else -1), -up, 90+knee)]
                world = [a+b for a,b in zip(fk(leg, quantized), f['body'])]
                self.assertLess(math.dist(world, f['feet'][leg]), 1.0)
            previous = f
        self.assertEqual(order, ['RM','LF','RR','RF','LR'])
        self.assertEqual(frames[-1]['body'], (8,0,70))
        for leg in LEGS:
            a = model['initial_feet'][leg]
            self.assertEqual(frames[-1]['feet'][leg], (a[0]+8,a[1],0))

    def test_all_joint_outputs_timing_stop_and_calibration(self):
        for selected in range(15):
            now = [0.0]; d = actual(lambda: now[0]); d.request(f'select {selected}')
            before = copy.deepcopy(d.s['joints']); plan = app.forward_plan(d.s)
            self.assertEqual(len(plan), 421)
            self.assertTrue(d.request('forward_preview')['cycle_forward'])
            for frame in range(461):
                now[0] = frame/20
                s = d.request('beat'); app.validate_state(s, full=True)
                if s['cycle_forward']:
                    self.assertEqual(s['current'], plan[d.forward_frame][selected])
                    self.assertTrue(LOW[selected]+5 <= s['current'] <= HIGH[selected]-5)
            self.assertFalse(s['armed']); self.assertTrue(s['off_confirmed'])
            self.assertEqual(s['current'], CENTERS[selected])
            self.assertEqual(before, d.s['joints'])

    def test_reject_whole_path_missing_calibration_and_count(self):
        for field, value in [('flags',7), ('direction',0)]:
            for i in range(15):
                d=actual(); d.s['joints'][i][field]=value
                self.assertFalse(d.request('forward_preview')['ok'])
                self.assertFalse(d.s['armed'])
        for change in ({'count':18}, {'forward_supported':False}, {'boards':[False,True]}):
            d=actual(); d.s.update(change)
            self.assertFalse(d.request('forward_preview')['ok']); self.assertFalse(d.s['armed'])
        d=actual(); d.s['joints'][2]['high']=490
        self.assertFalse(d.request('forward_preview')['ok']); self.assertFalse(d.s['armed'])
        self.assertFalse(actual().request('forward_preview extra')['ok'])

    def test_abort_timeout_and_no_catchup(self):
        now=[0.0]; d=actual(lambda:now[0]); d.request('forward_preview')
        now[0]=1; d.request('beat'); now[0]=1.05; d.request('beat')
        frame=d.forward_frame; now[0]=2; d.request('beat')
        self.assertEqual(d.forward_frame,frame+1)
        for cmd in ('record center','jog 5','count 18','arm','neutral_all','supported_sequence'):
            self.assertFalse(d.request(cmd)['ok'])
        d.request('stop'); self.assertFalse(d.s['cycle_forward']); self.assertTrue(d.s['off_confirmed'])
        d.request('forward_preview'); d.request('select 4'); self.assertFalse(d.s['armed'])
        d.request('forward_preview'); now[0]+=1.5
        self.assertTrue(d.request('beat')['off_confirmed'])
        d.request('forward_preview'); now[0]+=35; d.last_beat=now[0]
        self.assertTrue(d.request('beat')['off_confirmed']); self.assertFalse(d.s['cycle_forward'])

    def test_service_requires_support_live_page_capability_and_epoch(self):
        with tempfile.TemporaryDirectory() as folder:
            s=app.Service(folder); d=actual(time.monotonic)
            s.device=d; s.mode='hardware'; s.accept(copy.deepcopy(d.s))
            def act(**kw): return s.action(dict(action='forward_preview',epoch=s.epoch,**kw))
            with self.assertRaises(app.Rejected): act()
            with self.assertRaises(app.Rejected): act(supported=True)
            s.action({'action':'pulse'}); s.state['forward_supported']=False
            with self.assertRaises(app.Rejected): act(supported=True)
            s.state['forward_supported']=True; s.state['fault']=True
            with self.assertRaises(app.Rejected): act(supported=True)
            s.state['fault']=False; old=s.epoch; s.stop()
            with self.assertRaises(app.Rejected):
                s.action(dict(action='forward_preview',epoch=old,supported=True))
            self.assertTrue(act(supported=True)['state']['cycle_forward'])
            s.ui_heartbeat=time.monotonic()-2; s.tick()
            self.assertTrue(s.state['off_confirmed']); self.assertFalse(s.state['cycle_forward'])
            s.close_device()

    def test_telemetry_compatibility_and_conflicts(self):
        old=actual().s
        old.pop('cycle_forward'); old.pop('forward_supported')
        app.validate_state(old); self.assertFalse(old['forward_supported'])
        for change in ({'forward_supported':1}, {'cycle_forward':True}, {'cycle_phase':'advance'}):
            s=actual().s; s.update(change)
            with self.assertRaises(ValueError): app.validate_state(s)
        s=actual().s; s.pop('cycle_forward')
        with self.assertRaises(ValueError): app.validate_state(s)
        d=actual(); s=d.request('forward_preview'); s['cycle_sequence']=True
        with self.assertRaises(ValueError): app.validate_state(s)

if __name__=='__main__': unittest.main()
