# Software, build, and operation

The public source preserves the V1 movement implementation. Repository cleanup
changes fixture locations and Arduino CLI discovery only; generated motion data,
embedded phone assets, and the current ESP32 sketch retain the tested behavior.
It does not upload firmware or change an attached robot by itself.

## Components

| Location | Purpose |
| --- | --- |
| `firmware/HexapodCalibrator/` | Current ESP32 Arduino sketch and movement engines |
| `servo_calibrator/server.py` | Local USB bridge and supervised calibration service |
| `servo_calibrator/web/` | Desktop calibration and testing interface |
| `servo_calibrator/phone/` | Browser controller served by the ESP32 itself |
| `scripts/build_phone_assets.py` | Deterministic gzip embedding of phone HTML/CSS/JS |
| `firmware/planning/` | Offline kinematics, trajectory generation, and model checks |
| `servo_calibrator/tests/` | Python, C++, and JavaScript host tests |
| `firmware/tests/` | Earlier commissioning-helper tests |

## Dependencies

The firmware has been built with **Espressif Arduino ESP32 core 3.3.11**, **Adafruit
PWM Servo Driver Library 3.0.3**, and **Adafruit BusIO 1.17.4**. The selected board
is the classic **ESP32 Dev Module**, FQBN `esp32:esp32:esp32`, with its default
partition scheme. ESP32-S2/S3/C3 pin maps are not interchangeable with this build.

For desktop use install Python 3.10 or newer and Arduino CLI (standalone or bundled
with Arduino IDE). The native launcher and USB port discovery currently target
macOS. Offline host tests run on macOS or Linux with Node.js and `clang++`.
The phone interface needs only a modern mobile browser, not a Node server.

```sh
python3 -m venv firmware/.venv
firmware/.venv/bin/python -m pip install -r requirements.txt
```

Install the pinned Arduino dependencies with Arduino CLI:

```sh
arduino-cli core update-index --additional-urls https://espressif.github.io/arduino-esp32/package_esp32_index.json
arduino-cli core install esp32:esp32@3.3.11 --additional-urls https://espressif.github.io/arduino-esp32/package_esp32_index.json
arduino-cli lib install "Adafruit BusIO@1.17.4" "Adafruit PWM Servo Driver Library@3.0.3"
```

The desktop service finds `arduino-cli` on PATH, or uses the bundled macOS Arduino
IDE CLI. Set `ARDUINO_CLI` to an absolute executable path to override that lookup.

## Build without connecting hardware

From the repository root:

```sh
python3 scripts/build_phone_assets.py
arduino-cli compile --fqbn esp32:esp32:esp32 --output-dir firmware/build/calibrator_app firmware/HexapodCalibrator
```

This compiles only; no upload or serial connection occurs. The generated phone
header is checked in. If no phone-source changes were made, rebuilding it should
produce identical bytes.

## Run the desktop interface

```sh
firmware/.venv/bin/python servo_calibrator/server.py
```

Open the localhost URL printed by the server and choose **Try demo** to inspect
the controls without hardware. The service does not connect automatically.
The default local state folder is `~/Library/Application Support/Hexa Calibrate`;
`--data-dir /your/local/folder` overrides it. Never publish that folder.

For the optional macOS app wrapper, install Xcode Command Line Tools, then run:

```sh
python3 servo_calibrator/build_app.py
open "servo_calibrator/Hexa Calibrate.app"
```

The app uses the `firmware/.venv` environment and records this checkout's location
when built. Rebuild it after relocating the repository. Compiled `.app` bundles
are not included in source control.

## Installation and calibration

Support the body and disconnect the servo battery/UBEC before opening USB or
uploading; either can reset the ESP32. Leave USB connected for controller power.
Select the correct port and install the compiled companion firmware through the
desktop app, or upload the current sketch with Arduino IDE. This procedure does
not require erasing flash or restoring a calibration fixture.

After connection, verify that outputs are off and both boards respond before
reconnecting servo power. Select each joint and verify its identity, saved neutral,
observed direction, and lower/higher usable travel limits. Pulse counts are
commands, not measured shaft angles. The broad 150–500 tick window is a software
commissioning envelope, not a guarantee of mechanical travel. New hardware must
be calibrated on its own; do not apply another robot's reference fixture.

Use unloaded previews before floor tests when changing hardware, calibration, or
trajectories. Stop releases the joints; support the body before using it.

## Phone operation

Follow [Hexa Remote](../servo_calibrator/phone/README.md). The ESP32 hosts its own
Wi-Fi network and page at `http://192.168.4.1/`. It stores a unique generated Wi-Fi
password; the repository contains no real network password.

Hold a direction to keep walking. Release requests controlled recovery to saved
neutral and standing hold. Tap Hello for one raised left-front wave; hold Crouch
for repeated up/down movement. Stop cancels motion and disables joint PWM. Loss
of the control heartbeat also releases outputs. Desktop USB and phone ownership
are exclusive; the desktop session should be disconnected for phone control.

## Offline tests

With Python, Node.js, and `clang++` installed, run from the repository root:

```sh
python3 -m unittest discover -s servo_calibrator/tests -p 'test_*.py' -v
python3 firmware/tests/five_leg_plan_test.py
```

The main suite includes compiled C++ firmware/state-machine probes, JavaScript
pointer/hold behavior tests, generated-file consistency, invalid calibration
rejection, bounded release recovery, and modeled simultaneous foot motion. It uses
mock serial/network devices and never opens a physical USB connection.

The numeric fixtures preserve historical V1 joint-limit regressions while stripping
unneeded device/session metadata. These checks demonstrate software behavior and
provisional geometry, not measured torque, endurance, real-world speed, or balance.
See [fixture notes](../servo_calibrator/tests/fixtures/README.md).

GitHub Actions runs the host suite and builds the ESP32 sketch. A passing workflow
is separate from the physical observations recorded in the project report.

## Publication verification — December 1, 2026

The isolated publication copy passed **195 main host tests** and **4 early-geometry
tests** locally. The current ESP32 sketch compiled successfully with the pinned
core/libraries: 1,145,860 bytes of flash and 58,872 bytes of global RAM reported by
the compiler. All 15 current sketch/header files, phone behavior source, and the
coordinated motion JSON match the working project byte for byte. No controller
was connected, uploaded, or moved by this verification.
