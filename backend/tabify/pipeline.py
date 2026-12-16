"""End-to-end Tabify transcription pipeline orchestrator."""

from __future__ import annotations

import inspect
import shutil
import time
from pathlib import Path
from typing import Callable

from .audio_io import decode_to_wav, get_audio_duration, load_audio
from .fretboard import get_tuning_notes
from .models import SeparationQuality, TranscriptionResult, TuningId
from .separator import separate_bass
from .simplifier import build_arrangements, compute_transcription_confidence
from .transcriber import detect_tempo_and_beats, estimate_key, transcribe_bass


def run_transcription_pipeline(
    audio_path: Path,
    work_dir: Path,
    job_id: str,
    title: str,
    tuning: TuningId = "standard_4",
    start_sec: float | None = None,
    duration_sec: float | None = None,
    skip_separation: bool = False,
    separation_quality: SeparationQuality = "fast",
    progress_cb: Callable[..., None] | None = None,
) -> TranscriptionResult:
    """Decode audio, optionally isolate bass via Demucs, transcribe, and build 3 skill tabs."""
    work_dir.mkdir(parents=True, exist_ok=True)
    timings: dict[str, float] = {}

    def report(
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

    # 1. Decode to 44.1kHz stereo WAV
    t0 = time.perf_counter()
    report("decoding", 0.08, "Decoding audio to WAV...")
    original_wav = work_dir / "original.wav"
    decode_to_wav(
        input_path=audio_path,
        output_wav=original_wav,
        sample_rate=44100,
        channels=2,
        start_sec=start_sec,
        duration_sec=duration_sec,
    )
    track_duration = get_audio_duration(original_wav)
    timings["decode_sec"] = round(time.perf_counter() - t0, 3)

    # 2. Separate bass + no_bass stems (or copy when skip_separation=True)
    t1 = time.perf_counter()
    bass_wav = work_dir / "bass.wav"
    no_bass_wav = work_dir / "no_bass.wav"
    raw_bass_wav = work_dir / "bass_raw.wav"
    if skip_separation:
        report("separating", 0.55, "Skipping stem separation (clean bass mode)...")
        shutil.copyfile(original_wav, bass_wav)
        transcribe_source_wav = bass_wav
        has_no_bass_stem = False
    else:
        separate_bass(
            original_wav,
            bass_wav,
            output_no_bass_wav=no_bass_wav,
            output_raw_bass_wav=raw_bass_wav,
            quality=separation_quality,
            progress_cb=progress_cb,
        )
        transcribe_source_wav = raw_bass_wav if raw_bass_wav.exists() else bass_wav
        has_no_bass_stem = no_bass_wav.exists()
    timings["separation_sec"] = round(time.perf_counter() - t1, 3)

    # 3. Beat tracking on full mix + pitch transcription on un-distorted raw bass stem
    t2 = time.perf_counter()
    report("transcribing", 0.72, "Detecting tempo and beat grid...", detail="Analyzing full mix")
    mix_mono, _ = load_audio(original_wav, target_sr=22050, mono=True)
    bpm, beat_times = detect_tempo_and_beats(mix_mono, sr=22050)

    report("transcribing", 0.78, "Tracking bass pitch and note onsets...", detail=f"Detected {bpm} BPM")
    bass_mono, _ = load_audio(transcribe_source_wav, target_sr=22050, mono=True)
    raw_notes = transcribe_bass(bass_mono, sr=22050)
    detected_key = estimate_key(raw_notes)
    confidence = compute_transcription_confidence(
        raw_notes=raw_notes,
        bass_mono=bass_mono,
        sr=22050,
        beat_times=beat_times,
        bpm=bpm,
        duration_sec=track_duration,
    )
    timings["transcribe_sec"] = round(time.perf_counter() - t2, 3)

    # 4. Build Beginner / Intermediate / Original arrangements
    t3 = time.perf_counter()
    report(
        "arranging",
        0.90,
        "Generating Beginner, Intermediate, and Original tabs...",
        detail=f"{len(raw_notes)} bass notes · {detected_key} · {confidence.overall}% confidence",
    )
    arrangements = build_arrangements(
        raw_notes=raw_notes,
        beat_times=beat_times,
        bpm=bpm,
        duration_sec=track_duration,
        tuning=tuning,
        title=title,
    )
    timings["arrange_sec"] = round(time.perf_counter() - t3, 3)
    timings["total_sec"] = round(sum(timings.values()), 3)

    result = TranscriptionResult(
        job_id=job_id,
        title=title,
        duration_sec=round(track_duration, 2),
        bpm=bpm,
        time_signature="4/4",
        detected_key=detected_key,
        tuning=tuning,
        tuning_notes=get_tuning_notes(tuning),
        separation_used=not skip_separation,
        separation_quality=separation_quality,
        has_no_bass_stem=has_no_bass_stem,
        timings=timings,
        confidence=confidence,
        arrangements=arrangements,
    )

    result_path = work_dir / "result.json"
    result_path.write_text(result.model_dump_json(indent=2), encoding="utf-8")
    report("done", 1.0, "Tabs ready!")
    return result
