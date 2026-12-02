# Firmware

`HexapodCalibrator/` is the current ESP32 sketch: drive protocol **12**, held-control
protocol **2**, gesture protocol **1**, and gesture-pose version **2**. It contains
calibration, paired walking in six directions, phone control, Hello, and Crouch.
See [software setup](../docs/software.md) for dependencies and build instructions.

The source never automatically starts motion on boot. Joint centers, limits,
directions, and completion flags are stored in ESP32 nonvolatile preferences;
the numeric regression fixtures in this repository are not flashed as calibration.
Runtime checks validate every planned pulse against the controller's saved limits.
Stop disables PCA9685 PWM signals, not battery power.

`planning/` generates deterministic trajectory headers and matching desktop JSON.
`tests/` retains host checks for earlier centering/commissioning helpers.
`HexapodCenter/` and `HexapodDiagnostic/` are **historical commissioning sketches**,
retained to explain the development and support those legacy tests. The current
phone and desktop apps require `HexapodCalibrator`, not those older sketches.

No compiled binaries, board credentials, raw device logs, or local SDK are tracked.
