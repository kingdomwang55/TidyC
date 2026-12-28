# -*- mode: python ; coding: utf-8 -*-

from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_submodules


ROOT = Path.cwd()


datas = [
    (str(ROOT / "rules"), "rules"),
    (str(ROOT / "scripts" / "powershell"), "scripts/powershell"),
    (str(ROOT / "docs"), "docs"),
    (str(ROOT / "config.example.yaml"), "."),
    (str(ROOT / "README.md"), "."),
    (str(ROOT / "assets" / "branding" / "tidyc-deluxe.png"), "assets/branding"),
    (str(ROOT / "LICENSE"), "."),
    (str(ROOT / "SECURITY.md"), "."),
]
datas += collect_data_files("textual")

hiddenimports = collect_submodules("textual")


a = Analysis(
    [str(ROOT / "main.py")],
    pathex=[str(ROOT)],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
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
    name="tidyc",
    icon=str(ROOT / "assets" / "branding" / "tidyc-deluxe.ico"),
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=True,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
