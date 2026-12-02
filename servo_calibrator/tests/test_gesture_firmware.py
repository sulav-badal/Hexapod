"""Hardware-free checks of gesture motion and the real phone/serial handlers."""
import pathlib
import shutil
import subprocess
import tempfile
import unittest


class GestureFirmwareTests(unittest.TestCase):
    def test_gesture_engine_and_protocol(self):
        source = pathlib.Path(__file__).with_name('gesture_firmware_test.cpp')
        firmware = source.parents[2] / 'firmware' / 'HexapodCalibrator'
        with tempfile.TemporaryDirectory() as directory:
            temp = pathlib.Path(directory)
            for header in firmware.glob('*.h'):
                if header.name not in ('PhoneNetwork.h', 'PhoneAssets.h'):
                    shutil.copy2(header, temp / header.name)
            shutil.copy2(firmware / 'HexapodCalibrator.ino', temp / 'HexapodCalibrator.ino')
            for name in ('Arduino.h', 'Wire.h', 'Preferences.h', 'Adafruit_PWMServoDriver.h', 'PhoneNetwork.h'):
                (temp / name).write_text('#pragma once\n')
            binary = temp / 'gesture_firmware_test'
            subprocess.run(['clang++', '-std=c++17', '-Wall', '-Wextra', '-Werror', '-I', str(temp), str(source), '-o', str(binary)], check=True)
            subprocess.run([str(binary)], check=True, timeout=30)


if __name__ == '__main__':
    unittest.main()
