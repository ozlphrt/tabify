"""Beat-grid quantization and skill-level simplification for basslines."""

from __future__ import annotations

import numpy as np
from scipy.signal import welch

from .exporters import render_ascii_tab
from .fretboard import assign_fingerings, get_tuning_notes
from .models import (
    NoteEvent,
    QuantizedNote,
    SkillArrangement,
    SkillLevel,
    TranscriptionConfidence,
    TuningId,
)

_METRIC_WEIGHTS_16TH: dict[int, float] = {
    0: 1.00,
    8: 0.85,
    4: 0.70,
    12: 0.70,
    2: 0.45,
    6: 0.45,
    10: 0.45,
    14: 0.45,
}


def _metric_weight(step_in_measure: int) -> float:
    return _METRIC_WEIGHTS_16TH.get(step_in_measure, 0.20)


def _build_beat_grid(
    beat_times: np.ndarray,
    bpm: float,
    duration_sec: float,
) -> np.ndarray:
    """Ensure a monotonic beat array covering [0, duration_sec] with regular anchor steps."""
    beat_interval = 60.0 / max(40.0, bpm)
    if beat_times is None or len(beat_times) < 2:
        n_beats = max(4, int(np.ceil(duration_sec / beat_interval)) + 2)
        return np.arange(n_beats, dtype=np.float64) * beat_interval

    beats = np.sort(np.asarray(beat_times, dtype=np.float64))
    # Median interval is robust against occasional beat-tracker hiccups.
    diffs = np.diff(beats)
    diffs = diffs[diffs > 0.15]
    median_step = float(np.median(diffs)) if len(diffs) > 0 else beat_interval

    # Prepend beats back to <= 0.0 so notes before beat 0 map cleanly.
    prefix: list[float] = []
    first = float(beats[0])
    while first - median_step >= -median_step * 0.5:
        first -= median_step
        prefix.append(first)
    prefix.reverse()

    all_beats = list(prefix) + beats.tolist()
    last = float(all_beats[-1])
    target_end = max(duration_sec + median_step * 2.0, last + median_step)
    while last < target_end:
        last += median_step
        all_beats.append(last)

    # Pad to whole 4-beat measures.
    while len(all_beats) % 4 != 1:
        last += median_step
        all_beats.append(last)

    return np.asarray(all_beats, dtype=np.float64)


def _sec_to_step(sec: float, beat_grid: np.ndarray) -> float:
    """Convert timestamp (sec) to continuous 16th-note step index (4 steps per beat)."""
    beat_indices = np.arange(len(beat_grid), dtype=np.float64)
    beat_pos = float(np.interp(sec, beat_grid, beat_indices))
    return max(0.0, beat_pos * 4.0)


def _step_to_sec(step: int, beat_grid: np.ndarray) -> float:
    """Convert integer 16th-note step index back to timestamp in seconds."""
    beat_pos = max(0.0, step / 4.0)
    beat_indices = np.arange(len(beat_grid), dtype=np.float64)
    return max(0.0, float(np.interp(beat_pos, beat_indices, beat_grid)))


def _quantize_to_16ths(
    notes: list[NoteEvent],
    beat_grid: np.ndarray,
    bpm: float,
) -> list[QuantizedNote]:
    """Quantize raw NoteEvents onto a 16th-note grid and compute salience."""
    if not notes:
        return []

    beat_sec = 60.0 / max(40.0, bpm)
    raw_quantized: list[QuantizedNote] = []

    for note in notes:
        start_step_f = _sec_to_step(note.start_sec, beat_grid)
        end_step_f = _sec_to_step(note.end_sec, beat_grid)

        global_step = max(0, int(round(start_step_f)))
        dur_steps = max(1, int(round(end_step_f - start_step_f)))

        measure = (global_step // 16) + 1
        step_in_measure = global_step % 16

        dur_sec = max(0.02, note.end_sec - note.start_sec)
        dur_score = min(1.0, dur_sec / beat_sec)
        mw = _metric_weight(step_in_measure)
        salience = (0.45 * mw) + (0.35 * note.velocity) + (0.20 * dur_score) * max(0.5, note.confidence)

        q_start = _step_to_sec(global_step, beat_grid)
        q_end = _step_to_sec(global_step + dur_steps, beat_grid)

        raw_quantized.append(
            QuantizedNote(
                midi=note.midi,
                measure=measure,
                step_in_measure=step_in_measure,
                duration_steps=dur_steps,
                start_sec=q_start,
                end_sec=max(q_start + 0.04, q_end),
                velocity=note.velocity,
                salience=salience,
            )
        )

    # Bass is monophonic in v1: deduplicate simultaneous collisions on the exact same 16th step.
    by_step: dict[int, QuantizedNote] = {}
    for q in raw_quantized:
        g_step = (q.measure - 1) * 16 + q.step_in_measure
        existing = by_step.get(g_step)
        if existing is None or q.salience > existing.salience:
            by_step[g_step] = q

    ordered = [by_step[k] for k in sorted(by_step.keys())]
    return _clamp_durations_to_next(ordered, beat_grid, extend_to_next=False)


def _clamp_durations_to_next(
    notes: list[QuantizedNote],
    beat_grid: np.ndarray,
    extend_to_next: bool,
) -> list[QuantizedNote]:
    """Prevent overlapping durations and optionally sustain beginner notes smoothly."""
    if not notes:
        return []
    result: list[QuantizedNote] = []
    for i, curr in enumerate(notes):
        curr_step = (curr.measure - 1) * 16 + curr.step_in_measure
        if i + 1 < len(notes):
            nxt = notes[i + 1]
            nxt_step = (nxt.measure - 1) * 16 + nxt.step_in_measure
            gap = max(1, nxt_step - curr_step)
            new_dur = gap if extend_to_next else min(curr.duration_steps, gap)
        else:
            # Cap final note cleanly at end of its measure.
            rem_in_bar = 16 - curr.step_in_measure
            new_dur = rem_in_bar if extend_to_next else min(curr.duration_steps, rem_in_bar)
        new_dur = max(1, new_dur)
        new_end = _step_to_sec(curr_step + new_dur, beat_grid)
        result.append(
            curr.model_copy(
                update={
                    "duration_steps": new_dur,
                    "end_sec": max(curr.start_sec + 0.04, new_end),
                }
            )
        )
    return result


def _simplify_beginner(
    notes_16: list[QuantizedNote],
    beat_grid: np.ndarray,
    bpm: float,
) -> tuple[list[QuantizedNote], int]:
    """Reduce bassline to main beats & root anchors for beginners."""
    if not notes_16:
        return [], 4

    # Slow songs (< 80 BPM) may keep strong 8th-note groove anchors; otherwise quarter-note grid.
    use_eighth = bpm < 80.0
    snap_unit = 2 if use_eighth else 4
    grid_resolution = 8 if use_eighth else 4
    min_note_sec = 0.25 * (60.0 / max(40.0, bpm))

    # Group notes by half-bar first so we never drop the only note in a half-bar.
    half_bars: dict[tuple[int, int], list[QuantizedNote]] = {}
    for q in notes_16:
        hb = 0 if q.step_in_measure < 8 else 1
        half_bars.setdefault((q.measure, hb), []).append(q)

    kept_candidates: list[QuantizedNote] = []
    for (_, _), group in sorted(half_bars.items()):
        strong = [
            q
            for q in group
            if q.velocity >= 0.25 and (q.end_sec - q.start_sec) >= min_note_sec
        ]
        if not strong:
            # Keep the single most salient note in this half-bar so the bar doesn't go empty.
            strong = [max(group, key=lambda n: n.salience)]
        kept_candidates.extend(strong)

    # Snap onto beat/eighth buckets and keep highest salience per bucket.
    buckets: dict[int, QuantizedNote] = {}
    for q in kept_candidates:
        g_step = (q.measure - 1) * 16 + q.step_in_measure
        snapped = int(round(g_step / snap_unit)) * snap_unit
        # Avoid snapping past measure boundary accidentally altering bar grouping unevenly;
        # keep snapped global step consistent with measure/step.
        measure = (snapped // 16) + 1
        step_in_measure = snapped % 16

        # Recompute salience at snapped slot.
        snapped_note = q.model_copy(
            update={
                "measure": measure,
                "step_in_measure": step_in_measure,
                "start_sec": _step_to_sec(snapped, beat_grid),
            }
        )
        prev = buckets.get(snapped)
        if prev is None or snapped_note.salience > prev.salience:
            buckets[snapped] = snapped_note

    ordered = [buckets[k] for k in sorted(buckets.keys())]
    return _clamp_durations_to_next(ordered, beat_grid, extend_to_next=True), grid_resolution


def _simplify_intermediate(
    notes_16: list[QuantizedNote],
    beat_grid: np.ndarray,
) -> list[QuantizedNote]:
    """Reduce bassline to 8th-note groove & key passing tones for intermediate players."""
    if not notes_16:
        return []

    filtered = [q for q in notes_16 if q.velocity >= 0.20]
    if not filtered:
        filtered = list(notes_16)

    # Snap to 8th-note grid (steps 0, 2, 4, ..., 14); dense 16th runs collapse to strongest 8th anchors.
    buckets: dict[int, QuantizedNote] = {}
    for q in filtered:
        g_step = (q.measure - 1) * 16 + q.step_in_measure
        snapped = (g_step // 2) * 2
        if q.step_in_measure % 2 == 1:
            # Prefer snapping toward the nearest stronger metric 8th slot if close in salience.
            next_eighth = snapped + 2
            curr_w = _metric_weight(snapped % 16)
            next_w = _metric_weight(next_eighth % 16)
            if next_w > curr_w and (next_eighth % 16) != 0:
                snapped = next_eighth

        measure = (snapped // 16) + 1
        step_in_measure = snapped % 16
        snapped_note = q.model_copy(
            update={
                "measure": measure,
                "step_in_measure": step_in_measure,
                "start_sec": _step_to_sec(snapped, beat_grid),
            }
        )
        prev = buckets.get(snapped)
        if prev is None or snapped_note.salience > prev.salience:
            buckets[snapped] = snapped_note

    ordered = [buckets[k] for k in sorted(buckets.keys())]
    return _clamp_durations_to_next(ordered, beat_grid, extend_to_next=False)


def build_arrangements(
    raw_notes: list[NoteEvent],
    beat_times: np.ndarray,
    bpm: float,
    duration_sec: float,
    tuning: TuningId,
    title: str,
) -> dict[SkillLevel, SkillArrangement]:
    """Generate Beginner, Intermediate, and Original SkillArrangements from raw bass notes."""
    beat_grid = _build_beat_grid(beat_times, bpm=bpm, duration_sec=duration_sec)
    notes_16 = _quantize_to_16ths(raw_notes, beat_grid=beat_grid, bpm=bpm)
    notes_inter = _simplify_intermediate(notes_16, beat_grid=beat_grid)
    notes_beg, beg_res = _simplify_beginner(notes_16, beat_grid=beat_grid, bpm=bpm)

    all_notes = notes_16 + notes_inter + notes_beg
    total_measures = max([n.measure for n in all_notes], default=max(1, int(np.ceil(duration_sec / (4.0 * 60.0 / max(40.0, bpm))))))

    tuning_notes = get_tuning_notes(tuning)
    specs: list[tuple[SkillLevel, str, str, int, list[QuantizedNote]]] = [
        (
            "beginner",
            "Beginner",
            "Main beats & root anchors, optimized for open strings and frets 0–5.",
            beg_res,
            notes_beg,
        ),
        (
            "intermediate",
            "Intermediate",
            "Core 8th-note groove & passing tones with comfortable hand shifts.",
            8,
            notes_inter,
        ),
        (
            "original",
            "Original",
            "Full 16th-note rhythmic fidelity across the fretboard.",
            16,
            notes_16,
        ),
    ]

    arrangements: dict[SkillLevel, SkillArrangement] = {}
    for level, label, desc, res, q_notes in specs:
        raw_measures = assign_fingerings(
            q_notes,
            tuning=tuning,
            level=level,
            total_measures=total_measures,
        )
        measures = [
            m.model_copy(
                update={
                    "start_sec": round(_step_to_sec((m.measure - 1) * 16, beat_grid), 4),
                    "end_sec": round(_step_to_sec(m.measure * 16, beat_grid), 4),
                }
            )
            for m in raw_measures
        ]
        flat_notes = [note for m in measures for note in m.notes]
        min_fret = min((n.fret for n in flat_notes), default=0)
        max_fret = max((n.fret for n in flat_notes), default=0)
        ascii_tab = render_ascii_tab(
            measures=measures,
            tuning_notes=tuning_notes,
            bpm=bpm,
            title=title,
            level_label=label,
        )
        arrangements[level] = SkillArrangement(
            level=level,
            label=label,
            description=desc,
            grid_resolution=res,
            note_count=len(flat_notes),
            min_fret=min_fret,
            max_fret=max_fret,
            measures=measures,
            ascii_tab=ascii_tab,
        )

    return arrangements


def compute_transcription_confidence(
    raw_notes: list[NoteEvent],
    bass_mono: np.ndarray,
    sr: int,
    beat_times: np.ndarray,
    bpm: float,
    duration_sec: float,
) -> TranscriptionConfidence:
    """Compute overall confidence (0-100) from pitch certainty, grid fit, and stem clarity."""
    if not raw_notes:
        return TranscriptionConfidence(
            overall=0,
            label="Low",
            pitch=0,
            rhythm=0,
            stem_clarity=0,
        )

    durations = np.array([max(0.04, n.end_sec - n.start_sec) for n in raw_notes], dtype=np.float64)
    confs = np.array([n.confidence for n in raw_notes], dtype=np.float64)
    vels = np.array([n.velocity for n in raw_notes], dtype=np.float64)
    avg_pitch = float(np.sum(confs * durations) / max(1e-6, float(np.sum(durations))))
    pitch_score = int(round(max(0.0, min(100.0, (avg_pitch / 0.65) * 96.0))))

    beat_grid = _build_beat_grid(beat_times, bpm=bpm, duration_sec=duration_sec)
    steps_16 = np.array([_sec_to_step(n.start_sec, beat_grid) for n in raw_notes], dtype=np.float64)
    errs_16 = steps_16 - np.round(steps_16)
    steps_12 = steps_16 * 0.75  # 3 triplet subdivisions per beat
    errs_12 = steps_12 - np.round(steps_12)

    weights = durations * np.maximum(0.2, vels) * np.maximum(0.2, confs)
    w_sum = max(1e-6, float(np.sum(weights)))

    def _weighted_dev(errs: np.ndarray) -> float:
        order = np.argsort(errs)
        cum_w = np.cumsum(weights[order])
        med_idx = min(len(order) - 1, int(np.searchsorted(cum_w, 0.5 * cum_w[-1])))
        bias = float(np.clip(errs[order[med_idx]], -0.30, 0.30))
        return float(np.sum(weights * np.abs(errs - bias)) / w_sum)

    best_dev = min(_weighted_dev(errs_16), _weighted_dev(errs_12))
    rhythm_score = int(round(max(0.0, min(100.0, (1.0 - (best_dev / 0.36)) * 100.0))))

    stem_clarity = 0
    arr = np.asarray(bass_mono, dtype=np.float64)
    if arr.size >= 32 and sr > 0:
        freqs, psd = welch(arr, fs=sr, nperseg=min(4096, arr.size))
        bass_band = (freqs >= 35.0) & (freqs <= 650.0)
        full_band = (freqs >= 35.0) & (freqs <= 4000.0)
        total_pwr = float(np.sum(psd[full_band]))
        if total_pwr > 1e-12:
            ratio = float(np.sum(psd[bass_band])) / total_pwr
            stem_clarity = int(round(max(0.0, min(100.0, ratio * 108.0))))

    overall = int(
        round(max(0.0, min(100.0, 0.40 * pitch_score + 0.35 * rhythm_score + 0.25 * stem_clarity)))
    )
    label = "High" if overall >= 80 else ("Medium" if overall >= 62 else "Low")
    return TranscriptionConfidence(
        overall=overall,
        label=label,
        pitch=pitch_score,
        rhythm=rhythm_score,
        stem_clarity=stem_clarity,
    )
