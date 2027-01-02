<#
.SYNOPSIS
    ClearYap v1.0.1 Environment Installer (invoked by ClearYap-Setup-v1.0.1.exe).
    Installs portable Python 3.11.9, creates a local virtual environment, installs
    either NVIDIA CUDA 12.1 or Universal CPU dependencies, and caches DeepFilterNet3 weights.
#>
param(
    [Parameter(Mandatory = $true)]
    [string]$InstallDir,

    [Parameter(Mandatory = $true)]
    [ValidateSet("cuda", "cpu")]
    [string]$Mode
)

$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12

$logDir = Join-Path $InstallDir "logs"
New-Item -ItemType Directory -Force -Path $logDir | Out-Null
try { Start-Transcript -Path (Join-Path $logDir "install.log") -Force | Out-Null } catch {}

Write-Host "============================================================" -ForegroundColor Cyan
Write-Host "  ClearYap v1.0.1 Setup - Configuring Local Audio Engine" -ForegroundColor Cyan
Write-Host "  Target Folder : $InstallDir" -ForegroundColor Gray
Write-Host "  Engine Mode   : $($Mode.ToUpper())" -ForegroundColor Yellow
Write-Host "============================================================" -ForegroundColor Cyan
Write-Host ""

Set-Location -Path $InstallDir

$pyDir = Join-Path $InstallDir ".python311"
$pyExe = Join-Path $pyDir "python.exe"
$venvDir = Join-Path $InstallDir "venv"
$venvPy = Join-Path $venvDir "Scripts\python.exe"
$tmpDir = Join-Path $InstallDir ".setup_tmp"

New-Item -ItemType Directory -Force -Path $tmpDir | Out-Null
$env:TMP = $tmpDir
$env:TEMP = $tmpDir

try {
    # -------------------------------------------------------------------------
    # Step 1: Portable Python 3.11.9 (Official PSF NuGet package - full venv/pip)
    # -------------------------------------------------------------------------
    if (-not (Test-Path $pyExe)) {
        Write-Host "[1/4] Downloading portable Python 3.11.9 runtime (~28 MB)..." -ForegroundColor Green
        $nupkgZip = Join-Path $tmpDir "python-3.11.9.zip"
        $extractDir = Join-Path $tmpDir "py_extract"

        $wc = New-Object System.Net.WebClient
        $wc.DownloadFile("https://www.nuget.org/api/v2/package/python/3.11.9", $nupkgZip)

        Write-Host "      Extracting Python 3.11.9..." -ForegroundColor Gray
        Add-Type -AssemblyName System.IO.Compression.FileSystem
        [System.IO.Compression.ZipFile]::ExtractToDirectory($nupkgZip, $extractDir)

        $toolsDir = Join-Path $extractDir "tools"
        if (-not (Test-Path (Join-Path $toolsDir "python.exe"))) {
            throw "Portable Python package did not contain tools\python.exe."
        }
        if (Test-Path $pyDir) {
            Remove-Item -Path $pyDir -Recurse -Force
        }
        Move-Item -Path $toolsDir -Destination $pyDir -Force
        Remove-Item -Path $nupkgZip, $extractDir -Recurse -Force -ErrorAction SilentlyContinue
    } else {
        Write-Host "[1/4] Portable Python 3.11.9 already present." -ForegroundColor Green
    }

    # -------------------------------------------------------------------------
    # Step 2: Create local virtual environment
    # -------------------------------------------------------------------------
    Write-Host "[2/4] Creating local virtual environment..." -ForegroundColor Green
    if (-not (Test-Path $venvPy)) {
        & $pyExe -m venv $venvDir
        if ($LASTEXITCODE -ne 0) { throw "Failed to create virtual environment." }
    }

    & $venvPy -m pip install --upgrade pip --no-cache-dir --disable-pip-version-check
    if ($LASTEXITCODE -ne 0) { throw "Failed to upgrade pip." }

    # -------------------------------------------------------------------------
    # Step 3: Install chosen engine (NVIDIA CUDA 12.1 or Universal CPU)
    # -------------------------------------------------------------------------
    if ($Mode -eq "cuda") {
        $reqFile = Join-Path $InstallDir "requirements.txt"
        Write-Host "[3/4] Installing NVIDIA GPU CUDA 12.1 engine + DeepFilterNet3 + Pedalboard + Gradio..." -ForegroundColor Green
        Write-Host "      (Download size ~2.5 GB - runs ultra-fast on RTX/GTX with <5% CPU usage)" -ForegroundColor Gray
    } else {
        $reqFile = Join-Path $InstallDir "requirements-cpu.txt"
        Write-Host "[3/4] Installing Universal CPU engine + DeepFilterNet3 + Pedalboard + Gradio..." -ForegroundColor Green
        Write-Host "      (Lightweight download ~240 MB - runs smoothly on any Windows PC)" -ForegroundColor Gray
    }

    & $venvPy -m pip install --no-cache-dir --disable-pip-version-check -r $reqFile
    if ($LASTEXITCODE -ne 0) { throw "Package installation failed (exit code $LASTEXITCODE)." }

    # -------------------------------------------------------------------------
    # Step 4: Pre-download DeepFilterNet3 weights locally (8.3 MB -> 100% offline)
    # -------------------------------------------------------------------------
    Write-Host "[4/4] Caching DeepFilterNet3 AI model weights locally (8.3 MB)..." -ForegroundColor Green
    & $venvPy -c "import sys; sys.path.insert(0, r'$InstallDir'); import audio_processor as ap; print('Engine ready:', ap.preload_model())"
    if ($LASTEXITCODE -ne 0) {
        Write-Host "Warning: Could not pre-cache model weights now; they will download on first use." -ForegroundColor Yellow
    }

    Write-Host ""
    Write-Host "ClearYap v1.0.1 installation completed successfully!" -ForegroundColor Green
    exit 0
}
catch {
    Write-Host ""
    Write-Host "ERROR during ClearYap setup: $_" -ForegroundColor Red
    exit 1
}
finally {
    Remove-Item -Path $tmpDir -Recurse -Force -ErrorAction SilentlyContinue
    try { Stop-Transcript | Out-Null } catch {}
}
