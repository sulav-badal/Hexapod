# Acknowledgments and provenance

HexaBot V1 is a personal robotics project by Sulav Badal. The robot was assembled, wired, calibrated, and physically tested by the builder. Developed with AI-assisted tools.

## External tools and dependencies

- Arduino IDE/Arduino CLI and the Espressif Arduino-ESP32 platform are used to build and run the controller firmware.
- The firmware uses Arduino/ESP32 platform libraries, including I2C, persistent storage, Wi-Fi, and the web server. These dependencies are installed separately and keep their upstream licenses.
- Adafruit PWM Servo Driver Library and Adafruit BusIO are separately installed dependencies for the PCA9685 boards. Their upstream source and license notices remain with those libraries.
- Python, pyserial, Node.js, a C++ compiler, and Blender support the desktop tool, host tests, interface assets, and mechanical work. See the software and mechanical guides for the actual requirements.
- Bambu Studio projects are printer/slicer setup artifacts. Bambu Studio is an external tool, not an original part of this repository.
- Servo dimensions and purchased component specifications are external reference information. The mechanical guide preserves links to the references used; manufacturer product drawings are not republished as original artwork.

No upstream third-party source code should be relabeled as the builder's original work. Imported code, if added later, must retain its original notices and license terms.

## Images and reports

The selected build photographs and extracted video frames document the owner's robot. CAD views are renders and interface views are screenshots. [Media captions](media/README.md) identify the stage represented by each image.

The PDF and Word reports are archived development snapshots. Their screenshots, timings, incomplete-feature notes, and prototype costs may predate the current implementation. The current repository documentation takes precedence for present status.
