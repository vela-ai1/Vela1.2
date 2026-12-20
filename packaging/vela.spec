# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for Vela (Windows, onedir with bundled offline voice model).

Build from the repo root:
    .venv\\Scripts\\python.exe -m PyInstaller packaging\\vela.spec --noconfirm --clean
Outputs:
    dist\\Vela\\Vela.exe  (+ _internal with bundled faster-whisper base.en model)
"""

from pathlib import Path

from PyInstaller.utils.hooks import collect_all

ROOT = Path(SPECPATH).resolve().parent  # packaging/ -> repo root

MODEL_DIR = ROOT / "models" / "base.en"
# Only the files faster-whisper needs at runtime (skip download caches/readmes).
datas = [
    (str(MODEL_DIR / _name), "models/base.en")
    for _name in ("config.json", "model.bin", "tokenizer.json", "vocabulary.txt")
]
binaries = []
hiddenimports = [
    "win32com",
    "win32com.client",
    "win32com.server",
    "pythoncom",
    "pywintypes",
    "win32api",
    "win32con",
    "pyttsx3.drivers",
    "pyttsx3.drivers.sapi5",
]

for pkg in (
    "faster_whisper",
    "ctranslate2",
    "onnxruntime",
    "av",
    "sounddevice",
    "_sounddevice_data",
    "pyttsx3",
    "comtypes",
    "tokenizers",
    "huggingface_hub",
):
    try:
        d, b, h = collect_all(pkg)
    except Exception as exc:  # noqa: BLE001
        print(f"warning: collect_all({pkg}) failed: {exc}")
        continue
    datas += d
    binaries += b
    hiddenimports += h

a = Analysis(
    [str(ROOT / "run_vela.pyw")],
    pathex=[str(ROOT)],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["tkinter", "matplotlib", "IPython", "pytest"],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="Vela",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    icon=str(ROOT / "assets" / "vela.ico"),
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="Vela",
)
