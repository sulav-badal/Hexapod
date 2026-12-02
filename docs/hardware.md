# Hardware and wiring

HexaBot V1 uses six legs with three hobby servos per leg: hip yaw, thigh pitch, and knee pitch. The ESP32 sends commands over I²C to two PCA9685 boards; the boards generate the servo pulses. The robot has no external joint-angle or foot-contact feedback.

## Component list

| Component | Quantity | Use |
|---|---:|---|
| Classic ESP32 Dev Module | 1 | Motion control, calibration storage, USB communication, and local Wi-Fi interface |
| PCA9685 PWM driver board | 2 | Servo signals; configured at addresses `0x40` and `0x60` |
| Miuzei MG90S metal-gear micro servo | 18 | Three joints on each of six legs |
| LiPo battery | 1 | Portable power source; voltage and capacity are not documented as verified specifications here |
| UBEC set to a regulated 5 V output | 1 | Servo supply; measured continuous-current capacity is not established |
| PLA printed components | 24 in the R3 design package | Chassis, lid, battery mount, and six sets of leg parts |
| Servo horns, fasteners, bearings/spacers, rubber feet, and wiring | As required by the assembly | Mechanical connections, support, traction, and power distribution |
| Bambu Lab P2S | Fabrication equipment | Printer used for the project; not part of the robot |

The mechanical package specifies 683ZZ bearing seats and separate horn/fastener hardware. Check printed fit against the actual parts before assembling a whole set. R3 is a mechanical revision within **V1**, not the proposed V2 robot. No itemized cost or measured assembled mass is claimed.

## Logic connections

Make or change connections with **both USB and servo power disconnected**. Confirm pin labels on the actual breakout boards; do not identify power pins by wire color alone.

| ESP32 connection | Both PCA9685 boards |
|---|---|
| `3V3` | `VCC` — logic supply |
| `GND` | `GND` — common reference |
| `GPIO21` | `SDA` |
| `GPIO22` | `SCL` |

The boards share SDA and SCL and must have different addresses. The supplied configuration expects `0x40` and `0x60`. Match the address jumpers to those values and confirm both appear in the calibration app. Servo outputs are configured at **50 Hz**, using a nominal 25 MHz PCA9685 oscillator value. These are configured values, not an oscillator measurement.

The V1 wiring leaves **OE unconnected**. The firmware stops outputs through I²C; this is not a separate hardware emergency-stop circuit.

## Power connections

```text
LiPo battery ── 5 V UBEC ── PCA9685 V+ on both boards ── servo positive rails
     ground ─────────────── PCA9685 GND ──────────────── servo ground rails
                                      │
                                  ESP32 GND

USB power ── ESP32
ESP32 3V3 ── PCA9685 VCC on both boards
```

**VCC and V+ have different jobs:** VCC is the board's logic supply; V+ powers the servos. Do not connect raw LiPo voltage to the ESP32 or servo rail, and do not connect the 5 V servo supply to ESP32 `3V3`. Servo current should not pass through the ESP32 or a solderless breadboard's distribution rails.

The same battery can power an untethered ESP32 through an appropriate regulated branch compatible with the particular ESP32 board's power input, such as regulated USB power. Keep grounds common. The repository does not establish that a particular converter can sustain all servo loads without resetting the ESP32; verify the actual supply and wiring. Avoid connecting competing power sources to an undocumented board power path.

## Servo channel map

Left and right are the **robot's** sides when facing its intended direction of forward travel, not the viewer's sides. Mark the front on the chassis; the location of a loose cable is not a reliable orientation reference.

| Leg | Board address | Hip | Thigh | Knee | Internal joint IDs |
|---|---|---:|---:|---:|---|
| Right front (RF) | `0x40` | CH0 | CH1 | CH2 | 0, 1, 2 |
| Right middle (RM) | `0x40` | CH3 | CH4 | CH5 | 3, 4, 5 |
| Right rear (RR) | `0x40` | CH6 | CH7 | CH8 | 6, 7, 8 |
| Left front (LF) | `0x40` | CH9 | CH10 | CH11 | 9, 10, 11 |
| Left rear (LR) | `0x40` | CH12 | CH13 | CH14 | 12, 13, 14 |
| Left middle (LM) | `0x60` | CH0 | CH1 | CH2 | 15, 16, 17 |

CH15 on `0x40` and CH3–CH15 on `0x60` are unused by this map. Connect each servo's signal, positive, and ground to the corresponding labeled header pins. Observe each joint individually during [calibration](calibration.md) before trusting the map.

Source of the mapping: [`RobotConfig.h`](../firmware/HexapodCalibrator/RobotConfig.h). The current application uses a saved installed-joint count; a fresh setup defaults to five legs until six-leg mode is selected and saved.
