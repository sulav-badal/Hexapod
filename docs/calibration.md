# Calibration and first movement

Every physical build needs its own calibration. Servo horn alignment, mounting orientation, and printed tolerances affect the usable pose and range. A firmware update or a published example table is not a substitute for checking the assembled robot.

## What is saved

The desktop app records these values for each installed joint:

- **Identity:** the selected channel operates the named physical joint.
- **Center:** the pulse corresponding to the chosen neutral stance.
- **Direction:** the physical effect of increasing the pulse.
- **Lower and higher limits:** the usable pulse endpoints observed on this assembly.

The current table is stored in ESP32 nonvolatile storage under `hexacalapp`. The firmware validates its checksum and fields when loading it. It can import earlier centers from `hexacenter1` without rewriting that older namespace. It does not intentionally start movement at boot, even when an old configuration requested automatic movement.

Displayed ticks are **commanded PWM pulse counts**, not measured shaft angles. The PCA9685's configured 50 Hz output does not mean the controller knows where a servo has physically arrived. Readback of a PWM register confirms a command, not a moving joint or adequate torque.

## Prepare and identify the joints

1. Follow [software setup](software.md). Support the body and the joint being checked, with the feet clear.
2. Disconnect the servo battery/UBEC while connecting USB or installing firmware; opening USB may reset the ESP32.
3. Connect through the desktop app and confirm both boards are detected, outputs are off, and no fault is reported.
4. For a complete robot, select and save **six legs / 18 servos**. Fresh defaults retain the project's earlier five-leg configuration; the sixth leg is not enabled merely by plugging it in.
5. Reconnect the regulated servo supply with hands clear. Select one leg and one joint, then use **Start this servo**. Initial engagement can be quick because the present unpowered shaft angle is unknown.
6. Jog by one tick initially. Confirm the physical joint matches the selection before recording its identity. If it does not, stop, disconnect power, and correct the wiring or mapping.

## Record neutral, direction, and limits

1. Adjust the joint to its intended neutral position and choose **Save as center**. Provide usable travel on both sides; a center at a software endpoint leaves no movement margin in that direction.
2. Make a small positive jog and select what actually happened:

   | Joint | Positive-direction observation |
   |---|---|
   | Hip | Toward the front or toward the rear |
   | Thigh | Upward or downward |
   | Knee | Foot inward toward the body or outward away from it |

   This records an observed sign; it does not reverse the `+` and `−` jog buttons. Mirrored legs may need opposite signs. Watch the whole leg and the foot, not only the servo case.
3. Jog toward a lower pulse until reaching a conservative clear endpoint, then choose **Save lower**. Return to center and repeat with **Save higher**.
4. Use **Allow wider movement · 150–500 ticks** only when the smaller commissioning window prevents completing that check. Those values are software caps, not universally safe mechanical limits. Existing recorded limits still apply.
5. Stop before changing joints. Repeat for all 18 joints.

Saving a new center clears the lower/higher verification flags, because old endpoints need checking against the new reference. **Clear recorded limits** is an explicit recalibration action; widening limits is not a remedy for contact, load-induced sticking, or a poorly aligned horn. Disconnect servo power before removing or reseating a horn.

## Validate the complete stance

First run the brief all-neutral check while supported. Then check combined bending, individual steps, and standing hold. Verify every foot clears adjacent parts and wires throughout the move. Static per-joint limits alone do not establish collision-free combinations.

Walking and gestures require a complete calibration and a successful target preflight. The current motion tables and recovery paths are checked against the saved limits with a five-tick inset. An invalid plan is rejected rather than silently clipped. Different assemblies may need mechanical changes or new trajectories to fit those checks.

After supported checks, try one short floor movement on a level surface with a catch immediately below the body. Recheck physical direction and foot clearance under load before repeating cycles. See [testing](testing.md) for what this project has and has not established.

## Backups and control behavior

Use the desktop export action to save a calibration JSON file. The export identifies real versus demo state and includes joint mapping and direction conventions. Keep a backup before a firmware update, then compare installed-joint count, centers, directions, limits, and verification flags afterward. An exported file is a record; this guide does not assume a one-click restore feature. Erasing ESP32 flash can remove saved calibration.

The phone app does not edit calibration. Disconnect desktop serial control before taking phone control. Releasing a held direction requests a controlled return to neutral followed by standing hold. **Stop** disables servo signals and can let the body fall; support the body first. Connection loss or expiration of the control heartbeat can also release the joints. “Outputs off” does not mean battery power has been disconnected.
