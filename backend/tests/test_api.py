"""FastAPI backend endpoint tests using TestClient."""

from __future__ import annotations

import sys
import time
import xml.etree.ElementTree as ET
from pathlib import Path

import numpy as np
import soundfile as sf
from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import app as app_module
from app import app


def _make_sample_bass_wav(path: Path) -> None:
    sr = 22050
    bpm = 120.0
    beat_sec = 60.0 / bpm
    midis = [28, 31, 33, 35]
    chunks: list[np.ndarray] = []
    for midi in midis:
        n = int(beat_sec * 0.9 * sr)
        t = np.arange(n, dtype=np.float64) / sr
        freq = 440.0 * (2.0 ** ((midi - 69) / 12.0))
        env = np.minimum(1.0, t / 0.01) * np.exp(-t * 3.2)
        wave = (0.7 * np.sin(2 * np.pi * freq * t) + 0.25 * np.sin(2 * np.pi * 2 * freq * t)) * env
        chunks.append(wave.astype(np.float32))
        chunks.append(np.zeros(int(beat_sec * 0.1 * sr), dtype=np.float32))
    audio = np.concatenate(chunks)
    sf.write(str(path), audio, sr, subtype="PCM_16")


def test_api_health_upload_poll_audio_and_exports(tmp_path: Path, monkeypatch) -> None:
    jobs_dir = tmp_path / "jobs"
    jobs_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(app_module, "JOBS_DIR", jobs_dir)
    app_module._JOBS.clear()
    client = TestClient(app)

    res_health = client.get("/api/health")
    assert res_health.status_code == 200
    assert res_health.json()["status"] == "ok"

    wav_path = tmp_path / "api_bass.wav"
    _make_sample_bass_wav(wav_path)

    with wav_path.open("rb") as f:
        res_up = client.post(
            "/api/transcribe/upload",
            files={"file": ("api_bass.wav", f, "audio/wav")},
            data={
                "tuning": "standard_4",
                "skip_separation": "true",
                "separation_quality": "fast",
                "title": "API Test Groove",
            },
        )
    assert res_up.status_code == 200
    job_id = res_up.json()["job_id"]

    job_data = None
    for _ in range(120):
        poll = client.get(f"/api/jobs/{job_id}")
        assert poll.status_code == 200
        job_data = poll.json()
        if job_data["status"] in ("done", "error"):
            break
        time.sleep(0.15)

    assert job_data is not None
    assert job_data["status"] == "done", f"Job failed: {job_data.get('error')}"
    assert job_data["started_at"] > 0
    assert job_data["updated_at"] >= job_data["started_at"]
    assert job_data["server_time"] >= job_data["started_at"]
    assert job_data["elapsed_sec"] >= 0.0
    assert len(job_data["logs"]) >= 2
    assert job_data["result"]["has_no_bass_stem"] is False

    jobs_res = client.get("/api/jobs")
    assert jobs_res.status_code == 200
    assert any(item["job_id"] == job_id for item in jobs_res.json())
    arrangements = job_data["result"]["arrangements"]
    assert set(arrangements.keys()) == {"beginner", "intermediate", "original"}
    assert arrangements["beginner"]["note_count"] > 0

    for stem in ("original", "bass"):
        audio_res = client.get(f"/api/jobs/{job_id}/audio/{stem}")
        assert audio_res.status_code == 200
        assert len(audio_res.content) > 1000

    assert client.get(f"/api/jobs/{job_id}/audio/no_bass").status_code == 404

    txt_res = client.get(f"/api/jobs/{job_id}/export/beginner.txt")
    assert txt_res.status_code == 200
    assert "API Test Groove" in txt_res.text

    xml_res = client.get(f"/api/jobs/{job_id}/export/intermediate.musicxml")
    assert xml_res.status_code == 200
    root = ET.fromstring(xml_res.text)
    assert root.tag == "score-partwise"
