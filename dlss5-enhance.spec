# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec: one file, console subsystem, GUI hides the console itself."""

import re
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_dynamic_libs

VERSION = re.search(
    r'__version__ = "([^"]+)"',
    Path("dlss5_enhance/__init__.py").read_text(encoding="utf-8"),
).group(1)
_numbers = [int(part) for part in VERSION.split(".")]
_numbers += [0] * (4 - len(_numbers))
VERSION_FILE = Path("build") / "version_info.txt"
VERSION_FILE.parent.mkdir(parents=True, exist_ok=True)
VERSION_FILE.write_text(
    f"""VSVersionInfo(
  ffi=FixedFileInfo(
    filevers={tuple(_numbers)},
    prodvers={tuple(_numbers)},
    mask=0x3f,
    flags=0x0,
    OS=0x40004,
    fileType=0x1,
    subtype=0x0,
    date=(0, 0),
  ),
  kids=[
    StringFileInfo([
      StringTable(
        '040904B0',
        [
          StringStruct('CompanyName', 'dlss5-enhance'),
          StringStruct('FileDescription', 'DLSS 5 / Topaz upscale and enhance'),
          StringStruct('FileVersion', '{VERSION}'),
          StringStruct('InternalName', 'DLSS5-Enhance'),
          StringStruct('OriginalFilename', 'DLSS5-Enhance.exe'),
          StringStruct('ProductName', 'dlss5-enhance'),
          StringStruct('ProductVersion', '{VERSION}'),
        ],
      )
    ]),
    VarFileInfo([VarStruct('Translation', [1033, 1200])]),
  ],
)
""",
    encoding="utf-8",
)

datas = collect_data_files("tkinterdnd2") + [("dlss5-enhance.ico", ".")]
binaries = collect_dynamic_libs("tkinterdnd2")

a = Analysis(
    ["dlss5_entry.py"],
    pathex=["."],
    binaries=binaries,
    datas=datas,
    hiddenimports=["websocket", "tkinterdnd2"],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        "numpy",
        "PIL",
        "matplotlib",
        "scipy",
        "pandas",
        "PyQt5",
        "PySide2",
        "pytest",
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
    name="DLSS5-Enhance",
    icon="dlss5-enhance.ico",
    version=str(VERSION_FILE),
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    runtime_tmpdir=None,
    console=True,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
