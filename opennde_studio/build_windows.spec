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

from pathlib import Path

ROOT = Path(SPECPATH)
SRC = ROOT / "src" / "opennde_studio"

a = Analysis(
    [str(SRC / "main.py")],
    pathex=[str(ROOT / "src")],
    binaries=[],
    datas=[
        (str(SRC / "resources" / "schemas" / "*.json"), "opennde_studio/resources/schemas"),
        (str(SRC / "resources" / "themes" / "*.qss"), "opennde_studio/resources/themes"),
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

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="OpenNDE_Studio",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch="x86_64",
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name="OpenNDE_Studio",
)
