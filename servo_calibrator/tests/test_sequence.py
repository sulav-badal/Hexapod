import copy
import tempfile
import time
import unittest
from test_supported_cycle import calibrated, app


class SequenceTests(unittest.TestCase):
    def test_all_joint_trajectories_phases_release_and_calibration(self):
        for selected in range(15):
            clock=[0.0]; d=calibrated(lambda:clock[0]); d.request(f'select {selected}')
            before=copy.deepcopy(d.s['joints'])
            self.assertTrue(d.request('supported_sequence')['ok'])
            points=d.cycle_waypoints
            self.assertEqual(len(points),17)
            self.assertEqual(points[0],points[-1])
            last=300; observed=[]
            for frame in range(551):
                clock[0]=frame/20; s=d.request('beat'); app.validate_state(s,full=True)
                self.assertLessEqual(abs(s['current']-last),1 if clock[0]>=23.5 else 3)
                last=s['current']
                if s['cycle_phase']=='lift' and s['cycle_leg'] not in observed:
                    observed.append(s['cycle_leg'])
                if clock[0] in (0,26.5,27.5):
                    self.assertEqual(s['cycle_phase'],{0:'neutral',26.5:'finish',27.5:'off'}[clock[0]])
                if 1<=clock[0]<23.5:
                    segment=int((clock[0]-1)/1.5)
                    self.assertEqual(s['cycle_leg'],app.SEQUENCE_ORDER[segment//3])
                    self.assertEqual(s['cycle_phase'],('lift','swing','lower')[segment%3])
            self.assertEqual(observed,list(app.SEQUENCE_ORDER))
            self.assertEqual(last,300); self.assertTrue(s['off_confirmed'])
            self.assertFalse(s['armed']); self.assertFalse(s['cycle_sequence'])
            self.assertEqual(before,s['joints'])

    def test_plan_keeps_previous_hips_forward_and_only_moves_selected_leg(self):
        d=calibrated(); p=app.sequence_plan(d.s)
        for n,leg in enumerate(app.SEQUENCE_ORDER):
            for phase in range(1,4):
                dest=n*3+phase
                for i in range(15):
                    if i//3!=leg:self.assertEqual(p[dest][i],p[dest-1][i])
                self.assertEqual(p[dest][leg*3:leg*3+3],
                                 {1:[300,240,315],2:[330,240,315],3:[330,300,300]}[phase])
        self.assertEqual(p[15],[330 if i%3==0 else 300 for i in range(15)])

    def test_entire_plan_and_command_rejected_before_arm(self):
        for joint in range(15):
            for changes in ({'flags':7},{'direction':0},
                            {'low':236} if joint%3==1 else {'high':334 if joint%3==0 else 319}):
                d=calibrated(); d.s['joints'][joint].update(changes)
                self.assertFalse(d.request('supported_sequence')['ok']); self.assertFalse(d.s['armed'])
        for changes in ({'count':18},{'boards':[False,True]},{'sequence_supported':False}):
            d=calibrated(); d.s.update(changes)
            self.assertFalse(d.request('supported_sequence')['ok']); self.assertFalse(d.s['armed'])
        d=calibrated()
        self.assertFalse(d.request('supported_sequence extra')['ok'])

    def test_stop_mutation_disconnect_and_reboot(self):
        clock=[0.0]; d=calibrated(lambda:clock[0]); before=copy.deepcopy(d.s['joints'])
        d.request('supported_sequence')
        for command in ('supported_sequence','step_cycle 0 1','foot_cycle 0','stand_hold',
                        'neutral_all','arm','record center','direction -1','jog 5','count 18','extended 1'):
            self.assertFalse(d.request(command)['ok'],command)
        d.request('stop'); self.assertTrue(d.s['off_confirmed']); self.assertFalse(d.s['cycle_sequence'])
        d.request('supported_sequence'); d.request('select 4'); self.assertFalse(d.s['armed'])
        d.request('supported_sequence'); clock[0]=1.5
        self.assertTrue(d.request('beat')['off_confirmed'])
        d.request('supported_sequence'); reboot=app.DemoDevice(d.s)
        self.assertFalse(reboot.s['armed']); self.assertFalse(reboot.s['cycle_sequence'])
        self.assertEqual(before,reboot.s['joints'])

    def test_service_support_capability_epoch_and_heartbeat(self):
        with tempfile.TemporaryDirectory() as folder:
            s=app.Service(folder); d=calibrated(time.monotonic)
            s.device=d; s.mode='hardware'; s.accept(copy.deepcopy(d.s))
            def act(**kw):return s.action(dict(action='supported_sequence',epoch=s.epoch,**kw))
            with self.assertRaises(app.Rejected):act()
            with self.assertRaises(app.Rejected):act(supported=True)
            s.action({'action':'pulse'}); s.state['sequence_supported']=False
            with self.assertRaises(app.Rejected):act(supported=True)
            s.state['sequence_supported']=True
            old=s.epoch; s.stop()
            with self.assertRaises(app.Rejected):s.action(dict(action='supported_sequence',epoch=old,supported=True))
            self.assertTrue(act(supported=True)['state']['cycle_sequence'])
            s.ui_heartbeat=time.monotonic()-2; s.tick()
            self.assertTrue(s.state['off_confirmed']); self.assertFalse(s.state['cycle_sequence']); s.close_device()

    def test_telemetry_compatibility_and_inconsistent_states(self):
        old=calibrated().s
        for k in ('sequence_supported','cycle_sequence'):old.pop(k)
        app.validate_state(old); self.assertFalse(old['sequence_supported'])
        for changes in ({'cycle_sequence':True},{'cycle_sequence':1},{'sequence_supported':1}):
            s=calibrated().s; s.update(changes)
            with self.assertRaises(ValueError):app.validate_state(s,full=True)
        for changes in ({'cycle_step':True},{'cycle_quick':True},{'cycle_large':True},
                        {'cycle_leg':0},{'cycle_phase':'crouch'},{'sequence_supported':False},{'count':18}):
            d=calibrated(); s=d.request('supported_sequence'); s.update(changes)
            with self.assertRaises(ValueError):app.validate_state(s,full=True)
        s=calibrated().s; s.pop('cycle_sequence')
        with self.assertRaises(ValueError):app.validate_state(s)


if __name__=='__main__':unittest.main()
