# -*- mode: python ; coding: utf-8 -*-
import os
import sys

from PyInstaller.utils.hooks import collect_data_files, copy_metadata

ort_datas = copy_metadata("onnxruntime-directml") + collect_data_files(
    "onnxruntime",
    includes=["LICENSE", "Privacy.md", "ThirdPartyNotices.txt"],
    include_py_files=False,
)

runtime_bins = []
for dll in ("vcruntime140.dll", "vcruntime140_1.dll", "msvcp140.dll", "concrt140.dll"):
    for base in (sys.base_prefix, os.path.dirname(sys.executable),
                 r"C:\Windows\System32"):
        path = os.path.join(base, dll)
        if os.path.isfile(path):
            runtime_bins.append((path, "."))
            break

a = Analysis(
    ["run_vero.py"],
    pathex=[],
    binaries=runtime_bins,
    datas=ort_datas + [
        ("models/*.onnx", "models"),
        ("runtime/video/windows", "runtime/video/windows"),
        ("LICENSE", "licenses"),
        ("THIRD_PARTY_NOTICES.md", "licenses"),
        ("MODELS.md", "licenses"),
        ("FFMPEG_SOURCE.md", "licenses"),
        ("docs/VIDEO_TEST_REPORT.md", "licenses"),
        ("app/assets/logo.png", "app/assets"),
        ("app/assets/vero.ico", "app/assets"),
        ("app/assets/model_icons/*.png", "app/assets/model_icons"),
    ],
    hiddenimports=[],
    hookspath=[],
    runtime_hooks=[],
    excludes=["torch", "onnx", "einops", "tkinter", "pytest", "scipy", "matplotlib"],
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="VERO",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    icon="app/assets/vero.ico",
    version="app/version_info.txt",
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="VERO",
)
