"""Milestone 0 CLI for running Tabify on local audio files or URLs."""

from __future__ import annotations

import argparse
import sys
import uuid
from pathlib import Path

# Ensure backend/ is importable when invoked as `python backend/cli.py`
_BACKEND_DIR = Path(__file__).resolve().parent
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

from tabify.audio_io import download_url_audio
from tabify.exporters import export_musicxml
from tabify.pipeline import run_transcription_pipeline


def main() -> int:
    parser = argparse.ArgumentParser(description="Tabify Milestone 0 Bass Tab CLI")
    parser.add_argument("source", help="Path to an audio file or a YouTube/media URL")
    parser.add_argument("--start", type=float, default=None, help="Start offset in seconds")
    parser.add_argument("--duration", type=float, default=None, help="Clip duration in seconds")
    parser.add_argument(
        "--tuning",
        choices=["standard_4", "drop_d_4", "half_step_down_4"],
        default="standard_4",
        help="4-string bass tuning",
    )
    parser.add_argument(
        "--skip-separation",
        action="store_true",
        help="Skip Demucs stem separation (useful for isolated bass tracks)",
    )
    parser.add_argument(
        "--quality",
        choices=["turbo", "fast", "high", "studio"],
        default="fast",
        help="Separation quality: turbo (ONNX), fast (hdemucs_mmi), high (htdemucs_ft), or studio (BS-RoFormer + hdemucs_mmi)",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=_BACKEND_DIR / "data" / "cli_jobs",
        help="Directory to store decoded WAVs and outputs",
    )
    args = parser.parse_args()

    job_id = uuid.uuid4().hex[:8]
    work_dir = args.output_dir / job_id
    work_dir.mkdir(parents=True, exist_ok=True)

    source_str = args.source
    if source_str.startswith(("http://", "https://")):
        print(f"[download] Fetching audio from URL: {source_str}")
        audio_path, title = download_url_audio(source_str, work_dir / "download")
    else:
        audio_path = Path(source_str).expanduser().resolve()
        if not audio_path.exists():
            print(f"Error: File not found: {audio_path}", file=sys.stderr)
            return 1
        title = audio_path.stem

    def on_progress(stage: str, prog: float, msg: str) -> None:
        print(f"[{stage} {int(prog * 100):3d}%] {msg}")

    result = run_transcription_pipeline(
        audio_path=audio_path,
        work_dir=work_dir,
        job_id=job_id,
        title=title,
        tuning=args.tuning,
        start_sec=args.start,
        duration_sec=args.duration,
        skip_separation=args.skip_separation,
        separation_quality=args.quality,
        progress_cb=on_progress,
    )

    print("\n" + "=" * 72)
    print(
        f"Title: {result.title} | BPM: {result.bpm} | Key: {result.detected_key} | "
        f"Duration: {result.duration_sec}s | Timings: {result.timings}"
    )
    print("=" * 72)

    for level in ("beginner", "intermediate", "original"):
        arr = result.arrangements[level]
        print(f"\n--- {arr.label.upper()} ({arr.note_count} notes, frets {arr.min_fret}-{arr.max_fret}) ---")
        print(arr.ascii_tab)
        xml_path = work_dir / f"{level}.musicxml"
        xml_path.write_text(export_musicxml(result, level), encoding="utf-8")

    print(f"\nSaved JSON, WAVs, and MusicXML exports to: {work_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
