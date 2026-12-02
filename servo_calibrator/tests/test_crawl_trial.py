import copy
import tempfile
import time
import unittest
from test_six_forward_preview import six, app
from test_forward_preview import actual


class CrawlTrialTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.s = app.Service(self.folder.name)
        self.d = six(time.monotonic)
        self.s.device = self.d
        self.s.mode = 'hardware'
        self.s.accept(copy.deepcopy(self.d.s))
        self.s.action({'action': 'pulse'})

    def tearDown(self):
        self.s.close_device()
        self.folder.cleanup()

    def start(self, **changes):
        p = dict(action='crawl_trial', epoch=self.s.epoch,
                 preview_checked=True, catch_ready=True)
        p.update(changes)
        return self.s.action(p)

    def test_explicit_floor_setup_and_matching_preview_required(self):
        for changes in ({'preview_checked': False}, {'preview_checked': 'yes'},
                        {'catch_ready': False}, {'catch_ready': 1},
                        {'catch_ready': None, 'supported': True}):
            with self.assertRaises(app.Rejected):
                self.start(**changes)
            self.assertFalse(self.d.s['armed'])

    def test_same_plan_single_pass_auto_off_and_preserved_calibration(self):
        for factory in (actual, six):
            now = [0.0]
            self.d = factory(lambda: now[0])
            self.s.device = self.d
            self.s.state = None
            self.s.accept(copy.deepcopy(self.d.s))
            before = copy.deepcopy(self.d.s['joints'])
            result = self.start()
            self.assertTrue(result['crawl_trial_active'])
            self.assertFalse(result['floor_trial_active'])
            self.assertTrue(result['state']['cycle_forward'])
            for frame in range(561):
                now[0] = frame / 20
                self.s.send('beat')
            self.assertFalse(self.s.snapshot()['crawl_trial_active'])
            self.assertTrue(self.s.state['off_confirmed'])
            self.assertFalse(self.s.state['armed'])
            self.assertEqual(before, self.s.state['joints'])
            now[0] = 40
            self.s.send('beat')
            self.assertFalse(self.s.state['armed'])

    def test_stop_watchdog_and_no_floor_flag_leak(self):
        self.start()
        with self.assertRaises(app.Rejected):
            self.start()
        self.s.stop()
        self.assertFalse(self.s.snapshot()['crawl_trial_active'])
        self.s.action(dict(action='forward_preview', epoch=self.s.epoch, supported=True))
        self.assertFalse(self.s.snapshot()['crawl_trial_active'])
        self.s.stop()
        self.start()
        self.s.ui_heartbeat = time.monotonic() - 2
        self.s.tick()
        self.assertTrue(self.s.state['off_confirmed'])
        self.assertFalse(self.s.snapshot()['crawl_trial_active'])

    def test_rejects_stale_session_inactive_ui_wrong_firmware_and_limits(self):
        with self.assertRaises(app.Rejected):
            self.start(epoch=-1)
        self.s.ui_heartbeat = time.monotonic() - 2
        with self.assertRaises(app.Rejected):
            self.start()
        self.s.action({'action': 'pulse'})
        for capability in ('forward_supported', 'forward_six_supported'):
            self.s.state[capability] = False
            with self.assertRaises(app.Rejected):
                self.start()
            self.s.state[capability] = True
        self.s.state['joints'][16]['low'] = self.s.state['joints'][16]['center']
        with self.assertRaises(app.Rejected):
            self.start()
        self.assertFalse(self.d.s['armed'])


if __name__ == '__main__':
    unittest.main()
