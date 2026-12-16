"""Bass fretboard tunings and Viterbi/DP fingering optimization."""

from __future__ import annotations

from dataclasses import dataclass

from .models import QuantizedNote, SkillLevel, TabMeasure, TabNote, TuningId

TUNINGS: dict[TuningId, list[tuple[str, int]]] = {
    "standard_4": [("E", 28), ("A", 33), ("D", 38), ("G", 43)],
    "drop_d_4": [("D", 26), ("A", 33), ("D", 38), ("G", 43)],
    "half_step_down_4": [("Eb", 27), ("Ab", 32), ("Db", 37), ("Gb", 42)],
}

_NOTE_NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]


def midi_to_note_name(midi: int) -> str:
    """Convert a MIDI note number to scientific pitch notation (e.g., 28 -> E1)."""
    octave = (midi // 12) - 1
    return f"{_NOTE_NAMES[midi % 12]}{octave}"


def get_tuning_notes(tuning: TuningId) -> list[str]:
    """Return string names ordered low-to-high (index 0..3)."""
    return [name for name, _ in TUNINGS[tuning]]


@dataclass(frozen=True)
class _LevelProfile:
    max_fret: int
    soft_fret_limit: int
    soft_fret_penalty: float
    open_bonus: float
    shift_weight: float
    string_skip_weight: float
    fast_dt_sec: float
    fast_stretch_threshold: int
    fast_stretch_penalty: float
    box_span: int


_PROFILES: dict[SkillLevel, _LevelProfile] = {
    "beginner": _LevelProfile(
        max_fret=12,
        soft_fret_limit=5,
        soft_fret_penalty=3.5,
        open_bonus=-0.8,
        shift_weight=1.6,
        string_skip_weight=1.5,
        fast_dt_sec=0.30,
        fast_stretch_threshold=3,
        fast_stretch_penalty=3.0,
        box_span=4,
    ),
    "intermediate": _LevelProfile(
        max_fret=15,
        soft_fret_limit=9,
        soft_fret_penalty=1.4,
        open_bonus=-0.2,
        shift_weight=1.0,
        string_skip_weight=0.9,
        fast_dt_sec=0.25,
        fast_stretch_threshold=4,
        fast_stretch_penalty=2.5,
        box_span=4,
    ),
    "original": _LevelProfile(
        max_fret=20,
        soft_fret_limit=15,
        soft_fret_penalty=0.5,
        open_bonus=-0.05,
        shift_weight=0.7,
        string_skip_weight=0.6,
        fast_dt_sec=0.18,
        fast_stretch_threshold=4,
        fast_stretch_penalty=3.5,
        box_span=4,
    ),
}


def clamp_midi_to_tuning(
    midi: int,
    tuning: TuningId,
    max_fret: int,
) -> tuple[int, bool]:
    """Octave-adjust a MIDI pitch so it fits within the playable neck range."""
    strings = TUNINGS[tuning]
    lowest_open = strings[0][1]
    highest_playable = strings[-1][1] + max_fret
    adjusted = False
    target = midi
    while target < lowest_open:
        target += 12
        adjusted = True
    while target > highest_playable:
        target -= 12
        adjusted = True
    return target, adjusted


def candidate_positions(
    midi: int,
    tuning: TuningId,
    max_fret: int,
) -> list[tuple[int, int, str]]:
    """Return all playable (string_index, fret, string_name) positions for a MIDI pitch."""
    positions: list[tuple[int, int, str]] = []
    for string_idx, (string_name, open_midi) in enumerate(TUNINGS[tuning]):
        fret = midi - open_midi
        if 0 <= fret <= max_fret:
            positions.append((string_idx, fret, string_name))
    return positions


def _emission_cost(fret: int, profile: _LevelProfile) -> float:
    cost = 0.0
    if fret == 0:
        cost += profile.open_bonus
    elif fret > profile.soft_fret_limit:
        cost += (fret - profile.soft_fret_limit) * profile.soft_fret_penalty
    # Slight preference for lower neck positions all else equal.
    cost += fret * 0.05
    return cost


def _transition_cost(
    prev_pos: tuple[int, int, str],
    curr_pos: tuple[int, int, str],
    dt_sec: float,
    profile: _LevelProfile,
) -> float:
    s1, f1, _ = prev_pos
    s2, f2, _ = curr_pos

    # Open string transitions don't require a fretting-hand jump, only string change.
    if f1 == 0 or f2 == 0:
        fret_dist = 0
    else:
        fret_dist = abs(f1 - f2)

    string_diff = abs(s1 - s2)
    string_skip_cost = profile.string_skip_weight * max(0, string_diff - 1)

    if fret_dist <= profile.box_span:
        shift_cost = fret_dist * profile.shift_weight * 0.35
    else:
        shift_cost = fret_dist * profile.shift_weight

    stretch_cost = 0.0
    if dt_sec < profile.fast_dt_sec and fret_dist > profile.fast_stretch_threshold:
        stretch_cost = profile.fast_stretch_penalty * (fret_dist - profile.fast_stretch_threshold)

    return shift_cost + string_skip_cost + stretch_cost


def solve_fingerings(
    quantized_notes: list[QuantizedNote],
    tuning: TuningId = "standard_4",
    level: SkillLevel = "beginner",
) -> list[TabNote]:
    """Use Viterbi DP to find ergonomic string/fret positions for each note."""
    if not quantized_notes:
        return []

    profile = _PROFILES[level]
    ordered = sorted(quantized_notes, key=lambda n: (n.measure, n.step_in_measure, n.start_sec))

    # Build candidate lists per note after octave clamping.
    clamped_midis: list[tuple[int, bool]] = []
    candidates_per_note: list[list[tuple[int, int, str]]] = []
    for note in ordered:
        playable_midi, oct_adj = clamp_midi_to_tuning(note.midi, tuning, profile.max_fret)
        cands = candidate_positions(playable_midi, tuning, profile.max_fret)
        if not cands:
            # Fallback to full 24-fret neck if needed for edge pitches.
            playable_midi, oct_adj = clamp_midi_to_tuning(note.midi, tuning, 24)
            cands = candidate_positions(playable_midi, tuning, 24)
        clamped_midis.append((playable_midi, oct_adj))
        candidates_per_note.append(cands)

    n_notes = len(ordered)
    dp: list[list[float]] = []
    backptr: list[list[int]] = []

    first_costs = [_emission_cost(pos[1], profile) for pos in candidates_per_note[0]]
    dp.append(first_costs)
    backptr.append([-1] * len(first_costs))

    for i in range(1, n_notes):
        dt_sec = max(0.01, ordered[i].start_sec - ordered[i - 1].start_sec)
        curr_cands = candidates_per_note[i]
        prev_cands = candidates_per_note[i - 1]
        curr_costs = [0.0] * len(curr_cands)
        curr_prev = [0] * len(curr_cands)

        for j, curr_pos in enumerate(curr_cands):
            emit = _emission_cost(curr_pos[1], profile)
            best_val = float("inf")
            best_k = 0
            for k, prev_pos in enumerate(prev_cands):
                val = dp[i - 1][k] + _transition_cost(prev_pos, curr_pos, dt_sec, profile) + emit
                if val < best_val:
                    best_val = val
                    best_k = k
            curr_costs[j] = best_val
            curr_prev[j] = best_k

        dp.append(curr_costs)
        backptr.append(curr_prev)

    # Backtrack optimal path.
    chosen_indices = [0] * n_notes
    last_idx = min(range(len(dp[-1])), key=lambda idx: dp[-1][idx])
    chosen_indices[-1] = last_idx
    for i in range(n_notes - 1, 0, -1):
        chosen_indices[i - 1] = backptr[i][chosen_indices[i]]

    tab_notes: list[TabNote] = []
    for i, note in enumerate(ordered):
        s_idx, fret, s_name = candidates_per_note[i][chosen_indices[i]]
        playable_midi, oct_adj = clamped_midis[i]
        tab_notes.append(
            TabNote(
                id=f"{level}-{note.measure}-{note.step_in_measure}-{i}",
                string_index=s_idx,
                string_name=s_name,
                fret=fret,
                midi=playable_midi,
                note_name=midi_to_note_name(playable_midi),
                measure=note.measure,
                step_in_measure=note.step_in_measure,
                duration_steps=note.duration_steps,
                start_sec=round(note.start_sec, 4),
                end_sec=round(note.end_sec, 4),
                velocity=round(note.velocity, 3),
                octave_adjusted=oct_adj,
            )
        )
    return tab_notes


def group_into_measures(
    tab_notes: list[TabNote],
    total_measures: int | None = None,
) -> list[TabMeasure]:
    """Group TabNotes into consecutive 1-based TabMeasure buckets."""
    if not tab_notes and not total_measures:
        return []
    max_measure = max([n.measure for n in tab_notes] + ([total_measures] if total_measures else [1]))
    buckets: dict[int, list[TabNote]] = {m: [] for m in range(1, max_measure + 1)}
    for note in tab_notes:
        buckets[note.measure].append(note)
    return [TabMeasure(measure=m, notes=buckets[m]) for m in range(1, max_measure + 1)]


def assign_fingerings(
    quantized_notes: list[QuantizedNote],
    tuning: TuningId = "standard_4",
    level: SkillLevel = "beginner",
    total_measures: int | None = None,
) -> list[TabMeasure]:
    """Solve fretboard positions and return measure-grouped TabNotes."""
    tab_notes = solve_fingerings(quantized_notes, tuning=tuning, level=level)
    return group_into_measures(tab_notes, total_measures=total_measures)
