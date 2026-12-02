import copy
import json
import math
import unittest
from test_forward_preview import actual, app, ROOT, generate
from five_leg_plan import SIX_LEGS, YAW, fk, build_cycle


def six(clock=lambda: 0):
    d = actual(clock)
    d.s['count'] = 18
    # Completed October 30 recalibration; do not substitute older neutral values.
    for i, values in ((1, (312,152,397)), (7, (330,150,425)), (10, (260,150,400))):
        d.s['joints'][i].update(center=values[0], low=values[1], high=values[2])
    for j, values in zip(d.s['joints'][15:], [(365,245,465,1), (255,150,400,-1), (450,220,500,1)]):
        j.update(center=values[0], low=values[1], high=values[2], direction=values[3], flags=15)
    return d


class SixForwardTests(unittest.TestCase):
    def test_full_geometry_and_artifacts(self):
        data, header, model = generate(six=True)
        self.assertEqual(data, json.loads((ROOT/'servo_calibrator/forward_preview_six.json').read_text()))
        self.assertEqual(header, (ROOT/'firmware/HexapodCalibrator/SixForwardPreviewData.h').read_text())
        frames = [f for f in model['frames'] if f['phase'] != 'all feet down']
        previous = frames[0]; order = []
        for f, pulse in zip(frames, data['frames']):
            self.assertGreaterEqual(f['support_margin_mm']+1e-8, 8)
            self.assertLessEqual(sum(p[2]>1e-8 for p in f['feet'].values()), 1)
            if f['phase']=='lift' and (not order or order[-1]!=f['swing']): order.append(f['swing'])
            for i, leg in enumerate(SIX_LEGS):
                if leg != f['swing']: self.assertEqual(f['feet'][leg], previous['feet'][leg])
                angles = [math.radians(a) for a in f['angles_degrees'][leg]]
                self.assertLess(math.dist([a+b for a,b in zip(fk(leg,angles),f['body'])], f['feet'][leg]),1e-8)
                yaw,up,knee=[v/2.5 for v in pulse['offsets'][i*3:i*3+3]]
                angles=[math.radians(a) for a in (yaw*(1 if leg.startswith('R') else -1),-up,90+knee)]
                self.assertLess(math.dist([a+b for a,b in zip(fk(leg,angles),f['body'])],f['feet'][leg]),1)
            previous=f
        self.assertEqual(order,['RF','LR','RM','LF','RR','LM'])
        self.assertEqual(frames[-1]['body'],(35,0,70))
        for leg in SIX_LEGS:
            a=model['initial_feet'][leg]
            self.assertEqual(frames[-1]['feet'][leg],(a[0]+35,a[1],0))

    def test_visible_stride_lift_and_airborne_arc_within_saved_limits(self):
        data, _, model = generate(six=True)
        self.assertEqual((data['version'],data['stride_mm'],data['clearance_mm'],data['outset_mm']), (5,35,20,20))
        self.assertEqual(data['front_lift_ticks'],70)
        self.assertTrue(data['front_knee_neutral_during_lift'])
        for leg in SIX_LEGS:
            a=model['initial_feet'][leg]
            lifts=[f for f in model['frames'] if f['swing']==leg and f['phase']=='lift']
            if leg in ('RF','LF'):
                expected=tuple(x+y for x,y in zip(fk(leg,(0,math.radians(-28),math.pi/2)),(0,0,70)))
                self.assertTrue(all(abs(f['angles_degrees'][leg][2]-90)<1e-8 for f in lifts))
                i=SIX_LEGS.index(leg)
                pulses=[f['offsets'] for f in data['frames'] if f['phase']==2 and f['leg']==i]
                self.assertEqual(pulses[-1][i*3+1],70)
                self.assertTrue(all(p[i*3+2]==0 for p in pulses))
                self.assertTrue(all(b['feet'][leg][2]>=a['feet'][leg][2] for a,b in zip(lifts,lifts[1:])))
            else:
                expected=(a[0]+20*math.cos(YAW[leg]),a[1]+20*math.sin(YAW[leg]),20)
            self.assertLess(math.dist(lifts[-1]['feet'][leg],expected),1e-8)
        d=six();plan=app.forward_plan(d.s)
        self.assertGreaterEqual(min(min(v-j['low'],j['high']-v)
            for pose in plan for v,j in zip(pose,d.s['joints'])), 15)
        self.assertLessEqual(max(abs(a-b) for p,q in zip(plan,plan[1:]) for a,b in zip(p,q)), 9)
        for i in (1,4,7,10,13,16):
            excursion=max(abs(p[i]-d.s['joints'][i]['center']) for p in plan)
            self.assertGreaterEqual(excursion,45)
            self.assertLessEqual(excursion,70 if i in (1,10) else 60)
        for kw in ({'stride':36,'six':True}, {'outset':21,'six':True}, {'clearance':21,'six':True}, {'stride':20}, {'outset':1}, {'clearance':11}):
            with self.assertRaises(ValueError): build_cycle(**kw)
        for kw in ({'front_lift_degrees':28}, {'six':True,'front_lift_degrees':29},
                   {'six':True,'front_lift_degrees':float('nan')}):
            with self.assertRaises(ValueError): build_cycle(**kw)

    def test_only_front_airborne_paths_change(self):
        _,_,model=generate(six=True)
        old=build_cycle(stride=35,clearance=20,outset=20,balance_margin=8,smooth=True,six=True)
        self.assertEqual(len(model['frames']),len(old['frames']))
        for new,prev in zip(model['frames'],old['frames']):
            self.assertEqual(new['body'],prev['body'])
            self.assertEqual((new['phase'],new['swing']),(prev['phase'],prev['swing']))
            for leg in SIX_LEGS:
                if leg not in ('RF','LF') or leg!=new['swing']:
                    self.assertEqual(new['feet'][leg],prev['feet'][leg])

    def test_old_or_unknown_firmware_plan_is_rejected_before_motion(self):
        for revision in (None,1,2,3,4,6):
            d=six()
            if revision is None: d.s.pop('forward_six_version')
            else: d.s['forward_six_version']=revision
            app.validate_state(d.s,full=True)
            self.assertFalse(d.request('forward_preview')['ok'])
            self.assertFalse(d.s['armed'])
            self.assertTrue(d.s['off_confirmed'])
        for bad in (0,256,True,'2',2.5):
            d=six();d.s['forward_six_version']=bad
            with self.assertRaises(ValueError): app.validate_state(d.s,full=True)

    def test_all_18_outputs_release_and_preservation(self):
        for selected in range(18):
            now=[0.0];d=six(lambda:now[0]);d.request(f'select {selected}')
            before=copy.deepcopy(d.s['joints']);plan=app.forward_plan(d.s)
            self.assertEqual(len(plan),381)
            self.assertTrue(d.request('forward_preview')['cycle_forward'])
            for frame in range(421):
                now[0]=frame/20;s=d.request('beat');app.validate_state(s,full=True)
                if s['cycle_forward']:
                    self.assertEqual(s['current'],plan[d.forward_frame][selected])
                    j=before[selected];self.assertTrue(j['low']+5<=s['current']<=j['high']-5)
            self.assertFalse(s['armed']);self.assertTrue(s['off_confirmed'])
            self.assertEqual(s['current'],before[selected]['center'])
            self.assertEqual(before,d.s['joints'])

    def test_capability_calibration_stop_and_timeout(self):
        d=six();d.s['forward_six_supported']=False
        self.assertFalse(d.request('forward_preview')['ok']);self.assertFalse(d.s['armed'])
        for i in range(18):
            d=six();d.s['joints'][i]['flags']=7
            self.assertFalse(d.request('forward_preview')['ok'])
            d=six();d.s['joints'][i]['high']=d.s['joints'][i]['center']
            self.assertFalse(d.request('forward_preview')['ok'])
        for stop_at in (0,2,8,17,26.5):
            now=[0.0];d=six(lambda:now[0]);d.request('forward_preview')
            for frame in range(int(stop_at*20)+1): now[0]=frame/20;d.request('beat')
            d.request('stop');self.assertTrue(d.s['off_confirmed']);self.assertFalse(d.s['cycle_forward'])
        now=[0.0];d=six(lambda:now[0]);d.request('forward_preview');now[0]=45;d.last_beat=45
        self.assertTrue(d.request('beat')['off_confirmed'])
        d.request('forward_preview');now[0]+=1.5
        self.assertTrue(d.request('beat')['off_confirmed'])

if __name__=='__main__':unittest.main()
