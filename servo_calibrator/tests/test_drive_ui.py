"""Exercise shipped Walking controls with an isolated DOM and mocked API."""
import os
import pathlib
import shutil
import subprocess
import unittest


class DriveUITests(unittest.TestCase):
    def test_walking_controls(self):
        runtime = shutil.which('node')
        env = os.environ.copy()
        if runtime is None:
            electron = pathlib.Path('/Applications/Arduino IDE.app/Contents/MacOS/Arduino IDE')
            if not electron.is_file():
                self.skipTest('Node.js or the Arduino IDE Electron runtime is required')
            runtime = str(electron)
            env['ELECTRON_RUN_AS_NODE'] = '1'
        script = pathlib.Path(__file__).with_name('drive_ui_test.js')
        subprocess.run([runtime, str(script)], env=env, check=True, timeout=30)


if __name__ == '__main__':
    unittest.main()
