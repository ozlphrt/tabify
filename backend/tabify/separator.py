"""Demucs & BS-RoFormer bass stem separation + Bass Amp/Cabinet listening DSP."""

from __future__ import annotations

import inspect
import io
import os
import shutil
import tempfile
import time
import zipfile
from contextlib import contextmanager
from pathlib import Path
from typing import Callable

import numpy as np
import soundfile as sf
import torch
import tqdm
from demucs.apply import apply_model
from demucs.pretrained import get_model
from scipy.signal import butter, sosfiltfilt

from .audio_io import ensure_ffmpeg_on_path
from .models import SeparationQuality

_MODEL_CACHE: dict[str, object] = {}


def _emit_progress(
    progress_cb: Callable[..., None] | None,
    stage: str,
    progress: float,
    message: str,
    detail: str | None = None,
    eta_sec: float | None = None,
) -> None:
    if not progress_cb:
        return
    try:
        n_params = len(inspect.signature(progress_cb).parameters)
    except (TypeError, ValueError):
        n_params = 3
    if n_params >= 5:
        progress_cb(stage, progress, message, detail, eta_sec)
    else:
        progress_cb(stage, progress, message)


class _NullTqdmStream:
    """In-memory sink so tqdm never fails writing to detached Windows stdout/stderr."""

    def write(self, s: str) -> int:
        return len(s)

    def flush(self) -> None:
        return None

    def isatty(self) -> bool:
        return False


@contextmanager
def _capture_tqdm_progress(on_tick: Callable[[float, float, float], None]):
    """Intercept tqdm init, iteration, and update calls to capture live progress safely."""
    orig_init_desc = tqdm.tqdm.__dict__.get("__init__")
    orig_init = tqdm.tqdm.__init__
    orig_update = tqdm.tqdm.update
    orig_iter = tqdm.tqdm.__iter__

    def wrapped_init(self, *args, **kwargs):  # type: ignore[no-untyped-def]
        # Redirect tqdm writes away from stderr/stdout to avoid Windows [Errno 22] Invalid argument
        if len(args) > 5:
            args_list = list(args)
            args_list[5] = _NullTqdmStream()
            args = tuple(args_list)
        else:
            kwargs["file"] = _NullTqdmStream()
        return orig_init(self, *args, **kwargs)

    def _emit_tick(bar: object, cur: float, tot: float) -> None:
        if tot <= 0.0:
            return
        t0 = getattr(bar, "_tabify_t0", None)
        now = time.perf_counter()
        if t0 is None:
            setattr(bar, "_tabify_t0", now)
            t0 = now
        elapsed = max(0.001, now - float(t0))
        on_tick(cur, tot, elapsed)

    def wrapped_iter(self):  # type: ignore[no-untyped-def]
        setattr(self, "_tabify_iter_handled", True)
        setattr(self, "_tabify_t0", time.perf_counter())
        tot_raw = getattr(self, "total", None)
        if tot_raw is None and hasattr(self, "iterable"):
            try:
                tot_raw = len(self.iterable)
            except TypeError:
                tot_raw = None
        tot = float(tot_raw) if tot_raw is not None else 0.0
        for idx, item in enumerate(orig_iter(self), start=1):
            yield item
            try:
                if tot > 0.0:
                    _emit_tick(self, min(float(idx), tot), tot)
            except Exception:  # noqa: BLE001
                pass

    def wrapped_update(self, n=1):  # type: ignore[no-untyped-def]
        res = orig_update(self, n)
        try:
            if not getattr(self, "_tabify_iter_handled", False):
                tot = getattr(self, "total", None)
                cur = getattr(self, "n", None)
                if tot is not None and cur is not None and float(tot) > 0.0:
                    _emit_tick(self, float(cur), float(tot))
        except Exception:  # noqa: BLE001
            pass
        return res

    tqdm.tqdm.__init__ = wrapped_init  # type: ignore[method-assign]
    tqdm.tqdm.__iter__ = wrapped_iter  # type: ignore[method-assign]
    tqdm.tqdm.update = wrapped_update  # type: ignore[method-assign]
    try:
        yield
    finally:
        if orig_init_desc is not None:
            tqdm.tqdm.__init__ = orig_init_desc  # type: ignore[method-assign]
        else:
            tqdm.tqdm.__init__ = orig_init  # type: ignore[method-assign]
        tqdm.tqdm.__iter__ = orig_iter  # type: ignore[method-assign]
        tqdm.tqdm.update = orig_update  # type: ignore[method-assign]


def _get_demucs_model(model_name: str):
    if model_name not in _MODEL_CACHE:
        model = get_model(model_name)
        model.eval()
        _MODEL_CACHE[model_name] = model
    return _MODEL_CACHE[model_name]


def _butter_filter(
    data: np.ndarray,
    sr: int,
    cutoff_hz: float | tuple[float, float],
    btype: str,
    order: int = 4,
) -> np.ndarray:
    if len(data) < 32:
        return data.copy()
    nyq = 0.5 * sr
    if isinstance(cutoff_hz, tuple):
        lo = min(0.95, max(0.001, cutoff_hz[0] / nyq))
        hi = min(0.98, max(lo + 0.005, cutoff_hz[1] / nyq))
        wn: float | tuple[float, float] = (lo, hi)
    else:
        wn = min(0.98, max(0.001, cutoff_hz / nyq))
    sos = butter(order, wn, btype=btype, output="sos")
    return sosfiltfilt(sos, data, axis=0).astype(np.float32)


def enhance_bass_for_listening(bass_stereo: np.ndarray, sr: int) -> np.ndarray:
    """Clean linear EQ (sub-rumble cut + natural midrange presence) and peak-safe leveling."""
    arr = np.asarray(bass_stereo, dtype=np.float32)
    if arr.ndim == 1:
        arr = np.stack([arr, arr], axis=1)
    if arr.size == 0 or float(np.sqrt(np.mean(arr**2))) < 1e-5:
        return np.zeros_like(arr, dtype=np.float32)

    # 1. Pure linear filtering: remove <32 Hz rumble/DC and >2800 Hz separation hiss.
    clean = _butter_filter(arr, sr=sr, cutoff_hz=32.0, btype="high", order=2)
    clean = _butter_filter(clean, sr=sr, cutoff_hz=2800.0, btype="low", order=2)

    # 2. Pure linear midrange presence lift on the real stem (zero nonlinear distortion).
    mid_band = _butter_filter(clean, sr=sr, cutoff_hz=(160.0, 900.0), btype="band", order=2)
    enhanced = clean + 0.45 * mid_band

    # 3. Clean linear loudness leveling + strict linear peak ceiling (zero clipping/fuzz).
    mono = enhanced.mean(axis=1)
    block = max(1, int(round(0.020 * sr)))
    n_blocks = int(np.ceil(len(mono) / block))
    pad = n_blocks * block - len(mono)
    padded = np.pad(mono, (0, pad))
    block_rms = np.sqrt(np.mean(padded.reshape(n_blocks, block) ** 2, axis=1))
    active_blocks = block_rms[block_rms > 1e-4]
    active_rms = (
        float(np.percentile(active_blocks, 85))
        if len(active_blocks) > 0
        else float(np.sqrt(np.mean(enhanced**2)))
    )
    if active_rms > 1e-6:
        gain = float(np.clip(0.14 / active_rms, 0.5, 2.8))
        enhanced = enhanced * gain

    peak = float(np.max(np.abs(enhanced)))
    if peak > 0.90:
        enhanced = enhanced * (0.90 / peak)

    return enhanced.astype(np.float32)


def _resolve_output_path(output_dir: Path, path_str: str) -> Path:
    p = Path(path_str)
    if p.is_absolute() and p.exists():
        return p
    return output_dir / p.name


def _format_chunk_detail(prefix: str, cur: float, tot: float, elapsed: float) -> tuple[str, float | None]:
    rate = elapsed / max(cur, 1e-6) if cur > 0 else 0.0
    eta = max(0.0, (tot - cur) * rate) if cur > 0 and tot > cur else None
    is_int = abs(tot - round(tot)) < 1e-4 and abs(cur - round(cur)) < 1e-4
    if is_int:
        detail = f"{prefix}Chunk {int(round(cur))}/{int(round(tot))} · {rate:.1f}s/chunk"
    else:
        detail = f"{prefix}{cur:.1f}/{tot:.1f}s"
    return detail, round(eta, 1) if eta is not None else None


def _finalize_bass_outputs(
    orig_data: np.ndarray,
    orig_sr: int,
    raw_bass_stereo: np.ndarray,
    bass_sr: int,
    output_bass_wav: Path,
    output_no_bass_wav: Path | None,
    output_raw_bass_wav: Path | None,
    no_bass_override: np.ndarray | None = None,
    progress_cb: Callable[..., None] | None = None,
) -> Path:
    """Resample raw bass if needed, apply Bass Amp + Cabinet DSP, and write stems."""
    if raw_bass_stereo.ndim == 1:
        raw_bass_stereo = np.stack([raw_bass_stereo, raw_bass_stereo], axis=1)
    elif raw_bass_stereo.shape[1] == 1:
        raw_bass_stereo = np.repeat(raw_bass_stereo, 2, axis=1)
    elif raw_bass_stereo.shape[1] > 2:
        raw_bass_stereo = raw_bass_stereo[:, :2]

    if bass_sr != orig_sr:
        import librosa

        ch0 = librosa.resample(raw_bass_stereo[:, 0], orig_sr=bass_sr, target_sr=orig_sr)
        ch1 = librosa.resample(raw_bass_stereo[:, 1], orig_sr=bass_sr, target_sr=orig_sr)
        raw_bass_stereo = np.stack([ch0, ch1], axis=1).astype(np.float32)

    if output_raw_bass_wav is not None:
        output_raw_bass_wav.parent.mkdir(parents=True, exist_ok=True)
        sf.write(str(output_raw_bass_wav), raw_bass_stereo, orig_sr, subtype="PCM_16")

    _emit_progress(
        progress_cb,
        "separating",
        0.65,
        "Applying Bass Amp + Cabinet clarity DSP...",
        detail="Shaping bass harmonics & backing stem",
    )

    enhanced_bass = enhance_bass_for_listening(raw_bass_stereo, orig_sr)
    output_bass_wav.parent.mkdir(parents=True, exist_ok=True)
    sf.write(str(output_bass_wav), enhanced_bass, orig_sr, subtype="PCM_16")

    if output_no_bass_wav is not None:
        if no_bass_override is not None:
            no_bass_stereo = np.clip(no_bass_override, -0.98, 0.98).astype(np.float32)
        else:
            min_len = min(len(orig_data), len(raw_bass_stereo))
            no_bass_stereo = np.clip(
                orig_data[:min_len] - raw_bass_stereo[:min_len],
                -0.98,
                0.98,
            ).astype(np.float32)
        output_no_bass_wav.parent.mkdir(parents=True, exist_ok=True)
        sf.write(str(output_no_bass_wav), no_bass_stereo, orig_sr, subtype="PCM_16")

    _emit_progress(progress_cb, "separating", 0.68, "Bass & backing stems ready.")
    return output_bass_wav


def _read_stereo_wav(path: Path) -> tuple[np.ndarray, int]:
    data, sr = sf.read(str(path), dtype="float32", always_2d=True)
    if data.shape[1] == 1:
        data = np.repeat(data, 2, axis=1)
    elif data.shape[1] > 2:
        data = data[:, :2]
    return data, sr


def _separate_with_cloud_worker(
    cloud_url: str,
    stereo_wav_path: Path,
    output_bass_wav: Path,
    output_no_bass_wav: Path | None,
    output_raw_bass_wav: Path | None,
    quality: SeparationQuality,
    progress_cb: Callable[..., None] | None,
) -> Path:
    """Send stereo WAV to an optional Modal/remote GPU separator returning a ZIP of stems."""
    import httpx

    _emit_progress(
        progress_cb,
        "separating",
        0.22,
        f"Offloading {quality} separation to Cloud GPU...",
        detail="Uploading stereo audio to GPU worker",
    )
    headers: dict[str, str] = {}
    api_key = os.environ.get("TABIFY_CLOUD_API_KEY", "").strip()
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"

    orig_data, orig_sr = _read_stereo_wav(stereo_wav_path)
    with stereo_wav_path.open("rb") as f:
        resp = httpx.post(
            cloud_url,
            files={"file": (stereo_wav_path.name, f, "audio/wav")},
            data={"quality": quality},
            headers=headers,
            timeout=300.0,
        )
    resp.raise_for_status()

    with zipfile.ZipFile(io.BytesIO(resp.content), "r") as zf:
        if "bass_raw.wav" not in zf.namelist():
            raise RuntimeError("Cloud GPU response ZIP missing 'bass_raw.wav'.")
        raw_bass, bass_sr = sf.read(io.BytesIO(zf.read("bass_raw.wav")), dtype="float32", always_2d=True)
        no_bass_override = None
        if "no_bass.wav" in zf.namelist():
            nb_data, nb_sr = sf.read(io.BytesIO(zf.read("no_bass.wav")), dtype="float32", always_2d=True)
            if nb_sr == orig_sr:
                no_bass_override = nb_data

    return _finalize_bass_outputs(
        orig_data=orig_data,
        orig_sr=orig_sr,
        raw_bass_stereo=raw_bass,
        bass_sr=bass_sr,
        output_bass_wav=output_bass_wav,
        output_no_bass_wav=output_no_bass_wav,
        output_raw_bass_wav=output_raw_bass_wav,
        no_bass_override=no_bass_override,
        progress_cb=progress_cb,
    )


def _get_turbo_onnx_separator(
    model_cache_dir: Path,
    initial_output_dir: Path,
    model_filename: str = "kuielab_a_bass.onnx",
) -> tuple[object, str]:
    """Load and cache a native ONNX Separator with DirectML/CUDA if available."""
    cache_key = f"onnx_{model_filename}"
    cached = _MODEL_CACHE.get(cache_key)
    if cached is not None:
        return cached  # type: ignore[return-value]

    from audio_separator.separator import Separator

    sep = Separator(
        output_dir=str(initial_output_dir),
        output_format="WAV",
        model_file_dir=str(model_cache_dir),
        use_soundfile=True,
        mdx_params={
            "hop_length": 1024,
            "segment_size": 512,  # Matches kuielab_a_bass.onnx native dim_t=512 (avoids PyTorch fallback)
            "overlap": 0.25,
            "batch_size": 1,
            "enable_denoise": False,
        },
    )

    device_label = "CPU"
    current_providers = list(getattr(sep, "onnx_execution_provider", []) or [])
    if "CUDAExecutionProvider" in current_providers:
        device_label = "GPU · CUDA"
    else:
        try:
            import onnxruntime as ort

            available = ort.get_available_providers()
        except Exception:  # noqa: BLE001
            available = []
        if "DmlExecutionProvider" in available:
            sep.onnx_execution_provider = ["DmlExecutionProvider", "CPUExecutionProvider"]
            device_label = "GPU · DirectML"

    sep.load_model(model_filename=model_filename)
    entry = (sep, device_label)
    _MODEL_CACHE[cache_key] = entry
    return entry


def _run_onnx_bass_raw(
    stereo_wav_path: Path,
    orig_sr: int,
    model_filename: str = "kuielab_a_bass.onnx",
    progress_cb: Callable[..., None] | None = None,
    prog_start: float = 0.20,
    prog_end: float = 0.62,
    label_prefix: str = "Turbo · ",
    base_msg_template: str = "Turbo ONNX ({device}): Extracting bass stem (kuielab_a_bass)...",
    load_msg: str = "Turbo ONNX: Loading model...",
) -> tuple[np.ndarray, int, np.ndarray | None, str]:
    """Run ONNX bass extraction and return (raw_bass_stereo, bass_sr, no_bass_override, device_label)."""
    ensure_ffmpeg_on_path()

    model_cache_dir = Path.home() / ".cache" / "tabify-audio-separator"
    model_cache_dir.mkdir(parents=True, exist_ok=True)
    cache_key = f"onnx_{model_filename}"

    tmp_dir = Path(tempfile.mkdtemp(prefix="tabify_onnx_"))
    try:
        is_cached = cache_key in _MODEL_CACHE
        _emit_progress(
            progress_cb,
            "separating",
            prog_start,
            load_msg,
            detail="Reusing warm ONNX session..." if is_cached else "Loading ONNX model...",
        )
        sep, device_label = _get_turbo_onnx_separator(
            model_cache_dir, tmp_dir, model_filename=model_filename
        )
        sep.output_dir = str(tmp_dir)  # type: ignore[attr-defined]
        model_inst = getattr(sep, "model_instance", None)
        if model_inst is not None:
            model_inst.output_dir = str(tmp_dir)

        base_msg = base_msg_template.format(device=device_label)
        if device_label == "GPU · DirectML" and not is_cached:
            _emit_progress(
                progress_cb,
                "separating",
                prog_start,
                base_msg,
                detail="Running on GPU · DirectML (first song compiles shaders)...",
            )

        def on_onnx_tick(cur: float, tot: float, elapsed: float) -> None:
            frac = min(1.0, max(0.0, cur / max(tot, 1e-6)))
            prog = prog_start + frac * (prog_end - prog_start)
            detail, eta = _format_chunk_detail(label_prefix, cur, tot, elapsed)
            _emit_progress(
                progress_cb,
                "separating",
                prog,
                base_msg,
                detail=detail,
                eta_sec=eta,
            )

        with _capture_tqdm_progress(on_onnx_tick):
            out_files = sep.separate(str(stereo_wav_path))  # type: ignore[attr-defined]
        out_paths = [_resolve_output_path(tmp_dir, f) for f in out_files]

        bass_path = next(
            (p for p in out_paths if "(bass)" in p.name.lower() and "no" not in p.name.lower()),
            None,
        )
        if bass_path is None:
            bass_path = next(
                (p for p in out_paths if "bass" in p.name.lower() and "no " not in p.name.lower()),
                None,
            )
        if bass_path is None or not bass_path.exists():
            raise RuntimeError("ONNX separator did not produce a bass stem WAV.")

        no_bass_path = next(
            (p for p in out_paths if "no bass" in p.name.lower() or "no_bass" in p.name.lower()),
            None,
        )
        no_bass_override = None
        if no_bass_path and no_bass_path.exists():
            nb_data, nb_sr = _read_stereo_wav(no_bass_path)
            if nb_sr == orig_sr:
                no_bass_override = nb_data

        raw_bass_stereo, bass_sr = _read_stereo_wav(bass_path)
        return raw_bass_stereo, bass_sr, no_bass_override, device_label
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


def _separate_with_onnx_turbo(
    stereo_wav_path: Path,
    output_bass_wav: Path,
    output_no_bass_wav: Path | None,
    output_raw_bass_wav: Path | None,
    progress_cb: Callable[..., None] | None,
) -> Path:
    """Fast bass extraction using MDX-Net kuielab_a_bass.onnx (DirectML GPU when available)."""
    orig_data, orig_sr = _read_stereo_wav(stereo_wav_path)
    raw_bass_stereo, bass_sr, no_bass_override, _ = _run_onnx_bass_raw(
        stereo_wav_path=stereo_wav_path,
        orig_sr=orig_sr,
        model_filename="kuielab_a_bass.onnx",
        progress_cb=progress_cb,
        prog_start=0.20,
        prog_end=0.62,
    )
    return _finalize_bass_outputs(
        orig_data=orig_data,
        orig_sr=orig_sr,
        raw_bass_stereo=raw_bass_stereo,
        bass_sr=bass_sr,
        output_bass_wav=output_bass_wav,
        output_no_bass_wav=output_no_bass_wav,
        output_raw_bass_wav=output_raw_bass_wav,
        no_bass_override=no_bass_override,
        progress_cb=progress_cb,
    )


def _separate_with_audio_separator(
    stereo_wav_path: Path,
    output_bass_wav: Path,
    output_no_bass_wav: Path | None,
    output_raw_bass_wav: Path | None,
    progress_cb: Callable[..., None] | None,
) -> Path:
    """2-stage Studio separation: BS-RoFormer (overlap=2) -> Demucs hdemucs_mmi (shifts=1)."""
    ensure_ffmpeg_on_path()
    from audio_separator.separator import Separator

    model_cache_dir = Path.home() / ".cache" / "tabify-audio-separator"
    model_cache_dir.mkdir(parents=True, exist_ok=True)
    orig_data, orig_sr = _read_stereo_wav(stereo_wav_path)

    tmp_dir = Path(tempfile.mkdtemp(prefix="tabify_studio_"))
    try:
        _emit_progress(
            progress_cb,
            "separating",
            0.20,
            "Studio Stage 1/2: BS-RoFormer (fast overlap=2) stripping vocals & guitars...",
            detail="Loading BS-RoFormer model...",
        )

        sep = Separator(
            output_dir=str(tmp_dir),
            output_format="WAV",
            model_file_dir=str(model_cache_dir),
            use_soundfile=True,
            mdxc_params={
                "segment_size": 256,
                "override_model_segment_size": False,
                "batch_size": 1,
                "overlap": 2,
                "pitch_shift": 0,
            },
            demucs_params={
                "segment_size": "Default",
                "shifts": 1,
                "overlap": 0.25,
                "segments_enabled": True,
            },
        )
        sep.load_model(model_filename="model_bs_roformer_ep_937_sdr_10.5309.ckpt")

        def on_stage1_tick(cur: float, tot: float, elapsed: float) -> None:
            frac = min(1.0, max(0.0, cur / max(tot, 1e-6)))
            prog = 0.20 + frac * (0.48 - 0.20)
            detail, stage1_eta = _format_chunk_detail("Stage 1/2 · ", cur, tot, elapsed)
            _emit_progress(
                progress_cb,
                "separating",
                prog,
                "Studio Stage 1/2: BS-RoFormer (fast overlap=2) stripping vocals & guitars...",
                detail=detail,
                eta_sec=stage1_eta,
            )

        with _capture_tqdm_progress(on_stage1_tick):
            stage1_files = sep.separate(str(stereo_wav_path))
        stage1_paths = [_resolve_output_path(tmp_dir, f) for f in stage1_files]

        drum_bass_path = next(
            (
                p
                for p in stage1_paths
                if "(drum-bass)" in p.name.lower() and "no" not in p.name.lower()
            ),
            None,
        )
        if drum_bass_path is None:
            drum_bass_path = next(
                (p for p in stage1_paths if "drum-bass" in p.name.lower() and "no " not in p.name.lower()),
                stereo_wav_path,
            )

        _emit_progress(
            progress_cb,
            "separating",
            0.48,
            "Studio Stage 2/2: Extracting bass stem (hdemucs_mmi)...",
            detail="Loading hdemucs_mmi model...",
        )

        sep.load_model(model_filename="hdemucs_mmi.yaml")

        def on_stage2_tick(cur: float, tot: float, elapsed: float) -> None:
            frac = min(1.0, max(0.0, cur / max(tot, 1e-6)))
            prog = 0.48 + frac * (0.65 - 0.48)
            detail, stage2_eta = _format_chunk_detail("Stage 2/2 · ", cur, tot, elapsed)
            _emit_progress(
                progress_cb,
                "separating",
                prog,
                "Studio Stage 2/2: Extracting bass stem (hdemucs_mmi)...",
                detail=detail,
                eta_sec=stage2_eta,
            )

        with _capture_tqdm_progress(on_stage2_tick):
            stage2_files = sep.separate(str(drum_bass_path))
        stage2_paths = [_resolve_output_path(tmp_dir, f) for f in stage2_files]

        bass_path = next((p for p in stage2_paths if "(bass)" in p.name.lower()), None)
        if bass_path is None:
            bass_path = next((p for p in stage2_paths if "bass" in p.name.lower()), None)
        if bass_path is None or not bass_path.exists():
            raise RuntimeError("Studio separator did not produce a bass stem WAV.")

        raw_bass_stereo, bass_sr = _read_stereo_wav(bass_path)
        return _finalize_bass_outputs(
            orig_data=orig_data,
            orig_sr=orig_sr,
            raw_bass_stereo=raw_bass_stereo,
            bass_sr=bass_sr,
            output_bass_wav=output_bass_wav,
            output_no_bass_wav=output_no_bass_wav,
            output_raw_bass_wav=output_raw_bass_wav,
            progress_cb=progress_cb,
        )
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


def _run_demucs_bass_raw(
    orig_data: np.ndarray,
    orig_sr: int,
    model_name: str,
    overlap: float = 0.25,
    progress_cb: Callable[..., None] | None = None,
    prog_start: float = 0.25,
    prog_end: float = 0.60,
    load_msg: str = "Loading Demucs separation model...",
    msg_template: str = "Separating bass & band stems on {device}...",
    detail_prefix: str = "",
) -> tuple[np.ndarray, int, np.ndarray | None]:
    """Run Demucs (using single bass specialist sub-model when BagOfModels weights isolate bass)."""
    _emit_progress(progress_cb, "separating", max(0.18, prog_start - 0.05), load_msg)

    model = _get_demucs_model(model_name)
    device = "cuda" if torch.cuda.is_available() else "cpu"
    bass_idx = model.sources.index("bass")

    # For BagOfModels like htdemucs_ft where only one specialist has non-zero weight on bass,
    # running just that sub-model yields identical bass at ~4x the speed.
    has_bag = hasattr(model, "models") and hasattr(model, "weights")
    active_indices = (
        [i for i, w in enumerate(model.weights) if w[bass_idx] > 0]
        if has_bag
        else []
    )
    if has_bag and len(active_indices) == 1:
        target_model = model.models[active_indices[0]]
        target_model.eval()
        target_model.to(device)
        is_single_specialist = True
    else:
        target_model = model
        target_model.to(device)
        is_single_specialist = False

    data = orig_data
    model_sr = int(model.samplerate)
    if orig_sr != model_sr:
        import librosa

        ch0 = librosa.resample(orig_data[:, 0], orig_sr=orig_sr, target_sr=model_sr)
        ch1 = librosa.resample(orig_data[:, 1], orig_sr=orig_sr, target_sr=model_sr)
        data = np.stack([ch0, ch1], axis=1).astype(np.float32)

    sep_msg = msg_template.format(device=device.upper())
    _emit_progress(progress_cb, "separating", prog_start, sep_msg, detail="Processing chunks...")

    wav_tensor = torch.from_numpy(data.T.copy()).to(torch.float32)
    ref = wav_tensor.mean(0)
    ref_mean = ref.mean()
    ref_std = ref.std() + 1e-8
    norm_tensor = ((wav_tensor - ref_mean) / ref_std).unsqueeze(0).to(device)

    def on_demucs_tick(cur: float, tot: float, elapsed: float) -> None:
        frac = min(1.0, max(0.0, cur / max(tot, 1e-6)))
        prog = prog_start + frac * (prog_end - prog_start)
        detail, eta = _format_chunk_detail(detail_prefix, cur, tot, elapsed)
        _emit_progress(progress_cb, "separating", prog, sep_msg, detail=detail, eta_sec=eta)

    with torch.no_grad(), _capture_tqdm_progress(on_demucs_tick):
        sources = apply_model(
            target_model,
            norm_tensor,
            device=device,
            shifts=1,
            split=True,
            overlap=overlap,
            progress=True,
        )

    sources = sources * ref_std + ref_mean
    bass_tensor = sources[0, bass_idx].cpu().numpy()
    raw_bass_stereo = np.clip(bass_tensor.T, -1.0, 1.0).astype(np.float32)

    no_bass_override: np.ndarray | None = None
    if not is_single_specialist and model_sr == orig_sr:
        other_indices = [i for i in range(len(model.sources)) if i != bass_idx]
        no_bass_tensor = sources[0, other_indices].sum(dim=0).cpu().numpy()
        no_bass_override = np.clip(no_bass_tensor.T, -0.98, 0.98).astype(np.float32)

    return raw_bass_stereo, model_sr, no_bass_override


def _separate_with_studio_hybrid_ensemble(
    stereo_wav_path: Path,
    output_bass_wav: Path,
    output_no_bass_wav: Path | None,
    output_raw_bass_wav: Path | None,
    progress_cb: Callable[..., None] | None,
) -> Path:
    """Fast 2-stage Studio ensemble for non-CUDA systems: GPU MDX-Net + Transformer bass specialist."""
    orig_data, orig_sr = _read_stereo_wav(stereo_wav_path)

    onnx_bass, onnx_sr, _, _ = _run_onnx_bass_raw(
        stereo_wav_path=stereo_wav_path,
        orig_sr=orig_sr,
        model_filename="kuielab_a_bass.onnx",
        progress_cb=progress_cb,
        prog_start=0.20,
        prog_end=0.34,
        label_prefix="Stage 1/2 · ",
        base_msg_template="Studio Stage 1/2 ({device}): MDX-Net bass pass...",
        load_msg="Studio Stage 1/2: Loading GPU ONNX bass pass...",
    )

    demucs_bass, demucs_sr, _ = _run_demucs_bass_raw(
        orig_data=orig_data,
        orig_sr=orig_sr,
        model_name="htdemucs_ft",
        overlap=0.25,
        progress_cb=progress_cb,
        prog_start=0.34,
        prog_end=0.64,
        load_msg="Studio Stage 2/2: Loading fine-tuned Transformer bass specialist (htdemucs_ft)...",
        msg_template="Studio Stage 2/2 ({device}): Fine-tuned Transformer bass pass (htdemucs_ft)...",
        detail_prefix="Stage 2/2 · ",
    )

    if onnx_sr != demucs_sr:
        import librosa

        ch0 = librosa.resample(onnx_bass[:, 0], orig_sr=onnx_sr, target_sr=demucs_sr)
        ch1 = librosa.resample(onnx_bass[:, 1], orig_sr=onnx_sr, target_sr=demucs_sr)
        onnx_bass = np.stack([ch0, ch1], axis=1).astype(np.float32)

    min_len = min(len(demucs_bass), len(onnx_bass))
    blended_bass = np.clip(
        0.60 * demucs_bass[:min_len] + 0.40 * onnx_bass[:min_len],
        -1.0,
        1.0,
    ).astype(np.float32)

    return _finalize_bass_outputs(
        orig_data=orig_data,
        orig_sr=orig_sr,
        raw_bass_stereo=blended_bass,
        bass_sr=demucs_sr,
        output_bass_wav=output_bass_wav,
        output_no_bass_wav=output_no_bass_wav,
        output_raw_bass_wav=output_raw_bass_wav,
        no_bass_override=None,
        progress_cb=progress_cb,
    )


def separate_bass(
    stereo_wav_path: Path,
    output_bass_wav: Path,
    output_no_bass_wav: Path | None = None,
    output_raw_bass_wav: Path | None = None,
    quality: SeparationQuality = "fast",
    progress_cb: Callable[..., None] | None = None,
) -> Path:
    """Isolate bass + no-bass backing stems and enhance bass listening clarity."""
    cloud_url = os.environ.get("TABIFY_CLOUD_SEPARATOR_URL", "").strip()
    if cloud_url:
        return _separate_with_cloud_worker(
            cloud_url=cloud_url,
            stereo_wav_path=stereo_wav_path,
            output_bass_wav=output_bass_wav,
            output_no_bass_wav=output_no_bass_wav,
            output_raw_bass_wav=output_raw_bass_wav,
            quality=quality,
            progress_cb=progress_cb,
        )

    if quality == "turbo":
        return _separate_with_onnx_turbo(
            stereo_wav_path=stereo_wav_path,
            output_bass_wav=output_bass_wav,
            output_no_bass_wav=output_no_bass_wav,
            output_raw_bass_wav=output_raw_bass_wav,
            progress_cb=progress_cb,
        )

    if quality == "studio":
        if torch.cuda.is_available():
            return _separate_with_audio_separator(
                stereo_wav_path=stereo_wav_path,
                output_bass_wav=output_bass_wav,
                output_no_bass_wav=output_no_bass_wav,
                output_raw_bass_wav=output_raw_bass_wav,
                progress_cb=progress_cb,
            )
        return _separate_with_studio_hybrid_ensemble(
            stereo_wav_path=stereo_wav_path,
            output_bass_wav=output_bass_wav,
            output_no_bass_wav=output_no_bass_wav,
            output_raw_bass_wav=output_raw_bass_wav,
            progress_cb=progress_cb,
        )

    model_name = "htdemucs_ft" if quality == "high" else "hdemucs_mmi"
    label = "High (htdemucs_ft bass specialist)" if quality == "high" else "Fast (hdemucs_mmi)"
    mode_note = "htdemucs_ft bass specialist" if quality == "high" else "fast model"

    orig_data, orig_sr = _read_stereo_wav(stereo_wav_path)
    raw_bass_stereo, bass_sr, no_bass_override = _run_demucs_bass_raw(
        orig_data=orig_data,
        orig_sr=orig_sr,
        model_name=model_name,
        overlap=0.25,
        progress_cb=progress_cb,
        prog_start=0.25,
        prog_end=0.62,
        load_msg=f"Loading Demucs {label} separation model...",
        msg_template=f"Separating bass on {{device}} ({mode_note})...",
    )

    return _finalize_bass_outputs(
        orig_data=orig_data,
        orig_sr=orig_sr,
        raw_bass_stereo=raw_bass_stereo,
        bass_sr=bass_sr,
        output_bass_wav=output_bass_wav,
        output_no_bass_wav=output_no_bass_wav,
        output_raw_bass_wav=output_raw_bass_wav,
        no_bass_override=no_bass_override,
        progress_cb=progress_cb,
    )
