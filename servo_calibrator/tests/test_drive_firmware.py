"""Host execution of the finite directional drive firmware state machine."""
import pathlib
import subprocess
import tempfile
import unittest


class DriveFirmwareTests(unittest.TestCase):
    def test_drive_state_machine(self):
        source = pathlib.Path(__file__).with_name("drive_firmware_test.cpp")
        with tempfile.TemporaryDirectory() as directory:
            binary = pathlib.Path(directory) / "drive_test"
            subprocess.run(
                ["clang++", "-std=c++17", "-Wall", "-Wextra", "-Werror", str(source), "-o", str(binary)],
                check=True,
            )
            subprocess.run([str(binary)], check=True)


if __name__ == "__main__":
    unittest.main()
