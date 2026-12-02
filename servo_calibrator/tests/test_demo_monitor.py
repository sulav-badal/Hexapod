import copy
import tempfile
import unittest
from unittest.mock import patch

from test_turn import app, fixture


class ClockedClosing:
    """Run the real monitor loop without sleeping or opening a serial port."""

    def __init__(self, now, finished, before_tick=lambda: None):
        self.now = now
        self.finished = finished
        self.before_tick = before_tick
        self.waits = []

    def wait(self, interval):
        if self.finished():
            return True
        if len(self.waits) >= 10000:
            raise AssertionError('Monitor did not complete before its test deadline')
        self.waits.append(interval)
        self.now[0] += interval
        self.before_tick()
        return False


class DemoMonitorTests(unittest.TestCase):
    def test_monitor_completes_each_pace_at_controller_cadence(self):
        for direction in (0, 1):
            for pace in range(4):
                with self.subTest(direction=direction, pace=pace), tempfile.TemporaryDirectory() as tmp:
                    now = [0.0]
                    device = fixture(lambda: now[0])
                    before = copy.deepcopy(device.s['joints'])
                    service = app.Service(tmp)
                    service.device = device
                    service.mode = 'demo'
                    service.accept(device.request(f'drive {direction} 1 {pace} 0'))
                    self.assertTrue(service.state['cycle_drive'])
                    data = app.turn_data(device.s, direction) if direction else app.forward_data(device.s)
                    # Derive expected duration from the current trajectory schedule;
                    # Rapid skips interior samples but retains phase boundaries.
                    frame = advances = 0
                    while frame < len(data['frames']) - 1:
                        frame = app.next_drive_frame(data['frames'], frame, pace)
                        advances += 1
                    expected = (advances * app.DRIVE_INTERVALS[pace] + 2 * data['pause_ms']) / 1000
                    service.closing = ClockedClosing(
                        now, lambda: service.state['off_confirmed'],
                        lambda: setattr(service, 'ui_heartbeat', now[0]))
                    with patch.object(app.time, 'monotonic', lambda: now[0]):
                        service.monitor()
                    self.assertTrue(all(delay == .01 for delay in service.closing.waits))
                    self.assertAlmostEqual(now[0], expected, delta=.04)
                    self.assertFalse(service.state['armed'])
                    self.assertNotIn('timed out', service.state['message'])
                    self.assertEqual(service.error, '')
                    self.assertEqual(service.state['joints'], before)

    def test_faster_demo_polling_still_stops_when_ui_heartbeat_expires(self):
        with tempfile.TemporaryDirectory() as tmp:
            now = [0.0]
            device = fixture(lambda: now[0])
            service = app.Service(tmp)
            service.device = device
            service.mode = 'demo'
            service.ui_heartbeat = 0.0
            service.accept(device.request('drive 0 1 3 1'))
            service.closing = ClockedClosing(now, lambda: service.state['off_confirmed'])
            with patch.object(app.time, 'monotonic', lambda: now[0]):
                service.monitor()
            self.assertAlmostEqual(now[0], 1.3, delta=.011)
            self.assertEqual(service.error, app.WATCHDOG_STOP_MESSAGE)
            self.assertFalse(service.state['cycle_drive'])
            self.assertFalse(service.state['stand_active'])
            self.assertFalse(service.state['armed'])

    def test_hardware_communications_keep_existing_350_ms_interval(self):
        with tempfile.TemporaryDirectory() as tmp:
            now = [0.0]
            state_source = fixture(lambda: now[0])
            commands = []

            class FakeHardware:
                def request(self, command):
                    commands.append(command)
                    return state_source.request(command)

            service = app.Service(tmp)
            service.device = FakeHardware()
            service.mode = 'hardware'
            service.accept(copy.deepcopy(state_source.s))
            service.closing = ClockedClosing(now, lambda: len(commands) == 3)
            with patch.object(app.time, 'monotonic', lambda: now[0]):
                service.monitor()
            self.assertEqual(service.closing.waits, [.35, .35, .35])
            self.assertEqual(commands, ['status'] * 3)


if __name__ == '__main__':
    unittest.main()
