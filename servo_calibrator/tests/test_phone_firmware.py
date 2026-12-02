"""Host checks for the phone controller's exclusive, expiring command lease."""
import pathlib
import shutil
import subprocess
import tempfile
import unittest


class PhoneFirmwareTests(unittest.TestCase):
    def test_phone_handler_integration(self):
        source = pathlib.Path(__file__).with_name("phone_integration_test.cpp")
        firmware = source.parents[2] / "firmware" / "HexapodCalibrator"
        with tempfile.TemporaryDirectory() as directory:
            temp = pathlib.Path(directory)
            for header in firmware.glob("*.h"):
                if header.name not in ("PhoneNetwork.h", "PhoneAssets.h"):
                    shutil.copy2(header, temp / header.name)
            shutil.copy2(firmware / "HexapodCalibrator.ino", temp / "HexapodCalibrator.ino")
            for header in ("Arduino.h", "Wire.h", "Preferences.h", "Adafruit_PWMServoDriver.h", "PhoneNetwork.h"):
                (temp / header).write_text("#pragma once\n")
            binary = temp / "phone_integration_test"
            subprocess.run(
                ["clang++", "-std=c++17", "-Wall", "-Wextra", "-Werror", "-I", str(temp), str(source), "-o", str(binary)],
                check=True,
            )
            subprocess.run([str(binary)], check=True)

    def test_phone_lease_state_machine(self):
        source = pathlib.Path(__file__).with_name("phone_firmware_test.cpp")
        with tempfile.TemporaryDirectory() as directory:
            binary = pathlib.Path(directory) / "phone_firmware_test"
            subprocess.run(
                ["clang++", "-std=c++17", "-Wall", "-Wextra", "-Werror", str(source), "-o", str(binary)],
                check=True,
            )
            subprocess.run([str(binary)], check=True)

    def test_phone_http_transport(self):
        source = pathlib.Path(__file__).with_name("phone_network_test.cpp")
        firmware = source.parents[2] / "firmware" / "HexapodCalibrator"
        with tempfile.TemporaryDirectory() as directory:
            temp = pathlib.Path(directory)
            # Copy only this header so production assets and hardware SDKs are
            # replaced by deterministic host stubs, never real network clients.
            shutil.copy2(firmware / "PhoneNetwork.h", temp / "PhoneNetwork.h")
            for header in ("Arduino.h", "WiFi.h", "Preferences.h", "esp_system.h", "lwip/sockets.h"):
                target = temp / header
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text("#pragma once\n")
            (temp / "PhoneAssets.h").write_text(
                "#pragma once\n" + "".join(
                    f"const uint8_t kPhone{name}Gzip[]={{1,2,3}};\n"
                    f"const size_t kPhone{name}GzipSize=3;\n"
                    for name in ("Index", "Css", "Js")
                )
            )
            binary = temp / "phone_network_test"
            subprocess.run(
                ["clang++", "-std=c++17", "-Wall", "-Wextra", "-Werror", "-I", str(temp), str(source), "-o", str(binary)],
                check=True,
            )
            subprocess.run([str(binary)], check=True)


if __name__ == "__main__":
    unittest.main()
