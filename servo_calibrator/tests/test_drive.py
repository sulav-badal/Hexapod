import copy
import tempfile
import time
import unittest

from test_turn import fixture, app


DRIVE_KEYS = ('drive_supported', 'drive_version', 'cycle_drive', 'drive_pace', 'drive_hold', 'drive_gait')
MODES = (0, 1, -1, 2, 3, 4)
PACES = (0, 1, 2, 3)


def expected_schedule(frames, pace):
    if pace < 3:
        return list(range(len(frames)))
    result = []
    start = 0
    while start < len(frames):
        end = start
        key = (frames[start]['phase'], frames[start]['leg'])
        while end + 1 < len(frames) and (frames[end + 1]['phase'], frames[end + 1]['leg']) == key:
            end += 1
        result.extend(range(start, end + 1, 2))
        if result[-1] != end:
            result.append(end)
        start = end + 1
    return result


def expected_repeats(frames, pace, total):
    """Independent oracle: discard only scheduled all-zero seam padding."""
    schedule = expected_schedule(frames, pace)
    moving = [p for p, f in enumerate(schedule) if any(frames[f]['offsets'])]
    resume_pos, end_pos = moving[0] - 1, moving[-1] + 1
    resume, end = schedule[resume_pos], schedule[end_pos]
    result = [(1, 0)]
    for repeat in range(1, total + 1):
        start = 0 if repeat == 1 else resume_pos
        stop = len(schedule) - 1 if repeat == total else end_pos
        for f in schedule[start + 1:stop + 1]:
            result.append((repeat + 1, resume) if repeat < total and f == end else (repeat, f))
    return result, resume, end, schedule[resume_pos + 1]


class DriveTests(unittest.TestCase):
    def test_paired_profiles_follow_each_direction_through_the_grounded_push(self):
        profiles = app.drive_profiles()['2']
        self.assertEqual(set(profiles['directions']), {str(mode) for mode in MODES})
        for mode in MODES:
            data = app.drive_data({'count': 18}, mode, 2)
            frames = data['frames']
            profile = profiles['directions'][str(mode)]
            self.assertEqual(profile['frame_count'], len(frames))
            self.assertEqual(profile['version'], app.DRIVE_VERSION)
            self.assertEqual(profile['trajectory_version'], app.COORDINATED_DATA['version'])
            self.assertFalse(any(frames[-1]['offsets']))
            if mode:
                self.assertEqual(frames[-1]['phase'], 9)
                self.assertTrue(any(f['phase'] == 9 and any(f['offsets']) for f in frames))
            else:
                self.assertNotIn(9, {f['phase'] for f in frames})
            for timing in profile['paces']:
                self.assertEqual(timing['sample_count'], len(frames) - 1)
                self.assertEqual(timing['interval_ms'], 20)
            # No padded forward-sized array or wrong-mode source bounds.
            app.coordinated_recovery(mode, len(frames) - 1, 0)
            with self.assertRaises(app.Rejected):
                app.coordinated_recovery(mode, len(frames), 0)

    def test_paired_five_cycles_complete_each_mode_and_match_advertised_timing(self):
        for mode in MODES:
            now = [0.0]
            d = fixture(lambda: now[0])
            before = copy.deepcopy(d.s['joints'])
            data = app.drive_data(d.s, mode, 2)
            profile = app.drive_profiles()['2']['directions'][str(mode)]
            timing = profile['paces'][3]
            duration = 2 * profile['pause_ms'] + (timing['sample_count'] + 4 * timing['repeat_sample_count']) * timing['interval_ms']
            self.assertTrue(d.request(f'drive {mode} 5 3 1 2')['ok'])
            seen_pushes = set()
            for ms in range(20, duration + 121, 20):
                now[0] = ms / 1000
                state = d.request('beat')
                if state['cycle_drive'] and state['cycle_phase'] == 'advance':
                    seen_pushes.add(state['repeat_index'])
                if not state['cycle_drive']:
                    break
            self.assertLessEqual(abs(ms - duration), 40)
            self.assertTrue(state['stand_active'])
            self.assertFalse(state['fault'])
            self.assertEqual(state['joints'], before)
            if mode:
                self.assertEqual(seen_pushes, {1, 2, 3, 4, 5})

    def assert_released(self, s):
        self.assertTrue(s['off_confirmed'])
        self.assertEqual(s['drive_gait'], 0)
        for key in ('armed', 'moving', 'cycle_active', 'cycle_repeat', 'cycle_drive',
                    'drive_hold', 'turn_hold', 'stand_active'):
            self.assertFalse(s[key], key)
        self.assertEqual((s['drive_pace'], s['cycle_turn'], s['repeat_index'], s['repeat_total']), (0, 0, 0, 0))

    def test_all_modes_paces_and_completion_behaviors_have_identical_targets(self):
        durations = {}
        for mode in MODES:
            for pace in PACES:
                for hold in (False, True):
                    with self.subTest(mode=mode, pace=pace, hold=hold):
                        now = [0.0]
                        d = fixture(lambda: now[0])
                        d.request('select 1')
                        before = copy.deepcopy(d.s['joints'])
                        plan = app.drive_plan(d.s, mode, 1, pace, hold)
                        self.assertEqual(plan, app.drive_plan(d.s, mode, 1, 0, hold))
                        data = app.turn_data(d.s, mode) if mode else app.forward_data(d.s)
                        interval = app.DRIVE_INTERVALS[pace]
                        schedule = expected_schedule(data['frames'], pace)
                        expected_ms = (len(schedule) - 1) * interval + 2 * data['pause_ms']
                        s = d.request(f'drive {mode} 1 {pace} {int(hold)}')
                        self.assertTrue(s['ok'])
                        self.assertTrue(s['cycle_repeat'])
                        self.assertEqual((s['repeat_index'], s['repeat_total']), (1, 1))
                        seen = {0}
                        for ms in range(10, expected_ms + 101, 10):
                            now[0] = ms / 1000
                            s = d.request('beat')
                            app.validate_state(s, full=True)
                            if s['cycle_drive']:
                                seen.add(d.forward_frame)
                                self.assertEqual(s['current'], plan[d.forward_frame][1])
                                self.assertEqual(s['drive_pace'], pace)
                                self.assertEqual(s['turn_hold'], bool(mode and hold))
                                self.assertTrue(s['armed'])
                            else:
                                break
                        self.assertEqual(seen, set(schedule))
                        self.assertLessEqual(abs(ms - expected_ms), 20)
                        durations[mode, pace, hold] = ms
                        self.assertEqual(s['joints'], before)
                        self.assertEqual(s['current'], before[1]['center'])
                        self.assertFalse(s['cycle_drive'])
                        self.assertEqual((s['drive_pace'], s['drive_hold']), (0, False))
                        if hold:
                            self.assertTrue(s['stand_active'])
                            self.assertTrue(s['armed'])
                            self.assertFalse(s['off_confirmed'])
                        else:
                            self.assert_released(s)
        for mode in MODES:
            self.assertLess(durations[mode, 1, False], durations[mode, 0, False])
            self.assertLess(durations[mode, 2, False], durations[mode, 1, False])
            self.assertLess(durations[mode, 3, False], durations[mode, 2, False])
            for pace in PACES:
                self.assertEqual(durations[mode, pace, False], durations[mode, pace, True])
        self.assertEqual(app.DRIVE_INTERVALS, (50, 40, 20, 20))

    def test_rapid_schedule_retains_all_phase_boundaries_and_neutral(self):
        d = fixture()
        for mode in MODES:
            data = app.turn_data(d.s, mode) if mode else app.forward_data(d.s)
            frames = data['frames']
            expected = expected_schedule(frames, 3)
            actual = [0]
            while actual[-1] < len(frames) - 1:
                actual.append(app.next_drive_frame(frames, actual[-1], 3))
            self.assertEqual(actual, expected)
            self.assertEqual(len(actual) - 1, 233 if mode else 209)
            boundaries = {0, len(frames) - 1}
            for i in range(1, len(frames)):
                if (frames[i]['phase'], frames[i]['leg']) != (frames[i-1]['phase'], frames[i-1]['leg']):
                    boundaries.update((i-1, i))
            self.assertTrue(boundaries.issubset(actual))
            self.assertTrue(all(b-a in (1,2) for a,b in zip(actual,actual[1:])))

    def test_finite_repeats_keep_power_across_neutral_seams(self):
        cases = ((mode, total, pace) for mode in MODES for total in (2, 5) for pace in PACES)
        for mode, total, pace in cases:
            with self.subTest(mode=mode, total=total, pace=pace):
                now = [0.0]
                d = fixture(lambda: now[0])
                d.request('select 1')
                before = copy.deepcopy(d.s['joints'])
                plan = app.drive_plan(d.s, mode, total, pace, True)
                data = app.turn_data(d.s, mode) if mode else app.forward_data(d.s)
                frames = data['frames']
                expected, resume, end, first_moving = expected_repeats(frames, pace, total)
                self.assertEqual(app.repeat_drive_bounds(frames, pace), (resume, end))
                self.assertEqual(resume, 0 if mode == 0 else 1)
                self.assertEqual(end, 380 if mode == 0 else (425 if abs(mode) == 1 else (423 if pace == 3 else 422)))
                updates = (209 if mode == 0 else 233) if pace == 3 else (380 if mode == 0 else 428)
                trimmed = (0 if mode == 0 else (3 if abs(mode) == 1 else 4)) if pace == 3 else (0 if mode == 0 else (4 if abs(mode) == 1 else 7))
                interval = app.DRIVE_INTERVALS[pace]
                expected_ms = 2000 + (total * updates - (total - 1) * trimmed) * interval
                self.assertEqual(2000 + (len(expected) - 1) * interval, expected_ms)
                self.assertTrue(d.request(f'drive {mode} {total} {pace} 1')['ok'])
                # Only the first cycle gets the initial neutral pause.
                now[0] = .5
                self.assertEqual(d.request('beat')['cycle_phase'], 'neutral')
                now[0] = 1.0
                d.request('beat')
                seen = [(1, 0)]
                seams = []
                for update, expected_position in enumerate(expected[1:], 1):
                    ms = 1000 + update * interval
                    # A seam may not consume an extra pause, nor advance early.
                    now[0] = (ms - 1) / 1000
                    s = d.request('beat')
                    self.assertEqual((s['repeat_index'], d.forward_frame), seen[-1])
                    now[0] = ms / 1000
                    s = d.request('beat')
                    self.assertTrue(s['armed'])
                    self.assertFalse(s['off_confirmed'])
                    self.assertTrue(s['cycle_drive'])
                    self.assertEqual((s['repeat_index'], d.forward_frame), expected_position)
                    self.assertEqual(s['current'], plan[d.forward_frame][1])
                    if s['repeat_index'] != seen[-1][0]:
                        seams.append(s['repeat_index'])
                        self.assertEqual(d.forward_frame, resume)
                        self.assertEqual(s['current'], before[1]['center'])
                        self.assertEqual((s['cycle_phase'], s['cycle_leg']),
                                         (app.FORWARD_PHASES[frames[first_moving]['phase']], frames[first_moving]['leg']))
                        self.assertTrue(s['moving'])
                        self.assertAlmostEqual(d.forward_last, now[0])
                    seen.append(expected_position)
                # Every nonzero scheduled target survives once per cycle, in order.
                nonzero = [f for f in expected_schedule(frames, pace) if any(frames[f]['offsets'])]
                for repeat in range(1, total + 1):
                    self.assertEqual([f for r, f in seen if r == repeat and any(frames[f]['offsets'])], nonzero)
                self.assertEqual(seams, list(range(2, total + 1)))
                self.assertEqual(s['cycle_phase'], 'finish')
                self.assertEqual(d.forward_frame, len(frames) - 1)
                now[0] = (expected_ms - 500) / 1000
                self.assertTrue(d.request('beat')['cycle_drive'])
                now[0] = (expected_ms - 1) / 1000
                self.assertTrue(d.request('beat')['cycle_drive'])
                now[0] = expected_ms / 1000
                s = d.request('beat')
                self.assertTrue(s['stand_active'])
                self.assertFalse(s['cycle_active'])
                self.assertEqual(s['current'], before[1]['center'])
                self.assertEqual(s['joints'], before)

    def test_repeat_seams_stop_lease_and_delayed_updates(self):
        for mode, pace in ((0, 0), (0, 3), (1, 3), (2, 3)):
            for action in ('stop', 'lease', 'delay'):
                with self.subTest(mode=mode, pace=pace, action=action):
                    now = [0.0]
                    d = fixture(lambda: now[0])
                    before = copy.deepcopy(d.s['joints'])
                    frames = (app.turn_data(d.s, mode) if mode else app.forward_data(d.s))['frames']
                    schedule = expected_schedule(frames, pace)
                    _, resume, end, first_moving = expected_repeats(frames, pace, 2)
                    interval = app.DRIVE_INTERVALS[pace]
                    d.request(f'drive {mode} 2 {pace} 1')
                    now[0] = .5; d.request('beat')
                    now[0] = 1.0; d.request('beat')
                    for update in range(1, schedule.index(end) + 1):
                        now[0] = (1000 + update * interval) / 1000
                        s = d.request('beat')
                    self.assertEqual((s['repeat_index'], d.forward_frame), (2, resume))
                    if action == 'lease':
                        now[0] += 1.5
                        self.assert_released(d.request('beat'))
                    elif action == 'stop':
                        self.assert_released(d.request('stop'))
                    else:
                        start = d.cycle_started
                        now[0] += .2
                        s = d.request('beat')
                        self.assertEqual(d.forward_frame, first_moving)
                        self.assertEqual(d.cycle_started, start)
                        self.assertAlmostEqual(d.forward_last, now[0])
                        self.assertEqual(s['repeat_index'], 2)
                        # No backlog or immediate second update after a late tick.
                        now[0] += (interval - 1) / 1000
                        d.request('beat')
                        self.assertEqual(d.forward_frame, first_moving)
                        self.assert_released(d.request('stop'))
                    for _ in range(10):
                        now[0] += .1
                        self.assert_released(d.request('beat'))
                    self.assertEqual(d.s['joints'], before)

    def test_delayed_updates_do_not_catch_up_or_extend_deadline(self):
        for pace in PACES:
            now = [0.0]
            d = fixture(lambda: now[0])
            d.request(f'drive 1 1 {pace} 0')
            for t in range(1, 60):
                now[0] = t
                before = d.forward_frame
                s = d.request('beat')
                self.assertLessEqual(d.forward_frame - before, 2 if pace == 3 else 1)
                if s['off_confirmed']:
                    break
            self.assert_released(s)
            self.assertIn('timed out', s['message'])
            self.assertLessEqual(t * 1000, app.TURN_DATA['timeout_ms'])

    def test_stop_and_watchdog_clear_drive_and_never_restart(self):
        for mode in MODES:
            for stop_at in (0, 2, 12, 29):
                now = [0.0]
                d = fixture(lambda: now[0])
                d.request(f'drive {mode} 2 1 1')
                for step in range(1, stop_at * 20 + 1):
                    now[0] = step / 20
                    d.request('beat')
                self.assert_released(d.request('stop'))
                for _ in range(10):
                    now[0] += .1
                    self.assert_released(d.request('beat'))
            now = [0.0]
            d = fixture(lambda: now[0])
            d.request(f'drive {mode} 5 1 1')
            now[0] = 1.5
            self.assert_released(d.request('beat'))
        d = fixture()
        active = d.request('drive 0 5 1 1')
        restored = app.DemoDevice(copy.deepcopy(active))
        self.assert_released(restored.s)
        self.assertEqual(restored.s['joints'], active['joints'])

    def test_raw_commands_require_exact_arguments_and_never_arm_on_rejection(self):
        for command in ('drive', 'drive 0 1 0', 'drive 0 1 0 0 extra', 'drive 5 1 0 0',
                        'drive -2 1 0 0', 'drive 0 0 0 0', 'drive 0 6 0 0',
                        'drive 0 1 4 0', 'drive 0 1 0 2', 'drive 0 1.0 0 0',
                        'drive true 1 0 0', 'drive 0 1 true 0', 'drive 00 1 0 0'):
            with self.subTest(command=command):
                d = fixture()
                self.assertFalse(d.request(command)['ok'])
                self.assert_released(d.s)

    def test_telemetry_requires_whole_capability_group_and_consistent_active_state(self):
        old = fixture().s
        for key in DRIVE_KEYS:
            old.pop(key)
        app.validate_state(old, full=True)
        self.assertFalse(old['drive_supported'])
        self.assertEqual(old['drive_version'], 0)
        for missing in DRIVE_KEYS:
            s = fixture().s
            s.pop(missing)
            with self.assertRaises(ValueError):
                app.validate_state(s, full=True)
        active = fixture().request('drive 1 1 1 1')
        for change in ({'drive_supported': False}, {'drive_version': 0}, {'drive_pace': True},
                       {'drive_pace': 4}, {'drive_hold': 1}, {'cycle_drive': 1},
                       {'cycle_drive': False}, {'cycle_repeat': False}, {'cycle_forward': False},
                       {'turn_hold': False}, {'repeat_total': 0}, {'repeat_index': 2}):
            with self.subTest(change=change):
                s = copy.deepcopy(active)
                s.update(change)
                with self.assertRaises(ValueError):
                    app.validate_state(s, full=True)
        for change in ({'drive_pace': 1}, {'drive_hold': True}, {'drive_version': True}):
            s = fixture().s
            s.update(change)
            with self.assertRaises(ValueError):
                app.validate_state(s, full=True)

    def service_fixture(self, folder):
        service = app.Service(folder)
        d = fixture(time.monotonic)
        service.device = d
        service.mode = 'hardware'
        service.accept(copy.deepcopy(d.s))
        service.action({'action': 'pulse'})
        writes = []
        request = d.request
        def record(command):
            writes.append(command)
            return request(command)
        d.request = record
        return service, d, writes

    def request(self, service, **changes):
        payload = dict(action='drive_preview', direction=0, cycles=1, pace=0,
                       supported=True, epoch=service.epoch)
        payload.update(changes)
        return service.action(payload)

    def test_service_serial_contract_snapshot_and_stop(self):
        with tempfile.TemporaryDirectory() as folder:
            service, d, writes = self.service_fixture(folder)
            for mode in MODES:
                for pace in PACES:
                    snap = self.request(service, direction=mode, pace=pace)
                    self.assertEqual(writes[-1], f'drive {mode} 1 {pace} 0 0')
                    self.assertEqual(snap['drive_version'], app.DRIVE_VERSION)
                    self.assertTrue(snap['state']['cycle_drive'])
                    service.stop()
                    snap = self.request(service, action='drive_floor', direction=mode, cycles=5,
                                        pace=pace, floor_checked=True, catch_ready=True, pace_checked=True)
                    self.assertEqual(writes[-1], f'drive {mode} 5 {pace} 1 0')
                    self.assertTrue(snap['state']['drive_hold'])
                    service.stop()
                    self.assert_released(service.state)

    def test_rapid_stop_and_watchdog_release_every_direction_without_restart(self):
        for mode in MODES:
            for hold in (False, True):
                for stop_at in (0, 2, 7, 12):
                    with self.subTest(mode=mode, hold=hold, stop_at=stop_at):
                        now = [0.0]
                        d = fixture(lambda: now[0])
                        before = copy.deepcopy(d.s['joints'])
                        self.assertTrue(d.request(f'drive {mode} 2 3 {int(hold)}')['ok'])
                        for ms in range(20, stop_at * 1000 + 1, 20):
                            now[0] = ms / 1000
                            d.request('beat')
                        self.assert_released(d.request('stop'))
                        for _ in range(10):
                            now[0] += .1
                            self.assert_released(d.request('beat'))
                        self.assertEqual(d.s['joints'], before)
                now = [0.0]
                d = fixture(lambda: now[0])
                self.assertTrue(d.request(f'drive {mode} 5 3 {int(hold)}')['ok'])
                now[0] = 1.5
                self.assert_released(d.request('beat'))
                now[0] += .1
                self.assert_released(d.request('beat'))

    def test_old_firmware_rejects_every_drive_pace_without_writes(self):
        with tempfile.TemporaryDirectory() as folder:
            service, d, writes = self.service_fixture(folder)
            service.state['drive_version'] = 3
            # Old telemetry may be inspected, but never used to start a new drive.
            app.validate_state(service.state, full=True)
            for mode in MODES:
                for pace in PACES:
                    with self.subTest(mode=mode, pace=pace), self.assertRaises(app.Rejected):
                        self.request(service, direction=mode, pace=pace)
                    self.assertEqual(writes, [])
            d.s['drive_version'] = 3
            for mode in MODES:
                s = d.request(f'drive {mode} 1 2 0')
                self.assertFalse(s['ok'])
                self.assert_released(s)

    def test_previous_paired_firmware_is_readable_but_cannot_start_faster_paired_motion(self):
        with tempfile.TemporaryDirectory() as folder:
            service, d, writes = self.service_fixture(folder)
            service.state['drive_version'] = 7
            app.validate_state(service.state, full=True)
            calibration = copy.deepcopy(service.state['joints'])
            for mode in MODES:
                for action in ('drive_preview', 'drive_floor'):
                    with self.subTest(mode=mode, action=action), self.assertRaises(app.Rejected):
                        self.request(service, action=action, direction=mode, pace=3, gait=2,
                                     floor_checked=True, pace_checked=True, catch_ready=True)
                    self.assertEqual(writes, [])
                    self.assertEqual(service.state['joints'], calibration)

    def test_previous_forward_firmware_cannot_start_current_forward_plans(self):
        for version in (8, 9):
            with self.subTest(version=version), tempfile.TemporaryDirectory() as folder:
                service, d, writes = self.service_fixture(folder)
                service.state['drive_version'] = version
                app.validate_state(service.state, full=True)
                calibration = copy.deepcopy(service.state['joints'])
                for mode in MODES:
                    for action in ('drive_preview', 'drive_floor'):
                        with self.subTest(mode=mode, action=action), self.assertRaises(app.Rejected):
                            self.request(service, action=action, direction=mode, pace=3, gait=2,
                                         floor_checked=True, pace_checked=True, catch_ready=True)
                        self.assertEqual(writes, [])
                        self.assertEqual(service.state['joints'], calibration)
                d.s['drive_version'] = version
                for mode in MODES:
                    state = d.request(f'drive {mode} 1 3 0 2')
                    self.assertFalse(state['ok'])
                    self.assert_released(state)

    def test_rapid_keeps_saved_target_limits_and_requires_preview_for_floor(self):
        with tempfile.TemporaryDirectory() as folder:
            service, d, writes = self.service_fixture(folder)
            original = copy.deepcopy(service.state)
            for mode in MODES:
                for pace in (1, 2, 3):
                    for checked in (None, False, 1, 'true'):
                        with self.subTest(mode=mode, pace=pace, checked=checked), self.assertRaises(app.Rejected):
                            self.request(service, action='drive_floor', direction=mode, pace=pace,
                                         floor_checked=True, catch_ready=True, pace_checked=checked)
                        self.assertEqual(writes, [])
                service.state = copy.deepcopy(original)
                plan = app.drive_plan(service.state, mode, 1, 3, False)
                # Restrict one moving thigh to exclude its planned target.
                thigh = 1
                maximum = max(pose[thigh] for pose in plan)
                minimum = min(pose[thigh] for pose in plan)
                joint = service.state['joints'][thigh]
                if maximum > joint['center']:
                    joint['high'] = maximum + 4
                else:
                    joint['low'] = minimum - 4
                with self.subTest(mode=mode), self.assertRaises(app.Rejected):
                    self.request(service, direction=mode, pace=3)
                self.assertEqual(writes, [])

    def test_service_invalid_parameters_and_acknowledgments_make_no_writes(self):
        with tempfile.TemporaryDirectory() as folder:
            service, d, writes = self.service_fixture(folder)
            bad = [dict(direction=v) for v in (-2, 5, True, False, '0', .0, None)]
            bad += [dict(cycles=v) for v in (0, 6, True, '1', 1.0, None)]
            bad += [dict(pace=v) for v in (-1, 4, True, '1', 1.0, None)]
            bad += [dict(supported=v) for v in (False, 1, 'true', None)]
            bad += [dict(cycles=2), dict(epoch=True), dict(epoch=service.epoch - 1)]
            for kw in bad:
                with self.subTest(kw=kw), self.assertRaises(app.Rejected):
                    self.request(service, **kw)
                self.assertEqual(writes, [])
            for kw in ({}, {'floor_checked': True}, {'floor_checked': True, 'catch_ready': 1},
                       {'floor_checked': 1, 'catch_ready': True},
                       {'floor_checked': True, 'catch_ready': True, 'pace': 1},
                       {'floor_checked': True, 'catch_ready': True, 'pace': 1, 'pace_checked': 1},
                       {'floor_checked': True, 'catch_ready': True, 'pace': 2},
                       {'floor_checked': True, 'catch_ready': True, 'pace': 2, 'pace_checked': False},
                       {'floor_checked': True, 'catch_ready': True, 'pace': 2, 'pace_checked': 1},
                       {'floor_checked': True, 'catch_ready': True, 'pace': 3},
                       {'floor_checked': True, 'catch_ready': True, 'pace': 3, 'pace_checked': False},
                       {'floor_checked': True, 'catch_ready': True, 'pace': 3, 'pace_checked': 1}):
                with self.subTest(kw=kw), self.assertRaises(app.Rejected):
                    self.request(service, action='drive_floor', **kw)
                self.assertEqual(writes, [])

    def test_service_rejects_capabilities_versions_and_incomplete_calibration_without_writes(self):
        with tempfile.TemporaryDirectory() as folder:
            service, d, writes = self.service_fixture(folder)
            original = copy.deepcopy(service.state)
            changes = [('drive_supported', False), *[('drive_version', version) for version in range(app.DRIVE_VERSION)], ('drive_version', app.DRIVE_VERSION + 1),
                       ('drive_version', True), ('count', 15), ('forward_supported', False),
                       ('forward_six_supported', False), ('repeat_supported', False),
                       ('stand_supported', False), ('boards', [True, False])]
            for field, value in changes:
                service.state = copy.deepcopy(original)
                service.state[field] = value
                with self.subTest(field=field, value=value), self.assertRaises(app.Rejected):
                    self.request(service)
                self.assertEqual(writes, [])
            for mode, field in ((0, 'forward_six_version'), (1, 'turn_version')):
                for value in (None, 0, True, 255):
                    service.state = copy.deepcopy(original)
                    service.state[field] = value
                    with self.subTest(field=field, value=value), self.assertRaises(app.Rejected):
                        self.request(service, direction=mode)
                    self.assertEqual(writes, [])
            for i in range(18):
                for field, value in (('flags', 7), ('direction', 0), ('low', original['joints'][i]['center'] - 1)):
                    service.state = copy.deepcopy(original)
                    service.state['joints'][i][field] = value
                    with self.subTest(joint=i, field=field), self.assertRaises(app.Rejected):
                        self.request(service)
                    self.assertEqual(writes, [])

    def test_service_busy_stale_and_heartbeat_guards_make_no_writes(self):
        with tempfile.TemporaryDirectory() as folder:
            service, d, writes = self.service_fixture(folder)
            original = copy.deepcopy(service.state)
            for field in ('armed', 'moving', 'all_active', 'cycle_active', 'stand_active', 'off_confirmed'):
                service.state = copy.deepcopy(original)
                service.state[field] = field != 'off_confirmed'
                with self.subTest(field=field), self.assertRaises(app.Rejected):
                    self.request(service)
                self.assertEqual(writes, [])
            service.state = copy.deepcopy(original)
            service.ui_heartbeat = time.monotonic() - 2
            with self.assertRaises(app.Rejected):
                self.request(service)
            self.assertEqual(writes, [])
            service.action({'action': 'pulse'})
            self.request(service, action='drive_floor', floor_checked=True, catch_ready=True)
            before = len(writes)
            with self.assertRaises(app.Rejected):
                self.request(service)
            self.assertEqual(len(writes), before)
            service.ui_heartbeat = time.monotonic() - 2
            service.tick()
            self.assert_released(service.state)
            old_epoch = service.epoch
            service.stop()
            before = len(writes)
            with self.assertRaises(app.Rejected):
                self.request(service, epoch=old_epoch)
            self.assertEqual(len(writes), before)

    def test_explicit_confirmed_stop_clears_only_recoverable_watchdog_error(self):
        with tempfile.TemporaryDirectory() as folder:
            service, d, writes = self.service_fixture(folder)
            self.request(service)
            service.ui_heartbeat = time.monotonic() - 2
            service.tick()
            self.assertEqual(service.error, app.WATCHDOG_STOP_MESSAGE)
            self.assert_released(service.state)
            # Fresh heartbeats, status polls and internal stop calls do not acknowledge it.
            service.action({'action': 'pulse'})
            service.tick()
            service.stop()
            self.assertEqual(service.error, app.WATCHDOG_STOP_MESSAGE)
            self.assert_released(service.state)
            before = len(writes)
            snapshot = service.action({'action': 'stop'})
            self.assertEqual(writes[before:], ['stop'])
            self.assertEqual(snapshot['error'], '')
            self.assert_released(snapshot['state'])
            service.tick()
            self.assert_released(service.state)
            self.assertEqual(writes[-1], 'status')
            # An unrelated error must remain visible even after a successful Stop.
            unrelated = 'Connection lost. Stop is unconfirmed; disconnect the servo battery.'
            service.error = unrelated
            self.assertEqual(service.action({'action': 'stop'})['error'], unrelated)

    def test_unconfirmed_faulted_or_rejected_stop_does_not_clear_watchdog_error(self):
        for changes in ({'off_confirmed': False}, {'fault': True}, {'ok': False}):
            with self.subTest(changes=changes), tempfile.TemporaryDirectory() as folder:
                service, d, writes = self.service_fixture(folder)
                request = d.request
                def reply(command):
                    result = request(command)
                    result.update(changes)
                    return result
                d.request = reply
                service.error = app.WATCHDOG_STOP_MESSAGE
                if changes.get('ok') is False:
                    with self.assertRaises(app.Rejected):
                        service.action({'action': 'stop'})
                else:
                    service.action({'action': 'stop'})
                self.assertEqual(service.error, app.WATCHDOG_STOP_MESSAGE)
                self.assertEqual(writes, ['stop'])
        with tempfile.TemporaryDirectory() as folder:
            service = app.Service(folder)
            service.error = app.WATCHDOG_STOP_MESSAGE
            self.assertEqual(service.action({'action': 'stop'})['error'], app.WATCHDOG_STOP_MESSAGE)


if __name__ == '__main__':
    unittest.main()
