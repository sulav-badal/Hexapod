# Hexa Remote — phone controls

This browser app is served directly by the ESP32. It needs no App Store download, Internet connection, router, or laptop web server. This source requires **drive protocol 12, hold protocol 2, and gesture protocol 1**; it refuses to move with mismatched firmware. The page footer reads **PHONE REMOTE 12.1**, distinguishing this phone controller from the desktop testing page. Building this source does not install or physically validate it.

Phone movement uses the latest fixed **Rapid coordinated gait** (pace 3, gait 2) for forward, backward, both turns, and both sidesteps. There is no pace, gait, cycle-count, or readiness selector on the phone. Calibration editing remains in the desktop app; this page never writes centers, limits, or directions.

## Connection

1. Leave servo power disconnected during installation and USB reconnection. After installation, verify calibration and disconnect desktop serial control before using the phone.
2. The ESP32 creates its own **HexaBot-XXXX** network with a randomly generated password stored on the controller. With servo power disconnected, disconnect the desktop serial session, open Arduino Serial Monitor at **115200 baud**, enable newline ending, and send `1 phone_info` to read that device’s network name and password. Keep the password private.
3. Join the robot's Wi-Fi on the phone, choosing **use without Internet** if prompted. Open **http://192.168.4.1/** in Safari or Chrome. Use HTTP, not HTTPS or the laptop's localhost address.
4. Tap **Connect controls** once. This grants exclusive control; it does not move the robot. Connect the 5 V servo supply when the robot is positioned for the intended check.

## Movement

- **Hold to walk:** press and hold Forward, Backward, Turn left, Turn right, Sidestep left, or Sidestep right to move continuously, with no five-cycle limit. Releasing immediately requests a controlled return from the commanded pose to saved neutral, then keeps standing. It does not wait for the entire walking cycle to finish. After the return, press any direction again; no Stand confirmation is required. Only the direction actually held is highlighted.
- **Hello:** tap once to fully raise the left-front foot, pause briefly, make three broad waves while keeping it raised, center the hip, then lower to saved neutral standing. The gesture takes about five seconds. It does not repeat while tapped or held. Other movement controls stay unavailable until the gesture finishes.
- **Crouch:** hold to raise and lower the body repeatedly within the checked model range. Release to return from the current pose to saved neutral and hold standing. This uses the same pointer capture, release, and session timeout handling as held walking. Physical clearance and balance still need checking on the robot.
- **Advanced → Supported preview:** optional, collapsed by default. Choose a direction and tap Preview with the body supported and every foot clear. Runs one cycle, then releases all joints. Closing Advanced restores hold-to-walk controls when idle; it never starts movement.
- **Stand at saved neutral:** optional direct neutral hold. Initial engagement can be quick.
- **STOP** and **Disconnect controls:** cancel motion, release all joints, and relinquish control. Support the body first. Connect controls again before another run; reconnecting never resumes motion automatically.

Left and right mean the robot's own sides. Floor walking requires physical validation of this coordinated gait; software tests alone do not establish balance or clearance. Keep a catch beneath the body during initial floor checks.

Keep the browser visible and phone unlocked. Sliding off a direction or Crouch, losing pointer capture, or releasing the key requests a return to stand. Sliding back onto a button cannot restart motion; press again after the robot returns to stand. Missing held-button refreshes also request a return; late refreshes cannot restart a released run. Switching apps, locking the screen, or losing Wi-Fi can release the joints. If the phone lease expires after about **1.5 seconds** without heartbeats, the controller releases outputs. **Stop disables PWM signals; it does not disconnect battery power.**

## USB ownership and power

Phone and desktop motion control are exclusive. Stop desktop outputs, disconnect the desktop serial session, and close Serial Monitor before taking phone control. While the phone owns control, USB motion and calibration commands are blocked; explicit USB Stop still works. In drive 12, desktop background/watchdog/disconnect requests are conditional on USB ownership and cannot cancel the phone’s session. Desktop monitoring does not refresh the phone’s independent heartbeat. The USB cable may remain connected for ESP32 power.

For untethered use, the same LiPo may supply the servos and ESP32 through appropriate regulated branches. The existing servo path is battery → 5 V UBEC → PCA9685 V+. Power the ESP32 through a regulated supply compatible with its board power input, such as regulated USB power; never connect raw LiPo to the ESP32. Keep common grounds and PCA9685 logic VCC at ESP32 3.3 V. Do not feed the 5 V servo rail into ESP32 3V3. The shared supply must maintain the ESP32 voltage during servo load; its capacity and physical wiring have not been checked by software.
