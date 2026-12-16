"""Milestone 0 end-to-end audio spike test including Demucs bass separation."""

from __future__ import annotations

import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import numpy as np
import soundfile as sf

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from tabify.exporters import export_musicxml
from tabify.pipeline import run_transcription_pipeline


def _synth_multi_instrument_mix(out_wav: Path, sr: int = 44100) -> list[int]:
    """Create an 8-second stereo mix with drums, mid-range guitar chords, and a clear bassline."""
    bpm = 110.0
    beat_sec = 60.0 / bpm
    # 14 beats ~ 7.64 seconds, pad to 8.0s
    total_samples = int(8.0 * sr)
    t_all = np.arange(total_samples, dtype=np.float64) / sr

    bass_track = np.zeros(total_samples, dtype=np.float64)
    drums_track = np.zeros(total_samples, dtype=np.float64)
    guitar_track = np.zeros(total_samples, dtype=np.float64)

    # E1, E1, G1, A1, B1, A1, G1, E1, E1, G1, A1, B1, G1, E1
    bass_pattern = [28, 28, 31, 33, 35, 33, 31, 28, 28, 31, 33, 35, 31, 28]
    rng = np.random.default_rng(42)

    for idx, midi in enumerate(bass_pattern):
        start_s = int(idx * beat_sec * sr)
        dur_s = min(int(beat_sec * 0.85 * sr), total_samples - start_s)
        if dur_s <= 0:
            break
        t = np.arange(dur_s, dtype=np.float64) / sr
        freq = 440.0 * (2.0 ** ((midi - 69) / 12.0))
        env = np.minimum(1.0, t / 0.01) * np.exp(-t * 3.0)
        bass_note = (
            0.75 * np.sin(2 * np.pi * freq * t)
            + 0.22 * np.sin(2 * np.pi * 2 * freq * t) * np.exp(-t * 5.0)
            + 0.10 * np.sin(2 * np.pi * 3 * freq * t) * np.exp(-t * 8.0)
        ) * env
        bass_track[start_s : start_s + dur_s] += bass_note * 0.55

        # Kick on beats 0, 2; snare on beats 1, 3
        drum_len = min(int(0.18 * sr), total_samples - start_s)
        td = np.arange(drum_len, dtype=np.float64) / sr
        if idx % 2 == 0:
            # Kick pitch drop 130Hz -> 50Hz
            f_kick = 50.0 + 80.0 * np.exp(-td * 28.0)
            kick = np.sin(2 * np.pi * np.cumsum(f_kick) / sr) * np.exp(-td * 16.0)
            drums_track[start_s : start_s + drum_len] += kick * 0.35
        else:
            # Snare burst
            snare = rng.normal(0.0, 1.0, size=drum_len) * np.exp(-td * 22.0)
            drums_track[start_s : start_s + drum_len] += snare * 0.22

        # Mid-range electric guitar power chord (E3=164.8Hz, B3=246.9Hz, E4=329.6Hz)
        chord_freqs = [164.81, 246.94, 329.63] if midi in (28, 35) else [196.0, 293.66, 392.0]
        g_env = np.minimum(1.0, t / 0.015) * np.exp(-t * 2.5)
        chord = sum(np.sin(2 * np.pi * cf * t) for cf in chord_freqs) / len(chord_freqs)
        guitar_track[start_s : start_s + dur_s] += chord * g_env * 0.28

    # Gentle stereo panning for guitar/drums, center for bass
    left = bass_track + drums_track * 0.9 + guitar_track * 1.1 + 0.002 * np.sin(2 * np.pi * 200 * t_all)
    right = bass_track + drums_track * 1.1 + guitar_track * 0.9
    stereo = np.clip(np.stack([left, right], axis=1), -0.95, 0.95).astype(np.float32)

    out_wav.parent.mkdir(parents=True, exist_ok=True)
    sf.write(str(out_wav), stereo, sr, subtype="PCM_16")
    return bass_pattern


def test_milestone_0_demucs_e2e_spike(tmp_path: Path) -> None:
    mix_wav = tmp_path / "spike_mix.wav"
    expected_midis = _synth_multi_instrument_mix(mix_wav)

    work_dir = tmp_path / "job_spike"
    result = run_transcription_pipeline(
        audio_path=mix_wav,
        work_dir=work_dir,
        job_id="spike-0",
        title="Spike Test Mix",
        tuning="standard_4",
        skip_separation=False,
    )

    bass_wav = work_dir / "bass.wav"
    assert bass_wav.exists()
    bass_data, _ = sf.read(str(bass_wav), dtype="float32")
    bass_rms = float(np.sqrt(np.mean(bass_data**2)))
    assert bass_rms > 0.03
    assert float(np.max(np.abs(bass_data))) <= 0.92

    no_bass_wav = work_dir / "no_bass.wav"
    assert no_bass_wav.exists()
    no_bass_data, _ = sf.read(str(no_bass_wav), dtype="float32")
    assert float(np.sqrt(np.mean(no_bass_data**2))) > 1e-3
    assert result.has_no_bass_stem is True

    # Check all 3 arrangements exist and are populated
    for level in ("beginner", "intermediate", "original"):
        arr = result.arrangements[level]
        assert arr.note_count > 0
        assert len(arr.ascii_tab.strip()) > 0
        xml_str = export_musicxml(result, level)
        root = ET.fromstring(xml_str)
        assert root.tag == "score-partwise"

    assert result.arrangements["beginner"].max_fret <= 5

    # Verify pitch recovery against ground-truth bassline (at least 80% recall across sequence)
    orig_notes = [n for m in result.arrangements["original"].measures for n in m.notes]
    detected_midis = [n.midi for n in orig_notes]
    assert len(detected_midis) >= int(len(expected_midis) * 0.7)

    # Sequence-aligned recall check (allow +/- 1 index alignment shift via greedy ordered match)
    idx_det = 0
    matched = 0
    for target in expected_midis:
        for scan in range(idx_det, min(len(detected_midis), idx_det + 3)):
            if detected_midis[scan] == target:
                matched += 1
                idx_det = scan + 1
                break

    recall = matched / len(expected_midis)
    assert recall >= 0.80, f"Expected >= 80% bass note recall, got {recall:.2f} ({detected_midis})"
