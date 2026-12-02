# HexaBot V1

**An ESP32-powered, 3D-printed hexapod with 18 servo joints and a phone control interface.**  
Built and tested by **Sulav Badal**.

[![Software checks](https://github.com/sulav-badal/Hexapod/actions/workflows/software.yml/badge.svg)](https://github.com/sulav-badal/Hexapod/actions/workflows/software.yml)

![HexaBot V1 during an earlier six-leg floor test](media/robot-floor.jpg)

I built HexaBot to turn a childhood interest in walking robots into a practical electrical engineering project. Version 1 brought together mechanical design, 3D printing, power distribution, embedded control, calibration, and repeated physical testing. The most useful part was learning why a motion that looks correct in software can behave differently under the robot's weight.

**Start here:** [Hardware and wiring](docs/hardware.md) · [Software setup](docs/software.md) · [Calibration](docs/calibration.md) · [Test results](docs/testing.md) · [Design and print files](mechanical/README.md)

## See it walk

![HexaBot V1 walking forward](media/hexabot-v1-walking.mp4)

35-second cut from a longer uncut floor test — forward walking, turns, backward motion, and sidesteps. Also posted on [LinkedIn](https://www.linkedin.com/feed/update/urn:li:activity:7530940156749586432/).

More walking footage on YouTube — different takes, angles, and directions: [Hexapod Walking](https://youtube.com/shorts/0sD3A1svqoc) · [Hexabot v1 walking](https://youtube.com/shorts/WWJuzrPAGSM)

## What it does

- Walks forward and backward, turns left and right, and sidesteps in both directions.
- Uses coordinated leg pairs: right-front + left-rear, left-front + right-rear, then the two middle legs.
- Runs continuously while a phone direction button is held. Release requests a controlled return to the saved neutral pose and standing hold.
- Waves with a raised left-front leg using **Hello**.
- Repeats a body up/down movement while **Crouch** is held, then returns to neutral on release.
- Provides a desktop interface for identifying each joint and saving its center, direction, and travel limits.
- Serves the phone interface directly from the ESP32 over local Wi-Fi, without a laptop web server or Internet connection.

In my tests, the assembled robot completed floor walking, turning, sidestepping, paired stepping, and the final gestures. These are qualitative prototype results; I have not yet measured top speed, payload, or endurance. The photograph above is from an earlier test, not a recording of the latest gait. See [testing and limitations](docs/testing.md).

## System overview

```mermaid
flowchart LR
    Phone[Phone browser] -->|Local Wi-Fi| ESP[ESP32]
    Desktop[Desktop calibration app] -->|USB serial| ESP
    ESP -->|I2C: GPIO21 / GPIO22| A[PCA9685 · 0x40]
    ESP -->|I2C: GPIO21 / GPIO22| B[PCA9685 · 0x60]
    A --> Servos[18 MG90S servo joints]
    B --> Servos
    Battery[LiPo battery] --> UBEC[5 V UBEC]
    UBEC -->|Servo power V+| A
    UBEC -->|Servo power V+| B
```

The diagram shows the servo supply path. ESP32 power needs its own compatible regulated input or USB supply, and all grounds are shared. Raw LiPo voltage must not be connected to ESP32 power pins. See the [complete wiring guide](docs/hardware.md).

| Subsystem | Implementation |
| --- | --- |
| Controller | ESP32 |
| Actuation | 18 Miuzei MG90S servos, three joints per leg |
| PWM drivers | Two PCA9685 boards at I2C addresses `0x40` and `0x60` |
| Structure | Printed chassis, hip brackets, thigh links, and lower legs |
| Power | LiPo battery and 5 V UBEC for the servo rail |
| Embedded software | Arduino C++, stored calibration, motion tables, control ownership, and watchdogs |
| Interfaces | Python/HTML desktop calibration interface and ESP32-hosted HTML/CSS/JavaScript phone interface |
| Mechanical source | Blender source scenes, Python construction scripts, STL exports, and editable Bambu print projects |

## Engineering work

**Mechanical iteration.** The frame and leg parts were revised around servo fit, horn access, printability, and assembly. The CAD delivery is named **R3**, which is a design revision within **HexaBot V1**, not the planned second robot.

**Calibration before walking.** Each joint was identified physically, centered, checked for direction, and given observed travel limits. Direction mistakes and changes in horn alignment showed why equal PWM values do not imply equal physical poses across different joints.

**From individual steps to paired walking.** The controller progressed from unloaded joint checks to standing, single-leg steps, sequential crawling, and coordinated pairs. Later changes adjusted lift, swing range, timing, and transitions. Excessive front-thigh motion and feet catching under load were investigated through repeated supported and floor checks.

**Phone control.** The final interface uses held directions instead of repeated five-cycle commands. Walking and calibration have separate control ownership, and losing a control heartbeat disables the outputs. Releasing a direction normally settles to standing; **Stop releases every joint**, so the body must be supported before using it.

## Repository contents

| Location | Contents |
| --- | --- |
| [`firmware/`](firmware/) | ESP32 firmware, motion generators, and firmware-related tests |
| [`servo_calibrator/`](servo_calibrator/) | Desktop calibration software, phone source, motion data, and host tests |
| [`scripts/`](scripts/) | Build support, including embedded phone assets |
| [`mechanical/`](mechanical/) | Editable CAD, 24-part STL delivery, print projects, and mechanical notes |
| [`docs/`](docs/) | Wiring, calibration, setup, results, and the V2 roadmap |
| [`media/`](media/) | Build photographs, interface/CAD images, and the V1 walking video |
| [`docs/reports/`](docs/reports/) | Earlier illustrated project reports in PDF and editable Word formats |

## Build and reproduce

Follow [software setup](docs/software.md) for dependencies, host tests, phone-asset generation, and firmware compilation. Read [hardware](docs/hardware.md) and [calibration](docs/calibration.md) before enabling any motors. The checked-in calibration fixtures are specific to one prototype and are **not safe defaults for another assembled robot**.

On a fresh controller, the historical default is 15 installed joints. Select and save six-leg mode during commissioning to enable all 18 joints; installing the firmware alone does not perform that setup.

This repository preserves the current motion implementation. Packaging and portability changes do not install firmware or move the robot. An actual hardware build needs its own wiring, calibration, clearance, power, and load checks.

## Results and next version

V1 demonstrates a complete path from printed parts to a physically tested, phone-controlled walking robot. It also exposed limits: frame mass, leg clearance, servo load, floor friction, and the difference between a modeled foot trajectory and actual foot movement.

The next version will focus on a lighter structure, improved joint clearance, and measured motion and power performance. [V2 roadmap →](docs/roadmap.md)

For the development story, read the [12-page illustrated report](docs/reports/HexaBot_LinkedIn_Project_Report.pdf). The [full report](docs/reports/HexaBot_Full_Engineering_Report.pdf) and editable Word versions are archived alongside it. They describe an earlier milestone; the current README and testing guide supersede their earlier feature-status statements.

## Author and acknowledgments

**Sulav Badal** — personal robotics project, assembly, wiring, calibration, and physical testing. Developed with AI-assisted tools. Third-party dependencies and reference materials are identified in [NOTICE.md](NOTICE.md).

This is a public portfolio and engineering reference. No open-source reuse license has been selected for the project's original material; see [RIGHTS.md](RIGHTS.md).
