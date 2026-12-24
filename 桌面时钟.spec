# -*- mode: python ; coding: utf-8 -*-
"""打包桌面时钟。

素材（从 sam.jpg 实物照片提取的金壳与表冠）随包一同分发，
放在 assets/ 目录，运行时由 desktop_clock.py 优先从 exe 同级目录读取，
读不到时回退到包内 _MEIPASS/assets。

所有路径均相对于本 spec 文件所在目录，项目拷到任何机器都能直接打包。
"""

from pathlib import Path

ROOT = Path(SPECPATH).resolve()

a = Analysis(
    [str(ROOT / "desktop_clock.py")],
    pathex=[str(ROOT)],
    binaries=[],
    datas=[(str(ROOT / "assets"), "assets")],
    hiddenimports=["numpy"],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        # 本项目不用的大型可选依赖，排除后可明显缩小 EXE
        "matplotlib", "scipy", "pandas", "numba", "sympy",
        "IPython", "jupyter", "notebook", "nbconvert", "nbformat",
        "PyQt5", "PyQt6", "PySide2", "PySide6", "wx", "cv2",
        "pytest", "sqlalchemy", "bokeh", "tornado", "zmq",
        "setuptools", "pip", "docutils", "jinja2",
        # 只读取 PNG 素材，排除不用的图片格式插件（AVIF 一项就约 8MB）
        "PIL.AvifImagePlugin", "PIL._avif",
        "PIL.WebPImagePlugin", "PIL._webp",
        "PIL.ImageCms", "PIL._imagingcms",
        "PIL.ImageGrab", "PIL.ImageShow", "PIL.ImageQt",
        "PIL.BmpImagePlugin", "PIL.GifImagePlugin", "PIL.JpegImagePlugin",
        "PIL.Jpeg2KImagePlugin", "PIL.PpmImagePlugin", "PIL.TiffImagePlugin",
        "PIL.IcoImagePlugin", "PIL.MpoImagePlugin", "PIL.FpxImagePlugin",
        "PIL.MicImagePlugin",
    ],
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
    name="桌面时钟",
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
