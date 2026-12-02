"""Build a local Mac app. Does not open serial ports or upload firmware."""
from pathlib import Path
import plistlib
import subprocess
root=Path(__file__).resolve().parent
app=root/'Hexa Calibrate.app'
contents=app/'Contents'
(contents/'MacOS').mkdir(parents=True,exist_ok=True)
(contents/'Resources').mkdir(exist_ok=True)
plist=dict(CFBundleName='Hexa Calibrate',CFBundleDisplayName='Hexa Calibrate',
           CFBundleIdentifier='local.hexabot.calibrate',CFBundleVersion='1',
           CFBundleShortVersionString='1.0',CFBundleExecutable='HexaCalibrate',
           CFBundlePackageType='APPL',NSHighResolutionCapable=True,LSMinimumSystemVersion='12.0',
           HexaWorkspace=str(root.parent),
           NSAppTransportSecurity={'NSAllowsLocalNetworking':True})
(contents/'Info.plist').write_bytes(plistlib.dumps(plist))
subprocess.run(['xcrun','clang',str(root/'native/HexaCalibrate.m'),'-fobjc-arc','-fno-modules','-O2','-framework','AppKit','-framework','WebKit','-o',str(contents/'MacOS/HexaCalibrate')],check=True)
subprocess.run(['codesign','--force','--sign','-',str(app)],check=True)
print(app)
