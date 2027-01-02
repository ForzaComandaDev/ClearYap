# ClearYap

**100% Local AI Voice De-Noiser & Studio Mastering Desktop App — Zero-Lag Windows XP Edition**

ClearYap is an offline, privacy-first audio enhancement application built in Python. It removes background noise using **DeepFilterNet3** neural audio enhancement and applies a configurable studio vocal mastering chain powered by **Spotify Pedalboard**, wrapped in a nostalgic **Windows XP / Classic desktop UI** built with Gradio.

No cloud APIs, no telemetry, and no audio ever leaves your computer.

---

## Download Windows Installer (`v1.0.1` — CUDA + CPU)

Just like MSI Afterburner, ClearYap ships as a lightweight native **Windows Setup Wizard** (~1 MB) that installs everything cleanly (including portable Python 3.11, Start Menu & Desktop shortcuts, and a proper Windows Uninstaller) and lets you choose your engine during setup:

- **NVIDIA GPU (CUDA 12.1):** Auto-detected on RTX / GTX GPUs — ultra-fast AI denoising with **<5% CPU usage** and zero PC lag.
- **Universal CPU Mode:** Lightweight (~240 MB) — optimized with low-impact OS priority and smart thread capping so it runs smoothly on any 64-bit Windows PC without lagging your desktop.

### Install Steps
1. Go to **[Releases](https://github.com/ForzaComandaDev/ClearYap/releases/latest)** and download **`ClearYap-Setup-v1.0.1.exe`**.
2. *(Optional)* Verify its integrity against **`SHA256SUMS.txt`**:
   ```powershell
   Get-FileHash -Algorithm SHA256 .\ClearYap-Setup-v1.0.1.exe
   ```
3. Double-click **`ClearYap-Setup-v1.0.1.exe`**, choose your install folder and engine (**NVIDIA CUDA 12.1** or **Universal CPU**), and launch **ClearYap** from your Desktop or Start Menu.

> Looking for the older standalone portable ZIP without installer? **`v1.0.0`** remains available under [Releases](https://github.com/ForzaComandaDev/ClearYap/releases/tag/v1.0.0) as a legacy fallback.

---

## Key Features & Zero-Lag Optimizations (`v1.0.1`)

- **Zero PC Lag Architecture:**
  - Runs at Windows **`BELOW_NORMAL_PRIORITY_CLASS`** so your mouse, games, browser, and desktop always stay responsive.
  - Smart CPU thread cap (`<= 50%` cores, max 4 threads) on CPU mode — never pins your CPU to 100%.
  - **0% Idle CPU:** Strictly on-demand AI model loading (no aggressive background warmup at startup) + automatic memory cleanup (`gc.collect` / `torch.cuda.empty_cache`) after processing.
  - **Auto-Shutdown on Close:** Dedicated lightweight app window automatically stops the local server the moment you close it — zero lingering background processes.
  - Lightweight single-layer Windows XP CSS (no expensive scroll repaints).
- **Neural Noise Removal (DeepFilterNet3):** Cached singleton model with 30 s overlap-add chunking for long podcasts/recordings.
- **Studio DSP Mastering Chain (Spotify Pedalboard):**
  - **High-Pass Filter** (20–250 Hz rumble & plosive cut)
  - **Mud Reduction** (`~350 Hz` Peak Filter)
  - **Vocal Clarity Boost** (`~3.5 kHz` Peak Filter)
  - **Dynamic Compressor** with smooth proportional makeup gain
  - **Brickwall Limiter (`-1.0 dB`)**
- **4 One-Click Studio Presets:** **Podcast**, **Singing Vocals (`🎤 Cantando`)**, **Natural**, and **High Noise**.
- **Universal Audio Input:** Supports **WAV, MP3, M4A, FLAC, OGG** (mono, stereo, multichannel) with fast C++ resampling to `48 kHz` and guaranteed 16-bit PCM WAV output.

---

## Project Architecture

```text
ClearYap/
├── app.py                   # Zero-lag Gradio UI (Windows XP Edition) & auto-closing desktop launcher
├── audio_processor.py       # Decoupled AI + DSP engine (DeepFilterNet3 + Spotify Pedalboard)
├── requirements.txt         # NVIDIA GPU (CUDA 12.1) dependencies
├── requirements-cpu.txt     # Universal CPU dependencies
├── assets/
│   └── clearyap.ico         # Custom Windows XP retro icon
├── installer/
│   ├── launcher.cs          # Native C# ClearYap.exe launcher (BelowNormal priority, ~20 KB)
│   ├── setup_env.ps1        # Portable Python 3.11 + CUDA/CPU environment bootstrapper
│   └── ClearYapSetup.iss    # Inno Setup 6 Windows Setup Wizard script
├── SHA256SUMS.txt           # SHA-256 verification checksums
└── LICENSE                  # MIT License
```

---

## Building the Installer From Source

Requires Windows 10/11 (built-in `.NET csc.exe`) and [Inno Setup 6](https://jrsoftware.org/isinfo.php):

```powershell
# 1. Compile the native lightweight launcher (ClearYap.exe)
C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe /nologo /target:winexe /optimize+ /win32icon:assets\clearyap.ico /r:System.Windows.Forms.dll /out:installer\ClearYap.exe installer\launcher.cs

# 2. Build ClearYap-Setup-v1.0.1.exe with Inno Setup 6
& "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe" installer\ClearYapSetup.iss
```

---

## SHA-256 Checksum Verification

Official SHA-256 checksums are published in [`SHA256SUMS.txt`](SHA256SUMS.txt) and attached to every GitHub Release.

```text
c00d7cbfea3abc42f3abf1b15a77b2912f61185f694ffc0327adbb09c2692e78  ClearYap-Setup-v1.0.1.exe
```

```powershell
Get-FileHash -Algorithm SHA256 .\ClearYap-Setup-v1.0.1.exe
```

---

## License

This project is licensed under the [MIT License](LICENSE).
