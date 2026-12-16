"""Audio decoding, URL downloading, and WAV I/O utilities."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import imageio_ffmpeg
import librosa
import numpy as np
import soundfile as sf
import yt_dlp


def get_ffmpeg_exe() -> str:
    """Return path to the bundled static ffmpeg executable."""
    return imageio_ffmpeg.get_ffmpeg_exe()


def ensure_ffmpeg_on_path() -> str:
    """Ensure an `ffmpeg` binary is discoverable on PATH for third-party libraries."""
    bin_dir = Path(__file__).resolve().parents[1] / "data" / "bin"
    bin_dir.mkdir(parents=True, exist_ok=True)
    exe_name = "ffmpeg.exe" if os.name == "nt" else "ffmpeg"
    target = bin_dir / exe_name
    if not target.exists():
        shutil.copy2(get_ffmpeg_exe(), target)
    bin_str = str(bin_dir.resolve())
    curr_path = os.environ.get("PATH", "")
    if bin_str not in curr_path.split(os.pathsep):
        os.environ["PATH"] = f"{bin_str}{os.pathsep}{curr_path}" if curr_path else bin_str
    return str(target)


def decode_to_wav(
    input_path: Path,
    output_wav: Path,
    sample_rate: int = 44100,
    channels: int = 2,
    start_sec: float | None = None,
    duration_sec: float | None = None,
) -> Path:
    """Decode any audio/video file to PCM 16-bit WAV using bundled ffmpeg."""
    output_wav.parent.mkdir(parents=True, exist_ok=True)
    ffmpeg_exe = get_ffmpeg_exe()

    cmd: list[str] = [ffmpeg_exe, "-y"]
    if start_sec is not None and start_sec > 0:
        cmd.extend(["-ss", f"{start_sec:.3f}"])
    cmd.extend(["-i", str(input_path)])
    if duration_sec is not None and duration_sec > 0:
        cmd.extend(["-t", f"{duration_sec:.3f}"])
    cmd.extend(
        [
            "-vn",
            "-ar",
            str(sample_rate),
            "-ac",
            str(channels),
            "-c:a",
            "pcm_s16le",
            str(output_wav),
        ]
    )

    proc = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0 or not output_wav.exists() or output_wav.stat().st_size == 0:
        err_tail = (proc.stderr or proc.stdout or "").strip()[-600:]
        raise RuntimeError(f"ffmpeg decoding failed (code {proc.returncode}): {err_tail}")
    return output_wav


def download_url_audio(url: str, output_dir: Path) -> tuple[Path, str]:
    """Download audio from YouTube or supported URL using yt-dlp."""
    output_dir.mkdir(parents=True, exist_ok=True)
    outtmpl = str(output_dir / "source.%(ext)s")

    js_runtimes: dict[str, dict[str, str]] = {}
    if shutil.which("node"):
        js_runtimes["node"] = {}
    if shutil.which("deno"):
        js_runtimes["deno"] = {}

    base_opts: dict[str, object] = {
        "outtmpl": outtmpl,
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
        "ffmpeg_location": get_ffmpeg_exe(),
        "restrictfilenames": True,
        "retries": 3,
        "fragment_retries": 3,
        "remote_components": ["ejs:github"],
    }
    if js_runtimes:
        base_opts["js_runtimes"] = js_runtimes

    strategies: list[dict[str, object]] = [
        {"format": "bestaudio/best"},
        {
            "format": "bestaudio[protocol^=m3u8]/bestaudio/best",
            "extractor_args": {"youtube": {"player_client": ["web_safari", "tv_simply", "default"]}},
        },
        {
            "format": "bestaudio/best",
            "extractor_args": {"youtube": {"player_client": ["android_vr", "tv"]}},
        },
    ]

    last_err: Exception | None = None
    for strat in strategies:
        for stale in output_dir.glob("source.*"):
            try:
                stale.unlink()
            except OSError:
                pass

        ydl_opts = {**base_opts, **strat}
        try:
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                info = ydl.extract_info(url, download=True)
                title = str(info.get("title") or "Untitled Track")
                downloaded = Path(ydl.prepare_filename(info))

            if not downloaded.exists():
                candidates = [
                    p
                    for p in output_dir.glob("source.*")
                    if not p.name.endswith(".part") and not p.name.endswith(".ytdl")
                ]
                if not candidates:
                    raise RuntimeError("yt-dlp completed but no audio file was written.")
                downloaded = candidates[0]

            if downloaded.stat().st_size == 0:
                raise RuntimeError("Downloaded audio file is empty.")

            return downloaded, title
        except Exception as exc:  # noqa: BLE001
            last_err = exc

    assert last_err is not None
    raise last_err


def load_audio(
    path: Path,
    target_sr: int,
    mono: bool = True,
) -> tuple[np.ndarray, int]:
    """Load WAV audio as float32 and resample cleanly if needed."""
    data, sr = sf.read(str(path), dtype="float32", always_2d=True)
    # data shape: (samples, channels)
    if mono:
        audio = data.mean(axis=1)
    else:
        if data.shape[1] == 1:
            audio = np.repeat(data, 2, axis=1)
        else:
            audio = data[:, :2]

    if sr != target_sr:
        if mono:
            audio = librosa.resample(audio, orig_sr=sr, target_sr=target_sr)
        else:
            ch0 = librosa.resample(audio[:, 0], orig_sr=sr, target_sr=target_sr)
            ch1 = librosa.resample(audio[:, 1], orig_sr=sr, target_sr=target_sr)
            audio = np.stack([ch0, ch1], axis=1)
        sr = target_sr

    return np.asarray(audio, dtype=np.float32), sr


def get_audio_duration(path: Path) -> float:
    """Return audio duration in seconds from file headers."""
    info = sf.info(str(path))
    if info.samplerate <= 0:
        return 0.0
    return float(info.frames) / float(info.samplerate)
