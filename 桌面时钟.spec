# -*- mode: python ; coding: utf-8 -*-
"""打包桌面时钟。

素材（从 sam.jpg 实物照片提取的金壳与表冠）随包一同分发，
放在 assets/ 目录，运行时由 desktop_clock.py 优先从 exe 同级目录读取，
读不到时回退到包内 _MEIPASS/assets。
"""

a = Analysis(
    [r'D:\V\TIMER-B\desktop_clock.py'],
    pathex=[r'D:\V\TIMER-B'],
    binaries=[],
    datas=[(r'D:\V\TIMER-B\assets', 'assets')],
    hiddenimports=[],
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
    name='桌面时钟',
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
)
