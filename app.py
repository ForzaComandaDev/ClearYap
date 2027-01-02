"""
ClearYap v1.0.1 — Estudio Local de Limpieza y Masterizacion Vocal (Zero-Lag Windows XP Edition).

Optimizaciones de rendimiento de interfaz y sistema:
- Sin `background-attachment: fixed` ni capas pesadas de repintado en Chromium (0% lag en GPU/UI).
- Sin calentamiento agresivo al abrir la app: 0% CPU en reposo hasta que procesas un audio.
- Prioridad de proceso `BELOW_NORMAL_PRIORITY_CLASS` en Windows para no afectar juegos ni escritorio.
- Cierre automatico del servidor local al cerrar la ventana de la aplicacion (cero procesos huerfanos).
- 4 presets de estudio limpios: Podcast, Cantando, Natural y Ruido Alto.
"""

from __future__ import annotations

import inspect
import io
import logging
import os
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path
from typing import Optional, Tuple

os.environ.setdefault("GRADIO_ANALYTICS_ENABLED", "False")
os.environ.setdefault("KMP_DUPLICATE_LIB_OK", "TRUE")


class _SafeLogStream(io.TextIOBase):
    """Stream seguro con `.isatty()` para ejecucion sin ventana de consola (`pythonw.exe`)."""

    def __init__(self, log_path: Optional[Path] = None) -> None:
        self._file = None
        if log_path is not None:
            try:
                log_path.parent.mkdir(parents=True, exist_ok=True)
                self._file = open(log_path, "a", encoding="utf-8", buffering=1)
            except OSError:
                self._file = None

    def write(self, s: str) -> int:
        if self._file is not None:
            try:
                return self._file.write(s)
            except Exception:
                return len(s)
        return len(s)

    def flush(self) -> None:
        if self._file is not None:
            try:
                self._file.flush()
            except Exception:
                pass

    def isatty(self) -> bool:
        return False


def _ensure_valid_stdio() -> None:
    if sys.stdout is None or sys.stderr is None:
        base_dir = Path(__file__).resolve().parent
        stream = _SafeLogStream(base_dir / "logs" / "clearyap.log")
        if sys.stdout is None:
            sys.stdout = stream
        if sys.stderr is None:
            sys.stderr = stream


_ensure_valid_stdio()

import gradio as gr  # noqa: E402

from audio_processor import (  # noqa: E402
    AudioLoadError,
    AudioProcessingError,
    FFmpegMissingError,
    MasteringConfig,
    ModelInferenceError,
    OUTPUTS_DIR,
    get_device_info,
    process_audio_file,
    set_low_impact_priority,
)

set_low_impact_priority()

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
logger = logging.getLogger("clearyap.app")


# =============================================================================
# Presets de estudio vocal
# =============================================================================

PRESETS = {
    "podcast": (True, 80, -3.0, 3.0, -18.0),
    "singing": (True, 90, -2.5, 4.5, -22.0),
    "natural": (True, 65, -1.5, 1.5, -14.0),
    "noisy": (True, 110, -4.5, 4.0, -22.0),
}


def apply_preset(preset_key: str) -> Tuple[bool, float, float, float, float, str]:
    """Carga un perfil preconfigurado en los controles de la ventana."""
    ai_on, hp, mud, clarity, comp = PRESETS[preset_key]
    labels = {
        "podcast": "`C:\\ClearYap>` Preset cargado: **Podcast / Voz Clara** (ecualización y dinámica de estudio).",
        "singing": (
            "`C:\\ClearYap>` Preset cargado: **Voz Cantando** "
            "(HPF 90 Hz, cuerpo limpio -2.5 dB @ 350 Hz, brillo vocal +4.5 dB @ 3.5 kHz, compresión -22 dB). "
            "*Tip: si grabaste en cabina silenciosa, puedes desactivar IA para preservar aún más vibrato natural.*"
        ),
        "natural": "`C:\\ClearYap>` Preset cargado: **Voz Natural** (limpieza suave conservando el timbre original).",
        "noisy": "`C:\\ClearYap>` Preset cargado: **Ambiente Ruidoso** (corte de graves firme y mayor presencia vocal).",
    }
    return ai_on, hp, mud, clarity, comp, labels[preset_key]


# =============================================================================
# Iconos SVG ligeros estilo Windows XP
# =============================================================================

XP_APP_ICON_SVG = """
<svg width="20" height="20" viewBox="0 0 24 24" fill="none" xmlns="http://www.w3.org/2000/svg" aria-hidden="true">
  <circle cx="12" cy="12" r="10" fill="#e2e8f0" stroke="#1e293b" stroke-width="1.5"/>
  <path d="M12 2 A10 10 0 0 1 21 8 L14 11 A2.5 2.5 0 0 0 12 9.5 Z" fill="#67e8f9"/>
  <path d="M12 22 A10 10 0 0 1 3 16 L10 13 A2.5 2.5 0 0 0 12 14.5 Z" fill="#c084fc"/>
  <circle cx="12" cy="12" r="3.2" fill="#ffffff" stroke="#334155" stroke-width="1.3"/>
  <circle cx="12" cy="12" r="1.2" fill="#0f172a"/>
</svg>
"""

XP_SPEAKER_SVG = """
<svg width="15" height="15" viewBox="0 0 16 16" fill="none" xmlns="http://www.w3.org/2000/svg" aria-hidden="true">
  <path d="M2 6H5L9 2.5V13.5L5 10H2V6Z" fill="#facc15" stroke="#0f172a" stroke-width="1.2" stroke-linejoin="round"/>
  <path d="M11.2 5.2C12.3 6.3 12.3 9.7 11.2 10.8" stroke="#ffffff" stroke-width="1.4" stroke-linecap="round"/>
</svg>
"""

XP_START_FLAG_SVG = """
<svg width="15" height="15" viewBox="0 0 16 16" fill="none" xmlns="http://www.w3.org/2000/svg" aria-hidden="true">
  <path d="M1.5 2.8L7.3 1.9V7.5H1.5V2.8Z" fill="#ff5722"/>
  <path d="M8.4 1.8L14.5 1V7.5H8.4V1.8Z" fill="#8bc34a"/>
  <path d="M1.5 8.5H7.3V14.1L1.5 13.2V8.5Z" fill="#03a9f4"/>
  <path d="M8.4 8.5H14.5V15L8.4 14.2V8.5Z" fill="#ffc107"/>
</svg>
"""


# =============================================================================
# CSS ultraligero estilo Windows XP (optimizado para 0% lag de repintado)
# =============================================================================

WINDOWS_XP_CSS = """
:root, .light, .dark {
    color-scheme: light;
    --xp-face: #ece9d8;
    --xp-text: #111827;
}

/* Fondo Bliss ultraligero: 1 solo gradiente estatico (sin repintado por scroll) */
body, .gradio-container {
    background: linear-gradient(180deg, #2779db 0%, #63baf5 52%, #a9e3ff 73%, #57be4b 75%, #2c8f32 100%) !important;
    color: var(--xp-text) !important;
    font-family: "Tahoma", "Segoe UI", sans-serif !important;
}

.gradio-container {
    max-width: 1160px !important;
    margin: 0 auto !important;
    padding: 12px 12px 22px 12px !important;
}

.xp-shell {
    background: var(--xp-face) !important;
    border: 3px solid #0054e3 !important;
    border-radius: 8px 8px 4px 4px !important;
    box-shadow: 0 4px 12px rgba(0, 20, 60, 0.28) !important;
    overflow: hidden !important;
    padding: 0 !important;
    gap: 0 !important;
}

.xp-titlebar {
    background: linear-gradient(180deg, #3b8cff 0%, #0a58df 30%, #0047cc 85%, #0858e6 100%);
    padding: 7px 10px 7px 11px;
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 10px;
    border-bottom: 1px solid #002e8a;
    user-select: none;
}

.xp-title-left {
    display: flex;
    align-items: center;
    gap: 8px;
    min-width: 0;
}

.xp-title-text {
    color: #ffffff;
    font-family: "Trebuchet MS", "Tahoma", sans-serif;
    font-size: 0.95rem;
    font-weight: 700;
    text-shadow: 1px 1px 0 rgba(0, 18, 66, 0.85);
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
}

.xp-title-sub {
    font-size: 0.72rem;
    font-weight: 700;
    color: #dbeafe;
    background: rgba(0, 24, 80, 0.4);
    border: 1px solid rgba(191, 219, 254, 0.45);
    border-radius: 3px;
    padding: 1px 6px;
}

.xp-win-controls {
    display: flex;
    align-items: center;
    gap: 4px;
    flex-shrink: 0;
}

.xp-cap-btn {
    width: 22px;
    height: 21px;
    border-radius: 3px;
    border: 1px solid #ffffff;
    background: linear-gradient(180deg, #5ba4ff 0%, #1d62df 100%);
    color: #ffffff;
    font-family: "Tahoma", monospace;
    font-weight: 800;
    font-size: 0.76rem;
    display: inline-flex;
    align-items: center;
    justify-content: center;
    line-height: 1;
}

.xp-cap-close {
    background: linear-gradient(180deg, #f88770 0%, #cc2b14 100%);
}

.xp-menubar {
    background: #ece9d8;
    border-bottom: 1px solid #aca899;
    padding: 4px 12px;
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: space-between;
    gap: 8px;
    font-size: 0.78rem;
    color: #111827;
}

.xp-menu-items {
    display: flex;
    gap: 14px;
}

.xp-menu-items span {
    padding: 1px 5px;
    border-radius: 2px;
}

.xp-menu-items span:hover {
    background: #316ac5;
    color: #ffffff;
}

.xp-menu-badges {
    display: flex;
    flex-wrap: wrap;
    gap: 6px;
}

.xp-status-pill {
    background: #ffffff;
    border-top: 1px solid #808080;
    border-left: 1px solid #808080;
    border-right: 1px solid #ffffff;
    border-bottom: 1px solid #ffffff;
    padding: 1px 8px;
    font-family: "Consolas", "Tahoma", monospace;
    font-size: 0.73rem;
    font-weight: 700;
    color: #003399;
}

.xp-body-row {
    background: var(--xp-face) !important;
    padding: 12px 12px 10px 12px !important;
    gap: 12px !important;
}

.xp-group {
    background: #f5f3ea !important;
    border-top: 2px solid #ffffff !important;
    border-left: 2px solid #ffffff !important;
    border-right: 2px solid #808080 !important;
    border-bottom: 2px solid #808080 !important;
    border-radius: 3px !important;
    padding: 11px 13px !important;
}

.xp-subbar {
    background: linear-gradient(90deg, #000080 0%, #1064c8 75%, #3b8ee6 100%);
    color: #ffffff;
    font-size: 0.78rem;
    font-weight: 700;
    padding: 4px 9px;
    margin: 2px 0 9px 0;
    border: 1px solid #000066;
    display: flex;
    align-items: center;
    justify-content: space-between;
}

.xp-subbar-tag {
    background: #d4d0c8;
    color: #111827;
    font-family: "Consolas", monospace;
    font-size: 0.69rem;
    font-weight: 700;
    padding: 1px 6px;
    border-top: 1px solid #ffffff;
    border-left: 1px solid #ffffff;
    border-right: 1px solid #404040;
    border-bottom: 1px solid #404040;
}

.xp-preset-row button {
    background: linear-gradient(180deg, #ffffff 0%, #e5e0cf 100%) !important;
    color: #111827 !important;
    font-family: "Tahoma", sans-serif !important;
    font-size: 0.78rem !important;
    font-weight: 700 !important;
    border-top: 2px solid #ffffff !important;
    border-left: 2px solid #ffffff !important;
    border-right: 2px solid #6b685f !important;
    border-bottom: 2px solid #6b685f !important;
    border-radius: 3px !important;
    padding: 6px 8px !important;
}

.xp-preset-row button:hover {
    border-color: #316ac5 !important;
    color: #003399 !important;
}

button.xp-go-btn {
    margin-top: 8px !important;
    background: linear-gradient(180deg, #6fd650 0%, #37a322 55%, #2c8a19 100%) !important;
    color: #ffffff !important;
    font-family: "Trebuchet MS", "Tahoma", sans-serif !important;
    font-size: 1.0rem !important;
    font-weight: 800 !important;
    text-shadow: 1px 1px 0 rgba(0, 55, 0, 0.75) !important;
    padding: 10px 18px !important;
    border-radius: 5px !important;
    border: 2px solid #1d6b10 !important;
}

button.xp-go-btn:hover {
    filter: brightness(1.06);
}

.xp-lcd-console {
    background: #0c0f14 !important;
    border-top: 2px solid #404040 !important;
    border-left: 2px solid #404040 !important;
    border-right: 2px solid #ffffff !important;
    border-bottom: 2px solid #ffffff !important;
    border-radius: 2px !important;
    padding: 9px 12px !important;
    min-height: 70px;
}

.xp-lcd-console,
.xp-lcd-console p,
.xp-lcd-console li,
.xp-lcd-console strong {
    color: #52ff88 !important;
    font-family: "Consolas", "Lucida Console", monospace !important;
    font-size: 0.82rem !important;
}

.xp-lcd-console code {
    background: rgba(82, 255, 136, 0.14) !important;
    color: #fef08a !important;
    border: 1px solid rgba(82, 255, 136, 0.35) !important;
    padding: 1px 4px !important;
    border-radius: 2px !important;
}

.xp-group .block {
    background: #ffffff !important;
    border-top: 2px solid #808080 !important;
    border-left: 2px solid #808080 !important;
    border-right: 2px solid #ffffff !important;
    border-bottom: 2px solid #ffffff !important;
    border-radius: 2px !important;
    color: #111827 !important;
}

.xp-group label,
.xp-group span,
.xp-group .label-text {
    color: #111827 !important;
}

.xp-group .info {
    color: #4b5563 !important;
    font-size: 0.77rem !important;
}

.xp-chain-bar {
    margin-top: 7px;
    padding: 6px 9px;
    background: #e5e1d0;
    border-top: 2px solid #808080;
    border-left: 2px solid #808080;
    border-right: 2px solid #ffffff;
    border-bottom: 2px solid #ffffff;
    font-family: "Consolas", "Tahoma", monospace;
    font-size: 0.72rem;
    color: #1e293b;
    text-align: center;
}

.xp-chain-bar b {
    color: #003c9d;
}

.xp-taskbar-row {
    margin-top: 10px !important;
    background: linear-gradient(180deg, #3178e8 0%, #1b57cc 85%, #1546ad 100%) !important;
    border: 2px solid #0e3a96 !important;
    border-radius: 6px !important;
    padding: 0 8px 0 0 !important;
    align-items: center !important;
}

.xp-taskbar-left {
    display: flex;
    align-items: center;
    gap: 10px;
    min-height: 36px;
}

.xp-start-btn {
    background: linear-gradient(180deg, #7be05b 0%, #37a322 55%, #2d8f1b 100%);
    color: #ffffff;
    font-family: "Trebuchet MS", "Tahoma", sans-serif;
    font-size: 0.92rem;
    font-weight: 800;
    font-style: italic;
    text-shadow: 1px 1px 0 rgba(0, 50, 0, 0.85);
    padding: 6px 16px 6px 12px;
    border-radius: 4px 14px 14px 4px;
    border-right: 2px solid #1c6b0f;
    display: inline-flex;
    align-items: center;
    gap: 6px;
    user-select: none;
}

.xp-active-task {
    background: #1d4fb8;
    border-top: 1px solid #0c2b75;
    border-left: 1px solid #0c2b75;
    border-right: 1px solid #6ba2ff;
    border-bottom: 1px solid #6ba2ff;
    border-radius: 3px;
    padding: 4px 11px;
    color: #ffffff;
    font-size: 0.79rem;
    font-weight: 700;
    display: inline-flex;
    align-items: center;
    gap: 6px;
}

.xp-tray-text {
    color: #e0f2fe;
    font-size: 0.75rem;
    padding: 4px 9px;
    background: #0f82dd;
    border-left: 1px solid #0c4ea6;
    border-radius: 3px;
}

button.xp-exit-btn {
    background: linear-gradient(180deg, #f88770 0%, #c82812 100%) !important;
    color: #ffffff !important;
    font-family: "Tahoma", sans-serif !important;
    font-size: 0.77rem !important;
    font-weight: 700 !important;
    border: 1px solid #ffffff !important;
    border-radius: 4px !important;
}
"""


def _build_xp_theme() -> gr.themes.Base:
    return gr.themes.Base(
        primary_hue=gr.themes.colors.blue,
        secondary_hue=gr.themes.colors.green,
        neutral_hue=gr.themes.colors.slate,
    ).set(
        body_background_fill="#3a9bdc",
        body_background_fill_dark="#3a9bdc",
        body_text_color="#111827",
        body_text_color_dark="#111827",
        body_text_color_subdued="#374151",
        body_text_color_subdued_dark="#374151",
        background_fill_primary="#ece9d8",
        background_fill_primary_dark="#ece9d8",
        background_fill_secondary="#f5f3ea",
        background_fill_secondary_dark="#f5f3ea",
        block_background_fill="#ffffff",
        block_background_fill_dark="#ffffff",
        block_border_color="#808080",
        block_border_color_dark="#808080",
        block_label_text_color="#003399",
        block_label_text_color_dark="#003399",
        block_title_text_color="#003399",
        block_title_text_color_dark="#003399",
        input_background_fill="#ffffff",
        input_background_fill_dark="#ffffff",
        input_border_color="#7f9db9",
        input_border_color_dark="#7f9db9",
        button_secondary_background_fill="#ece9d8",
        button_secondary_background_fill_dark="#ece9d8",
        button_secondary_background_fill_hover="#f7f4e4",
        button_secondary_background_fill_hover_dark="#f7f4e4",
        button_secondary_text_color="#111827",
        button_secondary_text_color_dark="#111827",
        slider_color="#0a58d6",
        slider_color_dark="#0a58d6",
    )


# =============================================================================
# Callbacks
# =============================================================================

def sync_original_audio(input_audio: Optional[str]) -> Tuple[Optional[str], str]:
    if not input_audio:
        return (
            None,
            "`C:\\ClearYap>` Esperando archivo de audio (**WAV, MP3, M4A**) o grabación de micrófono...",
        )
    filename = Path(input_audio).name
    return (
        input_audio,
        f"`C:\\ClearYap>` Archivo cargado: **`{filename}`** — Ajusta los parámetros y pulsa **Mejorar Audio**.",
    )


def enhance_audio_handler(
    input_audio: Optional[str],
    enable_ai: bool,
    highpass_hz: float,
    mud_cut_db: float,
    clarity_boost_db: float,
    compressor_threshold_db: float,
    progress: gr.Progress = gr.Progress(track_tqdm=False),
) -> Tuple[Optional[str], Optional[str], Optional[str], str]:
    if not input_audio:
        return (
            None,
            None,
            None,
            "⚠️ `C:\\ClearYap>` **No hay audio de entrada.** Sube un archivo (WAV, MP3, M4A) o graba con tu micrófono.",
        )

    config = MasteringConfig(
        enable_ai_denoise=bool(enable_ai),
        highpass_hz=float(highpass_hz),
        mud_cut_db=float(mud_cut_db),
        clarity_boost_db=float(clarity_boost_db),
        compressor_threshold_db=float(compressor_threshold_db),
        limiter_threshold_db=-1.0,
    )

    def _on_progress(fraction: float, message: str) -> None:
        progress(fraction, desc=message)

    try:
        progress(0.02, desc="Iniciando ClearYap v1.0.1...")
        result = process_audio_file(
            input_path=input_audio,
            config=config,
            progress_callback=_on_progress,
        )

        ch_label = "Mono (1 ch)" if result.channels == 1 else f"Estéreo ({result.channels} ch)"
        ai_badge = "DeepFilterNet3 ACTIVO" if result.ai_applied else "Solo DSP C++"
        out_name = Path(result.output_path).name
        speed_x = round(result.duration_seconds / max(result.processing_seconds, 0.01), 1)

        summary_md = (
            f"✅ `C:\\ClearYap>` **PROCESO COMPLETADO** en **{result.processing_seconds:.2f} s** "
            f"(**{speed_x}x** velocidad tiempo real)  \n"
            f"- **Archivo:** `{out_name}` | `WAV 16-bit PCM` · `48.0 kHz` · `{ch_label}` · `{result.duration_seconds:.2f} s`  \n"
            f"- **Motor:** `{ai_badge}` en `{result.device_used}` · Remuestreo `{result.input_sample_rate} Hz -> 48000 Hz`  \n"
            f"- **Niveles:** Pico `{result.input_peak_dbfs} -> {result.output_peak_dbfs} dBFS` · "
            f"RMS `{result.input_rms_dbfs} -> {result.output_rms_dbfs} dBFS` · Limitador `-1.0 dB`"
        )
        return input_audio, result.output_path, result.output_path, summary_md

    except FFmpegMissingError as exc:
        logger.error("Error de FFmpeg: %s", exc)
        return input_audio, None, None, f"❌ `ERROR FFmpeg:` {exc}"
    except AudioLoadError as exc:
        logger.error("Error al cargar audio: %s", exc)
        return input_audio, None, None, f"❌ `ERROR DE LECTURA:` {exc}"
    except ModelInferenceError as exc:
        logger.error("Error de modelo IA: %s", exc)
        return input_audio, None, None, f"❌ `ERROR IA (DeepFilterNet3):` {exc}"
    except AudioProcessingError as exc:
        logger.error("Error de procesamiento: %s", exc)
        return input_audio, None, None, f"❌ `ERROR DE PROCESAMIENTO:` {exc}"
    except Exception as exc:
        logger.exception("Error inesperado en ClearYap")
        return input_audio, None, None, f"❌ `ERROR INESPERADO:` `{type(exc).__name__}: {exc}`"


def shutdown_console() -> str:
    def _delayed_exit() -> None:
        time.sleep(0.5)
        os._exit(0)

    threading.Thread(target=_delayed_exit, daemon=True).start()
    return "⏻ `C:\\ClearYap>` Aplicación cerrada correctamente. Ya puedes cerrar esta ventana."


# =============================================================================
# Construccion de la interfaz Gradio
# =============================================================================

def build_app() -> Tuple[gr.Blocks, gr.themes.Base, str]:
    theme = _build_xp_theme()
    device_badge = get_device_info()

    blocks_params = inspect.signature(gr.Blocks.__init__).parameters
    blocks_kwargs = {"title": "ClearYap v1.0.1 — Estudio Local de Audio (Windows XP Edition)"}
    if "theme" in blocks_params:
        blocks_kwargs["theme"] = theme
    if "css" in blocks_params:
        blocks_kwargs["css"] = WINDOWS_XP_CSS

    with gr.Blocks(**blocks_kwargs) as demo:
        with gr.Column(elem_classes=["xp-shell"]):
            gr.HTML(
                f"""
                <div class="xp-titlebar">
                    <div class="xp-title-left">
                        {XP_APP_ICON_SVG}
                        <span class="xp-title-text">ClearYap v1.0.1 — Estudio Local de Limpieza y Masterización Vocal</span>
                        <span class="xp-title-sub">ZERO-LAG · 100% LOCAL</span>
                    </div>
                    <div class="xp-win-controls" aria-hidden="true">
                        <span class="xp-cap-btn">_</span>
                        <span class="xp-cap-btn">□</span>
                        <span class="xp-cap-btn xp-cap-close">×</span>
                    </div>
                </div>
                <div class="xp-menubar">
                    <div class="xp-menu-items">
                        <span><u>A</u>rchivo</span>
                        <span><u>E</u>dición</span>
                        <span><u>A</u>udio DSP</span>
                        <span><u>I</u>A DeepFilterNet3</span>
                        <span>A<u>y</u>uda</span>
                    </div>
                    <div class="xp-menu-badges">
                        <span class="xp-status-pill">⚡ {device_badge}</span>
                        <span class="xp-status-pill">48.0 kHz WAV</span>
                        <span class="xp-status-pill">Limiter -1.0 dB</span>
                    </div>
                </div>
                """
            )

            with gr.Row(equal_height=False, elem_classes=["xp-body-row"]):
                with gr.Column(scale=5, elem_classes=["xp-group"]):
                    gr.HTML(
                        '<div class="xp-subbar"><span>📂 1. Entrada de Audio</span>'
                        '<span class="xp-subbar-tag">WAV / MP3 / M4A</span></div>'
                    )
                    input_audio = gr.Audio(
                        label="Subir archivo de audio o grabar con micrófono",
                        sources=["upload", "microphone"],
                        type="filepath",
                    )

                    gr.HTML(
                        '<div class="xp-subbar" style="margin-top: 11px;">'
                        '<span>🛡️ 2. Limpieza IA y Presets</span>'
                        '<span class="xp-subbar-tag">DEEPFILTERNET 3</span></div>'
                    )
                    enable_ai = gr.Checkbox(
                        label="Activar limpieza de ruido de fondo con IA (DeepFilterNet3)",
                        value=True,
                        info="Elimina ruido ambiental, ventiladores, estática y zumbidos localmente.",
                    )

                    with gr.Row(elem_classes=["xp-preset-row"]):
                        btn_podcast = gr.Button("🎙️ Podcast", size="sm")
                        btn_singing = gr.Button("🎤 Cantando", size="sm")
                        btn_natural = gr.Button("🌿 Natural", size="sm")
                        btn_noisy = gr.Button("🔊 Ruido Alto", size="sm")

                    gr.HTML(
                        '<div class="xp-subbar" style="margin-top: 11px;">'
                        '<span>🎚️ 3. Ecualización y Compresor de Estudio</span>'
                        '<span class="xp-subbar-tag">PEDALBOARD DSP</span></div>'
                    )
                    highpass_slider = gr.Slider(
                        minimum=20,
                        maximum=250,
                        value=80,
                        step=5,
                        label="Corte de graves — High-Pass (Hz)",
                        info="Quita retumbe subgrave, golpes de escritorio y ruido de aire.",
                    )
                    mud_slider = gr.Slider(
                        minimum=-12.0,
                        maximum=0.0,
                        value=-3.0,
                        step=0.5,
                        label="Reducción de frecuencias turbias ~350 Hz (dB)",
                        info="Limpia frecuencias encajonadas o nasales para aclarar la voz.",
                    )
                    clarity_slider = gr.Slider(
                        minimum=0.0,
                        maximum=12.0,
                        value=3.0,
                        step=0.5,
                        label="Realce de claridad vocal ~3.5 kHz (dB)",
                        info="Aporta definición, presencia e inteligibilidad vocal.",
                    )
                    comp_slider = gr.Slider(
                        minimum=-40.0,
                        maximum=0.0,
                        value=-18.0,
                        step=1.0,
                        label="Nivel de compresión — Threshold (dB)",
                        info="Nivela el volumen de la voz (Limitador final fijo en -1.0 dB).",
                    )

                    enhance_btn = gr.Button(
                        "▶ Mejorar Audio",
                        variant="primary",
                        elem_classes=["xp-go-btn"],
                    )

                with gr.Column(scale=6, elem_classes=["xp-group"]):
                    gr.HTML(
                        '<div class="xp-subbar"><span>🖥️ Consola de Estado — ClearYap Audio Player</span>'
                        '<span class="xp-subbar-tag">MONITOR A/B</span></div>'
                    )

                    status_md = gr.Markdown(
                        value="`C:\\ClearYap>` Listo (0% uso en reposo). Sube un archivo (**WAV, MP3, M4A**) o graba con tu micrófono.",
                        elem_classes=["xp-lcd-console"],
                    )

                    original_player = gr.Audio(
                        label="Audio Original",
                        type="filepath",
                        interactive=False,
                    )

                    processed_player = gr.Audio(
                        label="Audio Procesado (WAV 48 kHz Masterizado)",
                        type="filepath",
                        interactive=False,
                    )

                    download_file = gr.File(
                        label="💾 Guardar / Descargar WAV Masterizado",
                        interactive=False,
                    )

                    gr.HTML(
                        """
                        <div class="xp-chain-bar">
                            <b>CADENA:</b> Entrada ➔ 48 kHz C++ ➔ DeepFilterNet3 ➔ High-Pass ➔
                            EQ -350 Hz ➔ EQ +3.5 kHz ➔ Compresor ➔ Limitador -1 dB ➔ <b>WAV 16-bit</b>
                        </div>
                        """
                    )

        with gr.Row(equal_height=True, elem_classes=["xp-taskbar-row"]):
            with gr.Column(scale=8):
                gr.HTML(
                    f"""
                    <div class="xp-taskbar-left">
                        <span class="xp-start-btn">{XP_START_FLAG_SVG} Inicio</span>
                        <span class="xp-active-task">{XP_SPEAKER_SVG} ClearYap v1.0.1 — Estudio de Audio</span>
                        <span class="xp-tray-text">🔒 100% Local · Prioridad Baja (Cero Lag en PC)</span>
                    </div>
                    """
                )
            with gr.Column(scale=2):
                power_btn = gr.Button(
                    "✖ Salir de ClearYap",
                    size="sm",
                    elem_classes=["xp-exit-btn"],
                )

        input_audio.change(
            fn=sync_original_audio,
            inputs=[input_audio],
            outputs=[original_player, status_md],
        )

        btn_podcast.click(
            fn=lambda: apply_preset("podcast"),
            outputs=[enable_ai, highpass_slider, mud_slider, clarity_slider, comp_slider, status_md],
        )
        btn_singing.click(
            fn=lambda: apply_preset("singing"),
            outputs=[enable_ai, highpass_slider, mud_slider, clarity_slider, comp_slider, status_md],
        )
        btn_natural.click(
            fn=lambda: apply_preset("natural"),
            outputs=[enable_ai, highpass_slider, mud_slider, clarity_slider, comp_slider, status_md],
        )
        btn_noisy.click(
            fn=lambda: apply_preset("noisy"),
            outputs=[enable_ai, highpass_slider, mud_slider, clarity_slider, comp_slider, status_md],
        )

        enhance_btn.click(
            fn=enhance_audio_handler,
            inputs=[
                input_audio,
                enable_ai,
                highpass_slider,
                mud_slider,
                clarity_slider,
                comp_slider,
            ],
            outputs=[original_player, processed_player, download_file, status_md],
        )

        power_btn.click(
            fn=shutdown_console,
            outputs=[status_md],
        )

    return demo, theme, WINDOWS_XP_CSS


# =============================================================================
# Lanzador de escritorio ultraligero con cierre automatico limpio
# =============================================================================

def _find_free_port(preferred_port: int = 7860) -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        if s.connect_ex(("127.0.0.1", preferred_port)) != 0:
            return preferred_port
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _wait_for_server(url: str, timeout_seconds: float = 35.0) -> bool:
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    deadline = time.perf_counter() + timeout_seconds
    while time.perf_counter() < deadline:
        try:
            with opener.open(url, timeout=0.8) as resp:
                if resp.status < 500:
                    return True
        except Exception:
            time.sleep(0.15)
    return False


def _open_desktop_window(url: str) -> Optional[subprocess.Popen]:
    """
    Abre ClearYap en ventana dedicada (`--app=`) con perfil ligero propio para detectar
    cuando el usuario cierra la ventana y apagar el servidor automaticamente sin dejar procesos.
    """
    profile_dir = Path(__file__).resolve().parent / ".app_profile"
    try:
        profile_dir.mkdir(parents=True, exist_ok=True)
    except OSError:
        profile_dir = Path(os.environ.get("TEMP", ".")) / "ClearYap_Profile"
        profile_dir.mkdir(parents=True, exist_ok=True)

    candidates = [
        shutil.which("msedge"),
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        shutil.which("chrome"),
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    ]

    for browser_exe in candidates:
        if browser_exe and Path(browser_exe).is_file():
            try:
                return subprocess.Popen(
                    [
                        browser_exe,
                        f"--app={url}",
                        f"--user-data-dir={profile_dir}",
                        "--window-size=1240,840",
                        "--no-first-run",
                        "--no-default-browser-check",
                        "--disable-extensions",
                        "--disable-background-networking",
                    ],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
            except OSError:
                continue

    webbrowser.open(url)
    return None


def main() -> None:
    set_low_impact_priority()
    OUTPUTS_DIR.mkdir(parents=True, exist_ok=True)
    port = _find_free_port(7860)
    url = f"http://127.0.0.1:{port}"
    no_browser = "--no-browser" in sys.argv

    server_ready = threading.Event()
    server_error: list[BaseException] = []

    def _run_gradio_server() -> None:
        try:
            demo, theme, css = build_app()
            launch_params = inspect.signature(demo.launch).parameters
            launch_kwargs = {
                "server_name": "127.0.0.1",
                "server_port": port,
                "inbrowser": False,
                "prevent_thread_lock": False,
                "show_error": True,
                "allowed_paths": [str(OUTPUTS_DIR)],
            }
            if "theme" in launch_params:
                launch_kwargs["theme"] = theme
            if "css" in launch_params:
                launch_kwargs["css"] = css

            demo.queue(max_size=4, default_concurrency_limit=1).launch(**launch_kwargs)
        except BaseException as exc:
            server_error.append(exc)
            logger.exception("Error fatal al iniciar el servidor Gradio")
            server_ready.set()

    def _wait_and_signal() -> None:
        _wait_for_server(url, timeout_seconds=45.0)
        server_ready.set()

    server_thread = threading.Thread(target=_run_gradio_server, name="ClearYap-Server", daemon=True)
    server_thread.start()

    probe_thread = threading.Thread(target=_wait_and_signal, name="ClearYap-Probe", daemon=True)
    probe_thread.start()

    server_ready.wait(timeout=45.0)

    if server_error:
        raise server_error[0]

    logger.info("ClearYap v1.0.1 en linea en %s", url)

    if no_browser:
        try:
            server_thread.join()
        except KeyboardInterrupt:
            pass
        return

    win_proc = _open_desktop_window(url)
    if win_proc is not None:
        # Esperar a que el usuario cierre la ventana dedicada y apagar el servidor automaticamente
        try:
            win_proc.wait()
        except KeyboardInterrupt:
            pass
        logger.info("Ventana cerrada por el usuario. Deteniendo servidor local...")
        os._exit(0)
    else:
        try:
            server_thread.join()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
