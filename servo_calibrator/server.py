"""Loopback-only bridge for the Hexa Calibrate desktop app. Never auto-connects."""
from __future__ import annotations
import argparse
import copy
import json
import math
import os
from pathlib import Path
import secrets
import signal
import shutil
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = Path(__file__).resolve().parent
WORKSPACE = ROOT.parent
PROTOCOL = 'HEXACAL1'
APP_MIN, APP_MAX = 150, 500
DRIVE_VERSION = 12
DRIVE_INTERVALS = (50, 40, 20, 20)
LEGACY_MIN, LEGACY_MAX = 300, 450
LEG_NAMES = ['Right front', 'Right middle', 'Right rear', 'Left front', 'Left rear', 'Left middle']
ROLES = ['Hip / body swivel', 'Thigh / lift', 'Knee / lower leg']
SEQUENCE_ORDER = (0, 4, 1, 3, 2)
FORWARD_DATA = json.loads((ROOT/'forward_preview.json').read_text())
FORWARD_SIX_DATA = json.loads((ROOT/'forward_preview_six.json').read_text())
OVERLAP_FORWARD_DATA = json.loads((ROOT/'overlap_forward_preview.json').read_text())
COORDINATED_DATA = json.loads((ROOT/'coordinated_preview.json').read_text())
TURN_DATA = json.loads((ROOT/'turn_preview.json').read_text())
FORWARD_PHASES = {1: 'neutral', 2: 'lift', 6: 'swing', 7: 'lower',
                  8: 'weight_shift', 9: 'advance'}
SEED = [375, 375, 375, 375, 375, 370, 375, 375, 400, 375, 375, 375, 375, 375, 375, 375, 375, 375]
CLI = Path(os.environ.get('ARDUINO_CLI') or shutil.which('arduino-cli') or
           '/Applications/Arduino IDE.app/Contents/Resources/app/lib/backend/resources/arduino-cli')
WATCHDOG_STOP_MESSAGE = 'The app stopped responding. Servo signals were disabled.'


class Rejected(Exception):
    pass


def ports():
    try:
        from serial.tools.list_ports import comports
        return [dict(path=p.device, name=p.description) for p in comports()
                if p.device.startswith('/dev/cu.') and
                (p.vid is not None or p.device.startswith(('/dev/cu.usbserial', '/dev/cu.usbmodem')))]
    except ImportError:
        return []


def integer(value, low, high):
    if type(value) is not int or not low <= value <= high:
        raise Rejected('Invalid numeric value.')
    return value


def cycle_plan(s, leg=-1, larger=False):
    """Pulse-space commissioning check, not a measured foot trajectory."""
    integer(leg, -1, s['count']//3-1)
    if type(larger) is not bool or (larger and leg < 0):
        raise Rejected('Choose one installed leg for the clearer lift.')
    targets = []
    for i, j in enumerate(s['joints'][:s['count']]):
        if j['flags'] != 15 or j['direction'] not in (-1, 1):
            raise Rejected('Confirm identity, center, direction and both limits for every installed joint.')
        bends = leg == -1 or i//3 == leg
        target = j['center'] + ((0, 60 if larger else 30, 15)[i % 3] * j['direction'] if bends else 0)
        margin = 5 if bends and i % 3 else 0
        if not APP_MIN <= target <= APP_MAX or not j['low']+margin <= target <= j['high']-margin:
            raise Rejected(f'Joint {i}: the supported bend needs more room inside its saved limits. No movement started.')
        targets.append(target)
    return targets


def front_lift_plan(s):
    """Isolate RF/LF thigh travel; knees and all other joints stay at neutral."""
    targets = []
    for i, j in enumerate(s['joints'][:s['count']]):
        if j['flags'] != 15 or j['direction'] not in (-1, 1):
            raise Rejected('Complete calibration for every installed joint before the front-thigh check.')
        lifts = i in (1, 10)
        target = j['center'] + (70*j['direction'] if lifts else 0)
        margin = 5 if lifts else 0
        if not APP_MIN <= target <= APP_MAX or not j['low']+margin <= target <= j['high']-margin:
            raise Rejected(f'Joint {i}: front-thigh check exceeds its saved travel margin. No movement started.')
        targets.append(target)
    return targets


def standing_ready(s):
    if not all(j['flags'] == 15 and j['direction'] in (-1, 1)
               for j in s['joints'][:s['count']]):
        raise Rejected('Standing hold needs identity, center, both limits and direction for every installed joint.')


def step_plan(s, leg):
    """Five checked pulse-space waypoints for one unloaded stroke."""
    integer(leg, 0, s['count']//3-1)
    lift = cycle_plan(s, leg, True)
    center = [j['center'] for j in s['joints'][:s['count']]]
    hip = leg*3
    j = s['joints'][hip]
    forward = j['center'] + 30*j['direction']
    if not APP_MIN <= forward <= APP_MAX or not j['low']+5 <= forward <= j['high']-5:
        raise Rejected(f'Joint {hip}: the step needs more room inside its saved hip limits. No movement started.')
    swing, lower = lift.copy(), center.copy()
    swing[hip] = lower[hip] = forward
    return [center, lift, swing, lower, center.copy()]


def sequence_plan(s):
    """One unloaded five-leg rehearsal; no floor balance or contact model."""
    if s['count'] != 15:
        raise Rejected('This supported sequence requires the five-leg configuration.')
    points = [[j['center'] for j in s['joints'][:15]]]
    for leg in SEQUENCE_ORDER:
        stroke = step_plan(s, leg)
        for pose in stroke[1:4]:
            target = points[-1].copy()
            target[leg*3:leg*3+3] = pose[leg*3:leg*3+3]
            points.append(target)
    points.append(points[0].copy())
    return points


def forward_data(s):
    if s['count'] == 18:
        if not s.get('forward_six_supported', False):
            raise Rejected('Install the six-leg forward-preview update with servo power off.')
        if s.get('forward_six_version', 1) != FORWARD_SIX_DATA['version']:
            raise Rejected('Install matching six-leg crawl firmware with servo power off. No movement started.')
        return FORWARD_SIX_DATA
    if s['count'] == 15:
        return FORWARD_DATA
    raise Rejected('Forward preview requires five or six installed legs.')


def forward_plan(s):
    """Provisional IK preview, checked in full before any output is enabled."""
    data = forward_data(s)
    standing_ready(s)
    points = []
    for frame in data['frames']:
        point = []
        for i, j in enumerate(s['joints'][:s['count']]):
            value = j['center'] + frame['offsets'][i]*j['direction']
            if not APP_MIN <= value <= APP_MAX or not j['low']+5 <= value <= j['high']-5:
                raise Rejected(f'Joint {i}: forward preview exceeds the saved travel margin. No movement started.')
            point.append(value)
        points.append(point)
    return points


def turn_data(s, direction):
    integer(direction, -1, 4)
    if direction == 0:
        raise Rejected('Choose a maneuver direction.')
    if s['count'] != 18 or not s.get('turn_supported', False):
        raise Rejected('Maneuvers require six calibrated legs and matching firmware.')
    if s.get('turn_version') != TURN_DATA['version']:
        raise Rejected('Install matching maneuver firmware with servo power off.')
    return dict(TURN_DATA, frames=TURN_DATA['plans'][str(direction)])


def turn_plan(s, direction):
    data = turn_data(s, direction)
    standing_ready(s)
    points = []
    for frame in data['frames']:
        point = []
        for i, j in enumerate(s['joints'][:18]):
            value = j['center'] + frame['offsets'][i]*j['direction']
            if not APP_MIN <= value <= APP_MAX or not j['low']+5 <= value <= j['high']-5:
                raise Rejected(f'Joint {i}: maneuver exceeds its saved travel margin. No movement started.')
            point.append(value)
        points.append(point)
    return points


def drive_data(s, direction, gait=0):
    integer(direction, -1, 4)
    integer(gait, 0, 2)
    if gait == 2:
        if s.get('count') != 18:
            raise Rejected('Coordinated steps require all six calibrated legs.')
        return dict(COORDINATED_DATA, frames=COORDINATED_DATA['plans'][str(direction)],
                    pause_ms=1000, timeout_ms=35000 if direction else 45000)
    if gait == 1:
        if direction != 0 or s.get('count') != 18:
            raise Rejected('Overlapping steps require forward motion with all six legs.')
        return OVERLAP_FORWARD_DATA
    return turn_data(s, direction) if direction else forward_data(s)


def coordinated_recovery(mode, source, stage):
    """Match firmware's frozen-body, paired lift/reposition/lower recovery."""
    integer(mode, -1, 4)
    integer(source, 0, len(COORDINATED_DATA['plans'][str(mode)])-1)
    integer(stage, 0, COORDINATED_DATA['recovery_stages']-1)
    target = copy.deepcopy(COORDINATED_DATA['landings'][str(mode)][source])
    pairs = ((0, 4), (3, 2), (1, 5))
    group, part = divmod(stage, 3)
    for pair in pairs[:group]:
        for leg in pair:
            target['offsets'][leg*3:leg*3+3] = [0, 0, 0]
    for leg in pairs[group]:
        target['offsets'][leg*3+1] = COORDINATED_DATA['recovery_thigh_offsets'][leg]
        if part >= 1:
            target['offsets'][leg*3] = target['offsets'][leg*3+2] = 0
        if part == 2:
            target['offsets'][leg*3+1] = 0
    target.update(phase=(2, 6, 7)[part], leg=pairs[group][0],
                  swingMask=0 if part == 2 else sum(1 << leg for leg in pairs[group]))
    return target


def coordinated_plan(s, direction):
    """Check motion plus every possible release target before enabling output."""
    data = drive_data(s, direction, 2)
    standing_ready(s)
    def checked(frame):
        point = []
        for i, j in enumerate(s['joints'][:18]):
            value = j['center'] + frame['offsets'][i]*j['direction']
            if not APP_MIN <= value <= APP_MAX or not j['low']+5 <= value <= j['high']-5:
                raise Rejected(f'Joint {i}: coordinated motion or release exceeds its saved travel margin. No movement started.')
            point.append(value)
        return point
    points = [checked(frame) for frame in data['frames']]
    for source, landing in enumerate(data['landings'][str(direction)]):
        checked(landing)
        for stage in range(data['recovery_stages']):
            checked(coordinated_recovery(direction, source, stage))
    return points


def overlap_plan(s):
    """Check every overlapping target against the current saved calibration."""
    standing_ready(s)
    points = []
    for frame in OVERLAP_FORWARD_DATA['frames']:
        point = []
        for i, j in enumerate(s['joints'][:18]):
            value = j['center'] + frame['offsets'][i]*j['direction']
            if not APP_MIN <= value <= APP_MAX or not j['low']+5 <= value <= j['high']-5:
                raise Rejected(f'Joint {i}: overlapping preview exceeds its saved travel margin. No movement started.')
            point.append(value)
        points.append(point)
    return points


def drive_plan(s, direction, cycles, pace, hold, gait=0):
    """Validate every target and capability before issuing the finite drive command."""
    integer(direction, -1, 4)
    integer(cycles, 1, 5)
    integer(pace, 0, 3)
    integer(gait, 0, 2)
    if gait == 1 and direction != 0:
        raise Rejected('Overlapping steps are available for forward motion only.')
    if type(hold) is not bool:
        raise Rejected('Invalid drive completion behavior.')
    if (s.get('drive_supported') is not True or
            type(s.get('drive_version')) is not int or s['drive_version'] != DRIVE_VERSION):
        raise Rejected('Install matching direction and speed firmware with servo power off.')
    if (s.get('count') != 18 or not all(s.get(k) is True for k in
            ('forward_supported', 'forward_six_supported', 'repeat_supported', 'stand_supported'))):
        raise Rejected('Drive controls require six calibrated legs and updated firmware.')
    if s.get('boards') != [True, True]:
        raise Rejected('Both installed servo boards must respond.')
    # Require explicit trajectory version telemetry; never infer compatibility.
    version_key, version = ('turn_version', TURN_DATA['version']) if direction else ('forward_six_version', FORWARD_SIX_DATA['version'])
    if type(s.get(version_key)) is not int or s[version_key] != version:
        raise Rejected('Install matching movement firmware with servo power off.')
    if direction and s.get('turn_supported') is not True:
        raise Rejected('Install matching maneuver firmware with servo power off.')
    if gait == 2:
        return coordinated_plan(s, direction)
    return overlap_plan(s) if gait == 1 else turn_plan(s, direction) if direction else forward_plan(s)


def next_drive_frame(frames, current, pace, gait=0):
    """Rapid may omit one interior sample, never a phase/leg boundary."""
    following = min(current + 1, len(frames) - 1)
    if gait != 2 and pace == 3 and following + 1 < len(frames):
        keys = [(frames[i]['phase'], frames[i]['leg'])
                for i in (current, following, following + 1)]
        if keys[0] == keys[1] == keys[2]:
            following += 1
    return following


def repeat_drive_bounds(frames, pace, gait=0):
    """Find neutral padding using the actual pace schedule, preserving motion."""
    resume, end = 0, len(frames)-1
    seen_motion = needs_endpoint = False
    frame = 0
    while True:
        neutral = not any(frames[frame]['offsets'])
        if not neutral:
            seen_motion = needs_endpoint = True
        else:
            if not seen_motion:
                resume = frame
            if needs_endpoint:
                end = frame
                needs_endpoint = False
        if frame == len(frames)-1:
            break
        frame = next_drive_frame(frames, frame, pace, gait)
    return resume, end


def drive_profiles():
    """Timing derived from each actual frame and repeat schedule."""
    def profile(data, gait):
        frames = data['frames']
        paces = []
        for pace, interval in enumerate(DRIVE_INTERVALS):
            schedule = [0]
            while schedule[-1] < len(frames)-1:
                schedule.append(next_drive_frame(frames, schedule[-1], pace, gait))
            begin, end = repeat_drive_bounds(frames, pace, gait)
            paces.append(dict(interval_ms=data['interval_ms'] if gait == 2 else interval, sample_count=len(schedule)-1,
                              repeat_sample_count=schedule.index(end)-schedule.index(begin)))
        return dict(version=DRIVE_VERSION, trajectory_version=data['version'],
                    frame_count=len(frames), pause_ms=data['pause_ms'], paces=paces)
    profiles = {str(gait): profile(data, gait)
                for gait, data in ((0, FORWARD_SIX_DATA), (1, OVERLAP_FORWARD_DATA))}
    directions = {str(mode): profile(drive_data({'count': 18}, mode, 2), 2)
                  for mode in (0, 1, -1, 2, 3, 4)}
    profiles['2'] = dict(directions['0'], directions=directions)
    return profiles


def validate_state(s, full=False):
    def checked(value, low, high):
        try:
            return integer(value, low, high)
        except Rejected as e:
            raise ValueError('Invalid controller telemetry') from e
    if not isinstance(s, dict):
        raise ValueError('Invalid controller response')
    if s.get('protocol') != PROTOCOL:
        raise ValueError('Unsupported controller firmware')
    for key in ('armed', 'off_confirmed', 'fault', 'moving', 'extended', 'ok'):
        if type(s.get(key)) is not bool:
            raise ValueError('Incomplete controller response')
    if ('neutral_all_supported' in s) != ('all_active' in s):
        raise ValueError('Incomplete all-neutral capability')
    for key in ('neutral_all_supported', 'all_active'):
        if key in s and type(s[key]) is not bool:
            raise ValueError('Invalid all-neutral status')
        s.setdefault(key, False)  # Old firmware must never advertise this command.
    if s['all_active'] and (not s['neutral_all_supported'] or not s['armed'] or
                            s['moving'] or s['extended'] or s['off_confirmed']):
        raise ValueError('Inconsistent all-neutral status')
    cycle_keys = ('cycle_supported', 'cycle_active', 'cycle_phase')
    if any(k in s for k in cycle_keys) and not all(k in s for k in cycle_keys):
        raise ValueError('Incomplete supported-cycle capability')
    s.setdefault('cycle_supported', False)
    s.setdefault('cycle_active', False)
    s.setdefault('cycle_phase', 'off')
    if (type(s['cycle_supported']) is not bool or type(s['cycle_active']) is not bool or
            s['cycle_phase'] not in ('off', 'neutral', 'bend', 'crouch', 'return', 'finish', 'lift', 'swing', 'lower', 'weight_shift', 'advance')):
        raise ValueError('Invalid supported-cycle status')
    if s['cycle_active']:
        if (not s['cycle_supported'] or not s['armed'] or s['all_active'] or
                s['extended'] or s['off_confirmed'] or s['cycle_phase'] == 'off' or
                s['moving'] != (s['cycle_phase'] in ('bend', 'return', 'lift', 'swing', 'lower', 'weight_shift', 'advance'))):
            raise ValueError('Inconsistent supported-cycle status')
    elif s['cycle_phase'] != 'off':
        raise ValueError('Inactive supported cycle has an active phase')
    if ('foot_cycle_supported' in s) != ('cycle_leg' in s):
        raise ValueError('Incomplete one-leg cycle capability')
    s.setdefault('foot_cycle_supported', False)
    s.setdefault('cycle_leg', -1)
    if type(s['foot_cycle_supported']) is not bool:
        raise ValueError('Invalid one-leg cycle capability')
    checked(s['cycle_leg'], -1, 5)
    if s['cycle_leg'] >= 0 and (not s['foot_cycle_supported'] or not s['cycle_active']):
        raise ValueError('Inconsistent one-leg cycle status')
    if ('foot_cycle_large_supported' in s) != ('cycle_large' in s):
        raise ValueError('Incomplete clearer-lift capability')
    s.setdefault('foot_cycle_large_supported', False)
    s.setdefault('cycle_large', False)
    if any(type(s[k]) is not bool for k in ('foot_cycle_large_supported', 'cycle_large')):
        raise ValueError('Invalid clearer-lift status')
    if s['foot_cycle_large_supported'] and not s['foot_cycle_supported']:
        raise ValueError('Clearer lift requires one-leg support')
    if s['cycle_large'] and (not s['foot_cycle_large_supported'] or s['cycle_leg'] < 0):
        raise ValueError('Inconsistent clearer-lift status')
    step_keys = ('step_cycle_supported', 'cycle_step', 'cycle_quick')
    if any(k in s for k in step_keys) and not all(k in s for k in step_keys):
        raise ValueError('Incomplete supported-step capability')
    for k in step_keys:
        s.setdefault(k, False)
        if type(s[k]) is not bool:
            raise ValueError('Invalid supported-step status')
    if s['cycle_step'] and (not s['step_cycle_supported'] or not s['cycle_active'] or
                            s['cycle_leg'] < 0 or s['cycle_large'] or
                            s['cycle_phase'] not in ('neutral', 'lift', 'swing', 'lower', 'return', 'finish')):
        raise ValueError('Inconsistent supported-step status')
    sequence_keys = ('sequence_supported', 'cycle_sequence')
    if any(k in s for k in sequence_keys) and not all(k in s for k in sequence_keys):
        raise ValueError('Incomplete supported-sequence capability')
    for k in sequence_keys:
        s.setdefault(k, False)
        if type(s[k]) is not bool:
            raise ValueError('Invalid supported-sequence status')
    if s['cycle_sequence']:
        swinging = s['cycle_phase'] in ('lift', 'swing', 'lower')
        if (not s['sequence_supported'] or not s['cycle_active'] or s['cycle_step'] or
                s['cycle_quick'] or s['cycle_large'] or
                s['cycle_phase'] not in ('neutral', 'lift', 'swing', 'lower', 'return', 'finish') or
                (swinging and s['cycle_leg'] not in SEQUENCE_ORDER) or
                (not swinging and s['cycle_leg'] != -1)):
            raise ValueError('Inconsistent supported-sequence status')
    forward_keys = ('forward_supported', 'cycle_forward')
    if any(k in s for k in forward_keys) and not all(k in s for k in forward_keys):
        raise ValueError('Incomplete forward-preview capability')
    for k in forward_keys:
        s.setdefault(k, False)
        if type(s[k]) is not bool:
            raise ValueError('Invalid forward-preview status')
    s.setdefault('forward_six_supported', False)
    if type(s['forward_six_supported']) is not bool:
        raise ValueError('Invalid six-leg forward capability')
    s.setdefault('forward_six_version', 1)
    checked(s['forward_six_version'], 1, 255)
    if s['cycle_forward']:
        swinging = s['cycle_phase'] in ('lift', 'swing', 'lower')
        # A hold released during the planted body push first lowers its frozen
        # landing pose with no swinging leg. The hold group below separately
        # validates that this recovery belongs to an active phone-owned run.
        planted_recovery = (s['cycle_phase'] == 'lower' and s['cycle_leg'] == -1 and
                            s.get('hold_recovering') is True)
        if (not s['forward_supported'] or not s['cycle_active'] or s['cycle_sequence'] or
                s['cycle_step'] or s['cycle_quick'] or s['cycle_large'] or
                s['cycle_phase'] not in ('neutral', 'lift', 'swing', 'lower', 'weight_shift', 'advance', 'finish') or
                (swinging and not planted_recovery and s['cycle_leg'] not in range(6 if s['forward_six_supported'] else 5)) or
                (not swinging and s['cycle_leg'] != -1)):
            raise ValueError('Inconsistent forward-preview status')
    front_keys = ('front_lift_supported', 'cycle_front_lift')
    if any(k in s for k in front_keys) and not all(k in s for k in front_keys):
        raise ValueError('Incomplete front-thigh capability')
    for k in front_keys:
        s.setdefault(k, False)
        if type(s[k]) is not bool:
            raise ValueError('Invalid front-thigh status')
    if s['front_lift_supported'] and not s['cycle_supported']:
        raise ValueError('Front-thigh check requires supported-cycle capability')
    if s['cycle_front_lift'] and (not s['front_lift_supported'] or not s['cycle_active'] or
            s['cycle_leg'] != -1 or s['cycle_large'] or s['cycle_step'] or s['cycle_quick'] or
            s['cycle_sequence'] or s['cycle_forward'] or
            s['cycle_phase'] not in ('neutral', 'bend', 'crouch', 'return', 'finish')):
        raise ValueError('Inconsistent front-thigh status')
    if s['cycle_phase'] in ('weight_shift', 'advance') and not s['cycle_forward']:
        raise ValueError('Forward phase requires forward preview')
    if ((s['cycle_quick'] and not s['cycle_step']) or
            (s['cycle_phase'] in ('lift', 'swing', 'lower') and not (s['cycle_step'] or s['cycle_sequence'] or s['cycle_forward']))):
        raise ValueError('Inconsistent supported-step phase or pace')
    if ('stand_supported' in s) != ('stand_active' in s):
        raise ValueError('Incomplete standing-hold capability')
    for key in ('stand_supported', 'stand_active'):
        s.setdefault(key, False)
        if type(s[key]) is not bool:
            raise ValueError('Invalid standing-hold status')
    if s['stand_active'] and (not s['stand_supported'] or not s['armed'] or
                             s['all_active'] or s['cycle_active'] or s['moving'] or
                             s['extended'] or s['off_confirmed']):
        raise ValueError('Inconsistent standing-hold status')
    drive_keys = ('drive_supported', 'drive_version', 'cycle_drive', 'drive_pace', 'drive_hold')
    if (any(k in s for k in (*drive_keys, 'drive_gait')) and not all(k in s for k in drive_keys)):
        raise ValueError('Incomplete directional-drive capability')
    for k in ('drive_supported', 'cycle_drive', 'drive_hold'):
        s.setdefault(k, False)
        if type(s[k]) is not bool:
            raise ValueError('Invalid directional-drive status')
    s.setdefault('drive_version', 0)
    s.setdefault('drive_pace', 0)
    checked(s['drive_version'], 0, 255)
    checked(s['drive_pace'], 0, 3)
    if s['drive_version'] >= 5 and 'drive_gait' not in s:
        raise ValueError('Incomplete drive gait telemetry')
    s.setdefault('drive_gait', 0)
    checked(s['drive_gait'], 0, 2)
    if s['drive_gait'] == 2 and s['drive_version'] < 6:
        raise ValueError('Coordinated gait requires updated firmware')
    if s['drive_gait'] and s['drive_version'] < 5:
        raise ValueError('Overlapping gait requires updated firmware')
    if s['drive_supported'] != bool(s['drive_version']):
        raise ValueError('Inconsistent directional-drive capability')
    phone_keys = ('phone_supported', 'phone_version', 'phone_ready', 'control_owner')
    if any(k in s for k in phone_keys):
        if not all(k in s for k in phone_keys):
            raise ValueError('Incomplete phone ownership telemetry')
        if (type(s['phone_supported']) is not bool or type(s['phone_ready']) is not bool or
                type(s['phone_version']) is not int or
                s['phone_version'] != (1 if s['phone_supported'] else 0) or
                s['control_owner'] not in ('none', 'usb', 'phone')):
            raise ValueError('Invalid phone ownership telemetry')
        if ((s['phone_ready'] or s['control_owner'] == 'phone') and not s['phone_supported'] or
                s['control_owner'] == 'usb' and not s['armed'] or
                s['control_owner'] == 'none' and s['armed']):
            raise ValueError('Inconsistent control ownership')
    hold_keys = ('hold_version', 'hold_active', 'hold_requested', 'hold_id', 'hold_recovering')
    if any(k in s for k in hold_keys):
        if not all(k in s for k in hold_keys):
            raise ValueError('Incomplete phone hold telemetry')
        if (type(s['hold_version']) is not int or s['hold_version'] != 2 or
                any(type(s[k]) is not bool for k in ('hold_active', 'hold_requested', 'hold_recovering')) or
                s.get('phone_supported') is not True or s['drive_version'] < 11):
            raise ValueError('Invalid phone hold capability')
        checked(s['hold_id'], 0, 0xffffffff)
        if s['hold_active']:
            if (s.get('control_owner') != 'phone' or not s['hold_id'] or
                    not s['cycle_drive'] or not s['cycle_forward'] or not s['drive_hold'] or
                    s['hold_recovering'] and (s['hold_requested'] or s['drive_gait'] != 2)):
                raise ValueError('Inconsistent active phone hold')
        elif s['hold_id'] or s['hold_requested'] or s['hold_recovering']:
            raise ValueError('Inactive phone hold must clear its run state')
    elif s.get('phone_supported') and s['drive_version'] >= 11:
        raise ValueError('Missing phone hold telemetry')
    gesture_keys = ('gesture_version', 'gesture_active', 'gesture_type', 'gesture_phase',
                    'gesture_id', 'gesture_held', 'gesture_requested')
    if any(k in s for k in gesture_keys):
        if not all(k in s for k in gesture_keys):
            raise ValueError('Incomplete gesture telemetry')
        if (type(s['gesture_version']) is not int or s['gesture_version'] != 1 or
                s['drive_version'] < 12 or s.get('phone_supported') is not True or
                any(type(s[k]) is not bool for k in ('gesture_active', 'gesture_held', 'gesture_requested')) or
                s['gesture_type'] not in ('none', 'hello', 'crouch') or
                s['gesture_phase'] not in ('off', 'neutral', 'lift', 'wave', 'lower', 'rise', 'hold', 'return')):
            raise ValueError('Invalid gesture capability or state')
        checked(s['gesture_id'], 0, 0xffffffff)
        if s['gesture_active']:
            phases = ('neutral', 'lift', 'hold', 'wave', 'lower') if s['gesture_type'] == 'hello' else ('neutral', 'rise', 'hold', 'return')
            if (s.get('control_owner') != 'phone' or not s['armed'] or s['off_confirmed'] or
                    s['cycle_active'] or s['all_active'] or s['stand_active'] or s.get('hold_active') or
                    s['extended'] or not s['gesture_id'] or s['gesture_type'] == 'none' or
                    s['gesture_phase'] not in phases or
                    s['gesture_held'] != (s['gesture_type'] == 'crouch') or
                    s['gesture_type'] == 'hello' and s['gesture_requested'] or
                    s['moving'] != (s['gesture_phase'] not in ('neutral', 'hold'))):
                raise ValueError('Inconsistent active gesture')
            if 'count' in s and s['count'] != 18:
                raise ValueError('Gestures require all six legs')
        elif (s['gesture_type'] != 'none' or s['gesture_phase'] != 'off' or
              s['gesture_id'] or s['gesture_held'] or s['gesture_requested']):
            raise ValueError('Inactive gesture must clear its run state')
    elif s.get('phone_supported') and s['drive_version'] >= 12:
        raise ValueError('Missing gesture telemetry')
    phone_hold = s.get('hold_active') is True
    repeat_keys = ('repeat_supported', 'cycle_repeat', 'repeat_index', 'repeat_total')
    if any(k in s for k in repeat_keys) and not all(k in s for k in repeat_keys):
        raise ValueError('Incomplete repeat capability')
    for k in repeat_keys[:2]:
        s.setdefault(k, False)
        if type(s[k]) is not bool:
            raise ValueError('Invalid repeat status')
    for k in repeat_keys[2:]:
        s.setdefault(k, 0)
        checked(s[k], 0, 0xffffffff if phone_hold and k == 'repeat_index' else 5)
    if s['cycle_repeat']:
        valid_counters = (s['repeat_total'] == 0 and s['repeat_index'] >= 1 if phone_hold else
                          1 <= s['repeat_index'] <= s['repeat_total'] and
                          s['repeat_total'] >= (1 if s['cycle_drive'] else 2))
        if (not s['repeat_supported'] or not s['cycle_forward'] or not s['forward_six_supported'] or
                not s['stand_supported'] or not valid_counters):
            raise ValueError('Inconsistent repeated crawl status')
    elif s['repeat_index'] or s['repeat_total']:
        raise ValueError('Inactive repeat must clear counters')
    turn_keys = ('turn_supported', 'turn_version', 'cycle_turn', 'turn_hold')
    if any(k in s for k in turn_keys) and not all(k in s for k in turn_keys):
        raise ValueError('Incomplete turn capability')
    for k in ('turn_supported', 'turn_hold'):
        s.setdefault(k, False)
        if type(s[k]) is not bool:
            raise ValueError('Invalid turn status')
    s.setdefault('turn_version', 0)
    s.setdefault('cycle_turn', 0)
    checked(s['turn_version'], 0, 255)
    checked(s['cycle_turn'], -1, 4)
    if s['cycle_turn'] and (not s['turn_supported'] or not s['turn_version'] or
            not s['cycle_forward'] or not s['forward_six_supported'] or
            (s['cycle_repeat'] and not s['cycle_drive'])):
        raise ValueError('Inconsistent turn status')
    if s['turn_hold'] and (not s['cycle_turn'] or not s['stand_supported']):
        raise ValueError('Inconsistent turn hold')
    if s['cycle_drive']:
        if (not s['drive_supported'] or not s['cycle_forward'] or not s['cycle_repeat'] or
                s['turn_hold'] != bool(s['cycle_turn'] and s['drive_hold']) or
                (s['drive_gait'] == 1 and s['cycle_turn'])):
            raise ValueError('Inconsistent directional-drive motion')
    elif s['drive_pace'] or s['drive_hold'] or s['drive_gait']:
        raise ValueError('Inactive directional drive must clear pace and hold')
    checked(s.get('selected'), 0, 17)
    # Older firmware does not advertise its range. Never claim the new range
    # until the connected controller reports it, including on heartbeat replies.
    if ('range_min' in s) != ('range_max' in s):
        raise ValueError('Incomplete controller range')
    lo = checked(s.get('range_min', LEGACY_MIN), APP_MIN, APP_MAX)
    hi = checked(s.get('range_max', LEGACY_MAX), APP_MIN, APP_MAX)
    if (lo, hi) not in ((LEGACY_MIN, LEGACY_MAX), (APP_MIN, APP_MAX)):
        raise ValueError('Unsupported controller range')
    for key in ('current', 'target'):
        checked(s.get(key), lo, hi)
    if full or 'joints' in s:
        if s.get('count') not in (15, 18) or len(s.get('joints', [])) != 18:
            raise ValueError('Invalid joint table')
        if s['cycle_leg'] >= s['count']//3:
            raise ValueError('Cycle targets an uninstalled leg')
        if s['cycle_forward'] and s['count']==18 and not s['forward_six_supported']:
            raise ValueError('Six-leg forward preview requires updated firmware')
        if s['cycle_repeat'] and s['count'] != 18:
            raise ValueError('Repeated crawl requires six legs')
        if s['cycle_turn'] and s['count'] != 18:
            raise ValueError('Turning requires six legs')
        if s['cycle_sequence'] and s['count'] != 15:
            raise ValueError('Supported sequence requires five legs')
        if len(s.get('boards', [])) != 2 or any(type(x) is not bool for x in s['boards']):
            raise ValueError('Invalid board status')
        for i, j in enumerate(s['joints']):
            if j.get('id') != i:
                raise ValueError('Joint table is out of order')
            for k in ('center', 'low', 'high'):
                checked(j.get(k), lo, hi)
            checked(j.get('flags'), 0, 15)
            checked(j.get('direction'), -1, 1)
            if j['flags'] & 4 and j['low'] >= j['center']:
                raise ValueError('Invalid lower endpoint')
            if j['flags'] & 8 and j['high'] <= j['center']:
                raise ValueError('Invalid upper endpoint')
    s.setdefault('range_min', lo)
    s.setdefault('range_max', hi)
    return s


class SerialDevice:
    demo = False

    def __init__(self, port):
        import serial
        self.serial = serial.Serial(port=None, baudrate=115200, timeout=.025,
                                    write_timeout=.3, exclusive=True)
        self.serial.dtr = False
        self.serial.rts = False
        self.serial.port = port
        self.seq = 0
        self.rx = bytearray()
        try:
            self.serial.open()  # User must disconnect servo power before opening.
            time.sleep(1.8)
            self.serial.reset_input_buffer()
            self.serial.write(b'x\n')  # Both old and companion firmware understand stop.
            time.sleep(.15)
            self.serial.reset_input_buffer()
            self.initial = self.request('hello', timeout=1.5)
            validate_state(self.initial, full=True)
            if not self.initial['off_confirmed'] and not self.initial['fault']:
                raise ValueError('Controller did not confirm disabled outputs')
        except Exception:
            try:
                self.serial.write(b'x\n')
            except Exception:
                pass
            self.serial.close()
            raise

    def request(self, cmd, timeout=1.0):
        self.seq += 1
        self.serial.write(f'{self.seq} {cmd}\n'.encode('ascii'))
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            chunk = self.serial.read_until(b'\n', 4096)
            if not chunk:
                continue
            self.rx.extend(chunk)
            if len(self.rx) > 8192:
                raise ValueError('Oversized controller response')
            while b'\n' in self.rx:
                raw, _, remaining = self.rx.partition(b'\n')
                self.rx = bytearray(remaining)
                try:
                    result = json.loads(raw)
                except (ValueError, UnicodeError):
                    continue
                if isinstance(result, dict) and result.get('seq') == self.seq:
                    return validate_state(result)
        raise TimeoutError('Controller did not acknowledge. Disconnect the servo battery.')

    def close(self):
        self.serial.close()


class DemoDevice:
    """Independent simulation: no USB device is opened or written."""
    demo = True

    def __init__(self, saved=None, clock=time.monotonic):
        self.clock = clock
        self.last_beat = clock()
        self.all_started = 0
        self.cycle_started = 0
        self.cycle_targets = []
        self.s = dict(protocol=PROTOCOL, seq=0, ok=True, armed=False, off_confirmed=True,
                      fault=False, selected=0, current=375, target=375, moving=False,
                      extended=False, count=15, boards=[True, True],
                      range_min=APP_MIN, range_max=APP_MAX,
                      neutral_all_supported=True, all_active=False,
                      cycle_supported=True, cycle_active=False, cycle_phase='off',
                      foot_cycle_supported=True, cycle_leg=-1,
                      foot_cycle_large_supported=True, cycle_large=False,
                      front_lift_supported=True, cycle_front_lift=False,
                      step_cycle_supported=True, cycle_step=False, cycle_quick=False,
                      sequence_supported=True, cycle_sequence=False,
                      forward_supported=True, forward_six_supported=True, cycle_forward=False,
                      forward_six_version=FORWARD_SIX_DATA['version'],
                      stand_supported=True, stand_active=False,
                      repeat_supported=True, cycle_repeat=False, repeat_index=0, repeat_total=0,
                      turn_supported=True, turn_version=TURN_DATA['version'], cycle_turn=0, turn_hold=False,
                      drive_supported=True, drive_version=DRIVE_VERSION, cycle_drive=False,
                      drive_pace=0, drive_hold=False, drive_gait=0,
                      message='Demo ready. No hardware connection.',
                      joints=[dict(id=i, center=c, low=350, high=400, direction=0,
                                   flags=2 if i < 15 else 0) for i, c in enumerate(SEED)])
        if saved:
            validate_state(saved, full=True)
            self.s['joints'] = copy.deepcopy(saved['joints'])
            self.s['count'] = saved['count']
        self.initial = copy.deepcopy(self.s)

    def off(self):
        self.s.update(armed=False, moving=False, extended=False, all_active=False,
                      cycle_active=False, cycle_phase='off', cycle_leg=-1, cycle_large=False,
                      cycle_step=False, cycle_quick=False, cycle_sequence=False, cycle_forward=False,
                      cycle_front_lift=False, cycle_repeat=False, repeat_index=0, repeat_total=0,
                      cycle_turn=0, turn_hold=False,
                      cycle_drive=False, drive_pace=0, drive_hold=False, drive_gait=0,
                      stand_active=False, off_confirmed=True)
        self.s['target'] = self.s['current']

    def cycle_tick(self):
        s = self.s
        if not s['cycle_active']:
            return
        elapsed = self.clock()-self.cycle_started
        if s['cycle_forward']:
            data = (drive_data(s, s['cycle_turn'], s['drive_gait']) if s['cycle_drive'] else
                    turn_data(s, s['cycle_turn']) if s['cycle_turn'] else forward_data(s))
            now = self.clock()
            if elapsed >= data['timeout_ms']/1000 * (s['repeat_total'] or 1):
                name = 'Maneuver' if s['cycle_turn'] else 'Forward preview'
                self.off(); s['message'] = name+' timed out; outputs disabled'
                return
            if s['cycle_phase'] in ('neutral', 'finish'):
                if now-self.forward_phase_started < data['pause_ms']/1000:
                    return
                if s['cycle_phase'] == 'finish':
                    if (s['drive_hold'] if s['cycle_drive'] else (s['cycle_repeat'] or s['turn_hold'])):
                        s.update(cycle_active=False, cycle_phase='off', cycle_leg=-1, cycle_forward=False,
                                 cycle_repeat=False, repeat_index=0, repeat_total=0,
                                 cycle_turn=0, turn_hold=False,
                                 cycle_drive=False, drive_pace=0, drive_hold=False, drive_gait=0,
                                 stand_active=True, moving=False)
                        s['current'] = s['target'] = s['joints'][s['selected']]['center']
                        s['message'] = 'Motion finished; standing neutral held until Stop or lost control link'
                    else:
                        name = 'Maneuver' if s['cycle_turn'] else 'Forward preview'
                        self.off(); s['message'] = name+' finished at neutral; outputs disabled' 
                else:
                    first = data['frames'][1]
                    s.update(cycle_phase=FORWARD_PHASES[first['phase']], cycle_leg=first['leg'], moving=True)
                    self.forward_last = now
                return
            # Match firmware: bounded advance, never elapsed-time catch-up.
            interval = (data['interval_ms'] if s['drive_gait'] == 2 else DRIVE_INTERVALS[s['drive_pace']]) if s['cycle_drive'] else data['interval_ms']
            if now-self.forward_last+1e-9 < interval/1000:
                return
            self.forward_last = now
            self.forward_frame = next_drive_frame(
                data['frames'], self.forward_frame, s['drive_pace'] if s['cycle_drive'] else 0, s['drive_gait'])
            frame = data['frames'][self.forward_frame]
            s['current'] = s['target'] = self.cycle_waypoints[self.forward_frame][s['selected']]
            s.update(cycle_phase=FORWARD_PHASES[frame['phase']], cycle_leg=frame['leg'], moving=True)
            if s['repeat_index'] and s['repeat_index'] < s['repeat_total'] and self.forward_frame == self.repeat_end:
                # Emit the neutral endpoint now; next movement is one interval
                # later. Do not discard any nonzero scheduled position.
                s['repeat_index'] += 1
                self.forward_frame = self.repeat_resume
                following = next_drive_frame(data['frames'], self.forward_frame,
                                             s['drive_pace'] if s['cycle_drive'] else 0, s['drive_gait'])
                first = data['frames'][following]
                s.update(cycle_phase=FORWARD_PHASES[first['phase']], cycle_leg=first['leg'], moving=True)
            elif self.forward_frame == len(self.cycle_waypoints)-1:
                s.update(cycle_phase='finish', cycle_leg=-1, moving=False)
                self.forward_phase_started = now
            return
        if s['cycle_sequence']:
            if elapsed >= 27.5:
                s['current'] = s['target'] = s['joints'][s['selected']]['center']
                self.off(); s['message'] = 'Supported sequence finished at neutral; outputs disabled'
                return
            if elapsed < 1 or elapsed >= 26.5:
                s['current'] = s['target'] = s['joints'][s['selected']]['center']
                s.update(cycle_phase='neutral' if elapsed < 1 else 'finish', cycle_leg=-1, moving=False)
                return
            if elapsed >= 23.5:
                dest, phase, leg, start_time, travel = 16, 'return', -1, 23.5, 3
            else:
                segment = int((elapsed-1)/1.5)
                dest, phase, leg = segment+1, ('lift','swing','lower')[segment%3], SEQUENCE_ORDER[segment//3]
                start_time, travel = 1+segment*1.5, 1.5
            j = s['selected']
            start, end = self.cycle_waypoints[dest-1][j], self.cycle_waypoints[dest][j]
            t = math.floor((elapsed-start_time)*20+1e-9)/(travel*20)
            delta = (end-start)*t*t*(3-2*t)
            s.update(current=start+(1 if delta >= 0 else -1)*math.floor(abs(delta)+.5), target=end,
                     cycle_phase=phase, cycle_leg=leg, moving=True)
            return
        if s['cycle_step']:
            travel = 1.5 if s['cycle_quick'] else 2.5
            if elapsed >= 2+4*travel:
                s['current'] = s['target'] = s['joints'][s['selected']]['center']
                self.off(); s['message'] = 'Supported step finished at neutral; outputs disabled'
                return
            segment = max(0, min(3, int((elapsed-1)/travel)))
            phase = 'neutral' if elapsed < 1 else 'finish' if elapsed >= 1+4*travel else ('lift','swing','lower','return')[segment]
            j = s['selected']
            if phase in ('neutral', 'finish'):
                s['current'] = s['target'] = s['joints'][j]['center']
            else:
                start, end = self.cycle_waypoints[segment][j], self.cycle_waypoints[segment+1][j]
                t = math.floor((elapsed-1-segment*travel)*20+1e-9)/(travel*20)
                delta = (end-start)*t*t*(3-2*t)
                s['current'] = start + (1 if delta >= 0 else -1)*math.floor(abs(delta)+.5)
                s['target'] = end
            s.update(cycle_phase=phase, moving=phase not in ('neutral','finish'))
            return
        travel, pause = (6, 5) if s['cycle_large'] else (4, 5) if s['cycle_front_lift'] else (4, 2)
        bend_end = 2 + travel
        return_start = bend_end + pause
        finish_start = return_start + travel
        if elapsed >= finish_start + 2:
            s['current'] = s['target'] = s['joints'][s['selected']]['center']
            self.off(); s['message'] = 'Supported cycle finished at neutral; outputs disabled'
            return
        phase = ('neutral' if elapsed < 2 else 'bend' if elapsed < bend_end else
                 'crouch' if elapsed < return_start else 'return' if elapsed < finish_start else 'finish')
        j = s['selected']; center = s['joints'][j]['center']; bent = self.cycle_targets[j]
        if phase in ('bend', 'return'):
            steps = travel * 20
            t = (elapsed-(2 if phase == 'bend' else return_start))/travel
            t = math.floor(t*steps+1e-9)/steps
            fraction = t*t*(3-2*t)
            start, end = (center, bent) if phase == 'bend' else (bent, center)
            delta = (end-start)*fraction
            s['current'] = start + (1 if delta >= 0 else -1)*math.floor(abs(delta)+.5)
        else:
            s['current'] = bent if phase == 'crouch' else center
        s.update(cycle_phase=phase, moving=phase in ('bend', 'return'),
                 target=bent if phase in ('bend', 'crouch') else center)

    def request(self, cmd, timeout=1):
        s = self.s
        if s['all_active'] and self.clock()-self.all_started >= 5:
            self.off(); s['message'] = 'All-neutral check finished; outputs disabled'
        if s['armed'] and self.clock()-self.last_beat >= 1.5:
            self.off(); s['message'] = 'Control link timed out; outputs disabled'
        self.cycle_tick()
        tokens = cmd.split(); verb = tokens[0]
        s['ok'] = True
        try:
            if verb in ('hello', 'status'):
                pass
            elif verb == 'stop':
                self.off(); s['message'] = 'Outputs disabled'
            elif verb == 'beat':
                self.last_beat = self.clock()
            elif verb == 'select':
                self.off(); s['selected'] = integer(int(tokens[1]), 0, s['count']-1)
                s['current'] = s['target'] = s['joints'][s['selected']]['center']
                s['message'] = 'Joint selected; outputs disabled'
            elif verb == 'count':
                if s['armed'] or int(tokens[1]) not in (15, 18):
                    raise Rejected('Stop before changing installed legs.')
                s['count'] = int(tokens[1])
                if s['selected'] >= s['count']:
                    s['selected'] = 0
            elif verb in ('neutral_all', 'stand_hold'):
                standing = verb == 'stand_hold'
                if s['armed']:
                    raise Rejected('Stop active outputs before starting the all-neutral check.')
                if not all(j['flags'] & 3 == 3 for j in s['joints'][:s['count']]):
                    raise Rejected('Confirm identity and save center for every installed joint first.')
                if standing:
                    standing_ready(s)
                if not s['boards'][0] or (s['count'] == 18 and not s['boards'][1]):
                    raise Rejected('An installed servo board is missing.')
                s['current'] = s['target'] = s['joints'][s['selected']]['center']
                s.update(armed=True, all_active=not standing, stand_active=standing,
                         extended=False, off_confirmed=False)
                self.all_started = self.last_beat = self.clock()
                s['message'] = ('Standing neutral holding; Stop or lost control link releases all joints' if standing else
                                'All installed joints at saved centers; automatic release after five seconds')
            elif verb in ('supported_cycle', 'foot_cycle', 'step_cycle', 'supported_sequence', 'forward_preview', 'front_lift', 'repeat_walk', 'turn_preview', 'turn_floor', 'drive'):
                if s['armed']:
                    raise Rejected('Stop active outputs before the supported cycle.')
                if verb in ('supported_cycle', 'supported_sequence', 'forward_preview', 'front_lift') and len(tokens) != 1:
                    raise Rejected('Invalid supported-cycle command.')
                leg = -1; larger = False
                stepping = verb == 'step_cycle'; quick = False
                sequence = verb == 'supported_sequence'
                drive = verb == 'drive'
                repeat = verb == 'repeat_walk' or drive
                turning = verb in ('turn_preview', 'turn_floor')
                direction = 0; pace = 0; hold = False; repeats = 0; gait = 0
                if drive:
                    if (len(tokens) not in (5, 6) or tokens[1] not in ('-1','0','1','2','3','4') or
                            tokens[2] not in ('1','2','3','4','5') or
                            tokens[3] not in ('0','1','2','3') or tokens[4] not in ('0','1') or
                            (len(tokens) == 6 and tokens[5] not in ('0','1','2'))):
                        raise Rejected('Choose a direction, one to five cycles, and a supported pace.')
                    direction, repeats, pace, holding = map(int, tokens[1:5])
                    gait = int(tokens[5]) if len(tokens) == 6 else 0
                    hold = bool(holding)
                    self.cycle_waypoints = drive_plan(s, direction, repeats, pace, hold, gait)
                    turning = direction != 0
                if turning:
                    if not drive and (len(tokens) != 2 or tokens[1] not in ('1', '-1', '2', '3', '4')):
                        raise Rejected('Choose a maneuver direction.')
                    if verb == 'turn_floor' and not s['stand_supported']:
                        raise Rejected('Floor maneuver requires standing hold.')
                    if not drive:
                        direction = int(tokens[1])
                if repeat and not drive:
                    if len(tokens) != 2 or tokens[1] not in ('2','3','4','5'):
                        raise Rejected('Choose two to five cycles.')
                    if s['count'] != 18 or not s['repeat_supported'] or not s['stand_supported']:
                        raise Rejected('Repeated crawl needs six legs and updated firmware.')
                    repeats = int(tokens[1])
                forward = verb == 'forward_preview' or repeat or turning
                front_lift = verb == 'front_lift'
                if front_lift and not s['front_lift_supported']:
                    raise Rejected('Install the front-thigh check update first.')
                if forward and not s['forward_supported']:
                    raise Rejected('Install the forward-preview update first.')
                if sequence and not s['sequence_supported']:
                    raise Rejected('Install the supported-sequence update first.')
                if stepping:
                    if len(tokens) != 3 or not tokens[1].isdigit() or tokens[2] not in ('0', '1'):
                        raise Rejected('Invalid supported-step command.')
                    if not s['step_cycle_supported']:
                        raise Rejected('Install the supported-step update first.')
                    leg = integer(int(tokens[1]), 0, s['count']//3-1)
                    quick = tokens[2] == '1'
                if verb == 'foot_cycle':
                    if len(tokens) not in (2, 3) or not tokens[1].isdigit():
                        raise Rejected('Choose an installed leg.')
                    leg = integer(int(tokens[1]), 0, s['count']//3-1)
                    if len(tokens) == 3:
                        if tokens[2] not in ('0', '1'):
                            raise Rejected('Invalid one-leg profile.')
                        larger = tokens[2] == '1'
                if larger and not s['foot_cycle_large_supported']:
                    raise Rejected('Install the clearer-lift update first.')
                if stepping:
                    self.cycle_waypoints = step_plan(s, leg)
                if sequence:
                    self.cycle_waypoints = sequence_plan(s)
                if forward and not drive:
                    self.cycle_waypoints = turn_plan(s, direction) if turning else forward_plan(s)
                targets = front_lift_plan(s) if front_lift else self.cycle_waypoints[0] if sequence or forward else cycle_plan(s, leg, larger)
                if not s['boards'][0] or (s['count'] == 18 and not s['boards'][1]):
                    raise Rejected('An installed servo board is missing.')
                self.cycle_targets = targets
                self.cycle_started = self.last_beat = self.clock()
                self.forward_frame = 0
                self.forward_last = self.forward_phase_started = self.cycle_started
                if forward:
                    data = drive_data(s, direction, gait) if drive else turn_data(s, direction) if direction else forward_data(s)
                    self.repeat_resume, self.repeat_end = repeat_drive_bounds(data['frames'], pace, gait)
                s['current'] = s['target'] = s['joints'][s['selected']]['center']
                s.update(armed=True, moving=False, extended=False, off_confirmed=False,
                         cycle_active=True, cycle_phase='neutral', cycle_leg=leg, cycle_large=larger,
                         cycle_step=stepping, cycle_quick=quick, cycle_sequence=sequence, cycle_forward=forward,
                         cycle_turn=direction, turn_hold=bool(turning and hold) if drive else verb == 'turn_floor',
                         cycle_drive=drive, drive_pace=pace, drive_hold=hold, drive_gait=gait,
                         cycle_front_lift=front_lift, cycle_repeat=repeat, repeat_total=repeats, repeat_index=1 if repeat else 0)
                s['message'] = ('Directional drive started; finishes in standing hold' if drive and hold else
                                'Directional drive preview started; automatic release' if drive else
                                'Maneuver started; finishes in standing hold' if verb == 'turn_floor' else
                                'Supported turn preview started; automatic release' if turning else
                                'Repeated crawl started; finishes in standing hold until Stop' if repeat else
                                'Front thighs lift only; other joints hold neutral; automatic release' if front_lift else
                                'Forward preview started; body supported, feet clear; automatic release' if forward else
                                'Five-leg supported sequence started; feet clear; automatic release' if sequence else
                                'Supported step started; lift, swing, lower and return; automatic release' if stepping else
                                'Supported cycle started; neutral first, then slow bend and return' if leg < 0 else
                                'One-leg cycle started; other joints hold neutral; support body until release')
            elif verb == 'arm':
                if s['armed']:
                    raise Rejected('Joint is already active.')
                s['current'] = s['target'] = s['joints'][s['selected']]['center']
                s.update(armed=True, off_confirmed=False, extended=False)
                self.last_beat = self.clock()
                s['message'] = 'Selected joint active. Other channels disabled.'
            elif not s['armed']:
                raise Rejected('Start the selected joint first.')
            elif s['all_active']:
                raise Rejected('All-neutral check active; stop before individual calibration.')
            elif s['cycle_active']:
                raise Rejected('Supported cycle active; stop before calibration.')
            elif s['stand_active']:
                raise Rejected('Standing hold active; stop before calibration.')
            else:
                j = s['joints'][s['selected']]
                if verb == 'jog':
                    delta = int(tokens[1])
                    if delta not in (-5, -1, 1, 5):
                        raise Rejected('Invalid adjustment.')
                    target = s['current']+delta
                    lo, hi = ((APP_MIN, APP_MAX) if s['extended'] else (min(350, j['center']), max(400, j['center'])))
                    if j['flags'] & 4:
                        lo = max(lo, j['low'])
                    if j['flags'] & 8:
                        hi = min(hi, j['high'])
                    if not lo <= target <= hi:
                        raise Rejected('Calibration boundary reached; target unchanged.')
                    s['current'] = s['target'] = target
                elif verb == 'center':
                    s['current'] = s['target'] = j['center']
                elif verb == 'extended':
                    if tokens[1] == '0' and not min(350, j['center']) <= s['current'] <= max(400, j['center']):
                        raise Rejected('Return to center before narrowing the range.')
                    s['extended'] = tokens[1] == '1'
                elif verb == 'direction':
                    j['direction'] = integer(int(tokens[1]), -1, 1)
                elif verb == 'record':
                    field = tokens[1]
                    if field == 'center':
                        j['center'] = s['current']; j['flags'] = (j['flags'] | 2) & ~12
                    elif field == 'low' and s['current'] < j['center']:
                        j['low'] = s['current']; j['flags'] |= 4
                    elif field == 'high' and s['current'] > j['center']:
                        j['high'] = s['current']; j['flags'] |= 8
                    elif field == 'identity':
                        j['flags'] |= 1
                    elif field == 'clear_limits':
                        j['flags'] &= ~12
                    else:
                        raise Rejected('Lower endpoint must be below center; upper must be above.')
                else:
                    raise Rejected('Unknown command.')
                s['message'] = 'Demo adjustment saved locally.'
        except Rejected as e:
            s['ok'] = False; s['message'] = str(e)
        return copy.deepcopy(s)

    def close(self):
        self.off()


class Service:
    def __init__(self, data_dir, device_factory=SerialDevice):
        self.lock = threading.RLock()
        self.device = None
        self.device_factory = device_factory
        self.state = None
        self.mode = 'disconnected'
        self.error = ''
        self.epoch = 0
        self.ui_heartbeat = float('-inf')
        self.data_dir = Path(data_dir)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.install = dict(running=False, message='', success=False)
        self.export_path = ''
        self.floor_trial = False
        self.crawl_trial = False
        self.closing = threading.Event()

    def accept(self, result):
        validate_state(result)
        if self.state is None:
            validate_state(result, full=True)
            self.state = result
        else:
            self.state.update(result)
        if not self.state.get('cycle_sequence'):
            self.floor_trial = False
        if not self.state.get('cycle_forward'):
            self.crawl_trial = False
        if not result['ok']:
            raise Rejected(result.get('message', 'Command refused.'))
        return result

    def send(self, cmd):
        if not self.device:
            raise Rejected('Connect a controller or enter demo mode first.')
        try:
            result = self.device.request(cmd)
            return self.accept(result)
        except Rejected:
            raise
        except Exception as e:
            try:
                self.device.request(self.background_stop_command(), timeout=.3)
            except Exception:
                pass
            self.device.close(); self.device = None
            self.mode = 'lost'; self.epoch += 1
            if self.state:
                self.state['off_confirmed'] = False
            self.error = 'Connection lost. Outputs are unconfirmed; use Stop or disconnect the servo battery.'
            raise Rejected(self.error) from e

    def persist_snapshot(self):
        if not self.state:
            return
        name = 'demo-calibration.json' if self.mode == 'demo' else 'robot-calibration.json'
        payload = self.export()
        tmp = self.data_dir / (name+'.tmp')
        tmp.write_text(json.dumps(payload, indent=2)+'\n')
        os.replace(tmp, self.data_dir/name)

    def export(self):
        if not self.state:
            raise Rejected('Connect first to read a calibration table.')
        return dict(format='hexacal-export-v1', simulation=self.mode == 'demo',
                    pulse_frequency_hz=50, oscillator_hz_nominal=25000000,
                    angles_measured=False, calibration=copy.deepcopy(self.state),
                    mapping=[dict(id=i, leg=LEG_NAMES[i//3], role=ROLES[i%3],
                                  board='0x40' if i < 15 else '0x60',
                                  channel=i if i < 15 else i-15) for i in range(18)],
                    direction_positive_means=['hip forward', 'thigh raises leg', 'knee pulls foot inward'],
                    note='Direction is an observed sign, not a measured physical angle. Saved limits apply to this calibration firmware; other sketches do not inherit them.')

    def snapshot(self):
        with self.lock:
            return dict(mode=self.mode, state=copy.deepcopy(self.state), epoch=self.epoch,
                        error=self.error, install=copy.deepcopy(self.install),
                        floor_trial_supported=True,
                        floor_trial_active=bool(self.floor_trial and self.mode in ('hardware', 'demo') and
                                                self.state and self.state.get('cycle_sequence')),
                        crawl_trial_supported=True,
                        forward_six_version=FORWARD_SIX_DATA['version'],
                        turn_version=TURN_DATA['version'],
                        drive_version=DRIVE_VERSION, drive_profiles=drive_profiles(),
                        crawl_trial_active=bool(self.crawl_trial and self.mode in ('hardware', 'demo') and
                                                self.state and self.state.get('cycle_forward')),
                        export_path=self.export_path,
                        can_install=CLI.exists() and (WORKSPACE/'firmware/build/calibrator_app/HexapodCalibrator.ino.bin').exists())

    def stop(self):
        self.epoch += 1
        if self.device:
            return self.send('stop')

    def background_stop_command(self):
        # The firmware checks ownership when this command arrives. A cached
        # owner check alone could Stop a phone that just claimed the robot.
        if (self.state and self.state.get('drive_version', 0) >= 11 and
                self.state.get('hold_version') == 2 and self.state.get('phone_supported') is True):
            return 'usb_stop'
        # Older phone firmware cannot perform an atomic conditional stop.
        # Preserve known phone control; retain Stop for legacy USB sessions.
        return 'status' if self.state and self.state.get('control_owner') == 'phone' else 'stop'

    def background_stop(self):
        self.epoch += 1
        if self.device:
            return self.send(self.background_stop_command())

    def close_device(self):
        if self.device:
            try:
                self.background_stop()
            finally:
                if self.device:
                    self.device.close(); self.device = None
        self.state = None; self.mode = 'disconnected'; self.epoch += 1

    def action(self, p):
        with self.lock:
            action = p.get('action')
            if action == 'pulse':
                self.ui_heartbeat = time.monotonic(); return self.snapshot()
            if action in ('stop', 'background_stop'):
                result = self.stop() if action == 'stop' else self.background_stop()
                if (self.error == WATCHDOG_STOP_MESSAGE and result and result['ok'] and
                        result['off_confirmed'] and not result['armed'] and
                        not result['moving'] and not result['fault']):
                    self.error = ''
                return self.snapshot()
            if action == 'disconnect':
                self.close_device(); return self.snapshot()
            if self.install['running']:
                raise Rejected('Firmware installation is in progress.')
            if action == 'export_file':
                payload = self.export()
                folder = Path.home()/'Downloads'
                folder.mkdir(exist_ok=True)
                name = ('Hexa-demo-' if self.mode == 'demo' else 'Hexa-calibration-') + time.strftime('%Y%m%d-%H%M%S') + '.json'
                dest = folder/name
                dest.write_text(json.dumps(payload, indent=2)+'\n')
                self.export_path = str(dest)
                return self.snapshot()
            if action in ('demo', 'connect'):
                if self.device:
                    raise Rejected('Disconnect the current session first.')
                self.state = None; self.error = ''
                if action == 'demo':
                    saved = None
                    f = self.data_dir/'demo-calibration.json'
                    if f.exists():
                        try:
                            saved = json.loads(f.read_text())['calibration']
                        except (ValueError, KeyError):
                            pass
                    self.device = DemoDevice(saved)
                    self.mode = 'demo'
                else:
                    if p.get('power_off') is not True:
                        raise Rejected('Disconnect servo power before opening USB; it can reset the ESP32.')
                    if p.get('port') not in {p['path'] for p in ports()}:
                        raise Rejected('Choose an available USB serial port.')
                    try:
                        self.device = self.device_factory(p['port'])
                    except Exception as e:
                        self.mode = 'disconnected'
                        raise Rejected('Could not connect to the calibration firmware. Close Arduino Serial Monitor and install the companion firmware if needed. '+str(e)) from e
                    self.mode = 'hardware'
                self.accept(self.device.initial)
                self.epoch += 1; self.ui_heartbeat = time.monotonic()
                self.persist_snapshot()
                return self.snapshot()
            if action == 'install':
                if p.get('power_off') is not True:
                    raise Rejected('Disconnect the servo battery before installation.')
                port = p.get('port')
                if port not in {x['path'] for x in ports()}:
                    raise Rejected('Select the ESP32 USB port.')
                if not self.snapshot()['can_install']:
                    raise Rejected('The compiled firmware or Arduino uploader is missing.')
                self.close_device()
                self.install = dict(running=True, success=False, message='Uploading companion firmware. Keep servo power disconnected.')
                threading.Thread(target=self.upload, args=(port,), daemon=True).start()
                return self.snapshot()
            if type(p.get('epoch')) is not int or p['epoch'] != self.epoch:
                raise Rejected('That control belongs to an older session. Try again after the screen refreshes.')
            if not self.state or not self.device:
                raise Rejected('Connect first.')
            if self.state['fault']:
                raise Rejected('Controller reports a fault. Disconnect servo power and check the connection.')
            if action == 'select':
                jid = integer(p.get('id'), 0, self.state['count']-1)
                self.epoch += 1; self.send(f'select {jid}')
            elif action == 'arm':
                if self.mode == 'hardware' and p.get('supported') is not True:
                    raise Rejected('Support the robot and test leg before starting one servo.')
                if time.monotonic()-self.ui_heartbeat > 1.0:
                    raise Rejected('The app is not active; refresh it first.')
                self.send('arm')
                self.error = ''
            elif action in ('drive_preview', 'drive_floor'):
                direction = integer(p.get('direction'), -1, 4)
                cycles = integer(p.get('cycles'), 1, 5)
                pace = integer(p.get('pace'), 0, 3)
                gait = integer(p.get('gait', 0), 0, 2)
                hold = action == 'drive_floor'
                if hold:
                    if p.get('floor_checked') is not True or p.get('catch_ready') is not True:
                        raise Rejected('Confirm this direction passed on the floor, with feet on a level surface and a catch beneath the body.')
                    if (pace or gait) and p.get('pace_checked') is not True:
                        raise Rejected('Confirm the selected pace and gait passed its supported preview before a floor run.')
                elif p.get('supported') is not True or cycles != 1:
                    raise Rejected('The supported preview is one cycle, with body and all feet supported clear of the floor.')
                if (self.state['armed'] or self.state['moving'] or self.state['all_active'] or
                        self.state['cycle_active'] or self.state['stand_active'] or not self.state['off_confirmed']):
                    raise Rejected('Stop active outputs before starting a drive.')
                if time.monotonic()-self.ui_heartbeat > 1.0:
                    raise Rejected('The app is not active; refresh it first.')
                drive_plan(self.state, direction, cycles, pace, hold, gait)
                self.send(f'drive {direction} {cycles} {pace} {int(hold)} {gait}')
                self.floor_trial = self.crawl_trial = False
                self.error = ''
            elif action in ('neutral_all', 'supported_cycle', 'stand_hold', 'foot_cycle', 'step_cycle', 'supported_sequence', 'floor_trial', 'forward_preview', 'crawl_trial', 'front_lift', 'repeat_walk', 'turn_preview', 'turn_floor'):
                capability = {'neutral_all':'neutral_all_supported', 'supported_cycle':'cycle_supported',
                              'stand_hold':'stand_supported', 'foot_cycle':'foot_cycle_supported',
                              'step_cycle':'step_cycle_supported', 'supported_sequence':'sequence_supported',
                              'floor_trial':'sequence_supported', 'forward_preview':'forward_supported',
                              'crawl_trial':'forward_supported', 'front_lift':'front_lift_supported', 'repeat_walk':'repeat_supported',
                              'turn_preview':'turn_supported', 'turn_floor':'turn_supported'}[action]
                if not self.state.get(capability):
                    raise Rejected('Install the updated companion firmware for this check.')
                if action == 'floor_trial':
                    if p.get('steps_checked') is not True or p.get('catch_ready') is not True:
                        raise Rejected('Confirm all five individual loaded steps passed, feet on a level surface, catch directly beneath the body and hands clear.')
                elif action == 'repeat_walk':
                    if p.get('floor_checked') is not True or p.get('catch_ready') is not True:
                        raise Rejected('Confirm the floor crawl passed, feet on a level surface, catch beneath the body and hands clear.')
                    if self.state['count'] != 18 or not self.state.get('stand_supported'):
                        raise Rejected('Repeated crawl requires six calibrated legs and standing-hold firmware.')
                    repeats = integer(p.get('cycles'), 2, 5)
                elif action == 'turn_floor':
                    if p.get('preview_checked') is not True or p.get('catch_ready') is not True:
                        raise Rejected('Confirm this direction passed the supported preview, feet on a level surface and catch beneath the body.')
                    if not self.state.get('stand_supported'):
                        raise Rejected('Floor maneuver requires standing hold.')
                elif action == 'crawl_trial':
                    if p.get('preview_checked') is not True or p.get('catch_ready') is not True:
                        raise Rejected('Confirm the matching supported crawl passed smoothly, feet on a level surface, catch directly beneath the body and hands clear.')
                elif self.mode == 'hardware' and p.get('supported') is not True:
                    raise Rejected('Support the body and all legs; keep hands clear before starting.')
                if time.monotonic()-self.ui_heartbeat > 1.0:
                    raise Rejected('The app is not active; refresh it first.')
                if action == 'supported_cycle':
                    cycle_plan(self.state)
                if action == 'front_lift':
                    front_lift_plan(self.state)
                if action in ('forward_preview', 'crawl_trial', 'repeat_walk'):
                    forward_plan(self.state)
                if action in ('turn_preview', 'turn_floor'):
                    direction = integer(p.get('direction'), -1, 4)
                    turn_plan(self.state, direction)
                if action in ('supported_sequence', 'floor_trial'):
                    sequence_plan(self.state)
                if action == 'stand_hold':
                    standing_ready(self.state)
                # Same bounded, single sequence already checked unloaded. This is an
                # explicitly acknowledged floor trial, not a balance-controlled gait.
                command = 'supported_sequence' if action == 'floor_trial' else action
                if action == 'crawl_trial':
                    command = 'forward_preview'
                if action == 'repeat_walk':
                    command = f'repeat_walk {repeats}'
                if action in ('turn_preview', 'turn_floor'):
                    command = f'{action} {direction}'
                if action == 'step_cycle':
                    leg = integer(p.get('leg'), 0, self.state['count']//3-1)
                    quick = p.get('quick', True)
                    if type(quick) is not bool:
                        raise Rejected('Invalid supported-step pace.')
                    step_plan(self.state, leg)
                    command = f'step_cycle {leg} {int(quick)}'
                if action == 'foot_cycle':
                    leg = integer(p.get('leg'), 0, self.state['count']//3-1)
                    larger = p.get('larger', False)
                    if type(larger) is not bool:
                        raise Rejected('Invalid one-leg profile.')
                    if larger and not self.state.get('foot_cycle_large_supported'):
                        raise Rejected('Install the clearer-lift update with servo power disconnected.')
                    cycle_plan(self.state, leg, larger)
                    command = f'foot_cycle {leg}' + (' 1' if larger else '')
                self.send(command)
                self.floor_trial = action == 'floor_trial'
                self.crawl_trial = action == 'crawl_trial'
                self.error = ''
            elif action == 'jog':
                delta = integer(p.get('delta'), -5, 5)
                if delta not in (-5, -1, 1, 5):
                    raise Rejected('Choose a fine or normal step.')
                self.send(f'jog {delta}')
            elif action == 'center':
                self.send('center')
            elif action == 'record':
                what = p.get('what')
                if what not in ('center', 'low', 'high', 'identity', 'clear_limits'):
                    raise Rejected('Invalid calibration field.')
                self.send(f'record {what}'); self.persist_snapshot()
            elif action == 'direction':
                self.send(f'direction {integer(p.get("value"), -1, 1)}'); self.persist_snapshot()
            elif action == 'extended':
                if type(p.get('value')) is not bool:
                    raise Rejected('Choose on or off.')
                self.send('extended '+('1' if p['value'] else '0'))
            elif action == 'count':
                count = p.get('value')
                if count not in (15, 18):
                    raise Rejected('Choose five or six legs.')
                self.epoch += 1; self.send(f'count {count}'); self.persist_snapshot()
            else:
                raise Rejected('Unknown action.')
            return self.snapshot()

    def upload(self, port):
        cmd = [str(CLI), 'upload', '--fqbn', 'esp32:esp32:esp32', '--port', port,
               '--input-dir', str(WORKSPACE/'firmware/build/calibrator_app'),
               '--upload-property', 'upload.speed=115200', str(WORKSPACE/'firmware/HexapodCalibrator')]
        try:
            result = subprocess.run(cmd, capture_output=True, text=True, timeout=100)
            log = result.stdout+'\n'+result.stderr
            (self.data_dir/'firmware-install.log').write_text(log)
            success = result.returncode == 0 and 'Hash of data verified' in log
            message = ('Firmware installed. Keep servo power off and click Connect.' if success else
                       'Upload failed. Keep servo power off; close Arduino Serial Monitor and check the USB cable.')
        except Exception as e:
            success=False; message='Upload failed: '+str(e)
        with self.lock:
            self.install=dict(running=False, success=success, message=message)

    def tick(self):
        with self.lock:
            if not self.device:
                return
            try:
                if self.state and self.state.get('control_owner') == 'phone':
                    # The phone owns its heartbeat and motion watchdog. USB is
                    # only an observer, regardless of desktop page visibility.
                    self.send('status')
                elif self.state and self.state['armed']:
                    if time.monotonic()-self.ui_heartbeat > 1.3:
                        result = self.background_stop()
                        if result and result.get('control_owner') != 'phone':
                            self.error = WATCHDOG_STOP_MESSAGE
                    else:
                        self.send('beat')
                else:
                    self.send('status')
            except Rejected as e:
                self.error=str(e)

    def monitor(self):
        while True:
            # The simulated controller runs here rather than in an ESP32 loop.
            # Poll at a divisor of all 50/40/20 ms motion intervals so its
            # single-advance scheduler does not depend on slow UI/USB polling.
            # Real hardware retains its existing communications cadence.
            with self.lock:
                interval = .01 if isinstance(self.device, DemoDevice) else .35
            if self.closing.wait(interval):
                return
            self.tick()


def make_handler(service, token, web_root):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def respond(self, code, body, mime='application/json'):
            raw = json.dumps(body).encode() if mime == 'application/json' else body
            self.send_response(code)
            self.send_header('Content-Type', mime)
            self.send_header('Content-Length', str(len(raw)))
            self.send_header('Cache-Control', 'no-store')
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.send_header('Content-Security-Policy', "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'")
            self.end_headers(); self.wfile.write(raw)

        def trusted_host(self):
            return self.headers.get('Host') == f'127.0.0.1:{self.server.server_port}'

        def authorized(self):
            origin = self.headers.get('Origin')
            return self.trusted_host() and (origin is None or origin == f'http://127.0.0.1:{self.server.server_port}') and secrets.compare_digest(self.headers.get('X-Hexa-Key', ''), token)

        def do_GET(self):
            if not self.trusted_host():
                return self.respond(403, {'error':'Invalid host'})
            if self.path.startswith('/api/'):
                if not self.authorized():
                    return self.respond(403, {'error':'Unauthorized'})
                if self.path == '/api/state':
                    return self.respond(200, service.snapshot())
                if self.path == '/api/ports':
                    return self.respond(200, ports())
                if self.path == '/api/export':
                    try:
                        with service.lock:
                            return self.respond(200, service.export())
                    except Rejected as e:
                        return self.respond(409, {'error':str(e)})
                return self.respond(404, {'error':'Not found'})
            assets = {'/':('index.html','text/html; charset=utf-8'), '/app.js':('app.js','text/javascript; charset=utf-8'), '/style.css':('style.css','text/css; charset=utf-8')}
            if self.path not in assets:
                return self.respond(404, {'error':'Not found'})
            file, mime = assets[self.path]
            raw=(web_root/file).read_bytes()
            if file=='index.html':
                raw=raw.replace(b'__HEXA_TOKEN__',token.encode())
            self.respond(200, raw, mime)

        def do_POST(self):
            if self.path!='/api/action' or not self.authorized():
                return self.respond(403, {'error':'Unauthorized'})
            try:
                length=int(self.headers.get('Content-Length','0'))
                if not 0<length<=4096:
                    raise Rejected('Invalid request size.')
                p=json.loads(self.rfile.read(length))
                if not isinstance(p,dict):
                    raise Rejected('Invalid request.')
                return self.respond(200, service.action(p))
            except (Rejected, ValueError, KeyError, TypeError) as e:
                return self.respond(409, dict(error=str(e), snapshot=service.snapshot()))
            except Exception:
                return self.respond(500, dict(error='Operation failed. Use Stop and check the connection.',snapshot=service.snapshot()))
    return Handler


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--port',type=int,default=0)
    parser.add_argument('--data-dir',type=Path,default=Path.home()/'Library/Application Support/Hexa Calibrate')
    args=parser.parse_args()
    service=Service(args.data_dir)
    token=secrets.token_hex(32)
    server=ThreadingHTTPServer(('127.0.0.1',args.port),make_handler(service,token,ROOT/'web'))
    threading.Thread(target=service.monitor,daemon=True).start()
    def shutdown(signum=None, frame=None):
        service.closing.set()
        with service.lock:
            try:
                service.close_device()
            except Exception:
                pass
        threading.Thread(target=server.shutdown,daemon=True).start()
    signal.signal(signal.SIGTERM,shutdown); signal.signal(signal.SIGINT,shutdown)
    ready=dict(url=f'http://127.0.0.1:{server.server_port}')
    (args.data_dir/'session.json').write_text(json.dumps(ready))
    print(json.dumps(ready),flush=True)
    try:
        server.serve_forever(poll_interval=.2)
    finally:
        service.closing.set(); server.server_close()


if __name__=='__main__':
    main()
