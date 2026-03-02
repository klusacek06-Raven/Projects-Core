
# build_klink.py - Run this once to compile klink_v2.1.py into a standalone EXE
# pip install pyinstaller

import subprocess
import sys
import os

cmd = [
    sys.executable, "-m", "PyInstaller",
    "--onefile",
    "--noconsole",
    "--name", "KLink_v2.1",
    "--icon", "klink.ico",   # optional - remove line if no icon file
    "--add-data", "klink_v2.1.py;.",
    "--hidden-import", "pystray._win32",
    "--hidden-import", "PIL._tkinter_finder",
    "--hidden-import", "win32gui",
    "--hidden-import", "win32api",
    "--hidden-import", "win32con",
    "--hidden-import", "win32process",
    "--hidden-import", "comtypes.gen",
    "--hidden-import", "comtypes.client",
    "--hidden-import", "psutil",
    "klink_v2.1.py"
]

print("Running PyInstaller...")
print(" ".join(cmd))
result = subprocess.run(cmd, capture_output=False)
if result.returncode == 0:
    print("\nBuild successful! EXE is in the dist/ folder.")
else:
    print("\nBuild failed. Check output above.")
