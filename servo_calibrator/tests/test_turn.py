import copy
import json
import math
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from test_repeat_walk import fixture as repeat_fixture, app, ROOT
from generate_turn_preview import generate, artifacts, rotate, ORDER, MODES, TRANSLATIONS
from five_leg_plan import SIX_LEGS, fk


def fixture(clock=lambda: 0):
    d = repeat_fixture(clock)
    # November 8 saved calibration: all three left hips have direction -1.
    for i in (9, 12, 15):
        d.s['joints'][i]['direction'] = -1
    return d


class TurnTests(unittest.TestCase):
    def test_geometry_and_generated_artifacts(self):
        payload, header = artifacts()
        self.assertEqual(payload['version'], 3)
        self.assertEqual(payload, json.loads((ROOT/'servo_calibrator/turn_preview.json').read_text()))
        self.assertEqual(header, (ROOT/'firmware/HexapodCalibrator/TurnPreviewData.h').read_text())
        for direction in MODES:
            frames, model = generate(direction)
            initial = model[0]['feet']; previous = model[0]; order = []
            self.assertEqual(len(frames), 429)
            for frame, point in zip(frames, model):
                self.assertGreaterEqual(point['margin'], 8)
                self.assertGreaterEqual(min(p[2] for p in point['feet'].values()), -1e-8)
                self.assertLessEqual(sum(p[2]>1e-8 for p in point['feet'].values()), 1)
                if frame['phase']==2 and (not order or order[-1]!=point['swing']):order.append(point['swing'])
                for i, leg in enumerate(SIX_LEGS):
                    if leg!=point['swing']:self.assertEqual(point['feet'][leg], previous['feet'][leg])
                    local = fk(leg, point['angles'][leg])
                    world = tuple(a+b for a,b in zip(rotate((local[0], local[1], local[2]+70), point['yaw']), point['body']))
                    self.assertLess(math.dist(world, point['feet'][leg]), 1e-7)
                    h,t,k=frame['offsets'][3*i:3*i+3]
                    angles=tuple(map(math.radians, (h/2.5*(1 if leg.startswith('R') else -1), -t/2.5, 90+k/2.5)))
                    p=fk(leg,angles); p=tuple(a+b for a,b in zip(rotate((p[0],p[1],p[2]+70),point['yaw']),point['body']))
                    self.assertLess(math.dist(p,point['feet'][leg]), 1)
                previous=point
            self.assertEqual(tuple(order), ORDER)
            yaw=direction*math.radians(10) if direction in (-1,1) else 0.
            self.assertAlmostEqual(model[-1]['yaw'], yaw)
            self.assertEqual(model[-1]['body'], TRANSLATIONS[direction])
            for leg in SIX_LEGS:
                self.assertLess(math.dist(model[-1]['feet'][leg],tuple(a+b for a,b in zip(rotate(initial[leg],yaw), TRANSLATIONS[direction]))),1e-8)
            self.assertEqual(frames[0]['offsets'], [0]*18)
            self.assertEqual(frames[-1]['offsets'], [0]*18)
            d=fixture();plan=app.turn_plan(d.s,direction)
            self.assertGreaterEqual(min(min(v-j['low'],j['high']-v)
                for pose in plan for v,j in zip(pose,d.s['joints'])), 5)
            self.assertLessEqual(max(abs(a-b) for p,q in zip(plan,plan[1:]) for a,b in zip(p,q)), 6)

    def test_thigh_first_lift_keeps_knees_neutral_and_clearance_through_swing(self):
        for direction in MODES:
            frames, model = generate(direction)
            for leg, ticks, minimum_height in (('RF',90,42), ('LF',70,31),
                                                ('RR',70,31), ('LR',70,31)):
                with self.subTest(direction=direction, leg=leg):
                    i = SIX_LEGS.index(leg)
                    phases = {phase: [(f,p) for f,p in zip(frames,model)
                                      if f['phase']==phase and f['leg']==i]
                              for phase in (2,6,7)}
                    lift, swing, place = (phases[phase] for phase in (2,6,7))
                    samples = 24 if leg == 'RF' else 20
                    self.assertEqual((len(lift),len(swing),len(place)), (samples,20,samples))
                    self.assertTrue(all(f['offsets'][i*3+2]==0 for f,p in lift))
                    self.assertTrue(all(abs(p['angles'][leg][2]-math.pi/2)<1e-8 for f,p in lift))
                    self.assertEqual(lift[-1][0]['offsets'][i*3+1], ticks)
                    heights = [p['feet'][leg][2] for f,p in lift]
                    self.assertTrue(all(b>=a for a,b in zip(heights,heights[1:])))
                    self.assertGreater(heights[-1], minimum_height)
                    for f,p in swing:
                        self.assertAlmostEqual(p['feet'][leg][2], heights[-1])
                    heights = [p['feet'][leg][2] for f,p in place]
                    self.assertTrue(all(b<=a+1e-8 for a,b in zip(heights,heights[1:])))
                    self.assertAlmostEqual(heights[-1], 0)

    def test_timed_preview_and_floor_hold_preserve_calibration(self):
        for direction in MODES:
            for floor in (False,True):
                now=[0.0];d=fixture(lambda:now[0]);d.request('select 1')
                before=copy.deepcopy(d.s['joints']);plan=app.turn_plan(d.s,direction)
                data=app.turn_data(d.s,direction)
                duration_ms=(len(plan)-1)*data['interval_ms']+2*data['pause_ms']
                self.assertTrue(d.request(f'turn_{"floor" if floor else "preview"} {direction}')['ok'])
                seen=set()
                for elapsed_ms in range(0,duration_ms+data['interval_ms']+1,data['interval_ms']):
                    now[0]=elapsed_ms/1000;s=d.request('beat');app.validate_state(s,full=True)
                    if s['cycle_turn']:
                        seen.add(d.forward_frame)
                        self.assertEqual(s['current'],plan[d.forward_frame][1])
                        self.assertTrue(s['armed'])
                self.assertEqual(seen,set(range(len(plan))))
                self.assertEqual(s['joints'],before)
                self.assertFalse(s['cycle_active'])
                self.assertEqual(s['stand_active'],floor)
                self.assertEqual(s['off_confirmed'],not floor)
                self.assertEqual(s['current'],before[1]['center'])
                now[0]+=1.5;s=d.request('beat')
                self.assertTrue(s['off_confirmed']);self.assertFalse(s['stand_active'])

    def test_stop_lease_deadline_and_no_catchup(self):
        for stop_at in (0,2,10,19,22):
            now=[0.0];d=fixture(lambda:now[0]);d.request('turn_floor 1')
            for f in range(1,stop_at*20+1):now[0]=f/20;d.request('beat')
            d.request('stop')
            for _ in range(40):
                now[0]+=.05;s=d.request('beat')
                self.assertTrue(s['off_confirmed']);self.assertFalse(s['cycle_turn']);self.assertFalse(s['stand_active'])
        now=[0.0];d=fixture(lambda:now[0]);d.request('turn_floor 1');now[0]=1.5
        self.assertTrue(d.request('beat')['off_confirmed'])
        now=[0.0];d=fixture(lambda:now[0]);d.request('turn_floor -1')
        for t in range(1,36):
            now[0]=t;s=d.request('beat')
            if t==2:self.assertEqual(d.forward_frame,1)
        self.assertTrue(s['off_confirmed']);self.assertIn('timed out',s['message'])

    def test_guards_and_telemetry(self):
        for cmd in ('turn_preview','turn_preview 0','turn_preview 5','turn_preview -2','turn_preview 1.0','turn_preview 1 1','turn_floor'):
            d=fixture();self.assertFalse(d.request(cmd)['ok']);self.assertTrue(d.s['off_confirmed'])
        for field,value in (('count',15),('turn_supported',False),('turn_version',0),
                            ('turn_version',2),('turn_version',4),('boards',[True,False])):
            d=fixture();d.s[field]=value
            self.assertFalse(d.request('turn_preview 1')['ok']);self.assertFalse(d.s['armed'])
        d=fixture();d.s['stand_supported']=False
        self.assertFalse(d.request('turn_floor 1')['ok'])
        for i in range(18):
            d=fixture();d.s['joints'][i]['flags']=7
            self.assertFalse(d.request('turn_preview 1')['ok'])
            d=fixture();d.s['joints'][i]['low']=d.s['joints'][i]['center']-1
            self.assertFalse(d.request('turn_preview 1')['ok'])
        active=fixture().request('turn_floor 1')
        for change in ({'cycle_turn':5},{'cycle_turn':True},{'turn_supported':False},{'cycle_forward':False},{'turn_version':0},{'cycle_turn':0}):
            s=copy.deepcopy(active);s.update(change)
            with self.assertRaises(ValueError):app.validate_state(s,full=True)
        old=fixture().s
        for k in ('turn_supported','turn_version','cycle_turn','turn_hold'):old.pop(k)
        app.validate_state(old,full=True);self.assertFalse(old['turn_supported'])
        old.pop('turn_version')
        with self.assertRaises(ValueError):app.validate_state(old,full=True)

    def test_service_gates_freshness_and_stop(self):
        with tempfile.TemporaryDirectory() as folder:
            service=app.Service(folder);d=fixture(time.monotonic)
            service.device=d;service.mode='hardware';service.accept(copy.deepcopy(d.s))
            def act(**kw):
                p=dict(action='turn_preview',direction=1,supported=True,epoch=service.epoch)
                p.update(kw);return service.action(p)
            service.ui_heartbeat=time.monotonic()-2
            with self.assertRaises(app.Rejected):act()
            service.action({'action':'pulse'})
            for kw in ({'supported':False},{'direction':0},{'direction':True},{'direction':'1'},
                       {'action':'turn_floor','preview_checked':False,'catch_ready':True},
                       {'action':'turn_floor','preview_checked':True,'catch_ready':False}):
                with self.assertRaises((app.Rejected,ValueError)):act(**kw)
                self.assertTrue(service.state['off_confirmed'])
            old=service.epoch;service.stop()
            with self.assertRaises(app.Rejected):act(epoch=old)
            self.assertEqual(act()['state']['cycle_turn'],1)
            service.ui_heartbeat=time.monotonic()-2;service.tick()
            self.assertTrue(service.state['off_confirmed']);self.assertFalse(service.state['cycle_turn'])
            service.close_device()

    def test_firmware_state_machine(self):
        with tempfile.TemporaryDirectory() as folder:
            binary=Path(folder)/'turn_test'
            subprocess.run(['clang++','-std=c++17','-Wall','-Wextra','-Werror',str(Path(__file__).with_name('turn_test.cpp')),'-o',str(binary)],check=True)
            subprocess.run([str(binary)],check=True)


if __name__=='__main__':unittest.main()
