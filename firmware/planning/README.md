# Offline movement planning

The current phone controller uses `generate_coordinated_preview.py`: six legs move
as three simultaneous pairs (RF + LR, LF + RR, RM + LM), with plans for forward,
backward, both turns, and both sidesteps. Releasing a direction freezes body advance,
lands airborne feet, and recovers the pairs to neutral standing. The firmware runs
bounded interpolation and also validates the live controller calibration.

`generate_gesture_poses.py` provides the bounded body-height path and raised
left-front Hello geometry. All scripts here run offline and do not access USB.

The model assumes 65 mm hip radius, 22/50/70 mm coxa/femur/tibia links,
2.5 PCA9685 ticks per degree, neutral horizontal thighs/vertical lower legs,
a level floor, nonslipping feet, and a centered mass. These are provisional
assumptions, not measured physical guarantees. Pulse limits alone do not prove
collision clearance, motor torque, or dynamic balance.

Current model targets: 60 mm forward, 10 mm backward, 15 mm sidestep, and 20-degree
turns per paired cycle. Body-height gesture uses a 70–95 mm modeled hip-plane
height. These values describe generated geometry; they are not measured travel
or the robot's maximum capability.

From the repository root, regenerate only after reviewing the intended source:

```sh
python3 firmware/planning/generate_forward_preview.py
python3 firmware/planning/generate_overlap_forward_preview.py
python3 firmware/planning/generate_turn_preview.py
python3 firmware/planning/generate_coordinated_preview.py
python3 firmware/planning/generate_gesture_poses.py
python3 scripts/build_phone_assets.py
```

The current coordinated and gesture generators use the sanitized, robot-specific
regression fixtures in `servo_calibrator/tests/fixtures/`; see that directory's
README. They reject invalid targets rather than changing any saved endpoints.
The generated pulse-offset headers are included, so compiling the sketch does not
require regenerating trajectories or possessing Sulav's connected robot.

The earlier single-foot and partial-overlap generators remain for desktop legacy
modes and regression tests. Selecting a legacy mode is different from the paired
phone gait. `five_leg_plan.py` retains the early five-leg geometry study.

Run the host suite described in [software setup](../../docs/software.md).
Its generated-file comparisons catch drift between the firmware and desktop app.
The static support-polygon concept is described in
[Modeling and Control of Legged Robots](https://groups.csail.mit.edu/robotics-center/public_papers/Wieber15.pdf).
