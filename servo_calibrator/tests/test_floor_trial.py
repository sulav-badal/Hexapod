import copy
import tempfile
import time
import unittest
from test_supported_cycle import calibrated, app


class FloorTrialTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.service = app.Service(self.folder.name)
        self.device = calibrated(time.monotonic)
        self.service.device = self.device
        self.service.mode = 'hardware'
        self.service.accept(copy.deepcopy(self.device.s))
        self.service.action({'action': 'pulse'})

    def tearDown(self):
        self.service.close_device()
        self.folder.cleanup()

    def start(self, **changes):
        p = dict(action='floor_trial', epoch=self.service.epoch,
                 steps_checked=True, catch_ready=True)
        p.update(changes)
        return self.service.action(p)

    def test_requires_loaded_setup_not_air_support_flag(self):
        for changes in ({'steps_checked': False}, {'catch_ready': False},
                        {'steps_checked': 'yes'}, {'catch_ready': 1},
                        {'catch_ready': None, 'supported': True}):
            with self.assertRaises(app.Rejected):
                self.start(**changes)
            self.assertFalse(self.device.s['armed'])

    def test_same_bounded_plan_one_pass_and_preserved_calibration(self):
        clock = [0.0]
        self.device.clock = lambda: clock[0]
        before = copy.deepcopy(self.device.s['joints'])
        result = self.start()
        self.assertTrue(result['floor_trial_active'])
        self.assertEqual(self.device.cycle_waypoints, app.sequence_plan(self.device.s))
        for frame in range(551):
            clock[0] = frame / 20
            self.service.send('beat')
        result = self.service.snapshot()
        self.assertTrue(result['state']['off_confirmed'])
        self.assertFalse(result['floor_trial_active'])
        self.assertFalse(result['state']['armed'])
        self.assertEqual(before, result['state']['joints'])
        clock[0] = 40
        self.service.send('beat')
        self.assertFalse(self.service.state['armed'])

    def test_stop_watchdog_and_no_mode_leak_into_air_sequence(self):
        self.start()
        with self.assertRaises(app.Rejected):
            self.start()
        self.service.stop()
        self.assertFalse(self.service.snapshot()['floor_trial_active'])
        self.service.action(dict(action='supported_sequence', epoch=self.service.epoch, supported=True))
        self.assertFalse(self.service.snapshot()['floor_trial_active'])
        self.service.stop()
        self.start()
        self.service.ui_heartbeat = time.monotonic() - 2
        self.service.tick()
        self.assertTrue(self.service.state['off_confirmed'])
        self.assertFalse(self.service.snapshot()['floor_trial_active'])

    def test_rejects_stale_session_heartbeat_capability_and_bad_limits(self):
        with self.assertRaises(app.Rejected):
            self.start(epoch=-1)
        self.service.ui_heartbeat = time.monotonic() - 2
        with self.assertRaises(app.Rejected):
            self.start()
        self.service.action({'action': 'pulse'})
        self.service.state['sequence_supported'] = False
        with self.assertRaises(app.Rejected):
            self.start()
        self.service.state['sequence_supported'] = True
        self.service.state['joints'][1]['low'] = 250
        with self.assertRaises(app.Rejected):
            self.start()
        self.assertFalse(self.device.s['armed'])


if __name__ == '__main__':
    unittest.main()
