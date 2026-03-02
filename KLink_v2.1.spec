# -*- mode: python ; coding: utf-8 -*-


a = Analysis(
    ['klink_v2.1.py'],
    pathex=[],
    binaries=[],
    datas=[('klink_v2.1.py', '.')],
    hiddenimports=['pystray._win32', 'PIL._tkinter_finder', 'win32gui', 'win32api', 'win32con', 'win32process', 'comtypes.gen', 'comtypes.client', 'psutil'],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='KLink_v2.1',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=['klink.ico'],
)
