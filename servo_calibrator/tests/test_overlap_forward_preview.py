"""Offline trajectory tests. These tests never open a serial connection."""
import copy
import hashlib
import json
import math
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT/'firmware/planning'))
from five_leg_plan import SIX_LEGS, build_cycle, fk, margin
from generate_forward_preview import generate as sequential
from generate_overlap_forward_preview import generate, overlap_model, merge_handoff, active_legs


class OverlapForwardTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data, cls.header, cls.model = generate()
        cls.base, _, cls.source = sequential(six=True)

    def test_generated_contract_and_no_stationary_handoff_pause(self):
        self.assertEqual(self.data, json.loads((ROOT/'servo_calibrator/overlap_forward_preview.json').read_text()))
        self.assertEqual(self.header, (ROOT/'firmware/HexapodCalibrator/OverlapForwardPreviewData.h').read_text())
        self.assertIn('namespace OverlapForwardPreviewData {', self.header)
        self.assertEqual((self.base['version'], len(self.base['frames'])), (5, 381))
        self.assertEqual((self.data['version'], len(self.data['frames'])), (1, 341))
        self.assertEqual((self.data['interval_ms'], self.data['pause_ms'], self.data['timeout_ms']), (50, 1000, 45000))
        self.assertEqual((self.data['repeat_begin_frame'], self.data['repeat_end_frame']), (0, 340))
        self.assertEqual(self.data['body_advance_begin_frame'], 321)
        self.assertEqual(len(self.model['handoffs']), 5)
        self.assertEqual([h['overlap_frames'] for h in self.model['handoffs']], [8]*5)
        self.assertEqual([(h['from_leg'],h['to_leg']) for h in self.model['handoffs']],
                         [('RF','LR'),('LR','RM'),('RM','LF'),('LF','RR'),('RR','LM')])
        for model in (self.source, self.model):
            self.assertFalse(any(f['phase']=='weight shift' for f in model['frames']))
        self.assertFalse(any(self.data['frames'][0]['offsets']))
        self.assertFalse(any(self.data['frames'][-1]['offsets']))
        self.assertTrue(all(-1 <= f['leg'] <= 5 for f in self.data['frames']))

    def test_contacts_support_and_reachable_quantized_geometry(self):
        previous = self.model['frames'][0]
        overlaps = 0
        for frame, pulse in zip(self.model['frames'], self.data['frames']):
            active = active_legs(frame)
            self.assertLessEqual(len(active), 2)
            self.assertLessEqual(sum(p[2]>1e-8 for p in frame['feet'].values()), 2)
            overlaps += len(active)==2
            contacts = [frame['feet'][leg] for leg in SIX_LEGS if leg not in active]
            self.assertGreaterEqual(len(contacts), 4)
            self.assertGreaterEqual(margin(frame['body'], contacts)+1e-8, 8)
            self.assertAlmostEqual(margin(frame['body'], contacts), frame['support_margin_mm'])
            for i,leg in enumerate(SIX_LEGS):
                if leg not in active:
                    self.assertEqual(frame['feet'][leg], previous['feet'][leg])
                angles = [math.radians(a) for a in frame['angles_degrees'][leg]]
                world = tuple(a+b for a,b in zip(fk(leg,angles),frame['body']))
                self.assertLess(math.dist(world,frame['feet'][leg]), 1e-8)
                yaw,up,knee = (v/2.5 for v in pulse['offsets'][i*3:i*3+3])
                angles = [math.radians(a) for a in (yaw*(1 if leg.startswith('R') else -1),-up,knee+90)]
                quantized = tuple(a+b for a,b in zip(fk(leg,angles),frame['body']))
                self.assertLess(math.dist(quantized,frame['feet'][leg]),1)
            previous=frame
        self.assertEqual(overlaps,40)
        self.assertGreaterEqual(self.data['minimum_support_margin_mm'],20)

    def test_individual_paths_and_body_advance_are_unchanged(self):
        # Each leg retains all 60 lift/swing/place samples, in the same order.
        for leg in SIX_LEGS:
            before=[f['feet'][leg] for f in self.source['frames']
                    if f['swing']==leg and f['phase'] in ('lift','swing','place')]
            after=[f['feet'][leg] for f in self.model['frames'] if leg in active_legs(f)]
            self.assertEqual(len(before),60)
            self.assertEqual(before,after)
        before=[f for f in self.source['frames'] if f['phase']=='body advance']
        after=[f for f in self.model['frames'] if f['phase']=='body advance']
        self.assertEqual(before,after)
        self.assertEqual(self.model['frames'][-1]['body'],(35,0,70))
        for leg in SIX_LEGS:
            initial=self.source['initial_feet'][leg]
            self.assertEqual(self.model['frames'][-1]['feet'][leg],(initial[0]+35,initial[1],0))

    def test_front_initial_lift_keeps_knee_neutral_even_during_overlap(self):
        for leg in ('RF','LF'):
            frames=[f for f in self.model['frames'] if leg in active_legs(f)][:20]
            self.assertEqual(len(frames),20)
            self.assertTrue(all(abs(f['angles_degrees'][leg][2]-90)<1e-8 for f in frames))
            self.assertAlmostEqual(frames[-1]['angles_degrees'][leg][1],-28)
            self.assertTrue(all(b['feet'][leg][2]>=a['feet'][leg][2] for a,b in zip(frames,frames[1:])))

    def test_current_calibration_limits_and_speed_are_not_widened(self):
        path=ROOT/'servo_calibrator/tests/fixtures/calibration-overlap.json'
        raw=path.read_bytes()
        calibration=json.loads(raw)
        fingerprint=hashlib.sha256(json.dumps(calibration,sort_keys=True).encode()).hexdigest()
        self.assertEqual(fingerprint,'725ee4dd4a0b4f9f80931fa5a64d3af21792824752b0303e2d60a3527719c891')
        joints=calibration['joints']
        points=[]
        for frame in self.data['frames']:
            point=[j['center']+off*j['direction'] for j,off in zip(joints,frame['offsets'])]
            for value,joint in zip(point,joints):
                self.assertLessEqual(150,value)
                self.assertLessEqual(value,500)
                self.assertLessEqual(joint['low']+5,value)
                self.assertLessEqual(value,joint['high']-5)
            points.append(point)
        # Overlap changes concurrency, not individual joint sample spacing.
        self.assertLessEqual(max(abs(a-b) for p,q in zip(points,points[1:]) for a,b in zip(p,q)),9)
        self.assertEqual(path.read_bytes(),raw)

    def test_unsupported_handoffs_are_skipped_and_inputs_are_not_mutated(self):
        snapshot=copy.deepcopy(self.source)
        untouched=overlap_model(self.source,max_overlap=0)
        expected=[f for f in self.source['frames'] if f['phase']!='all feet down']
        self.assertEqual(untouched['frames'],expected)
        # An impossible requested margin must fall back to single-foot motion.
        rejected=overlap_model(self.source,required_margin=1000)
        self.assertEqual(rejected['frames'],expected)
        self.assertTrue(all(h['overlap_frames']==0 for h in rejected['handoffs']))
        self.assertEqual(self.source,snapshot)
        previous=[f for f in expected if f['swing']=='RF' and f['phase']=='place'][-8:]
        incoming=[f for f in expected if f['swing']=='LR' and f['phase']=='lift'][:8]
        corrupt=copy.deepcopy(incoming)
        point=corrupt[0]['feet']['RM']
        corrupt[0]['feet']['RM']=(point[0]+1,point[1],point[2])
        with self.assertRaises(ValueError):merge_handoff(previous,corrupt)
        corrupt=copy.deepcopy(incoming);corrupt[0]['body']=(1,0,70)
        with self.assertRaises(ValueError):merge_handoff(previous,corrupt)
        for maximum in (-1,9,True,1.2):
            with self.assertRaises(ValueError):overlap_model(self.source,max_overlap=maximum)
        for threshold in (7,float('nan'),float('inf')):
            with self.assertRaises(ValueError):overlap_model(self.source,required_margin=threshold)

    def test_five_leg_shifts_and_artifacts_stay_intact(self):
        data,header,model=sequential()
        self.assertEqual(len(data['frames']),421)
        self.assertEqual(sum(f['phase']=='weight shift' for f in model['frames']),100)
        self.assertEqual(data,json.loads((ROOT/'servo_calibrator/forward_preview.json').read_text()))
        self.assertEqual(header,(ROOT/'firmware/HexapodCalibrator/ForwardPreviewData.h').read_text())
        with self.assertRaises(ValueError):overlap_model(model)


if __name__=='__main__':unittest.main()
