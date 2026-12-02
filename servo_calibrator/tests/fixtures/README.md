# Offline regression fixtures

These files make the checked motion generation and host tests reproducible without
publishing device sessions or requiring a connected robot.

- `calibration-planning.json`, `calibration-v1.json`, `calibration-overlap.json`, and
  `calibration-gestures.json` contain the original V1 robot's numeric joint settings
  used for the relevant regression checks: identity index, center, low/high pulse
  endpoints, observed direction, and completion flags. Other session/device data
  was removed. The planning fixture preserves the wrapper expected by its generator.
- `coordinated-before-timing.json` and `coordinated-before-maneuvers.json` freeze
  earlier generated trajectories for assertions that unrelated movements remain
  unchanged after a targeted update.
- `gesture-pose-v1.json` freezes the first generated height path for comparison
  with the later raised-Hello revision. Its geometric figures are model values.

**These are reference test inputs, not calibration defaults for another robot.**
Servo installation and horn alignment differ. Calibrate each installed joint on
your own hardware; the controller checks its own saved settings before motion.
The files do not contain Wi-Fi passwords, control tokens, USB identifiers, or
raw serial logs. Tests use dummy tokens only.
