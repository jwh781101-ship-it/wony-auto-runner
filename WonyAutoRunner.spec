# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller 빌드 정의 (onefile / noconsole).

v3 는 브라우저 확장·Playwright 가 전혀 없다. 표준 라이브러리 + Pillow + pystray 만
묶어서 WonyAutoRunner.exe 하나로 만든다.
"""

datas = [
    ("app/web", "app/web"),
    ("assets", "assets"),
]
binaries = []
hiddenimports = [
    "pystray._win32",
    "pystray._base",
    "pystray._util",
    "pystray._util.win32",
    "six",
    "six.moves",
    "PIL.Image",
    "PIL.ImageDraw",
    "PIL.ImageFont",
    "PIL.ImageGrab",
]

a = Analysis(
    ["main.py"],
    pathex=[],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["tkinter", "test", "unittest", "pydoc_data", "playwright", "pyee", "greenlet"],
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="WonyAutoRunner",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon="assets/wony.ico",
)
