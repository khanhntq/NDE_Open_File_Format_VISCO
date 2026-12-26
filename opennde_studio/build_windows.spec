# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller specification for packaging OpenNDE Studio by VISCO on Windows 10/11 (64-bit).

Note on GNU LGPL v3 compliance (PySide6 / Qt 6):
Packaged in one-directory (COLLECT) mode so Qt 6 / PySide6 shared libraries remain separate
dynamically loaded binaries alongside LICENSE, NOTICE, and THIRD_PARTY_LICENSES.md.

Build on Windows:
    cd opennde_studio
    pip install -e ".[dev]"
    pyinstaller --clean --noconfirm build_windows.spec
"""

import re
import sys
from pathlib import Path

ROOT = Path(SPECPATH)
SRC = ROOT / "src" / "opennde_studio"


def _read_app_version() -> str:
    init_text = (SRC / "__init__.py").read_text(encoding="utf-8")
    m = re.search(r'__version__\s*=\s*"([^"]+)"', init_text)
    return m.group(1) if m else "1.10.0"


def _build_win32_version_info(version_str: str):
    """Build Windows PE VSVersionInfo metadata synced from __version__ (consistent with Inno Setup)."""
    if sys.platform != "win32":
        return None
    from PyInstaller.utils.win32.versioninfo import (
        FixedFileInfo,
        StringFileInfo,
        StringStruct,
        StringTable,
        VarFileInfo,
        VarStruct,
        VSVersionInfo,
    )

    parts = [int(p) for p in re.findall(r"\d+", version_str)[:4]]
    while len(parts) < 4:
        parts.append(0)
    ver_tuple = tuple(parts[:4])
    ver_4 = ".".join(str(x) for x in ver_tuple)

    return VSVersionInfo(
        ffi=FixedFileInfo(
            filevers=ver_tuple,
            prodvers=ver_tuple,
            mask=0x3F,
            flags=0x0,
            OS=0x40004,  # VOS_NT_WINDOWS32
            fileType=0x1,  # VFT_APP
            subtype=0x0,
            date=(0, 0),
        ),
        kids=[
            StringFileInfo(
                [
                    StringTable(
                        "040904B0",
                        [
                            StringStruct("CompanyName", "Vietnam Inspection Solutions Co., Ltd. (VISCO)"),
                            StringStruct(
                                "FileDescription",
                                "OpenNDE Studio — NDE Open File Format Inspection & Weld Merge",
                            ),
                            StringStruct("FileVersion", ver_4),
                            StringStruct("InternalName", "OpenNDE_Studio"),
                            StringStruct(
                                "LegalCopyright",
                                "Copyright (c) 2025 Evident; Copyright (c) 2026 VISCO (MIT License)",
                            ),
                            StringStruct("OriginalFilename", "OpenNDE_Studio.exe"),
                            StringStruct("ProductName", "OpenNDE Studio"),
                            StringStruct("ProductVersion", ver_4),
                        ],
                    )
                ]
            ),
            VarFileInfo([VarStruct("Translation", [1033, 1200])]),
        ],
    )


APP_VERSION = _read_app_version()
WIN_VERSION_INFO = _build_win32_version_info(APP_VERSION)

a = Analysis(
    [str(SRC / "main.py")],
    pathex=[str(ROOT / "src")],
    binaries=[],
    datas=[
        (str(SRC / "resources" / "schemas" / "*.json"), "opennde_studio/resources/schemas"),
        (str(SRC / "resources" / "themes" / "*.qss"), "opennde_studio/resources/themes"),
        (str(SRC / "resources" / "palettes" / "*.pal"), "opennde_studio/resources/palettes"),
        (str(ROOT / "LICENSE"), "."),
        (str(ROOT / "NOTICE"), "."),
        (str(ROOT / "THIRD_PARTY_LICENSES.md"), "."),
        (str(ROOT / "LICENSE"), "opennde_studio/resources/legal"),
        (str(ROOT / "NOTICE"), "opennde_studio/resources/legal"),
        (str(ROOT / "THIRD_PARTY_LICENSES.md"), "opennde_studio/resources/legal"),
    ],
    hiddenimports=[
        "h5py.defs",
        "h5py.utils",
        "h5py.h5ac",
        "h5py._proxy",
        "pyqtgraph.graphicsItems.ViewBox.axisCtrlTemplate_pyside6",
        "pyqtgraph.graphicsItems.PlotItem.plotConfigTemplate_pyside6",
        "pyqtgraph.imageview.ImageViewTemplate_pyside6",
        "fastjsonschema",
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["tkinter", "matplotlib", "PyQt5", "PyQt6"],
    noarchive=False,
)

pyz = PYZ(a.pure)

# NOTE: upx=False is mandatory for Windows SmartScreen / Defender reputation and valid Authenticode signing.
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="OpenNDE_Studio",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch="x86_64",
    version=WIN_VERSION_INFO,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="OpenNDE_Studio",
)
