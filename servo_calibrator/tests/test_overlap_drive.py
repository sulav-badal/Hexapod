import copy
import tempfile
import unittest
from unittest.mock import patch

import test_drive
from test_turn import fixture, app


class OverlapDriveTests(unittest.TestCase):
    service_fixture = test_drive.DriveTests.service_fixture
    request = test_drive.DriveTests.request
    assert_released = test_drive.DriveTests.assert_released

    def test_selected_plan_uses_current_calibration_without_mutation(self):
        d = fixture()
        before = copy.deepcopy(d.s['joints'])
        plan = app.drive_plan(d.s, 0, 1, 3, False, 1)
        self.assertEqual(len(plan), 341)
        for frame, point in zip(app.OVERLAP_FORWARD_DATA['frames'], plan):
            self.assertEqual(point, [j['center'] + offset * j['direction']
                                    for j, offset in zip(before, frame['offsets'])])
        # Center edits must be incorporated at execution time, not cached in a plan.
        d.s['joints'][0]['center'] += 1
        edited = app.drive_plan(d.s, 0, 1, 0, False, 1)
        self.assertEqual([p[0] for p in edited], [p[0] + 1 for p in plan])
        self.assertEqual(d.s['joints'][1:], before[1:])
        self.assertEqual(app.drive_plan(fixture().s, 0, 1, 0, False),
                         app.drive_plan(fixture().s, 0, 1, 0, False, 0))

    def test_overlap_repeat_schedule_and_completion_all_paces(self):
        frames = app.OVERLAP_FORWARD_DATA['frames']
        for pace in range(4):
            for hold in (False, True):
                with self.subTest(pace=pace, hold=hold):
                    now = [0.0]
                    d = fixture(lambda: now[0])
                    d.request('select 1')
                    before = copy.deepcopy(d.s['joints'])
                    plan = app.drive_plan(d.s, 0, 2, pace, hold, 1)
                    expected, resume, end, _ = test_drive.expected_repeats(frames, pace, 2)
                    self.assertEqual((resume, end), (0, 340))
                    self.assertTrue(d.request(f'drive 0 2 {pace} {int(hold)} 1')['ok'])
                    now[0] = .5; d.request('beat')
                    now[0] = 1.0; d.request('beat')
                    for update, position in enumerate(expected[1:], 1):
                        now[0] = (1000 + update * app.DRIVE_INTERVALS[pace]) / 1000
                        s = d.request('beat')
                        self.assertEqual((s['repeat_index'], d.forward_frame), position)
                        self.assertEqual(s['drive_gait'], 1)
                        self.assertTrue(s['armed'])
                        self.assertEqual(s['current'], plan[d.forward_frame][1])
                        app.validate_state(s, full=True)
                    now[0] += .5; d.request('beat')
                    now[0] += .5; s = d.request('beat')
                    self.assertEqual(s['drive_gait'], 0)
                    self.assertEqual(s['joints'], before)
                    if hold:
                        self.assertTrue(s['stand_active'])
                        self.assertTrue(s['armed'])
                    else:
                        self.assert_released(s)

    def test_stop_and_watchdog_cancel_overlap_without_restart(self):
        for pace in (0, 3):
            for method in ('stop', 'lease'):
                now = [0.0]
                d = fixture(lambda: now[0])
                before = copy.deepcopy(d.s['joints'])
                self.assertTrue(d.request(f'drive 0 5 {pace} 1 1')['ok'])
                for ms in range(20, 4001, 20):
                    now[0] = ms / 1000
                    d.request('beat')
                if method == 'lease':
                    now[0] += 1.5
                self.assert_released(d.request('stop' if method == 'stop' else 'beat'))
                for _ in range(10):
                    now[0] += .1
                    self.assert_released(d.request('beat'))
                self.assertEqual(d.s['joints'], before)

    def test_service_gait_contract_and_floor_preview_acknowledgment(self):
        with tempfile.TemporaryDirectory() as folder:
            service, d, writes = self.service_fixture(folder)
            before = copy.deepcopy(d.s['joints'])
            snap = self.request(service, gait=1, pace=3)
            self.assertEqual(writes[-1], 'drive 0 1 3 0 1')
            self.assertEqual(snap['state']['drive_gait'], 1)
            self.assertEqual(snap['drive_profiles'], app.drive_profiles())
            service.stop()
            writes.clear()
            for checked in (None, False, 1, 'true'):
                with self.assertRaises(app.Rejected):
                    self.request(service, action='drive_floor', gait=1, pace=0,
                                 floor_checked=True, catch_ready=True, pace_checked=checked)
                self.assertEqual(writes, [])
            self.request(service, action='drive_floor', gait=1, cycles=2, pace=0,
                         floor_checked=True, catch_ready=True, pace_checked=True)
            self.assertEqual(writes[-1], 'drive 0 2 0 1 1')
            service.stop()
            self.assert_released(service.state)
            self.assertEqual(d.s['joints'], before)

    def test_invalid_gaits_modes_and_versions_reject_without_writes(self):
        with tempfile.TemporaryDirectory() as folder:
            service, d, writes = self.service_fixture(folder)
            for gait in (None, True, False, -1, 3, '1', 1.0):
                with self.subTest(gait=gait), self.assertRaises(app.Rejected):
                    self.request(service, gait=gait)
                self.assertEqual(writes, [])
            for direction in (-1, 1, 2, 3, 4):
                with self.subTest(direction=direction), self.assertRaises(app.Rejected):
                    self.request(service, direction=direction, gait=1)
                self.assertEqual(writes, [])
            original = copy.deepcopy(service.state)
            for changes in ({'count': 15}, {'drive_version': 4}, {'boards': [True, False]}):
                service.state = copy.deepcopy(original)
                service.state.update(changes)
                with self.assertRaises(app.Rejected):
                    self.request(service, gait=1)
                self.assertEqual(writes, [])
        for command in ('drive 0 1 0 0 3', 'drive 1 1 0 0 1', 'drive 0 1 0 0 true',
                        'drive 0 1 0 0 01', 'drive 0 1 0 0 1 extra'):
            d = fixture()
            self.assertFalse(d.request(command)['ok'], command)
            self.assert_released(d.s)

    def test_preflight_checks_even_frames_rapid_would_skip_without_clamping(self):
        frames = app.OVERLAP_FORWARD_DATA['frames']
        scheduled = set(test_drive.expected_schedule(frames, 3))
        skipped = next(i for i in range(len(frames)) if i not in scheduled)
        data = copy.deepcopy(app.OVERLAP_FORWARD_DATA)
        data['frames'][skipped]['offsets'][1] = 1000
        with tempfile.TemporaryDirectory() as folder:
            service, d, writes = self.service_fixture(folder)
            before = copy.deepcopy(service.state['joints'])
            with patch.object(app, 'OVERLAP_FORWARD_DATA', data):
                with self.assertRaises(app.Rejected):
                    self.request(service, gait=1, pace=3)
            self.assertEqual(writes, [])
            self.assertEqual(service.state['joints'], before)
            plan = app.drive_plan(service.state, 0, 1, 3, False, 1)
            service.state['joints'][1]['low'] = min(p[1] for p in plan) - 4
            with self.assertRaises(app.Rejected):
                self.request(service, gait=1, pace=3)
            self.assertEqual(writes, [])

    def test_gait_telemetry_consistency_and_legacy_inspection(self):
        old = fixture().s
        old['drive_version'] = 4
        old.pop('drive_gait')
        app.validate_state(old, full=True)
        self.assertEqual(old['drive_gait'], 0)
        s = fixture().s
        s.pop('drive_gait')
        with self.assertRaises(ValueError):
            app.validate_state(s, full=True)
        for changes in ({'drive_gait': 1}, {'drive_gait': True}, {'drive_gait': 2}):
            s = fixture().s
            s.update(changes)
            with self.assertRaises(ValueError):
                app.validate_state(s, full=True)
        active = fixture().request('drive 1 1 0 0 0')
        active['drive_gait'] = 1
        with self.assertRaises(ValueError):
            app.validate_state(active, full=True)

    def test_profile_counts_match_executable_schedule(self):
        profiles = app.drive_profiles()
        for gait, frames, updates, rapid in ((0, 381, 380, 209), (1, 341, 340, 189)):
            p = profiles[str(gait)]
            self.assertEqual((p['version'], p['frame_count'], p['pause_ms']), (app.DRIVE_VERSION, frames, 1000))
            self.assertEqual([pace['sample_count'] for pace in p['paces']], [updates]*3 + [rapid])
            self.assertEqual([pace['repeat_sample_count'] for pace in p['paces']], [updates]*3 + [rapid])
            self.assertEqual([pace['interval_ms'] for pace in p['paces']], [50, 40, 20, 20])


if __name__ == '__main__':
    unittest.main()
