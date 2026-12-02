"""Provisional geometry model used by the supported crawl-preview generator.

Uses R3 CAD lengths and a provisional horizontal-thigh / vertical-tibia neutral.
It assumes a level floor, nonslipping feet and center of mass at body origin.
The preview applies saved joint directions; angle-to-pulse slopes and mass
distribution remain unmeasured. This module itself performs no hardware I/O.
"""
import json
import math
from pathlib import Path

LEGS = ('RF', 'RM', 'RR', 'LF', 'LR')  # LM deliberately absent
YAW = dict(zip(LEGS, map(math.radians, (-45, -90, -135, 45, 135))))
SIX_LEGS = LEGS + ('LM',)
YAW['LM'] = math.pi/2
RADIUS, COXA, FEMUR, TIBIA = 65.0, 22.0, 50.0, 70.0


def cross(a, b, p):
    return (b[0]-a[0])*(p[1]-a[1]) - (b[1]-a[1])*(p[0]-a[0])


def hull(points):
    points = sorted(set(tuple(p[:2]) for p in points))
    if len(points) < 3:
        raise ValueError('Need at least three distinct contacts')
    lower, upper = [], []
    for chain, ordered in ((lower, points), (upper, reversed(points))):
        for p in ordered:
            while len(chain) >= 2 and cross(chain[-2], chain[-1], p) <= 0:
                chain.pop()
            chain.append(p)
    polygon = lower[:-1] + upper[:-1]
    if len(polygon) < 3:
        raise ValueError('Degenerate support polygon')
    return polygon


def margin(point, contacts):
    poly = hull(contacts)
    return min(cross(a, b, point) / math.hypot(b[0]-a[0], b[1]-a[1])
               for a, b in zip(poly, poly[1:]+poly[:1]))


def hip(leg):
    a = YAW[leg]
    return RADIUS*math.cos(a), RADIUS*math.sin(a)


def fk(leg, angles):
    """Hip-relative yaw; thigh angle positive DOWN; relative knee flexion."""
    yaw, thigh, knee = angles
    radial = COXA + FEMUR*math.cos(thigh) + TIBIA*math.cos(thigh+knee)
    down = FEMUR*math.sin(thigh) + TIBIA*math.sin(thigh+knee)
    hx, hy = hip(leg)
    return hx+radial*math.cos(YAW[leg]+yaw), hy+radial*math.sin(YAW[leg]+yaw), -down


def ik(leg, foot, body):
    hx, hy = hip(leg)
    dx, dy = foot[0]-body[0]-hx, foot[1]-body[1]-hy
    down = body[2]-foot[2]
    radial = math.hypot(dx, dy)-COXA
    cosine = (radial**2+down**2-FEMUR**2-TIBIA**2)/(2*FEMUR*TIBIA)
    if not all(math.isfinite(v) for v in (*foot, *body)) or radial <= 0 or not -1 <= cosine <= 1:
        raise ValueError('Unreachable foot target')
    knee = math.acos(cosine)
    thigh = math.atan2(down, radial)-math.atan2(TIBIA*math.sin(knee), FEMUR+TIBIA*math.cos(knee))
    yaw = math.atan2(math.sin(math.atan2(dy, dx)-YAW[leg]), math.cos(math.atan2(dy, dx)-YAW[leg]))
    return yaw, thigh, knee


def nearest_supported_body(current, contacts, required_margin):
    # Small bounded grid search; no unbounded shift to repair an unstable target.
    candidates = ((current[0]+x, current[1]+y, current[2])
                  for x in range(-20, 21) for y in range(-20, 21))
    valid = [p for p in candidates if margin(p, contacts) >= required_margin]
    if not valid:
        raise ValueError('No support shift within 20 mm per axis')
    return min(valid, key=lambda p: (p[0]-current[0])**2+(p[1]-current[1])**2)


def lerp(a, b, t):
    return tuple(x+(y-x)*t for x, y in zip(a, b))


def build_cycle(stride=6.0, clearance=8.0, balance_margin=12.0, smooth=False, six=False,
                outset=0.0, front_lift_degrees=None):
    if not (0 < stride <= (35 if six else 10) and 0 < clearance <= (20 if six else 10) and
            8 <= balance_margin <= 18 and 0 <= outset <= (20 if six else 0)):
        raise ValueError('Offline commissioning envelope exceeded')
    if front_lift_degrees is not None and not (six and 0 < front_lift_degrees <= 28):
        raise ValueError('Front lift exceeds the checked commissioning command')
    legs = SIX_LEGS if six else LEGS
    order = ('RF', 'LR', 'RM', 'LF', 'RR', 'LM') if six else ('RM', 'LF', 'RR', 'RF', 'LR')
    body = (0.0, 0.0, TIBIA)
    feet = {leg: (*fk(leg, (0, 0, math.pi/2))[:2], 0.0) for leg in legs}
    initial = dict(feet)
    frames = []

    def fraction(sample):
        t = sample/20
        return t*t*(3-2*t) if smooth else t

    def append(phase, swing=None):
        contacts = [feet[leg] for leg in legs if leg != swing]
        support_margin = margin(body, contacts)
        if support_margin < balance_margin-1e-8:
            raise ValueError('Modeled center of mass outside support margin')
        angles = {leg: ik(leg, feet[leg], body) for leg in legs}
        frames.append(dict(phase=phase, swing=swing, body=body, feet=dict(feet),
                           support_margin_mm=support_margin,
                           angles_degrees={leg: list(map(math.degrees, a)) for leg, a in angles.items()}))

    append('start')
    for leg in order:
        contacts = [feet[name] for name in legs if name != leg]
        shifted = nearest_supported_body(body, contacts, balance_margin)
        start = body
        # Six-leg stance can already have the required support margin. Holding
        # that identical pose for 20 samples introduced a pause before every leg.
        # Preserve meaningful shifts and the checked five-leg sequence exactly.
        if not six or math.dist(start, shifted) > 1e-9:
            for sample in range(1, 21):
                body = lerp(start, shifted, fraction(sample))
                append('weight shift')  # Every planted foot remains world-fixed.
        start_foot = feet[leg]
        front_reference = front_lift_degrees is not None and leg in ('RF', 'LF')
        leg_outset, leg_clearance = outset, clearance
        if front_reference:
            # Match the checked thigh-only lift (70 ticks at the provisional
            # 2.5 ticks/degree slope). Its distances remain model predictions.
            angle = math.radians(front_lift_degrees)
            leg_outset = FEMUR*math.cos(angle) + TIBIA*math.sin(angle) - FEMUR
            leg_clearance = TIBIA + FEMUR*math.sin(angle) - TIBIA*math.cos(angle)
        # The airborne outward arc makes room for lift without requiring deeper
        # knee flexion. It returns to the original lateral position at touchdown.
        outward = (leg_outset*math.cos(YAW[leg]), leg_outset*math.sin(YAW[leg]))
        for phase, end in (
            ('lift', (start_foot[0]+outward[0], start_foot[1]+outward[1], leg_clearance)),
            ('swing', (start_foot[0]+stride+outward[0], start_foot[1]+outward[1], leg_clearance)),
            ('place', (start_foot[0]+stride, start_foot[1], 0.0))):
            origin = feet[leg]
            if front_reference and phase == 'lift':
                # Joint-space lift keeps the front knee at neutral throughout,
                # rather than flexing it along a straight Cartesian chord.
                start_angles, end_angles = ik(leg, origin, body), ik(leg, end, body)
            for sample in range(1, 21):
                if front_reference and phase == 'lift':
                    local = fk(leg, lerp(start_angles, end_angles, fraction(sample)))
                    feet[leg] = tuple(a+b for a,b in zip(local, body))
                else:
                    feet[leg] = lerp(origin, end, fraction(sample))
                append(phase, leg)
        append('all feet down')
    origin, end = body, (stride, 0.0, TIBIA)
    for sample in range(1, 21):
        body = lerp(origin, end, fraction(sample))
        append('body advance')
    return dict(status='OFFLINE MODEL ONLY — NOT READY FOR MOTOR EXECUTION',
                assumptions=['CAD dimensions, not measured joint angles',
                             'center of mass at body origin', 'level floor with nonslipping foot contacts',
                             'no torque, collision, compliance or actuator model'],
                missing=['hip directions', 'joint angle-to-pulse calibration',
                         'measured center of mass / stance', 'physical foot lift and weight-shift checks'],
                legs=legs, stride_mm=stride, clearance_mm=clearance, outset_mm=outset,
                balance_margin_mm=balance_margin, initial_feet=initial, frames=frames)


if __name__ == '__main__':
    report = build_cycle()
    dest = Path(__file__).with_name('five_leg_geometry_study.json')
    dest.write_text(json.dumps(report, indent=2)+'\n')
    print('Offline five-leg geometry study:', len(report['frames']), 'samples; no motor commands generated.')
