# -*- mode: python ; coding: utf-8 -*-
"""
PyInstaller spec para compilar ClearYap MK-IV como aplicacion de escritorio Windows (.exe).

Usa modo --onedir (dist/ClearYap/ClearYap.exe) para arranque instantaneo (~2 s)
sin descomprimir gigabytes en %TEMP% en cada ejecucion, empaquetando todos los
pesos de DeepFilterNet3, FFmpeg, Spotify Pedalboard, PyTorch y Gradio 100% offline.
"""

from pathlib import Path
from PyInstaller.utils.hooks import collect_all, copy_metadata

PROJECT_DIR = Path(SPECPATH).resolve()
MODELS_DIR = PROJECT_DIR / "models" / "DeepFilterNet3"
ICON_PATH = PROJECT_DIR / "assets" / "clearyap.ico"

datas = []
binaries = []
hiddenimports = [
    "audio_processor",
    "uvicorn.logging",
    "uvicorn.loops",
    "uvicorn.loops.auto",
    "uvicorn.protocols",
    "uvicorn.protocols.http",
    "uvicorn.protocols.http.auto",
    "uvicorn.protocols.websockets",
    "uvicorn.protocols.websockets.auto",
    "uvicorn.lifespan",
    "uvicorn.lifespan.on",
    "df.enhance",
    "df.deepfilternet3",
    "df.model",
    "df.io",
    "df.utils",
    "df.logger",
    "df.modules",
    "df.checkpoint",
    "libdf",
    "torchaudio.functional",
    "imageio_ffmpeg",
]

# Recolectar recursos, binarios nativos y frontend completo de cada libreria clave
for pkg in (
    "gradio",
    "gradio_client",
    "safehttpx",
    "groovy",
    "hf_gradio",
    "df",
    "libdf",
    "pedalboard",
    "soundfile",
    "imageio_ffmpeg",
    "torchaudio",
):
    pkg_datas, pkg_bins, pkg_hidden = collect_all(pkg)
    datas += pkg_datas
    binaries += pkg_bins
    hiddenimports += pkg_hidden

# Metadatos dist-info necesarios para importlib.metadata en tiempo de ejecucion
for dist_name in (
    "gradio",
    "gradio_client",
    "deepfilternet",
    "deepfilterlib",
    "pedalboard",
    "torch",
    "torchaudio",
    "numpy",
    "soundfile",
    "packaging",
    "imageio_ffmpeg",
    "huggingface_hub",
    "pydantic",
    "fastapi",
    "uvicorn",
):
    try:
        datas += copy_metadata(dist_name)
    except Exception:
        pass

# Empaquetar pesos de DeepFilterNet3 dentro del ejecutable (100% offline en cualquier PC)
if MODELS_DIR.is_dir():
    datas.append((str(MODELS_DIR), "models/DeepFilterNet3"))

a = Analysis(
    [str(PROJECT_DIR / "app.py")],
    pathex=[str(PROJECT_DIR)],
    binaries=binaries,
    datas=datas,
    hiddenimports=list(dict.fromkeys(hiddenimports)),
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        "tkinter",
        "_tkinter",
        "matplotlib",
        "IPython",
        "jupyter",
        "notebook",
        "pytest",
        "sphinx",
        "mypy",
        "black",
    ],
    noarchive=False,
    optimize=0,
    # Evita errores de inspect.getsource en Gradio dentro del ejecutable congelado
    module_collection_mode={
        "gradio": "py",
        "gradio_client": "py",
    },
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="ClearYap",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=str(ICON_PATH) if ICON_PATH.is_file() else None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="ClearYap",
)
