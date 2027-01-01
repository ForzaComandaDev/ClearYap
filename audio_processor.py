"""
ClearYap - Motor de procesamiento y masterizacion de audio 100% local y optimizado.

Disenado para arrancar al instante y ejecutarse rapido en cualquier equipo (con GPU CUDA o solo CPU),
tanto en Python directo como empaquetado en un ejecutable independiente (.exe con PyInstaller):
1. Carga diferida (lazy loading) de PyTorch/DeepFilterNet + calentamiento en segundo plano.
2. Carga universal de WAV, FLAC, OGG, MP3, M4A, AAC, WebM con remuestreo C++ nativo a 48 kHz
   (Pedalboard AudioFile.resampled_to / FFmpeg -ar 48000) sin depender de PyTorch en modo solo DSP.
3. Procesamiento neuronal DeepFilterNet3 por bloques con superposicion (overlap-add crossfade)
   para audios largos (>30 s), manteniendo bajo consumo de RAM/VRAM en cualquier PC.
4. Auto-ajuste de hilos de CPU para PyTorch + aceleracion CUDA con respaldo automatico a CPU.
5. Cadena DSP de estudio con Spotify Pedalboard (High-Pass, EQ ~350 Hz, EQ ~3.5 kHz, Compresor, Limitador -1 dB).
"""

from __future__ import annotations

import logging
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import types
import warnings
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional, Tuple

# Evita conflictos de bibliotecas OpenMP en equipos Windows con multiples runtimes Intel/PyTorch
os.environ.setdefault("KMP_DUPLICATE_LIB_OK", "TRUE")

import numpy as np
import soundfile as sf
from pedalboard import (
    Compressor,
    Gain,
    HighpassFilter,
    Limiter,
    PeakFilter,
    Pedalboard,
)
from pedalboard.io import AudioFile as PedalboardAudioFile

logger = logging.getLogger("clearyap.audio_processor")

# Frecuencia de muestreo obligatoria para DeepFilterNet3
TARGET_SAMPLE_RATE: int = 48_000

# Segmentacion inteligente para audios largos (evita picos de RAM/VRAM en equipos modestos)
CHUNK_DURATION_SECONDS: float = 30.0
OVERLAP_DURATION_SECONDS: float = 0.5


def _resolve_paths() -> Tuple[Path, Path]:
    """
    Resuelve rutas compatibles tanto en ejecucion normal como congelado con PyInstaller (.exe):
      - models_dir: carpeta donde viven los pesos locales de DeepFilterNet3.
      - outputs_dir: carpeta escribible donde se guardan los WAV masterizados.
    """
    if getattr(sys, "frozen", False):
        exe_dir = Path(sys.executable).resolve().parent
        meipass_dir = Path(getattr(sys, "_MEIPASS", exe_dir))
        # Preferir modelos empaquetados dentro del bundle (_internal/models) o junto al .exe
        bundled_models = meipass_dir / "models"
        side_models = exe_dir / "models"
        if (bundled_models / "DeepFilterNet3" / "config.ini").is_file():
            models_dir = bundled_models
        elif (side_models / "DeepFilterNet3" / "config.ini").is_file():
            models_dir = side_models
        else:
            models_dir = side_models

        candidate_out = exe_dir / "outputs"
        try:
            candidate_out.mkdir(parents=True, exist_ok=True)
            probe = candidate_out / ".write_test"
            probe.write_text("ok", encoding="utf-8")
            probe.unlink(missing_ok=True)
            outputs_dir = candidate_out
        except OSError:
            outputs_dir = Path.home() / "Documents" / "ClearYap_Outputs"
            outputs_dir.mkdir(parents=True, exist_ok=True)
        return models_dir, outputs_dir

    project_dir = Path(__file__).resolve().parent
    return project_dir / "models", project_dir / "outputs"


LOCAL_MODELS_DIR, OUTPUTS_DIR = _resolve_paths()
ProgressCallback = Callable[[float, str], None]


# =============================================================================
# Excepciones especificas del motor de audio
# =============================================================================

class AudioProcessingError(Exception):
    """Error base para fallos controlados durante el procesamiento de audio."""


class AudioLoadError(AudioProcessingError):
    """Error al leer o decodificar el archivo de audio de entrada."""


class FFmpegMissingError(AudioLoadError):
    """Error lanzado cuando se necesita FFmpeg (ej. M4A/AAC) y no esta disponible."""


class ModelInferenceError(AudioProcessingError):
    """Error durante la carga o inferencia del modelo DeepFilterNet."""


# =============================================================================
# Estructuras de configuracion y resultado
# =============================================================================

@dataclass(frozen=True)
class MasteringConfig:
    """Parametros de limpieza IA y cadena de ecualizacion/masterizacion DSP."""

    enable_ai_denoise: bool = True
    highpass_hz: float = 80.0
    mud_cut_db: float = -3.0
    clarity_boost_db: float = 3.0
    compressor_threshold_db: float = -18.0
    limiter_threshold_db: float = -1.0

    # Frecuencias centrales y factores Q de estudio
    mud_freq_hz: float = 350.0
    mud_q: float = 1.2
    clarity_freq_hz: float = 3500.0
    clarity_q: float = 1.0
    compressor_ratio: float = 3.0
    compressor_attack_ms: float = 10.0
    compressor_release_ms: float = 120.0

    def validate(self) -> None:
        """Valida los rangos de parametros para evitar inestabilidad en los filtros DSP."""
        if not (20.0 <= self.highpass_hz <= 500.0):
            raise AudioProcessingError(
                f"El corte de graves debe estar entre 20 Hz y 500 Hz (recibido: {self.highpass_hz} Hz)."
            )
        if not (-18.0 <= self.mud_cut_db <= 6.0):
            raise AudioProcessingError(
                f"El ajuste de frecuencias turbias debe estar entre -18 dB y +6 dB (recibido: {self.mud_cut_db} dB)."
            )
        if not (-6.0 <= self.clarity_boost_db <= 15.0):
            raise AudioProcessingError(
                f"El realce de claridad vocal debe estar entre -6 dB y +15 dB (recibido: {self.clarity_boost_db} dB)."
            )
        if not (-45.0 <= self.compressor_threshold_db <= 0.0):
            raise AudioProcessingError(
                f"El umbral del compresor debe estar entre -45 dB y 0 dB (recibido: {self.compressor_threshold_db} dB)."
            )


@dataclass
class ProcessingResult:
    """Resultado completo y metricas tecnicas tras procesar un archivo de audio."""

    output_path: str
    input_sample_rate: int
    output_sample_rate: int
    channels: int
    duration_seconds: float
    processing_seconds: float
    ai_applied: bool
    device_used: str
    input_peak_dbfs: float
    output_peak_dbfs: float
    input_rms_dbfs: float
    output_rms_dbfs: float


# =============================================================================
# Carga diferida y optimizacion de PyTorch + compatibilidad DeepFilterNet
# =============================================================================

_TORCH_CONFIGURED = False
_TORCH_LOCK = threading.Lock()


def _import_torch_optimized():
    """Importa PyTorch de forma diferida y ajusta hilos/CUDA para maximo rendimiento en cualquier PC."""
    global _TORCH_CONFIGURED
    import torch

    if not _TORCH_CONFIGURED:
        with _TORCH_LOCK:
            if not _TORCH_CONFIGURED:
                cpu_count = os.cpu_count() or 4
                # Evitar sobre-suscripcion de hilos en GRU/STFT (mejora velocidad en laptops y CPUs multinucleo)
                optimal_threads = max(1, min(cpu_count - 1 if cpu_count > 2 else cpu_count, 8))
                try:
                    torch.set_num_threads(optimal_threads)
                except Exception:
                    pass
                try:
                    torch.set_num_interop_threads(1)
                except Exception:
                    pass
                try:
                    if torch.cuda.is_available():
                        torch.backends.cudnn.benchmark = True
                        if hasattr(torch, "set_float32_matmul_precision"):
                            torch.set_float32_matmul_precision("high")
                except Exception:
                    pass
                _TORCH_CONFIGURED = True
    return torch


def _ensure_df_runtime_compat() -> None:
    """
    Asegura compatibilidad de DeepFilterNet 0.5.6 en Windows, entornos congelados (.exe)
    y versiones recientes de torchaudio:
    1. Shim seguro si torchaudio >= 2.2 elimino `torchaudio.backend.common.AudioMetaData`.
    2. Protege `df.utils.get_git_root` / `get_commit_hash` / `df.logger.get_commit_hash`
       contra FileNotFoundError cuando `git` no esta instalado en Windows.
    """
    import torchaudio

    with warnings.catch_warnings():
        warnings.simplefilter("ignore", UserWarning)
        warnings.simplefilter("ignore", FutureWarning)
        try:
            from torchaudio.backend.common import AudioMetaData  # noqa: F401
        except ImportError:
            audio_meta_cls = getattr(torchaudio, "AudioMetaData", None)
            if audio_meta_cls is None:
                @dataclass
                class _CompatAudioMetaData:
                    sample_rate: int = 0
                    num_frames: int = 0
                    num_channels: int = 0
                    bits_per_sample: int = 0
                    encoding: str = ""

                audio_meta_cls = _CompatAudioMetaData

            backend_mod = sys.modules.get("torchaudio.backend")
            if backend_mod is None:
                backend_mod = types.ModuleType("torchaudio.backend")
                sys.modules["torchaudio.backend"] = backend_mod

            common_mod = sys.modules.get("torchaudio.backend.common")
            if common_mod is None:
                common_mod = types.ModuleType("torchaudio.backend.common")
                sys.modules["torchaudio.backend.common"] = common_mod

            setattr(common_mod, "AudioMetaData", audio_meta_cls)
            setattr(backend_mod, "common", common_mod)

        # Evitar crash en Windows cuando `git` no esta en el PATH (df/utils.py solo captura CalledProcessError)
        try:
            import df.logger as df_logger
            import df.utils as df_utils

            def _safe_git_none() -> Optional[str]:
                return None

            df_utils.get_git_root = _safe_git_none
            df_utils.get_commit_hash = _safe_git_none
            df_logger.get_commit_hash = _safe_git_none
        except ImportError:
            pass


# =============================================================================
# Cache en memoria (Singleton thread-safe) para DeepFilterNet3
# =============================================================================

class _DeepFilterCache:
    """Mantiene una unica instancia del modelo DeepFilterNet3 en memoria entre ejecuciones."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._model = None
        self._df_state = None
        self._device_label: str = "AUTO (Listo)"
        self._torch_device = None
        self._warmup_started = False

    def get_device_summary(self) -> str:
        """Devuelve una descripcion legible del acelerador sin bloquear el arranque."""
        if self._model is not None:
            return self._device_label
        # Si torch ya esta cargado en sys.modules, consultarlo directamente
        torch_mod = sys.modules.get("torch")
        if torch_mod is not None:
            try:
                if torch_mod.cuda.is_available():
                    return f"GPU CUDA ({torch_mod.cuda.get_device_name(0)})"
                return f"CPU ({os.cpu_count() or 4} hilos)"
            except Exception:
                return "CPU"
        return f"AUTO · {os.cpu_count() or 4}C (Iniciando IA...)"

    def get_model(self, force_cpu: bool = False):
        """Carga DeepFilterNet3 una sola vez y lo devuelve desde la cache en llamadas posteriores."""
        with self._lock:
            torch = _import_torch_optimized()
            if self._model is not None and not (
                force_cpu and self._torch_device is not None and self._torch_device.type == "cuda"
            ):
                return self._model, self._df_state, self._device_label

            _ensure_df_runtime_compat()
            LOCAL_MODELS_DIR.mkdir(parents=True, exist_ok=True)

            try:
                with warnings.catch_warnings():
                    warnings.simplefilter("ignore", UserWarning)
                    warnings.simplefilter("ignore", FutureWarning)
                    import df.enhance as df_enhance
                    import df.modules as df_modules
                    import df.utils as df_utils
                    from df.enhance import init_df
            except ImportError as exc:
                raise ModelInferenceError(
                    "No se pudo importar `deepfilternet`. Verifica la instalacion de ClearYap."
                ) from exc

            original_utils_cache = getattr(df_utils, "get_cache_dir", None)
            original_enhance_cache = getattr(df_enhance, "get_cache_dir", None)
            local_cache_str = str(LOCAL_MODELS_DIR)

            def _local_cache_dir() -> str:
                return local_cache_str

            # Validar GPU CUDA o seleccionar CPU optimizado
            target_device = torch.device("cpu")
            device_label = f"CPU ({torch.get_num_threads()} hilos)"

            if not force_cpu and torch.cuda.is_available():
                try:
                    gpu_name = torch.cuda.get_device_name(0)
                    _probe = torch.zeros(1, device="cuda")
                    del _probe
                    target_device = torch.device("cuda")
                    device_label = f"GPU CUDA ({gpu_name})"
                except Exception as cuda_exc:
                    logger.warning("CUDA no inicializable (%s). Usando CPU optimizado.", cuda_exc)
                    target_device = torch.device("cpu")
                    device_label = f"CPU ({torch.get_num_threads()} hilos · respaldo)"

            def _active_device():
                return target_device

            df_modules.get_device = _active_device
            df_enhance.get_device = _active_device

            try:
                if original_utils_cache is not None:
                    df_utils.get_cache_dir = _local_cache_dir
                if original_enhance_cache is not None:
                    df_enhance.get_cache_dir = _local_cache_dir

                preexisting_dir = LOCAL_MODELS_DIR / "DeepFilterNet3"
                model_base_dir = (
                    str(preexisting_dir)
                    if (preexisting_dir / "config.ini").is_file()
                    else None
                )

                with warnings.catch_warnings():
                    warnings.simplefilter("ignore", UserWarning)
                    warnings.simplefilter("ignore", FutureWarning)
                    model, df_state, _ = init_df(
                        model_base_dir=model_base_dir,
                        post_filter=False,
                        log_level="WARNING",
                        log_file=None,
                    )
            except Exception as exc:
                raise ModelInferenceError(
                    f"Error al inicializar DeepFilterNet3: {exc}. "
                    f"Verifica que los pesos existan en '{LOCAL_MODELS_DIR}'."
                ) from exc
            finally:
                if original_utils_cache is not None:
                    df_utils.get_cache_dir = original_utils_cache
                if original_enhance_cache is not None:
                    df_enhance.get_cache_dir = original_enhance_cache

            try:
                model = model.to(target_device)
                model.eval()
            except Exception as move_exc:
                logger.warning("Fallo al mover modelo a %s (%s). Usando CPU.", target_device, move_exc)
                target_device = torch.device("cpu")
                device_label = f"CPU ({torch.get_num_threads()} hilos · respaldo)"
                df_modules.get_device = lambda: torch.device("cpu")
                df_enhance.get_device = lambda: torch.device("cpu")
                model = model.to(target_device)
                model.eval()

            self._model = model
            self._df_state = df_state
            self._torch_device = target_device
            self._device_label = device_label

            logger.info("DeepFilterNet3 cargado y cacheado en %s", device_label)
            return self._model, self._df_state, self._device_label

    def fallback_to_cpu(self):
        """Libera memoria CUDA y mueve el modelo cacheado a CPU en caso de OOM o error de driver."""
        with self._lock:
            torch = _import_torch_optimized()
            if torch.cuda.is_available():
                try:
                    torch.cuda.empty_cache()
                except Exception:
                    pass
            try:
                import df.enhance as df_enhance
                import df.modules as df_modules

                df_modules.get_device = lambda: torch.device("cpu")
                df_enhance.get_device = lambda: torch.device("cpu")
            except ImportError:
                pass
            if self._model is not None:
                self._model = self._model.to(torch.device("cpu"))
                self._model.eval()
                self._torch_device = torch.device("cpu")
                self._device_label = f"CPU ({torch.get_num_threads()} hilos · respaldo)"
                return self._model, self._df_state, self._device_label
        return self.get_model(force_cpu=True)

    def warmup_async(self) -> None:
        """Precarga silenciosamente PyTorch y DeepFilterNet3 en segundo plano tras abrir la UI."""
        if self._warmup_started or self._model is not None:
            return
        self._warmup_started = True

        def _worker() -> None:
            try:
                self.get_model()
            except Exception as exc:
                logger.warning("Calentamiento en segundo plano omitido: %s", exc)

        threading.Thread(target=_worker, name="ClearYap-AI-Warmup", daemon=True).start()


_MODEL_CACHE = _DeepFilterCache()


def get_device_info() -> str:
    """Devuelve el estado del acelerador (GPU CUDA o CPU) para mostrar en la interfaz."""
    return _MODEL_CACHE.get_device_summary()


def preload_model() -> str:
    """Precarga el modelo DeepFilterNet3 de forma sincrona."""
    _, _, device_label = _MODEL_CACHE.get_model()
    return device_label


def warmup_in_background() -> None:
    """Inicia la precarga del modelo en un hilo demonio para que la UI abra al instante."""
    _MODEL_CACHE.warmup_async()


# =============================================================================
# Utilidades de FFmpeg, lectura rapida, remuestreo C++ y metricas
# =============================================================================

def _find_ffmpeg_executable() -> Optional[str]:
    """Busca `ffmpeg` en el bundle congelado, en `imageio-ffmpeg` o en el PATH del sistema."""
    try:
        import imageio_ffmpeg

        bundled_ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
        if bundled_ffmpeg and Path(bundled_ffmpeg).is_file():
            return bundled_ffmpeg
    except Exception:
        pass

    system_ffmpeg = shutil.which("ffmpeg")
    if system_ffmpeg:
        return system_ffmpeg

    return None


def _decode_with_ffmpeg(
    input_path: Path,
    target_sr: int = TARGET_SAMPLE_RATE,
) -> Tuple[np.ndarray, int]:
    """
    Decodifica MP3, M4A, AAC, WebM, Opus, etc. con FFmpeg y remuestrea en un solo paso nativo C
    a `target_sr` (48 kHz) en formato float32 PCM.
    """
    ffmpeg_exe = _find_ffmpeg_executable()
    if not ffmpeg_exe:
        raise FFmpegMissingError(
            f"No se encontro `ffmpeg` para decodificar '{input_path.name}' ({input_path.suffix}). "
            "Instala `imageio-ffmpeg` (`pip install imageio-ffmpeg`) o agrega FFmpeg al PATH."
        )

    tmp_wav_path: Optional[Path] = None
    try:
        with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp_file:
            tmp_wav_path = Path(tmp_file.name)

        # En Windows ocultamos la ventana de consola del subproceso ffmpeg
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0

        cmd = [
            ffmpeg_exe,
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-i",
            str(input_path),
            "-vn",
            "-ar",
            str(int(target_sr)),
            "-c:a",
            "pcm_f32le",
            str(tmp_wav_path),
        ]

        completed = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            check=False,
            timeout=300,
            creationflags=creationflags,
        )

        if completed.returncode != 0 or not tmp_wav_path.is_file() or tmp_wav_path.stat().st_size == 0:
            stderr_msg = (completed.stderr or "").strip()
            raise AudioLoadError(
                f"FFmpeg no pudo decodificar '{input_path.name}'. "
                f"Verifica que el archivo no este corrupto. Detalle: {stderr_msg or 'sin detalle'}"
            )

        data, sr = sf.read(str(tmp_wav_path), dtype="float32", always_2d=True)
        return np.ascontiguousarray(data.T, dtype=np.float32), int(sr)

    except subprocess.TimeoutExpired as exc:
        raise AudioLoadError(
            f"Tiempo de espera agotado al decodificar '{input_path.name}' con FFmpeg."
        ) from exc
    except (FFmpegMissingError, AudioLoadError):
        raise
    except Exception as exc:
        raise AudioLoadError(
            f"Fallo inesperado al decodificar '{input_path.name}' con FFmpeg: {exc}"
        ) from exc
    finally:
        if tmp_wav_path is not None and tmp_wav_path.exists():
            try:
                tmp_wav_path.unlink()
            except OSError:
                pass


def load_audio_at_target_sr(
    audio_path: str | Path,
    target_sr: int = TARGET_SAMPLE_RATE,
) -> Tuple[np.ndarray, int, int]:
    """
    Carga y remuestrea a 48 kHz por la ruta mas rapida disponible en C++:
      1. PedalboardAudioFile.resampled_to(48000): decodifica WAV/MP3/FLAC/OGG y remuestrea
         en C++ nativo sin importar PyTorch (hasta 10x mas rapido en CPU).
      2. soundfile (si falla Pedalboard en alguna variante WAV/AIFF).
      3. FFmpeg (-ar 48000) para M4A, AAC, MP4, WebM, Opus, etc.

    Retorna: (audio_float32_channels_first, original_sr, loaded_sr)
    """
    path = Path(audio_path)
    if not path.is_file():
        raise AudioLoadError(f"El archivo de audio no existe: '{path}'.")
    if path.stat().st_size == 0:
        raise AudioLoadError(f"El archivo de audio esta vacio: '{path.name}'.")

    errors: list[str] = []

    # 1. Ruta C++ ultra rapida con Spotify Pedalboard (WAV, MP3, FLAC, OGG, AIFF)
    try:
        with PedalboardAudioFile(str(path)) as af:
            orig_sr = int(af.samplerate)
            if orig_sr == target_sr:
                frames = af.read(af.frames)
                loaded_sr = orig_sr
            else:
                with af.resampled_to(float(target_sr)) as raf:
                    frames = raf.read(raf.frames)
                    loaded_sr = int(target_sr)
            if frames.size > 0:
                if frames.ndim == 1:
                    frames = frames[np.newaxis, :]
                return np.ascontiguousarray(frames, dtype=np.float32), orig_sr, loaded_sr
    except Exception as exc:
        errors.append(f"pedalboard: {exc}")

    # 2. Respaldo directo con soundfile
    try:
        data, sr = sf.read(str(path), dtype="float32", always_2d=True)
        if data.size > 0:
            return np.ascontiguousarray(data.T, dtype=np.float32), int(sr), int(sr)
    except Exception as exc:
        errors.append(f"soundfile: {exc}")

    # 3. Respaldo universal con FFmpeg (M4A, AAC, WebM, Opus, etc.) remuestreando directo a 48 kHz
    try:
        audio_48k, loaded_sr = _decode_with_ffmpeg(path, target_sr=target_sr)
        return audio_48k, loaded_sr, loaded_sr
    except FFmpegMissingError:
        raise
    except AudioLoadError as exc:
        raise AudioLoadError(
            f"No se pudo cargar '{path.name}'. "
            f"Intentos previos ({'; '.join(errors)}). {exc}"
        ) from exc


def normalize_channels(audio: np.ndarray) -> np.ndarray:
    """
    Garantiza formato (canales, muestras) float32 limpio:
    - Mono (1, N) permanece mono.
    - Estereo (2, N) permanece estereo.
    - Multicanal (>2 canales) se reduce de forma segura a estereo (2, N).
    """
    if audio.ndim == 1:
        audio = audio[np.newaxis, :]
    elif audio.ndim != 2:
        raise AudioLoadError(f"Formato de audio no soportado: shape={audio.shape}.")

    channels, num_samples = audio.shape
    if num_samples == 0:
        raise AudioLoadError("El archivo de audio no contiene muestras validas (duracion 0 s).")

    audio = np.nan_to_num(audio, nan=0.0, posinf=1.0, neginf=-1.0).astype(np.float32, copy=False)

    if channels == 1 or channels == 2:
        return np.ascontiguousarray(audio)

    logger.info("Audio multicanal detectado (%d canales). Reduciendo a estereo.", channels)
    left = np.mean(audio[0::2], axis=0, keepdims=True)
    right = np.mean(audio[1::2], axis=0, keepdims=True)
    return np.ascontiguousarray(np.vstack([left, right]), dtype=np.float32)


def resample_to_target(
    audio: np.ndarray,
    orig_sr: int,
    target_sr: int = TARGET_SAMPLE_RATE,
) -> np.ndarray:
    """Remuestrea de respaldo usando torchaudio si la carga no pudo remuestrear en C++."""
    if orig_sr <= 0:
        raise AudioLoadError(f"Frecuencia de muestreo invalida: {orig_sr} Hz.")
    if orig_sr == target_sr:
        return np.ascontiguousarray(audio, dtype=np.float32)

    torch = _import_torch_optimized()
    import torchaudio

    tensor = torch.from_numpy(np.ascontiguousarray(audio, dtype=np.float32))
    resampled = torchaudio.functional.resample(
        tensor,
        orig_freq=orig_sr,
        new_freq=target_sr,
    )
    return np.ascontiguousarray(resampled.cpu().numpy(), dtype=np.float32)


def _compute_audio_metrics(audio: np.ndarray) -> Tuple[float, float]:
    """Calcula Peak dBFS y RMS dBFS para telemetria del procesamiento."""
    eps = 1e-12
    peak = float(np.max(np.abs(audio)))
    rms = float(np.sqrt(np.mean(np.square(audio, dtype=np.float64))))
    peak_db = 20.0 * np.log10(max(peak, eps))
    rms_db = 20.0 * np.log10(max(rms, eps))
    return round(peak_db, 1), round(rms_db, 1)


# =============================================================================
# Inferencia optimizada con DeepFilterNet3 (con bloques Overlap-Add)
# =============================================================================

def _enhance_single_segment(torch_mod, enhance_fn, model, df_state, segment_np: np.ndarray) -> np.ndarray:
    """Ejecuta DeepFilterNet3 sobre un segmento continuo (canales, muestras) float32."""
    audio_tensor = torch_mod.from_numpy(np.ascontiguousarray(segment_np, dtype=np.float32))
    with torch_mod.inference_mode():
        enhanced_tensor = enhance_fn(model, df_state, audio_tensor, pad=True)
    enhanced_np = enhanced_tensor.detach().cpu().numpy().astype(np.float32, copy=False)
    if enhanced_np.ndim == 1:
        enhanced_np = enhanced_np[np.newaxis, :]
    return np.ascontiguousarray(enhanced_np)


def _enhance_chunked(
    torch_mod,
    enhance_fn,
    model,
    df_state,
    audio_48k: np.ndarray,
    progress_callback: Optional[Callable[[float, str], None]] = None,
) -> np.ndarray:
    """
    Procesa audios largos en bloques de 30 s con crossfade lineal de 0.5 s.
    Esto mantiene memoria plana y estable tanto en laptops con 8 GB de RAM como en GPUs de 4 GB.
    """
    channels, total_samples = audio_48k.shape
    chunk_samples = int(CHUNK_DURATION_SECONDS * TARGET_SAMPLE_RATE)
    overlap_samples = int(OVERLAP_DURATION_SECONDS * TARGET_SAMPLE_RATE)

    if total_samples <= chunk_samples:
        return _enhance_single_segment(torch_mod, enhance_fn, model, df_state, audio_48k)

    step = chunk_samples - overlap_samples
    starts = list(range(0, total_samples, step))
    total_chunks = len(starts)

    output = np.zeros((channels, total_samples), dtype=np.float32)
    fade_in = np.linspace(0.0, 1.0, overlap_samples, dtype=np.float32)[np.newaxis, :]
    fade_out = 1.0 - fade_in

    for idx, start in enumerate(starts):
        end = min(start + chunk_samples, total_samples)
        chunk = audio_48k[:, start:end]

        if progress_callback is not None:
            frac = 0.35 + 0.38 * (idx / max(total_chunks, 1))
            progress_callback(
                frac,
                f"Escudo Neuronal IA: procesando bloque {idx + 1}/{total_chunks}...",
            )

        enhanced_chunk = _enhance_single_segment(torch_mod, enhance_fn, model, df_state, chunk)
        seg_len = min(enhanced_chunk.shape[1], end - start)
        enhanced_chunk = enhanced_chunk[:, :seg_len]

        if idx == 0:
            output[:, start : start + seg_len] = enhanced_chunk
        else:
            ov = min(overlap_samples, seg_len, total_samples - start)
            if ov > 0:
                fi = fade_in[:, :ov] if ov == overlap_samples else np.linspace(0.0, 1.0, ov, dtype=np.float32)[np.newaxis, :]
                fo = 1.0 - fi
                output[:, start : start + ov] = (
                    output[:, start : start + ov] * fo + enhanced_chunk[:, :ov] * fi
                )
            if seg_len > ov:
                output[:, start + ov : start + seg_len] = enhanced_chunk[:, ov:seg_len]

        if end >= total_samples:
            break

    return np.ascontiguousarray(output, dtype=np.float32)


def apply_deepfilternet(
    audio_48k: np.ndarray,
    progress_callback: Optional[ProgressCallback] = None,
) -> Tuple[np.ndarray, str]:
    """
    Aplica eliminacion de ruido neuronal DeepFilterNet3 sobre audio a 48 kHz.
    Soporta mono (1, N) y estereo (2, N), procesamiento por bloques en audios largos,
    y respaldo automatico de GPU CUDA a CPU si ocurre cualquier error de memoria o driver.
    """
    torch = _import_torch_optimized()
    _ensure_df_runtime_compat()

    with warnings.catch_warnings():
        warnings.simplefilter("ignore", UserWarning)
        warnings.simplefilter("ignore", FutureWarning)
        from df.enhance import enhance

    model, df_state, device_label = _MODEL_CACHE.get_model()

    try:
        enhanced = _enhance_chunked(
            torch, enhance, model, df_state, audio_48k, progress_callback=progress_callback
        )
        return enhanced, device_label
    except RuntimeError as exc:
        err_lower = str(exc).lower()
        is_cuda_issue = (
            "cuda" in err_lower
            or "out of memory" in err_lower
            or "cudnn" in err_lower
            or "cublas" in err_lower
        )
        if is_cuda_issue and "GPU" in device_label:
            logger.warning("Error CUDA durante inferencia (%s). Reintentando en CPU...", exc)
            cpu_model, cpu_state, cpu_label = _MODEL_CACHE.fallback_to_cpu()
            try:
                enhanced = _enhance_chunked(
                    torch, enhance, cpu_model, cpu_state, audio_48k, progress_callback=progress_callback
                )
                return enhanced, cpu_label
            except Exception as cpu_exc:
                raise ModelInferenceError(
                    f"La inferencia de DeepFilterNet fallo tanto en GPU como en CPU: {cpu_exc}"
                ) from cpu_exc
        raise ModelInferenceError(f"Error en DeepFilterNet durante la limpieza IA: {exc}") from exc
    except Exception as exc:
        raise ModelInferenceError(f"Error inesperado en DeepFilterNet: {exc}") from exc


# =============================================================================
# Cadena DSP de estudio con Spotify Pedalboard
# =============================================================================

def build_mastering_board(config: MasteringConfig) -> Pedalboard:
    """
    Construye la cadena DSP parametrizable de estudio en Spotify Pedalboard:
      1. HighpassFilter: elimina ruido subgrave, vibraciones y golpes de microfono.
      2. PeakFilter (~350 Hz): limpia resonancias turbias ("boxiness / mud").
      3. PeakFilter (~3.5 kHz): aporta claridad, definicion y presencia vocal.
      4. Compressor: controla la dinamica para una voz uniforme y profesional.
      5. Gain (makeup suave): compensa ligeramente la atenuacion de compresion intensa.
      6. Limiter (-1.0 dB): techo de seguridad contra saturacion digital.
    """
    effects = []

    if config.highpass_hz > 20.0:
        effects.append(HighpassFilter(cutoff_frequency_hz=float(config.highpass_hz)))

    if abs(config.mud_cut_db) > 1e-3:
        effects.append(
            PeakFilter(
                cutoff_frequency_hz=float(config.mud_freq_hz),
                gain_db=float(config.mud_cut_db),
                q=float(config.mud_q),
            )
        )

    if abs(config.clarity_boost_db) > 1e-3:
        effects.append(
            PeakFilter(
                cutoff_frequency_hz=float(config.clarity_freq_hz),
                gain_db=float(config.clarity_boost_db),
                q=float(config.clarity_q),
            )
        )

    effects.append(
        Compressor(
            threshold_db=float(config.compressor_threshold_db),
            ratio=float(config.compressor_ratio),
            attack_ms=float(config.compressor_attack_ms),
            release_ms=float(config.compressor_release_ms),
        )
    )

    if config.compressor_threshold_db < -12.0:
        compression_depth = abs(config.compressor_threshold_db + 12.0)
        makeup_db = min(6.0, compression_depth * 0.22)
        if makeup_db > 0.1:
            effects.append(Gain(gain_db=float(round(makeup_db, 2))))

    effects.append(
        Limiter(
            threshold_db=float(config.limiter_threshold_db),
            release_ms=100.0,
        )
    )

    return Pedalboard(effects)


def apply_pedalboard_chain(
    audio: np.ndarray,
    sample_rate: int,
    config: MasteringConfig,
) -> np.ndarray:
    """Ejecuta la cadena DSP de Pedalboard sobre audio (canales, muestras) float32."""
    board = build_mastering_board(config)
    processed = board(np.ascontiguousarray(audio, dtype=np.float32), float(sample_rate))
    if processed.ndim == 1:
        processed = processed[np.newaxis, :]
    processed = np.nan_to_num(processed, nan=0.0, posinf=1.0, neginf=-1.0)
    processed = np.clip(processed, -1.0, 1.0)
    return np.ascontiguousarray(processed, dtype=np.float32)


def save_wav_file(
    audio: np.ndarray,
    sample_rate: int,
    output_path: Optional[str | Path] = None,
    source_stem: str = "clearyap",
) -> Path:
    """Exporta el audio procesado como WAV PCM 16-bit valido a 48 kHz."""
    if output_path is None:
        OUTPUTS_DIR.mkdir(parents=True, exist_ok=True)
        safe_stem = "".join(c if c.isalnum() or c in ("-", "_") else "_" for c in source_stem).strip("_")
        safe_stem = safe_stem[:48] or "audio"
        timestamp = time.strftime("%Y%m%d_%H%M%S")
        dest = OUTPUTS_DIR / f"{safe_stem}_clearyap_{timestamp}.wav"
    else:
        dest = Path(output_path)
        dest.parent.mkdir(parents=True, exist_ok=True)

    samples_first = np.ascontiguousarray(audio.T, dtype=np.float32)
    sf.write(
        str(dest),
        samples_first,
        samplerate=int(sample_rate),
        subtype="PCM_16",
        format="WAV",
    )

    if not dest.is_file() or dest.stat().st_size <= 44:
        raise AudioProcessingError("No se pudo generar un archivo WAV de salida valido.")

    return dest


# =============================================================================
# Pipeline principal de alto nivel
# =============================================================================

def process_audio_file(
    input_path: str | Path,
    config: Optional[MasteringConfig] = None,
    output_path: Optional[str | Path] = None,
    progress_callback: Optional[ProgressCallback] = None,
) -> ProcessingResult:
    """
    Ejecuta el pipeline completo de ClearYap sobre un archivo de audio:
      1. Carga rapida + remuestreo C++ nativo a 48 kHz (Pedalboard / FFmpeg)
      2. Normalizacion segura de canales (mono / estereo / multicanal)
      3. Limpieza de ruido con IA (DeepFilterNet3) en bloques overlap-add si esta activada
      4. Cadena DSP de estudio (Pedalboard: High-Pass, EQ 350 Hz, EQ 3.5 kHz, Compressor, Limiter -1 dB)
      5. Exportacion garantizada a WAV PCM 16-bit 48 kHz
    """
    cfg = config or MasteringConfig()
    cfg.validate()

    def _notify(fraction: float, message: str) -> None:
        if progress_callback is not None:
            try:
                progress_callback(fraction, message)
            except Exception:
                pass

    t0 = time.perf_counter()
    in_path = Path(input_path)

    _notify(0.08, "Cargando y calibrando señal de audio a 48 kHz...")
    raw_audio, orig_sr, loaded_sr = load_audio_at_target_sr(in_path, target_sr=TARGET_SAMPLE_RATE)
    audio = normalize_channels(raw_audio)
    input_peak_db, input_rms_db = _compute_audio_metrics(audio)

    if loaded_sr != TARGET_SAMPLE_RATE:
        _notify(0.22, f"Remuestreando señal ({loaded_sr} Hz -> {TARGET_SAMPLE_RATE} Hz)...")
        audio_48k = resample_to_target(audio, loaded_sr, TARGET_SAMPLE_RATE)
    else:
        audio_48k = audio

    device_used = "DSP C++ (IA desactivada)"
    if cfg.enable_ai_denoise:
        _notify(0.32, "Activando Escudo Neuronal IA (DeepFilterNet3)...")
        audio_48k, device_used = apply_deepfilternet(audio_48k, progress_callback=_notify)
    else:
        _notify(0.45, "Modo directo DSP C++ (IA en espera)...")

    _notify(0.78, "Aplicando ecualizacion, compresion y limitador de estudio (-1 dB)...")
    mastered = apply_pedalboard_chain(audio_48k, TARGET_SAMPLE_RATE, cfg)
    output_peak_db, output_rms_db = _compute_audio_metrics(mastered)

    _notify(0.92, "Codificando transmisión WAV masterizada (48 kHz / 16-bit PCM)...")
    saved_path = save_wav_file(
        mastered,
        sample_rate=TARGET_SAMPLE_RATE,
        output_path=output_path,
        source_stem=in_path.stem,
    )

    elapsed = round(time.perf_counter() - t0, 2)
    duration_sec = round(mastered.shape[1] / float(TARGET_SAMPLE_RATE), 2)

    _notify(1.0, "Transmisión completada.")

    return ProcessingResult(
        output_path=str(saved_path),
        input_sample_rate=orig_sr,
        output_sample_rate=TARGET_SAMPLE_RATE,
        channels=int(mastered.shape[0]),
        duration_seconds=duration_sec,
        processing_seconds=elapsed,
        ai_applied=cfg.enable_ai_denoise,
        device_used=device_used,
        input_peak_dbfs=input_peak_db,
        output_peak_dbfs=output_peak_db,
        input_rms_dbfs=input_rms_db,
        output_rms_dbfs=output_rms_db,
    )
