"""Hardware-free checks of the phone controls and shipped embedded assets."""
import gzip
import importlib.util
import os
from pathlib import Path
import re
import shutil
import subprocess
import unittest


class PhoneUITests(unittest.TestCase):
    def test_browser_controls(self):
        runtime = shutil.which('node')
        env = os.environ.copy()
        if runtime is None:
            runtime = '/Applications/Arduino IDE.app/Contents/MacOS/Arduino IDE'
            if not Path(runtime).is_file():
                self.skipTest('Node.js or Arduino IDE Electron is required')
            env['ELECTRON_RUN_AS_NODE'] = '1'
        subprocess.run([runtime, str(Path(__file__).with_name('phone_ui_test.js'))],
                       env=env, check=True, timeout=30)

    def test_embedded_assets_round_trip_and_match_source(self):
        root = Path(__file__).resolve().parents[2]
        spec = importlib.util.spec_from_file_location('phone_assets', root / 'scripts/build_phone_assets.py')
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        generated = module.render()
        self.assertEqual(generated, module.render(), 'Asset generation must be deterministic')
        self.assertEqual(module.OUTPUT.read_text(), generated, 'Regenerate PhoneAssets.h after source edits')
        for filename, symbol in [('index.html', 'Index'), ('style.css', 'Css'), ('app.js', 'Js')]:
            match = re.search(r'kPhone' + symbol + r'Gzip\[\] = \{([^}]+)\}', generated)
            self.assertIsNotNone(match)
            data = bytes(int(value) for value in re.findall(r'\d+', match[1]))
            self.assertEqual(data[9], 255, 'Embedded gzip must not depend on the build host OS')
            self.assertEqual(gzip.decompress(data), (module.SOURCE / filename).read_bytes())


if __name__ == '__main__':
    unittest.main()
