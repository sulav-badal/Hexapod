"""Serial telemetry and desktop lifetime must not interrupt a phone-owned run."""
import copy
from pathlib import Path
import sys
import tempfile
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import server as app


def phone_state():
    state = app.DemoDevice().initial
    state.update(gesture_version=1,gesture_active=False,gesture_type='none',gesture_phase='off',gesture_id=0,gesture_held=False,gesture_requested=False,
                 count=18, phone_supported=True, phone_version=1, phone_ready=True,
                 control_owner='phone', hold_version=2, hold_active=True,
                 hold_requested=True, hold_id=7, hold_recovering=False,
                 armed=True, off_confirmed=False, cycle_active=True,
                 cycle_phase='neutral', cycle_forward=True, cycle_repeat=True,
                 repeat_index=1, repeat_total=0, cycle_drive=True,
                 drive_pace=3, drive_gait=2, drive_hold=True)
    return state


def clear_motion(state):
    state.update(armed=False, off_confirmed=True, moving=False, stand_active=False,
                 cycle_active=False, cycle_phase='off', cycle_leg=-1,
                 cycle_forward=False, cycle_repeat=False, repeat_index=0, repeat_total=0,
                 cycle_drive=False, drive_pace=0, drive_gait=0, drive_hold=False,
                 cycle_turn=0, turn_hold=False)
    if 'gesture_version' in state:
        state.update(gesture_active=False,gesture_type='none',gesture_phase='off',gesture_id=0,gesture_held=False,gesture_requested=False)
    if 'control_owner' in state:
        state.update(control_owner='none', hold_active=False, hold_requested=False,
                     hold_id=0, hold_recovering=False)


class PhoneSerial:
    """Fake firmware applies usb_stop atomically against its current owner."""
    def __init__(self, state):
        self.state = copy.deepcopy(state)
        self.calls = []
        self.closed = False
        self.bad_response = None

    def request(self, command, timeout=1):
        self.calls.append(command)
        if command == 'stop' or command == 'usb_stop' and self.state.get('control_owner') != 'phone':
            clear_motion(self.state)
        result = copy.deepcopy(self.state)
        if self.bad_response == command:
            self.bad_response = None
            result['current'] = 999
        if command == 'beat' and self.state.get('control_owner') == 'phone':
            result.update(ok=False, message='Phone has control')
        return result

    def close(self):
        self.closed = True


class PhoneTelemetryTests(unittest.TestCase):
    def test_gesture_telemetry_preserves_phone_ownership_and_excludes_other_motion(self):
        for kind, phases in [('hello', ('neutral','lift','hold','wave','lower')), ('crouch', ('neutral','rise','hold','return'))]:
            for phase in phases:
                for requested in ([False] if kind=='hello' else [True,False]):
                    state=phone_state(); clear_motion(state)
                    state.update(control_owner='phone',armed=True,off_confirmed=False,
                                 gesture_active=True,gesture_type=kind,gesture_phase=phase,
                                 gesture_id=99,gesture_held=kind=='crouch',gesture_requested=requested,
                                 moving=phase not in ('neutral','hold'))
                    app.validate_state(state,full=True)
                    for change in ({'control_owner':'usb'},{'armed':False},{'off_confirmed':True},
                                   {'stand_active':True},{'cycle_active':True},{'gesture_id':0},
                                   {'gesture_held':kind!='crouch'},{'gesture_version':0}):
                        invalid=copy.deepcopy(state);invalid.update(change)
                        with self.assertRaises(ValueError):app.validate_state(invalid,full=True)
        state=phone_state()
        for name in tuple(state):
            if name.startswith('gesture_'):state.pop(name)
        with self.assertRaisesRegex(ValueError,'Missing gesture'):app.validate_state(state)

    def test_phone_hold_accepts_unlimited_count_and_uint32_run_index(self):
        for index in (1, 5, 6, 1000, 0xffffffff):
            for recovering in (False, True):
                with self.subTest(index=index, recovering=recovering):
                    state = phone_state()
                    state.update(repeat_index=index, hold_requested=not recovering,
                                 hold_recovering=recovering)
                    app.validate_state(state, full=True)
                    for key in ('joints', 'boards', 'count'):
                        state.pop(key)
                    app.validate_state(state)  # Compact serial status/beat replies.

    def test_release_and_saved_neutral_hold_telemetry_are_valid(self):
        state = phone_state()
        state.update(hold_requested=False)  # Release received, recovery not yet started.
        app.validate_state(state)
        clear_motion(state)
        state.update(control_owner='phone', armed=True, off_confirmed=False, stand_active=True)
        app.validate_state(state, full=True)

    def test_release_during_planted_body_push_accepts_lowering_without_a_swing_leg(self):
        state = phone_state()
        state.update(cycle_phase='lower', cycle_leg=-1, moving=True,
                     hold_requested=False, hold_recovering=True)
        app.validate_state(state, full=True)
        for change in ({'hold_recovering': False}, {'hold_requested': True},
                       {'control_owner': 'usb'}, {'drive_gait': 0}, {'hold_active': False}):
            with self.subTest(change=change):
                invalid = copy.deepcopy(state)
                invalid.update(change)
                with self.assertRaises(ValueError):
                    app.validate_state(invalid)

    def test_unlimited_counters_require_complete_consistent_phone_hold(self):
        for key in ('phone_supported', 'phone_version', 'phone_ready', 'control_owner',
                    'hold_version', 'hold_active', 'hold_requested', 'hold_id', 'hold_recovering'):
            with self.subTest(missing=key):
                state = phone_state()
                state.pop(key)
                with self.assertRaises(ValueError):
                    app.validate_state(state)
        changes = ({'control_owner': 'usb'}, {'control_owner': 'none'}, {'control_owner': 'other'},
                   {'phone_supported': False}, {'phone_version': True}, {'phone_ready': 1},
                   {'hold_version': 1}, {'hold_version': True}, {'drive_version': 10},
                   {'hold_active': 1}, {'hold_requested': 1}, {'hold_recovering': 1},
                   {'hold_id': True}, {'hold_id': 0}, {'hold_id': -1}, {'hold_id': 0x100000000},
                   {'hold_recovering': True}, {'hold_active': False}, {'drive_hold': False},
                   {'repeat_total': 1}, {'repeat_index': 0}, {'repeat_index': -1},
                   {'repeat_index': True}, {'repeat_index': 0x100000000}, {'cycle_repeat': False})
        for change in changes:
            with self.subTest(change=change):
                state = phone_state()
                state.update(change)
                with self.assertRaises(ValueError):
                    app.validate_state(state)

    def test_finite_usb_and_phone_preview_counters_remain_strict(self):
        for owner in ('usb', 'phone'):
            for total in (1, 5):
                state = phone_state()
                state.update(control_owner=owner, hold_active=False, hold_requested=False,
                             hold_id=0, repeat_total=total, repeat_index=total)
                app.validate_state(state)
                for change in ({'repeat_total': 0}, {'repeat_total': 6}, {'repeat_index': 0},
                               {'repeat_index': total+1}, {'repeat_index': 0xffffffff}):
                    with self.subTest(owner=owner, total=total, change=change):
                        invalid = copy.deepcopy(state)
                        invalid.update(change)
                        with self.assertRaises(ValueError):
                            app.validate_state(invalid)

    def test_old_phone_telemetry_is_readable_but_cannot_advertise_unlimited_hold(self):
        state = phone_state()
        clear_motion(state)
        state['drive_version'] = 10
        for key in tuple(state):
            if key.startswith('gesture_'):state.pop(key)
        for key in ('hold_version', 'hold_active', 'hold_requested', 'hold_id', 'hold_recovering'):
            state.pop(key)
        app.validate_state(state)


class DesktopPhoneCoexistenceTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.service = app.Service(self.folder.name)
        self.device = PhoneSerial(phone_state())
        self.service.device = self.device
        self.service.mode = 'hardware'
        self.service.accept(copy.deepcopy(self.device.state))

    def tearDown(self):
        self.service.close_device()
        self.folder.cleanup()

    def stale_usb_cache(self):
        cached = phone_state()
        clear_motion(cached)
        cached.update(control_owner='usb', armed=True, off_confirmed=False)
        self.service.state = cached

    def test_phone_owned_tick_only_polls_with_live_or_expired_desktop_heartbeat(self):
        for age in (0, 10):
            self.service.ui_heartbeat = time.monotonic()-age
            for index in (6, 100, 0xffffffff):
                self.device.state['repeat_index'] = index
                self.service.tick()
                self.assertEqual(self.service.state['repeat_index'], index)
                self.assertTrue(self.device.state['hold_requested'])
                self.assertEqual(self.service.mode, 'hardware')
        self.assertEqual(self.device.calls, ['status']*6)
        self.assertEqual(self.service.error, '')

    def test_background_stop_preserves_phone_motion_and_invalidates_queued_desktop_actions(self):
        before = copy.deepcopy(self.device.state)
        epoch = self.service.epoch
        self.service.action({'action': 'background_stop'})
        self.assertEqual(self.device.calls, ['usb_stop'])
        self.assertEqual(self.device.state, before)
        self.assertGreater(self.service.epoch, epoch)

    def test_disconnect_closes_usb_without_revoking_current_or_new_phone_owner(self):
        for stale in (False, True):
            with self.subTest(stale_cache=stale):
                self.service.device = self.device
                self.service.state = copy.deepcopy(self.device.state)
                if stale:
                    self.stale_usb_cache()
                self.device.calls.clear()
                self.service.close_device()
                self.assertEqual(self.device.calls, ['usb_stop'])
                self.assertTrue(self.device.closed)
                self.assertIsNone(self.service.device)
                self.assertEqual(self.device.state['control_owner'], 'phone')
                self.assertTrue(self.device.state['hold_requested'])

    def test_stale_usb_watchdog_cannot_stop_phone_that_claimed_since_last_status(self):
        self.stale_usb_cache()
        self.service.ui_heartbeat = time.monotonic()-10
        self.service.tick()
        self.assertEqual(self.device.calls, ['usb_stop'])
        self.assertEqual(self.service.state['control_owner'], 'phone')
        self.assertTrue(self.device.state['hold_requested'])
        self.assertNotEqual(self.service.error, app.WATCHDOG_STOP_MESSAGE)
        self.service.tick()
        self.assertEqual(self.device.calls, ['usb_stop', 'status'])

    def test_error_cleanup_uses_atomic_usb_stop_even_with_stale_owner_cache(self):
        for stale in (False, True):
            with self.subTest(stale_cache=stale):
                self.service.device = self.device
                self.service.state = copy.deepcopy(self.device.state)
                if stale:
                    self.stale_usb_cache()
                self.device.calls.clear()
                self.device.bad_response = 'status'
                with self.assertRaises(app.Rejected):
                    self.service.send('status')
                self.assertEqual(self.device.calls, ['status', 'usb_stop'])
                self.assertTrue(self.device.state['hold_requested'])
                self.assertTrue(self.device.closed)
                self.assertIsNone(self.service.device)
                self.assertEqual(self.service.mode, 'lost')
                self.assertFalse(self.service.state['off_confirmed'])

    def test_explicit_stop_remains_global(self):
        self.service.action({'action': 'stop'})
        self.assertEqual(self.device.calls, ['stop'])
        self.assertEqual(self.device.state['control_owner'], 'none')
        self.assertFalse(self.device.state['armed'])
        self.assertTrue(self.device.state['off_confirmed'])

    def test_usb_background_stop_and_watchdog_still_disable_outputs(self):
        for operation in ('background_stop', 'watchdog'):
            with self.subTest(operation=operation):
                self.stale_usb_cache()
                self.device.state = copy.deepcopy(self.service.state)
                self.device.calls.clear()
                if operation == 'watchdog':
                    self.service.ui_heartbeat = time.monotonic()-10
                    self.service.tick()
                    self.assertEqual(self.service.error, app.WATCHDOG_STOP_MESSAGE)
                else:
                    self.service.action({'action': 'background_stop'})
                self.assertEqual(self.device.calls, ['usb_stop'])
                self.assertFalse(self.device.state['armed'])
                self.assertTrue(self.device.state['off_confirmed'])

    def test_legacy_usb_fallback_still_sends_stop(self):
        self.device.state = app.DemoDevice().initial
        self.device.state.update(drive_version=10, armed=True, off_confirmed=False)
        for key in tuple(self.device.state):
            if key.startswith('gesture_'):self.device.state.pop(key)
        self.service.state = copy.deepcopy(self.device.state)
        self.service.action({'action': 'background_stop'})
        self.assertEqual(self.device.calls, ['stop'])
        self.assertTrue(self.device.state['off_confirmed'])


if __name__ == '__main__':
    unittest.main(verbosity=2)
