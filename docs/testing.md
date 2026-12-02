# Testing, results, and limits

**Status: December 1, 2026.** HexaBot V1 is a working personal prototype. Sulav reported successful operation of the final walking controls and gestures after iterative calibration and physical testing. This page distinguishes those observations from software checks and geometric predictions.

## Evidence categories

| Evidence | What it establishes | What it does not establish |
|---|---|---|
| Host software tests | Command validation, motion-state transitions, ownership, timeout/release handling, and generated-data consistency within the tested cases | Real balance, torque, grip, or servo tracking |
| Firmware compilation | The selected source builds for the configured ESP32 target | That a particular robot is running it or moving correctly |
| PCA9685 detection and register readback | Board communication and programmed register state | Servo wiring identity, physical joint angle, or available power under load |
| Supported physical preview | The owner can observe direction, paired movement, and clearance without body weight on the feet | Floor traction or load-bearing behavior |
| Owner-observed floor tests | The assembled robot moved and remained balanced in the reported trials | Instrumented distance, speed, payload, endurance, or performance on other surfaces |

The reproducible software commands and current package validation belong in [software setup](software.md). Test counts in historical reports describe earlier snapshots and should not be combined into a cumulative reliability claim.

## Observed project milestones

| Capability | Recorded physical outcome |
|---|---|
| Joint calibration and neutral stance | All 18 joints were calibrated after the left-middle leg was added; the owner confirmed a stable six-leg stance |
| Forward walking | Single and repeated floor cycles moved forward and stayed balanced after direction and clearance corrections |
| Paired gait | The owner confirmed RF + LR, LF + RR, and RM + LM moved together; later floor trials reported forward progress, balance, and feet clear |
| Turning, backward movement, and sidesteps | The owner reported the floor checks passed; stronger steering was subsequently judged satisfactory |
| Longer forward stride and faster commands | The owner reported the longer-stride repeated tests and later refinements worked; no measured travel or top speed is published |
| Phone control | The final hold-to-move controls were reported working; release returns to standing instead of requiring another five-cycle command |
| Hello and Crouch | The owner approved the revised raised left-front wave and repeated up/down body movement after testing |

These are qualitative owner reports from this build. Earlier photos and video frames illustrate assembly and testing stages; they are not necessarily recordings of the final firmware revision. A new assembly must repeat its own physical checks.

## Current gait and targets

The phone uses coordinated **pairs**, not an alternating tripod gait. The pairs are right-front + left-rear, left-front + right-rear, then right-middle + left-middle. Two feet lift and swing together while four remain in the modeled support set. Forward walking advances the body through the sequence; turns and translations in the other directions retain a planted body-push phase. Removing intentional inter-cycle waits does not remove the lift, swing, placement, and recovery phases.

| Motion | Current planned quantity | Interpretation |
|---|---:|---|
| Forward | 60 mm per cycle | Geometric travel target, not a measured distance |
| Turn left/right | ±20° per cycle | Modeled heading change, not verified yaw measurement |
| Backward | 10 mm per cycle | Geometric target |
| Sidestep left/right | 15 mm per cycle | Geometric target |
| Crouch control | Modeled hip-plane body height 70–95 mm | Repeated rise/return while held; not an established physical maximum |
| Hello | Three left-front hip waves with the foot raised | Approximately five seconds of scheduled motion; no measured wave height is claimed |

The geometry uses assumed link dimensions, foot contacts, neutral angles, and pulse conversion. Slip, compliance, horn alignment, load, and servo tracking can change the real result. A command schedule is not a servo-speed rating. Firmware reads command registers, not external joint encoders or ground-contact sensors.

## Problems that informed the design

- **Wrong hip directions:** observation of the whole leg exposed mirrored-direction mistakes. Individual hip checks were used before saving corrections.
- **Front-foot clearance:** thigh-only checks distinguished insufficient lift from knee/thigh coordination that canceled foot rise. Lift and swing coordination were revised.
- **Knee recovery under load:** the right-front leg could move freely when supported but resist recovery on the floor. This motivated attention to load, foot placement, and controlled return paths; it was not evidence that saved centers had changed.
- **Pauses and ineffective overlap:** early paths still moved feet almost one at a time. Explicit concurrent pairs replaced the brief handoff overlap. Repeated stationary samples and serial-telemetry blocking were also addressed.
- **Weak steering with paired steps:** preserving the planted steering stroke made body translation/rotation more visible. Later longer-stride and timing changes retained saved calibration rather than widening limits automatically.

## Repeating a physical check

Use complete calibration, a supported preview, then one short floor run before extended repetition. Record firmware revision, surface, battery state, command, observed direction, foot clearance, and any slipping or straining. For quantitative results, film from a fixed position with a scale and starting marker, then measure distance and elapsed time separately. Report multiple trials rather than deriving ground speed from the planned stride alone.

Normal button release requests settling and standing hold. Stop, a controller fault, or a lost control lease can release every joint; support the body before intentionally stopping. No automatic motion starts at boot or reconnection.

## Remaining limits

The repository does not establish maximum payload, battery runtime, sustained current, motor temperature, fall recovery, stair or uneven-terrain performance, closed-loop balance, or a maximum safe gait speed. The owner identified restricted foot/frame clearance and frame weight relative to the chosen servos as V1 design limitations. Successful recent trials do not remove those mechanical constraints. See the [V2 roadmap](roadmap.md).
