# What comes after V1

V1's purpose was to turn a childhood interest in walking robots into an assembled, calibrated machine with controllable movement. The next priority is better mechanical clearance and more predictable movement under load—not another unmeasured increase in commanded speed.

## Complete the V1 record

- Record one clearly labeled demonstration of the final firmware, including forward motion, both turns, sidesteps, release-to-standing, Hello, and Crouch.
- Measure repeated travel distance, heading change, elapsed time, battery voltage under motion, assembled mass, and runtime using a stated test method.
- Maintain a private calibration backup and document any horn, servo, or frame changes before recalibration.
- Verify the actual untethered regulated power path and behavior during simultaneous servo loads.

## V2 mechanical priorities

1. Increase the foot's usable swing clearance around the frame and adjacent legs.
2. Reduce unnecessary printed mass and reconsider the location of heavier components.
3. Select joint geometry and actuators together using measured load and speed requirements.
4. Improve access to servo horns, fasteners, connectors, and replaceable parts.
5. Design power distribution and strain relief into the frame instead of routing around it afterward.

R3 in this repository is a **V1 CAD revision**. V2 is a future redesign, not an already built or validated machine.

## Optional control experiments

Possible later work includes an IMU for attitude measurements, foot-contact sensing, measured joint feedback, smoother velocity commands, and additional gait patterns. Each requires its own integration and validation; none is claimed as a completed V1 feature. More dynamic gaits should follow measured actuator and balance capability rather than an assumption that fewer stepping phases automatically produce a better robot.
