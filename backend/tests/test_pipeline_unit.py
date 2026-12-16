"""Unit tests for simplifier, fretboard DP, exporters, and clean bass transcription."""

from __future__ import annotations

import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import numpy as np
import tqdm

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from tabify.exporters import export_musicxml, render_ascii_tab
from tabify.fretboard import assign_fingerings, get_tuning_notes
from tabify.models import NoteEvent, QuantizedNote, TranscriptionResult
from tabify.separator import _capture_tqdm_progress, enhance_bass_for_listening
from tabify.simplifier import build_arrangements, compute_transcription_confidence
from tabify.transcriber import detect_tempo_and_beats, transcribe_bass


def _synth_plucked_bass_note(freq_hz: float, duration_sec: float, sr: int) -> np.ndarray:
    n = int(duration_sec * sr)
    t = np.arange(n, dtype=np.float64) / sr
    # Fundamental + 2nd/3rd harmonics with exponential pluck decay
    env = np.minimum(1.0, t / 0.008) * np.exp(-t * 3.5)
    wave = (
        0.70 * np.sin(2 * np.pi * freq_hz * t)
        + 0.25 * np.sin(2 * np.pi * 2 * freq_hz * t) * np.exp(-t * 6.0)
        + 0.12 * np.sin(2 * np.pi * 3 * freq_hz * t) * np.exp(-t * 9.0)
    )
    return (wave * env).astype(np.float32)


def test_simplifier_skill_hierarchy_and_grid_alignment() -> None:
    bpm = 120.0
    beat_sec = 0.5  # 120 BPM
    sixteenth = beat_sec / 4.0
    beat_times = np.arange(0.0, 4.5, beat_sec)

    # Create a busy 2-bar bassline with 16th-note passing tones and quiet ghost notes
    raw_notes: list[NoteEvent] = []
    pattern = [
        (0, 28, 0.90, 0.45),   # M1 Beat 1: E1 (strong root)
        (3, 31, 0.20, 0.08),   # M1 16th ghost
        (4, 31, 0.80, 0.40),   # M1 Beat 2: G1
        (6, 33, 0.75, 0.20),   # M1 8th offbeat: A1
        (7, 34, 0.22, 0.09),   # M1 16th passing ghost
        (8, 35, 0.90, 0.45),   # M1 Beat 3: B1
        (10, 33, 0.70, 0.20),  # M1 8th offbeat: A1
        (12, 31, 0.85, 0.45),  # M1 Beat 4: G1
        (14, 30, 0.65, 0.20),  # M1 8th offbeat: F#1
        (16, 28, 0.95, 0.45),  # M2 Beat 1: E1
        (20, 28, 0.80, 0.40),  # M2 Beat 2: E1
        (24, 33, 0.88, 0.45),  # M2 Beat 3: A1
        (28, 35, 0.85, 0.45),  # M2 Beat 4: B1
    ]
    for step, midi, vel, dur in pattern:
        start = step * sixteenth
        raw_notes.append(
            NoteEvent(midi=midi, start_sec=start, end_sec=start + dur, velocity=vel, confidence=0.95)
        )

    arr = build_arrangements(
        raw_notes=raw_notes,
        beat_times=beat_times,
        bpm=bpm,
        duration_sec=4.0,
        tuning="standard_4",
        title="Hierarchy Test",
    )

    beg = arr["beginner"]
    inter = arr["intermediate"]
    orig = arr["original"]

    assert orig.note_count >= inter.note_count >= beg.note_count > 0

    # Beginner notes must sit on quarter-note beats (0, 4, 8, 12) at 120 BPM
    for m in beg.measures:
        for n in m.notes:
            assert n.step_in_measure in (0, 4, 8, 12)

    # Intermediate notes must sit on 8th-note steps (even steps)
    for m in inter.measures:
        for n in m.notes:
            assert n.step_in_measure % 2 == 0

    # Root notes on measure downbeats should be preserved in Beginner
    m1_beg_midis = [n.midi for n in beg.measures[0].notes]
    assert 28 in m1_beg_midis  # E1 root


def test_fretboard_dp_beginner_positions_drop_d_and_clamping() -> None:
    # Standard tuning: E1 (28), G1 (31), A1 (33), B1 (35)
    q_notes = [
        QuantizedNote(midi=28, measure=1, step_in_measure=0, duration_steps=4, start_sec=0.0, end_sec=0.5, velocity=0.9, salience=0.9),
        QuantizedNote(midi=31, measure=1, step_in_measure=4, duration_steps=4, start_sec=0.5, end_sec=1.0, velocity=0.85, salience=0.8),
        QuantizedNote(midi=33, measure=1, step_in_measure=8, duration_steps=4, start_sec=1.0, end_sec=1.5, velocity=0.85, salience=0.85),
        QuantizedNote(midi=35, measure=1, step_in_measure=12, duration_steps=4, start_sec=1.5, end_sec=2.0, velocity=0.85, salience=0.8),
    ]
    measures = assign_fingerings(q_notes, tuning="standard_4", level="beginner")
    notes = measures[0].notes
    assert len(notes) == 4
    assert all(0 <= n.fret <= 5 for n in notes)
    assert notes[0].string_name == "E" and notes[0].fret == 0  # Open E1
    assert notes[2].string_name == "A" and notes[2].fret == 0  # Open A1

    # Drop D: D1 (26) should map to string 0 fret 0
    drop_d_notes = [
        QuantizedNote(midi=26, measure=1, step_in_measure=0, duration_steps=4, start_sec=0.0, end_sec=0.5, velocity=0.9, salience=0.9),
    ]
    d_measures = assign_fingerings(drop_d_notes, tuning="drop_d_4", level="beginner")
    assert d_measures[0].notes[0].string_index == 0
    assert d_measures[0].notes[0].fret == 0

    # Octave clamping: sub-bass C1 (24) in standard EADG must clamp up an octave to C2 (36)
    sub_notes = [
        QuantizedNote(midi=24, measure=1, step_in_measure=0, duration_steps=4, start_sec=0.0, end_sec=0.5, velocity=0.9, salience=0.9),
    ]
    clamped_measures = assign_fingerings(sub_notes, tuning="standard_4", level="beginner")
    assert clamped_measures[0].notes[0].octave_adjusted is True
    assert clamped_measures[0].notes[0].midi == 36


def test_exporters_ascii_alignment_and_musicxml_valid() -> None:
    q_notes = [
        QuantizedNote(midi=28, measure=1, step_in_measure=0, duration_steps=4, start_sec=0.0, end_sec=0.5, velocity=0.9, salience=0.9),
        QuantizedNote(midi=45, measure=1, step_in_measure=4, duration_steps=4, start_sec=0.5, end_sec=1.0, velocity=0.9, salience=0.8),  # A2 -> fret 12 on A or 2 on G
        QuantizedNote(midi=55, measure=1, step_in_measure=8, duration_steps=8, start_sec=1.0, end_sec=2.0, velocity=0.9, salience=0.8),  # G3 -> fret 12 on G
    ]
    measures = assign_fingerings(q_notes, tuning="standard_4", level="original")
    tuning_notes = get_tuning_notes("standard_4")
    ascii_tab = render_ascii_tab(measures, tuning_notes, bpm=120.0, title="Align Test", level_label="Original")

    # All 4 string rows must have the exact same line length (barlines aligned even with 2-digit fret 12)
    tab_lines = [line for line in ascii_tab.splitlines() if "|" in line and not line.startswith("Tempo:")]
    assert len(tab_lines) == 4
    lengths = {len(line) for line in tab_lines}
    assert len(lengths) == 1

    arr = build_arrangements(
        raw_notes=[
            NoteEvent(midi=28, start_sec=0.0, end_sec=0.45, velocity=0.9, confidence=0.95),
            NoteEvent(midi=55, start_sec=0.5, end_sec=0.95, velocity=0.9, confidence=0.95),
        ],
        beat_times=np.array([0.0, 0.5, 1.0, 1.5, 2.0]),
        bpm=120.0,
        duration_sec=2.0,
        tuning="standard_4",
        title="XML Test",
    )
    res = TranscriptionResult(
        job_id="test1",
        title="XML Test",
        duration_sec=2.0,
        bpm=120.0,
        detected_key="E minor",
        tuning="standard_4",
        tuning_notes=tuning_notes,
        separation_used=False,
        arrangements=arr,
    )
    xml_str = export_musicxml(res, "original")
    root = ET.fromstring(xml_str)
    assert root.tag == "score-partwise"
    assert root.find(".//clef/sign").text == "TAB"
    assert root.find(".//technical/fret") is not None


def test_transcribe_clean_synthesized_bassline() -> None:
    sr = 22050
    bpm = 120.0
    beat_dur = 60.0 / bpm  # 0.5s
    # E1 (28), G1 (31), A1 (33), B1 (35), E2 (40)
    expected_midis = [28, 31, 33, 35, 40, 35, 33, 28]
    note_dur = beat_dur * 0.9

    chunks: list[np.ndarray] = []
    for midi in expected_midis:
        freq = 440.0 * (2.0 ** ((midi - 69) / 12.0))
        note_audio = _synth_plucked_bass_note(freq, note_dur, sr)
        gap = np.zeros(int((beat_dur - note_dur) * sr), dtype=np.float32)
        chunks.append(note_audio)
        chunks.append(gap)

    mix = np.concatenate(chunks)
    detected_bpm, _ = detect_tempo_and_beats(mix, sr=sr)
    assert abs(detected_bpm - bpm) <= 5.0 or abs(detected_bpm - bpm / 2) <= 5.0

    detected_notes = transcribe_bass(mix, sr=sr)
    detected_midis = [n.midi for n in detected_notes]
    assert len(detected_midis) >= len(expected_midis) - 1
    # Check exact pitch match across sequence
    matches = sum(1 for a, b in zip(detected_midis, expected_midis) if a == b)
    assert matches >= 7


def test_transcribe_preserves_repeated_same_pitch_plucks() -> None:
    """Legato-connected 8th-note plucks on the same pitch must stay distinct notes."""
    sr = 22050
    note_dur = 0.348  # ~86 BPM 8th-note chug
    midi_b1 = 35
    freq = 440.0 * (2.0 ** ((midi_b1 - 69) / 12.0))

    # Concatenate with zero silence gap so RMS sustains continuously into the next attack
    plucks = [_synth_plucked_bass_note(freq, note_dur, sr) for _ in range(8)]
    mix = np.concatenate(plucks)

    detected_notes = transcribe_bass(mix, sr=sr)
    b1_notes = [n for n in detected_notes if n.midi == midi_b1]
    assert len(b1_notes) >= 7, f"Expected >=7 distinct B1 plucks, got {len(b1_notes)}: {detected_notes}"


def test_compute_transcription_confidence_scores_clean_bass_high() -> None:
    sr = 22050
    bpm = 120.0
    beat_dur = 0.5
    note_dur = beat_dur * 0.9
    beat_times = np.arange(0.0, 4.5, beat_dur, dtype=np.float64)
    gap = np.zeros(int((beat_dur - note_dur) * sr), dtype=np.float32)
    chunks: list[np.ndarray] = []
    for _ in range(8):
        chunks.append(_synth_plucked_bass_note(55.0, note_dur, sr))
        chunks.append(gap)
    bass_mono = np.concatenate(chunks)
    notes = transcribe_bass(bass_mono, sr=sr)
    conf = compute_transcription_confidence(
        raw_notes=notes,
        bass_mono=bass_mono,
        sr=sr,
        beat_times=beat_times,
        bpm=bpm,
        duration_sec=len(bass_mono) / sr,
    )
    assert 0 <= conf.overall <= 100
    assert 0 <= conf.pitch <= 100
    assert 0 <= conf.rhythm <= 100
    assert 0 <= conf.stem_clarity <= 100
    assert conf.label in ("High", "Medium", "Low")
    assert conf.overall >= 75


def test_enhance_bass_for_listening_is_clean_and_linear() -> None:
    sr = 44100
    dur = 1.5
    t = np.arange(int(dur * sr), dtype=np.float64) / sr

    # Clean quiet 55 Hz A1 + natural 220 Hz harmonic + 15 Hz sub-rumble (0 energy > 400 Hz)
    raw_mono = (
        0.04 * np.sin(2 * np.pi * 55.0 * t)
        + 0.015 * np.sin(2 * np.pi * 220.0 * t)
        + 0.03 * np.sin(2 * np.pi * 15.0 * t)
    ).astype(np.float32)
    raw_stereo = np.stack([raw_mono, raw_mono], axis=1)

    enhanced = enhance_bass_for_listening(raw_stereo, sr=sr)
    assert enhanced.shape == raw_stereo.shape
    assert float(np.max(np.abs(enhanced))) <= 0.91

    # Loudness is cleanly lifted without distortion
    raw_rms = float(np.sqrt(np.mean(raw_mono**2)))
    enh_rms = float(np.sqrt(np.mean(enhanced[:, 0] ** 2)))
    assert enh_rms > raw_rms * 1.5

    freqs = np.fft.rfftfreq(len(t), 1.0 / sr)
    mag = np.abs(np.fft.rfft(enhanced[:, 0])) ** 2
    tot = float(mag.sum() + 1e-12)
    sub_rumble = float(mag[freqs < 25.0].sum()) / tot
    thd_above_400 = float(mag[freqs > 400.0].sum()) / tot
    assert sub_rumble < 0.05
    assert thd_above_400 < 0.005, f"Expected zero-distortion linear DSP, got THD>400Hz={thd_above_400:.4f}"


def test_capture_tqdm_progress_hooks_and_restores() -> None:
    orig_init_desc = tqdm.tqdm.__dict__.get("__init__")
    orig_update = tqdm.tqdm.update
    ticks: list[tuple[float, float, float]] = []

    class _BrokenStream:
        def write(self, _s: str) -> int:
            raise OSError(22, "Invalid argument")

        def flush(self) -> None:
            raise OSError(22, "Invalid argument")

        def isatty(self) -> bool:
            return False

    with _capture_tqdm_progress(lambda cur, tot, elapsed: ticks.append((cur, tot, elapsed))):
        for _ in tqdm.tqdm(range(3), file=_BrokenStream()):  # type: ignore[arg-type]
            pass

    assert tqdm.tqdm.__dict__.get("__init__") is orig_init_desc
    assert tqdm.tqdm.update is orig_update
    assert len(ticks) == 3
    assert ticks[-1][0] == 3.0 and ticks[-1][1] == 3.0 and ticks[-1][2] > 0.0
