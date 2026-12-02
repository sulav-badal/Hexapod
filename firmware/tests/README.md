# Firmware checks

`calibration_test.cpp` checks saved-state integrity, rejecting incomplete automatic-startup calibration, out-of-range pulses, corrupted/version-mismatched storage, and duplicate channel assignments. Run with both 15 and 18 active servos:

```sh
clang++ -std=c++17 -Wall -Wextra -Werror calibration_test.cpp -o host_test
./host_test
clang++ -std=c++17 -Wall -Wextra -Werror -DHEXAPOD_ACTIVE_SERVOS=18 calibration_test.cpp -o host_test_18
./host_test_18
```

Current build commands and host-validation scope are documented in [software setup](../../docs/software.md). Raw board boot/serial logs are kept outside the public repository. These host checks do not simulate motor loads, power faults, I2C timing or physical joint travel.

`timed_left_test.cpp` checks the six-channel activation sequence, the shared five-second hold, cancellation during every stage, restart, delayed loops, and timer rollover. Compile and run it with the same native compiler flags above. It does not exercise the actual I2C hardware.

`simultaneous_neutral_test.cpp` checks the single-transaction CH0–14 payload,
preservation of individual trims, exclusion of CH15, rejection of missing or
corrupt calibration and out-of-range pulses, refusal of an eighteen-servo build,
and the five-second timeout/cancellation/restart across timer rollover. Run both
15- and 18-servo variants using the native flags above. Actual burst readback and
shutdown must also be checked on the ESP32 with servo power disconnected before
the first powered run.

`slow_pose_test.cpp` exercises the known-start gate, mixed-direction transitions,
unchanged channels, pulse bounds, one-tick update limit, missed-loop behavior,
pause/restart/clear, timer rollover, candidate-frame validation and calibration
preservation. It requires the 15-servo configuration. On-device tests with servo
power disconnected additionally check serial command guards, frame readback,
continuous holding, temporary crouch state, stop behavior and Test One regression.

The slow-pose suite also checks that expanded limits require a known stationary
pose, never widen hip or saved-neutral limits, reject out-of-range frames before
writing bytes, retain the one-tick slew limit across the wider range, and clear
on stop/reseed. Larger nudge deltas are opt-in only. These tests do not establish
mechanical clearance or actual motor response under load.

`five_leg_checks_test.cpp` tests the supported hip probe: all five hip-only
targets, preservation of upper/knee trims and saved calibration, neutral-start
precondition, atomic rejection when any hip target is invalid, and refusal of
the eighteen-servo configuration. Run 15- and 18-servo builds. The fifteen-servo
test also exercises gradual movement and state clearing.

`five_leg_plan_test.py` tests the separate offline crawl geometry study. It checks
forward/inverse kinematics, the need to shift the modeled center of mass before
lifting either remaining left foot, world-fixed stance contacts, one swinging
foot at most, per-sample modeled support margin, and rejection of invalid or
unreachable geometry. These checks do not validate physical balance or motor
commands. The study cannot send hardware commands.
