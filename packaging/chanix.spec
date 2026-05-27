# -*- mode: python ; coding: utf-8 -*-

from pathlib import Path
import sys

from PyInstaller.utils.hooks import collect_all, collect_data_files, collect_submodules

ROOT = Path(SPECPATH).parent
sys.path.insert(0, str(ROOT))

pyqt_datas, pyqt_binaries, pyqt_hiddenimports = collect_all("PyQt6")
chanix_datas = collect_data_files("chanix", includes=["db/*.sql"])
chanix_hiddenimports = collect_submodules("chanix")

a = Analysis(
    [str(Path(SPECPATH) / "pyinstaller_entry.py")],
    pathex=[str(ROOT)],
    binaries=pyqt_binaries,
    datas=[*pyqt_datas, *chanix_datas],
    hiddenimports=[*pyqt_hiddenimports, *chanix_hiddenimports],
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
    [],
    exclude_binaries=True,
    name="Chanix",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name="Chanix",
)
