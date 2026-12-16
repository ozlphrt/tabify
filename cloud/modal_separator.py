"""Optional Modal GPU endpoint for ~8-12s Studio bass separation."""

from __future__ import annotations

import io
import os
import tempfile
import zipfile
from pathlib import Path

import modal

app = modal.App("tabify-gpu-separator")

image = (
    modal.Image.debian_slim(python_version="3.11")
    .apt_install("ffmpeg")
    .pip_install("audio-separator[gpu]", "soundfile", "numpy", "fastapi")
)

models_vol = modal.Volume.from_name("tabify-separator-models", create_if_missing=True)
MODEL_CACHE_DIR = "/models"


@app.function(
    image=image,
    gpu="L4",
    volumes={MODEL_CACHE_DIR: models_vol},
    timeout=600,
    scaledown_window=120,
)
@modal.fastapi_endpoint(method="POST")
def separate(file_bytes: bytes, quality: str = "studio"):
    """Separate bass_raw.wav and no_bass.wav on GPU and return as a ZIP archive."""
    import numpy as np
    import soundfile as sf
    from audio_separator.separator import Separator
    from fastapi import File, Form, Response, UploadFile  # noqa: F401

    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        in_wav = tmp_path / "input.wav"
        in_wav.write_bytes(file_bytes)
        orig_data, orig_sr = sf.read(str(in_wav), dtype="float32", always_2d=True)

        sep = Separator(
            output_dir=str(tmp_path),
            output_format="WAV",
            model_file_dir=MODEL_CACHE_DIR,
            use_soundfile=True,
        )

        if quality == "turbo":
            sep.load_model("kuielab_a_bass.onnx")
            outs = sep.separate(str(in_wav))
            bass_file = next(tmp_path / Path(p).name for p in outs if "(bass)" in p.lower() and "no" not in p.lower())
        elif quality == "fast":
            sep.load_model("hdemucs_mmi.yaml")
            outs = sep.separate(str(in_wav))
            bass_file = next(tmp_path / Path(p).name for p in outs if "(bass)" in p.lower())
        elif quality == "high":
            sep.load_model("htdemucs_ft.yaml")
            outs = sep.separate(str(in_wav))
            bass_file = next(tmp_path / Path(p).name for p in outs if "(bass)" in p.lower())
        else:
            sep.load_model("model_bs_roformer_ep_937_sdr_10.5309.ckpt")
            s1 = sep.separate(str(in_wav))
            drum_bass = next(
                tmp_path / Path(p).name
                for p in s1
                if "(drum-bass)" in p.lower() and "no" not in p.lower()
            )
            sep.load_model("hdemucs_mmi.yaml")
            s2 = sep.separate(str(drum_bass))
            bass_file = next(tmp_path / Path(p).name for p in s2 if "(bass)" in p.lower())

        raw_bass, bass_sr = sf.read(str(bass_file), dtype="float32", always_2d=True)
        min_len = min(len(orig_data), len(raw_bass))
        no_bass = np.clip(orig_data[:min_len] - raw_bass[:min_len], -0.98, 0.98).astype(np.float32)

        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_STORED) as zf:
            b_io = io.BytesIO()
            sf.write(b_io, raw_bass, bass_sr, format="WAV", subtype="PCM_16")
            zf.writestr("bass_raw.wav", b_io.getvalue())

            nb_io = io.BytesIO()
            sf.write(nb_io, no_bass, orig_sr, format="WAV", subtype="PCM_16")
            zf.writestr("no_bass.wav", nb_io.getvalue())

        models_vol.commit()
        from fastapi.responses import Response as FastResponse

        return FastResponse(content=buf.getvalue(), media_type="application/zip")


# Optional multipart FastAPI ASGI wrapper matching Tabify's `_separate_with_cloud_worker` client:
@app.function(
    image=image,
    gpu="L4",
    volumes={MODEL_CACHE_DIR: models_vol},
    timeout=600,
    scaledown_window=120,
)
@modal.asgi_app()
def fastapi_app():
    from fastapi import FastAPI, File, Form, HTTPException, Header, UploadFile

    web = FastAPI()

    @web.post("/")
    async def separate_upload(
        file: UploadFile = File(...),
        quality: str = Form("studio"),
        authorization: str | None = Header(default=None),
    ):
        expected_key = os.environ.get("TABIFY_CLOUD_API_KEY", "").strip()
        if expected_key and authorization != f"Bearer {expected_key}":
            raise HTTPException(status_code=401, detail="Invalid API key")
        data = await file.read()
        return separate.local(data, quality=quality)

    return web
