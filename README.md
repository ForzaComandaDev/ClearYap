# ClearYap

**100% Local AI Voice De-Noiser & Studio Mastering Desktop/Web Application — Windows XP Edition**

ClearYap is an offline, privacy-first audio enhancement application built in Python. It removes background noise using **DeepFilterNet3** neural audio enhancement and applies a configurable studio vocal mastering chain powered by **Spotify Pedalboard**, wrapped in a nostalgic **Windows XP / Classic desktop UI** built with Gradio.

No cloud APIs, no telemetry, and no audio ever leaves your computer.

---

## Features

- **100% Local & Private Processing:** Runs completely offline on your GPU (NVIDIA CUDA) or CPU with automatic fallback.
- **Neural Noise Removal (DeepFilterNet3):** Cached singleton model loaded once into memory with chunked overlap-add streaming (30 s chunks / 0.5 s crossfade) to process long recordings smoothly even on modest laptops.
- **Studio DSP Mastering Chain (Spotify Pedalboard):**
  - **High-Pass Filter:** Removes low-end rumble, desk thumps, and HVAC hum (20–250 Hz).
  - **Mud Reduction (`~350 Hz` Peak Filter):** Cleans boxy/muddy vocal frequencies.
  - **Vocal Clarity Boost (`~3.5 kHz` Peak Filter):** Enhances speech presence and intelligibility.
  - **Dynamic Compressor:** Evens out vocal peaks with gentle automatic makeup gain.
  - **Brickwall Limiter (`-1.0 dB`):** Prevents digital clipping on the final output.
- **Fast C++ Audio Pipeline:** Native C++ resampling to `48 kHz` via Pedalboard / bundled FFmpeg (`imageio-ffmpeg`), supporting **WAV, MP3, M4A, FLAC, OGG**, mono, stereo, and multichannel audio, always exporting a valid **48 kHz 16-bit PCM WAV**.
- **Classic Windows XP Desktop UI:** Bliss sky-and-meadow wallpaper backdrop, Luna royal-blue window chrome, classic 3D beveled panels, quick studio presets, black Command Prompt-style telemetry monitor, A/B audio players, and a classic Windows XP taskbar.
- **Standalone Windows `.exe` Packaging:** Includes a tuned `ClearYap.spec` for PyInstaller (`--onedir` for fast ~5 s startup) and a custom pixel-retro icon (`assets/clearyap.ico`).

---

## Project Architecture

```text
ClearYap/
├── app.py               # Gradio UI (Windows XP Edition) & desktop app-mode launcher
├── audio_processor.py   # Decoupled AI + DSP audio engine (DeepFilterNet3 + Pedalboard)
├── requirements.txt     # Python dependencies (PyTorch CUDA 12.1 / CPU, DeepFilterNet, Pedalboard, Gradio)
├── ClearYap.spec        # PyInstaller specification for building standalone ClearYap.exe
├── assets/
│   └── clearyap.ico     # Custom Windows XP retro audio window icon
├── SHA256SUMS.txt       # SHA-256 verification checksums for ClearYap.exe and source files
└── LICENSE              # MIT License
```

---

## Quick Start (From Source)

> **Python Version Note:** Use **Python 3.10 or 3.11** on Windows (`deepfilterlib 0.5.6` provides precompiled Windows wheels up to Python 3.11).

```powershell
# 1. Clone the repository
git clone https://github.com/ForzaComandaDev/ClearYap.git
cd ClearYap

# 2. Create and activate a Python 3.11 virtual environment
py -3.11 -m venv venv
.\venv\Scripts\Activate.ps1

# 3. Install dependencies (NVIDIA CUDA 12.1 by default)
python -m pip install --upgrade pip
pip install -r requirements.txt

# 4. Run ClearYap
python app.py
```

### CPU-Only Installation
If your computer does not have an NVIDIA GPU, install the lighter CPU builds of PyTorch before installing the remaining packages:

```powershell
pip install torch==2.5.1 torchaudio==2.5.1 --index-url https://download.pytorch.org/whl/cpu
pip install deepfilternet==0.5.6 pedalboard "numpy>=1.24.0,<2.0.0" "soundfile>=0.12.1,<0.13.0" "packaging>=23.0,<24.0" imageio-ffmpeg gradio
```

---

## Building the Standalone Windows `.exe`

```powershell
.\venv\Scripts\Activate.ps1
pyinstaller --noconfirm ClearYap.spec
```

The standalone bundle is created at `dist/ClearYap/ClearYap.exe`. It automatically launches in a clean desktop window and keeps all models (`DeepFilterNet3`), FFmpeg, and DSP libraries self-contained offline.

---

## SHA-256 Checksum Verification

Checksums for the compiled executable and repository source files are published in [`SHA256SUMS.txt`](SHA256SUMS.txt).

```text
9c4255d134f0cda4b4ffd35f250913a16d0834b7c7e628a964f114cb9631760a  dist/ClearYap/ClearYap.exe
db171cca38b627f288b5ceb3b0bcb4780a03c27a0a0d118cb5f787e34eefa147  app.py
41349ccc23bcab028213248d97d7d342bace7f8f4beb1d3fa69608fea3bdf7fb  audio_processor.py
af1d6237e82b8873c782ee6272000d4f77ab6ad79257e2a92afb913ece0937ef  requirements.txt
404bfd1630327784c18d2493d2ab00de1f9032f5df02359f25385ce23b71b75e  ClearYap.spec
70add945ddf63189c4c84910f7f247ab8a10efb3e7454ba8e976a1f89f9cabd6  assets/clearyap.ico
```

### Verify on Windows (PowerShell)
```powershell
Get-FileHash -Algorithm SHA256 .\dist\ClearYap\ClearYap.exe
```

### Verify on Linux / macOS / Git Bash
```bash
sha256sum -c SHA256SUMS.txt
```

---

## Tech Stack

- **AI Denoising:** [DeepFilterNet3](https://github.com/Rikorose/DeepFilterNet) (`deepfilternet`, `torch`, `torchaudio`)
- **Studio DSP & Resampling:** [Spotify Pedalboard](https://github.com/spotify/pedalboard)
- **Audio I/O:** `soundfile`, `numpy`, `imageio-ffmpeg`
- **Desktop / Web UI:** [Gradio](https://www.gradio.app/)
- **Executable Packaging:** [PyInstaller](https://pyinstaller.org/)

---

## License

This project is licensed under the [MIT License](LICENSE).
