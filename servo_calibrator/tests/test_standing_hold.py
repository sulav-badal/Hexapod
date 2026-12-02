import copy
import tempfile
import time
import unittest
from test_supported_cycle import calibrated
import server as app


class StandingHoldTests(unittest.TestCase):
    def test_holds_past_timers_then_stops_and_preserves_calibration(self):
        clock = [0.0]
        d = calibrated(lambda: clock[0])
        before = copy.deepcopy(d.s['joints'])
        s = d.request('stand_hold')
        self.assertTrue(s['stand_active'])
        for frame in range(1, 241):
            clock[0] = frame / 4
            s = d.request('beat')
            app.validate_state(s, full=True)
            self.assertTrue(s['armed'] and s['stand_active'])
            self.assertFalse(s['moving'] or s['all_active'] or s['cycle_active'])
            self.assertEqual(s['current'], s['joints'][s['selected']]['center'])
        for cmd in ('jog 5', 'record center', 'record low', 'record high', 'direction -1',
                    'center', 'extended 1', 'count 18', 'neutral_all', 'supported_cycle', 'stand_hold', 'arm'):
            self.assertFalse(d.request(cmd)['ok'], cmd)
        s = d.request('stop')
        self.assertTrue(s['off_confirmed'])
        self.assertFalse(s['armed'] or s['stand_active'])
        self.assertEqual(d.s['joints'], before)
        self.assertFalse(d.request('status')['stand_active'])
        d.request('neutral_all')
        for frame in range(1, 21):
            clock[0] = 60 + frame / 4
            s = d.request('beat')
        self.assertTrue(s['off_confirmed'])  # Original timed neutral still releases.

    def test_lease_loss_selection_and_new_boot_never_resume_hold(self):
        clock = [0.0]
        d = calibrated(lambda: clock[0])
        d.request('stand_hold')
        clock[0] = 1.5
        s = d.request('beat')
        self.assertFalse(s['stand_active'])
        self.assertTrue(s['off_confirmed'])
        d.request('stand_hold')
        self.assertTrue(d.request('select 4')['off_confirmed'])
        d.request('stand_hold')
        reboot = app.DemoDevice(saved=d.s, clock=lambda: clock[0])
        self.assertFalse(reboot.s['stand_active'] or reboot.s['armed'])
        self.assertEqual(reboot.s['joints'], d.s['joints'])

    def test_calibration_and_board_requirements_cover_installed_joints(self):
        d = calibrated()
        d.s['count'] = 18
        self.assertFalse(d.request('stand_hold')['ok'])
        for j in d.s['joints'][15:]:
            j.update(flags=15, direction=1)
        d.s['boards'][1] = False
        self.assertFalse(d.request('stand_hold')['ok'])
        d.s['boards'][1] = True
        d.s['joints'][17]['flags'] = 7
        self.assertFalse(d.request('stand_hold')['ok'])
        d.s['joints'][17]['flags'] = 15
        self.assertTrue(d.request('stand_hold')['stand_active'])

    def test_service_requires_capability_support_epoch_and_live_heartbeat(self):
        with tempfile.TemporaryDirectory() as folder:
            service = app.Service(folder)
            d = calibrated(time.monotonic)
            service.device = d
            service.mode = 'hardware'
            service.accept(copy.deepcopy(d.s))
            def start(**kw):
                return service.action(dict(action='stand_hold', epoch=service.epoch, **kw))
            with self.assertRaises(app.Rejected):
                start()
            with self.assertRaises(app.Rejected):
                start(supported=True)
            service.action({'action': 'pulse'})
            service.state['stand_supported'] = False
            with self.assertRaises(app.Rejected):
                start(supported=True)
            service.state['stand_supported'] = True
            old = service.epoch
            service.stop()
            with self.assertRaises(app.Rejected):
                service.action(dict(action='stand_hold', epoch=old, supported=True))
            self.assertTrue(start(supported=True)['state']['stand_active'])
            service.ui_heartbeat = time.monotonic() - 2
            service.tick()
            self.assertTrue(service.state['off_confirmed'])
            self.assertFalse(service.state['stand_active'])
            service.close_device()

    def test_telemetry_backward_compatibility_and_conflicting_modes(self):
        old = calibrated().s
        old.pop('stand_supported'); old.pop('stand_active')
        app.validate_state(old)
        self.assertFalse(old['stand_supported'])
        for change in ({'stand_supported': 1}, {'stand_active': True},
                       {'stand_active': True, 'armed': True, 'off_confirmed': False, 'moving': True},
                       {'stand_active': True, 'armed': True, 'off_confirmed': False, 'all_active': True},
                       {'stand_active': True, 'armed': True, 'off_confirmed': False,
                        'cycle_active': True, 'cycle_phase': 'neutral'}):
            s = calibrated().s; s.update(change)
            with self.assertRaises(ValueError):
                app.validate_state(s)
        s = calibrated().s; s.pop('stand_active')
        with self.assertRaises(ValueError):
            app.validate_state(s)


if __name__ == '__main__':
    unittest.main()
