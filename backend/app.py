"""FastAPI backend server for Tabify."""

from __future__ import annotations

import shutil
import sys
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, PlainTextResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

_BACKEND_DIR = Path(__file__).resolve().parent
_ROOT_DIR = _BACKEND_DIR.parent
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

from tabify.audio_io import download_url_audio
from tabify.exporters import export_musicxml
from tabify.models import SeparationQuality, SkillLevel, TranscriptionResult, TuningId
from tabify.pipeline import run_transcription_pipeline

JOBS_DIR = _BACKEND_DIR / "data" / "jobs"
JOBS_DIR.mkdir(parents=True, exist_ok=True)


class JobStatus(BaseModel):
    job_id: str
    status: Literal["queued", "running", "done", "error"]
    stage: str = "queued"
    progress: float = Field(default=0.0, ge=0.0, le=1.0)
    message: str = "Queued..."
    error: str | None = None
    result: TranscriptionResult | None = None
    started_at: float = Field(default_factory=time.time)
    updated_at: float = Field(default_factory=time.time)
    elapsed_sec: float = 0.0
    eta_sec: float | None = None
    detail: str | None = None
    logs: list[str] = Field(default_factory=list)
    server_time: float = Field(default_factory=time.time)


class JobSummary(BaseModel):
    job_id: str
    title: str
    status: Literal["queued", "running", "done", "error"]
    separation_quality: SeparationQuality = "fast"
    duration_sec: float = 0.0
    bpm: float = 0.0
    created_at: float = 0.0


class UrlTranscribeRequest(BaseModel):
    url: str
    tuning: TuningId = "standard_4"
    start_sec: float | None = None
    duration_sec: float | None = None
    skip_separation: bool = False
    separation_quality: SeparationQuality = "fast"


_JOBS: dict[str, JobStatus] = {}
_CANCELLED_JOBS: set[str] = set()
_JOBS_LOCK = threading.Lock()
_EXECUTOR = ThreadPoolExecutor(max_workers=1)

app = FastAPI(title="Tabify API", version="0.1.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5188",
        "http://127.0.0.1:5188",
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:4173",
        "http://127.0.0.1:4173",
        "https://ozlphrt.github.io",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def _add_private_network_header(request, call_next):  # type: ignore[no-untyped-def]
    response = await call_next(request)
    response.headers["Access-Control-Allow-Private-Network"] = "true"
    return response


def _format_log_entry(message: str, detail: str | None) -> str:
    ts = datetime.now().strftime("%H:%M:%S")
    return f"[{ts}] {message} ({detail})" if detail else f"[{ts}] {message}"


def _update_job(
    job_id: str,
    *,
    status: Literal["queued", "running", "done", "error"] | None = None,
    stage: str | None = None,
    progress: float | None = None,
    message: str | None = None,
    detail: str | None = None,
    eta_sec: float | None = None,
    clear_eta: bool = False,
    error: str | None = None,
    result: TranscriptionResult | None = None,
) -> None:
    with _JOBS_LOCK:
        job = _JOBS.get(job_id)
        if job is None:
            return
        now = time.time()
        updates: dict[str, object] = {
            "updated_at": now,
            "server_time": now,
            "elapsed_sec": round(max(0.0, now - job.started_at), 1),
        }
        if status is not None:
            updates["status"] = status
        if stage is not None:
            updates["stage"] = stage
        if progress is not None:
            updates["progress"] = float(max(0.0, min(1.0, progress)))
        if message is not None:
            updates["message"] = message
        if detail is not None:
            updates["detail"] = detail
        elif message is not None and message != job.message:
            updates["detail"] = None
        if clear_eta:
            updates["eta_sec"] = None
        elif eta_sec is not None:
            updates["eta_sec"] = float(max(0.0, eta_sec))
        if error is not None:
            updates["error"] = error
        if result is not None:
            updates["result"] = result

        next_msg = message if message is not None else job.message
        next_detail = updates.get("detail", job.detail)
        detail_str = next_detail if isinstance(next_detail, str) else None
        entry_body = f"{next_msg} ({detail_str})" if detail_str else next_msg
        existing_logs = list(job.logs)
        last_body = existing_logs[-1].split("] ", 1)[-1] if existing_logs else ""
        if entry_body and entry_body != last_body:
            existing_logs.append(_format_log_entry(next_msg, detail_str))
            if len(existing_logs) > 20:
                existing_logs = existing_logs[-20:]
        updates["logs"] = existing_logs

        _JOBS[job_id] = job.model_copy(update=updates)


def _is_cancelled(job_id: str) -> bool:
    with _JOBS_LOCK:
        return job_id in _CANCELLED_JOBS


def _run_file_job(
    job_id: str,
    audio_path: Path,
    work_dir: Path,
    title: str,
    tuning: TuningId,
    start_sec: float | None,
    duration_sec: float | None,
    skip_separation: bool,
    separation_quality: SeparationQuality,
) -> None:
    if _is_cancelled(job_id):
        return
    try:
        _update_job(
            job_id,
            status="running",
            stage="starting",
            progress=0.05,
            message="Starting pipeline...",
            clear_eta=True,
        )
        result = run_transcription_pipeline(
            audio_path=audio_path,
            work_dir=work_dir,
            job_id=job_id,
            title=title,
            tuning=tuning,
            start_sec=start_sec,
            duration_sec=duration_sec,
            skip_separation=skip_separation,
            separation_quality=separation_quality,
            progress_cb=lambda st, pr, msg, det=None, eta=None: _update_job(
                job_id,
                stage=st,
                progress=pr,
                message=msg,
                detail=det,
                eta_sec=eta,
                clear_eta=(eta is None),
            ),
        )
        _update_job(
            job_id,
            status="done",
            stage="done",
            progress=1.0,
            message="Tabs ready!",
            clear_eta=True,
            result=result,
        )
    except Exception as exc:  # noqa: BLE001
        _update_job(
            job_id,
            status="error",
            stage="error",
            progress=1.0,
            message="Transcription failed.",
            clear_eta=True,
            error=str(exc),
        )


def _run_url_job(
    job_id: str,
    url: str,
    work_dir: Path,
    tuning: TuningId,
    start_sec: float | None,
    duration_sec: float | None,
    skip_separation: bool,
    separation_quality: SeparationQuality,
) -> None:
    if _is_cancelled(job_id):
        return
    try:
        _update_job(
            job_id,
            status="running",
            stage="downloading",
            progress=0.03,
            message="Downloading audio from URL...",
            clear_eta=True,
        )
        audio_path, title = download_url_audio(url, work_dir / "download")
        result = run_transcription_pipeline(
            audio_path=audio_path,
            work_dir=work_dir,
            job_id=job_id,
            title=title,
            tuning=tuning,
            start_sec=start_sec,
            duration_sec=duration_sec,
            skip_separation=skip_separation,
            separation_quality=separation_quality,
            progress_cb=lambda st, pr, msg, det=None, eta=None: _update_job(
                job_id,
                stage=st,
                progress=pr,
                message=msg,
                detail=det,
                eta_sec=eta,
                clear_eta=(eta is None),
            ),
        )
        _update_job(
            job_id,
            status="done",
            stage="done",
            progress=1.0,
            message="Tabs ready!",
            clear_eta=True,
            result=result,
        )
    except Exception as exc:  # noqa: BLE001
        _update_job(
            job_id,
            status="error",
            stage="error",
            progress=1.0,
            message="URL transcription failed.",
            clear_eta=True,
            error=str(exc),
        )


def _get_job_or_404(job_id: str) -> JobStatus:
    with _JOBS_LOCK:
        job = _JOBS.get(job_id)
    if job is not None:
        now = time.time()
        elapsed = (
            round(max(0.0, now - job.started_at), 1)
            if job.status in ("queued", "running")
            else job.elapsed_sec
        )
        return job.model_copy(update={"server_time": now, "elapsed_sec": elapsed})

    # Fallback: reload completed job from disk if server restarted
    result_file = JOBS_DIR / job_id / "result.json"
    if result_file.exists():
        res = TranscriptionResult.model_validate_json(result_file.read_text(encoding="utf-8"))
        mtime = result_file.stat().st_mtime
        job = JobStatus(
            job_id=job_id,
            status="done",
            stage="done",
            progress=1.0,
            message="Tabs ready!",
            result=res,
            started_at=mtime,
            updated_at=mtime,
            elapsed_sec=res.timings.get("total_sec", 0.0),
            server_time=time.time(),
        )
        with _JOBS_LOCK:
            _JOBS[job_id] = job
        return job

    raise HTTPException(status_code=404, detail=f"Job '{job_id}' not found.")


@app.get("/api/health")
def health() -> dict[str, str]:
    return {"status": "ok", "service": "tabify"}


@app.get("/api/jobs", response_model=list[JobSummary])
def list_jobs() -> list[JobSummary]:
    items: dict[str, JobSummary] = {}
    with _JOBS_LOCK:
        for job in _JOBS.values():
            res = job.result
            items[job.job_id] = JobSummary(
                job_id=job.job_id,
                title=res.title if res else job.message,
                status=job.status,
                separation_quality=res.separation_quality if res else "fast",
                duration_sec=res.duration_sec if res else 0.0,
                bpm=res.bpm if res else 0.0,
                created_at=job.started_at,
            )

    for result_file in JOBS_DIR.glob("*/result.json"):
        jid = result_file.parent.name
        if jid in items:
            continue
        try:
            res = TranscriptionResult.model_validate_json(result_file.read_text(encoding="utf-8"))
            items[jid] = JobSummary(
                job_id=jid,
                title=res.title,
                status="done",
                separation_quality=res.separation_quality,
                duration_sec=res.duration_sec,
                bpm=res.bpm,
                created_at=result_file.stat().st_mtime,
            )
        except Exception:  # noqa: BLE001
            continue

    ordered = sorted(items.values(), key=lambda x: x.created_at, reverse=True)
    return ordered[:15]


@app.post("/api/transcribe/upload", response_model=JobStatus)
async def transcribe_upload(
    file: UploadFile = File(...),
    tuning: TuningId = Form("standard_4"),
    start_sec: float | None = Form(None),
    duration_sec: float | None = Form(None),
    skip_separation: bool = Form(False),
    separation_quality: SeparationQuality = Form("fast"),
    title: str | None = Form(None),
) -> JobStatus:
    job_id = uuid.uuid4().hex[:10]
    work_dir = JOBS_DIR / job_id
    work_dir.mkdir(parents=True, exist_ok=True)

    orig_name = file.filename or "recording.wav"
    ext = Path(orig_name).suffix or ".wav"
    input_path = work_dir / f"input{ext}"
    with input_path.open("wb") as out_f:
        shutil.copyfileobj(file.file, out_f)

    track_title = (title or "").strip() or Path(orig_name).stem or "Recorded Clip"
    now = time.time()
    job = JobStatus(
        job_id=job_id,
        status="queued",
        stage="queued",
        progress=0.0,
        message="Queued for processing...",
        started_at=now,
        updated_at=now,
        server_time=now,
        logs=[_format_log_entry("Queued for processing...", track_title)],
    )
    with _JOBS_LOCK:
        _JOBS[job_id] = job

    _EXECUTOR.submit(
        _run_file_job,
        job_id,
        input_path,
        work_dir,
        track_title,
        tuning,
        start_sec,
        duration_sec,
        skip_separation,
        separation_quality,
    )
    return job


@app.post("/api/transcribe/url", response_model=JobStatus)
def transcribe_url(req: UrlTranscribeRequest) -> JobStatus:
    url = req.url.strip()
    if not url.startswith(("http://", "https://")):
        raise HTTPException(status_code=400, detail="Please enter a valid http:// or https:// URL.")

    job_id = uuid.uuid4().hex[:10]
    work_dir = JOBS_DIR / job_id
    work_dir.mkdir(parents=True, exist_ok=True)

    now = time.time()
    job = JobStatus(
        job_id=job_id,
        status="queued",
        stage="queued",
        progress=0.0,
        message="Queued for URL download...",
        started_at=now,
        updated_at=now,
        server_time=now,
        logs=[_format_log_entry("Queued for URL download...", None)],
    )
    with _JOBS_LOCK:
        _JOBS[job_id] = job

    _EXECUTOR.submit(
        _run_url_job,
        job_id,
        url,
        work_dir,
        req.tuning,
        req.start_sec,
        req.duration_sec,
        req.skip_separation,
        req.separation_quality,
    )
    return job


@app.post("/api/jobs/{job_id}/cancel", response_model=JobStatus)
def cancel_job(job_id: str) -> JobStatus:
    with _JOBS_LOCK:
        job = _JOBS.get(job_id)
        if job is None:
            raise HTTPException(status_code=404, detail=f"Job '{job_id}' not found.")
        if job.status != "queued":
            return job
        _CANCELLED_JOBS.add(job_id)
        now = time.time()
        cancelled_job = job.model_copy(
            update={
                "status": "error",
                "stage": "cancelled",
                "progress": 1.0,
                "message": "Cancelled while queued.",
                "error": "Cancelled by user.",
                "updated_at": now,
                "server_time": now,
                "elapsed_sec": round(max(0.0, now - job.started_at), 1),
                "logs": job.logs + [_format_log_entry("Cancelled while queued.", None)],
            }
        )
        _JOBS[job_id] = cancelled_job
        return cancelled_job


@app.get("/api/jobs/{job_id}", response_model=JobStatus)
def get_job(job_id: str) -> JobStatus:
    return _get_job_or_404(job_id)


@app.get("/api/jobs/{job_id}/audio/{stem}")
def get_job_audio(
    job_id: str,
    stem: Literal["original", "bass", "bass_raw", "no_bass"],
) -> FileResponse:
    _get_job_or_404(job_id)
    wav_path = JOBS_DIR / job_id / f"{stem}.wav"
    if not wav_path.exists():
        raise HTTPException(status_code=404, detail=f"Audio stem '{stem}' not available yet.")
    return FileResponse(path=wav_path, media_type="audio/wav", filename=f"{job_id}-{stem}.wav")


@app.get("/api/jobs/{job_id}/export/{level}.{ext}")
def export_job_tab(
    job_id: str,
    level: SkillLevel,
    ext: Literal["txt", "musicxml"],
) -> Response:
    job = _get_job_or_404(job_id)
    if job.status != "done" or job.result is None:
        raise HTTPException(status_code=409, detail="Transcription is not finished yet.")

    safe_title = "".join(c if c.isalnum() or c in ("-", "_") else "_" for c in job.result.title).strip("_") or "bass_tab"
    if ext == "txt":
        content = job.result.arrangements[level].ascii_tab
        return PlainTextResponse(
            content=content,
            headers={"Content-Disposition": f'attachment; filename="{safe_title}-{level}.txt"'},
        )

    xml_content = export_musicxml(job.result, level)
    return Response(
        content=xml_content,
        media_type="application/vnd.recordare.musicxml+xml",
        headers={"Content-Disposition": f'attachment; filename="{safe_title}-{level}.musicxml"'},
    )


_FRONTEND_DIST = _ROOT_DIR / "frontend" / "dist"
if _FRONTEND_DIST.exists():
    app.mount("/", StaticFiles(directory=str(_FRONTEND_DIST), html=True), name="frontend")
