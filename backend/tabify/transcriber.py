"""Beat tracking, bass pitch/onset segmentation, and key estimation."""

from __future__ import annotations

import librosa
import numpy as np
from scipy.signal import butter, sosfiltfilt

from .models import NoteEvent

_NOTE_NAMES_PC = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]

# Krumhansl-Schmuckler key profiles
_MAJOR_PROFILE = np.array(
    [6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88],
    dtype=np.float64,
)
_MINOR_PROFILE = np.array(
    [6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17],
    dtype=np.float64,
)


def _butter_lowpass(y: np.ndarray, sr: int, cutoff_hz: float, order: int = 4) -> np.ndarray:
    nyq = 0.5 * sr
    norm_cutoff = min(0.95, max(0.01, cutoff_hz / nyq))
    sos = butter(order, norm_cutoff, btype="low", output="sos")
    if len(y) < 32:
        return y.copy()
    return sosfiltfilt(sos, y).astype(np.float32)


def detect_tempo_and_beats(mix_mono: np.ndarray, sr: int) -> tuple[float, np.ndarray]:
    """Estimate musical BPM (60-180) and beat timestamps from the full mix."""
    duration = len(mix_mono) / float(sr) if sr > 0 else 0.0
    if duration < 0.5 or float(np.sqrt(np.mean(mix_mono**2))) < 1e-5:
        bpm = 110.0
        step = 60.0 / bpm
        return bpm, np.arange(0.0, max(2.0, duration), step, dtype=np.float64)

    tempo_raw, beat_frames = librosa.beat.beat_track(y=mix_mono, sr=sr, units="frames")
    bpm = float(np.atleast_1d(tempo_raw)[0]) if tempo_raw is not None else 110.0
    if not np.isfinite(bpm) or bpm <= 0:
        bpm = 110.0

    beat_times = librosa.frames_to_time(beat_frames, sr=sr)

    while bpm > 180.0:
        bpm /= 2.0
        if len(beat_times) >= 4:
            beat_times = beat_times[::2]
    while bpm < 60.0:
        bpm *= 2.0
        if len(beat_times) >= 2:
            mids = 0.5 * (beat_times[:-1] + beat_times[1:])
            beat_times = np.sort(np.concatenate([beat_times, mids]))

    if len(beat_times) < 2:
        step = 60.0 / bpm
        beat_times = np.arange(0.0, max(2.0, duration), step, dtype=np.float64)

    return round(bpm, 1), np.asarray(beat_times, dtype=np.float64)


def estimate_key(notes: list[NoteEvent]) -> str:
    """Estimate musical key via duration-weighted Krumhansl-Schmuckler correlation."""
    if not notes:
        return "E minor"

    hist = np.zeros(12, dtype=np.float64)
    for n in notes:
        dur = max(0.05, n.end_sec - n.start_sec)
        hist[n.midi % 12] += dur * max(0.2, n.velocity)

    if hist.sum() <= 0:
        return "E minor"

    best_score = -np.inf
    best_key = "E minor"
    for root in range(12):
        rotated = np.roll(hist, -root)
        maj_corr = float(np.corrcoef(rotated, _MAJOR_PROFILE)[0, 1])
        min_corr = float(np.corrcoef(rotated, _MINOR_PROFILE)[0, 1])
        if np.isfinite(maj_corr) and maj_corr > best_score:
            best_score = maj_corr
            best_key = f"{_NOTE_NAMES_PC[root]} major"
        if np.isfinite(min_corr) and min_corr > best_score:
            best_score = min_corr
            best_key = f"{_NOTE_NAMES_PC[root]} minor"
    return best_key


def _weighted_median(values: np.ndarray, weights: np.ndarray) -> float:
    if len(values) == 1:
        return float(values[0])
    order = np.argsort(values)
    v_sorted = values[order]
    w_sorted = np.maximum(1e-6, weights[order])
    cum_w = np.cumsum(w_sorted)
    cutoff = 0.5 * cum_w[-1]
    idx = int(np.searchsorted(cum_w, cutoff))
    idx = min(idx, len(v_sorted) - 1)
    return float(v_sorted[idx])


def _goertzel_power(samples: np.ndarray, sr: int, freq_hz: float) -> float:
    """Measure narrowband signal energy at freq_hz."""
    n = len(samples)
    if n < 32 or freq_hz <= 0 or freq_hz >= sr * 0.45:
        return 0.0
    w = samples * np.hanning(n)
    k = 2.0 * np.pi * freq_hz / sr
    cos_k = np.cos(k)
    sin_k = np.sin(k)
    coeff = 2.0 * cos_k
    q0 = 0.0
    q1 = 0.0
    q2 = 0.0
    for x in w:
        q0 = coeff * q1 - q2 + float(x)
        q2 = q1
        q1 = q0
    real = q1 - q2 * cos_k
    imag = q2 * sin_k
    return float(real * real + imag * imag) / max(1, n)


def transcribe_bass(bass_mono: np.ndarray, sr: int = 22050) -> list[NoteEvent]:
    """Transcribe an isolated monophonic bass stem into timed NoteEvents."""
    if bass_mono.size == 0:
        return []

    rms_overall = float(np.sqrt(np.mean(bass_mono**2)))
    if rms_overall < 1e-4:
        return []

    peak = float(np.max(np.abs(bass_mono)))
    y = (bass_mono / max(peak, 1e-6)).astype(np.float32)

    # Low-pass for clean fundamental F0 tracking; broadband (<1500 Hz) rejects cymbal/snare bleed.
    y_lp = _butter_lowpass(y, sr=sr, cutoff_hz=420.0, order=4)
    y_broad = _butter_lowpass(y, sr=sr, cutoff_hz=1500.0, order=4)

    # Downsample low-passed stem to ~11 kHz for ~8x faster pYIN with identical 36-400 Hz F0 tracking.
    sr_pitch = 11025 if sr >= 22050 else sr
    y_lp_pitch = (
        librosa.resample(y_lp, orig_sr=sr, target_sr=sr_pitch)
        if sr_pitch != sr
        else y_lp
    )
    frame_length_pitch = 2048 if sr_pitch <= 12000 else 4096
    hop_pitch = 256 if sr_pitch <= 12000 else 512
    hop_broad = int(round(hop_pitch * sr / float(sr_pitch)))
    frame_dur = hop_broad / float(sr)

    f0, voiced_flag, voiced_prob = librosa.pyin(
        y_lp_pitch,
        fmin=36.0,
        fmax=400.0,
        sr=sr_pitch,
        frame_length=frame_length_pitch,
        hop_length=hop_pitch,
        resolution=0.2,
    )

    rms = librosa.feature.rms(y=y_broad, frame_length=2048, hop_length=hop_broad)[0]
    n_frames = min(len(f0), len(rms), len(voiced_flag), len(voiced_prob))
    f0 = f0[:n_frames]
    voiced_flag = voiced_flag[:n_frames]
    voiced_prob = voiced_prob[:n_frames]
    rms = rms[:n_frames]

    if n_frames == 0:
        return []

    # Adaptive noise floor from active track RMS + minimum voiced probability gate.
    nonzero_rms = rms[rms > 1e-5]
    ref_95 = float(np.percentile(nonzero_rms, 95)) if len(nonzero_rms) > 0 else 0.1
    noise_floor = max(0.012, ref_95 * 0.08)

    voiced_mask = voiced_flag & np.isfinite(f0) & (rms > noise_floor) & (voiced_prob >= 0.08)
    if not np.any(voiced_mask):
        return []

    midi_frames = np.full(n_frames, -1, dtype=np.int32)
    midi_float = np.full(n_frames, np.nan, dtype=np.float64)
    valid_idx = np.where(voiced_mask)[0]
    midi_vals = librosa.hz_to_midi(f0[valid_idx])
    midi_float[valid_idx] = midi_vals
    midi_frames[valid_idx] = np.round(midi_vals).astype(np.int32)

    # Detect plucked attacks inside 45-1500 Hz without backtracking so attacks stay beat-aligned.
    onset_env = librosa.onset.onset_strength(
        y=y_broad,
        sr=sr,
        hop_length=hop_broad,
        fmin=45.0,
        fmax=1500.0,
    )
    onset_env = onset_env[:n_frames]
    voiced_flux = onset_env[voiced_mask]
    flux_floor = (
        max(0.30, float(np.percentile(voiced_flux, 60)) * 0.40)
        if len(voiced_flux) > 0
        else 0.30
    )
    onset_frames = librosa.onset.onset_detect(
        onset_envelope=onset_env,
        sr=sr,
        hop_length=hop_broad,
        backtrack=False,
        wait=max(1, int(0.115 / frame_dur)),
        pre_max=2,
        post_max=2,
        delta=0.09,
    )
    onset_set = set(int(f) for f in onset_frames if 0 <= int(f) < n_frames)

    # Segment voiced frames into discrete note spans (start_frame, end_frame_exclusive).
    min_hold_frames = max(2, int(np.ceil(0.045 / frame_dur)))
    segments: list[tuple[int, int]] = []
    seg_start: int | None = None
    active_midi: int | None = None

    i = 0
    while i < n_frames:
        m = int(midi_frames[i])
        if m < 0:
            if seg_start is not None:
                segments.append((seg_start, i))
                seg_start = None
                active_midi = None
            i += 1
            continue

        if seg_start is None:
            seg_start = i
            active_midi = m
            i += 1
            continue

        # Split on detected onset if current segment already has meaningful length.
        if i in onset_set and (i - seg_start) >= min_hold_frames:
            segments.append((seg_start, i))
            seg_start = i
            active_midi = m
            i += 1
            continue

        # Split when pitch shifts >= 1 semitone and holds for >= min_hold_frames (~45ms).
        if abs(m - active_midi) >= 1:
            end_look = min(n_frames, i + min_hold_frames)
            window = midi_frames[i:end_look]
            if len(window) >= min_hold_frames and np.all(window >= 0):
                # Stable pitch change if majority of lookahead matches new pitch region.
                if np.sum(np.abs(window - active_midi) >= 1) >= max(1, min_hold_frames - 1):
                    segments.append((seg_start, i))
                    seg_start = i
                    active_midi = int(np.round(np.median(window)))
                    i += 1
                    continue

        i += 1

    if seg_start is not None:
        segments.append((seg_start, n_frames))

    # Build NoteEvents from valid segments.
    raw_notes: list[tuple[NoteEvent, bool]] = []  # (event, separated_by_onset)
    min_note_dur = 0.060
    transient_skip_frames = max(1, int(round(0.020 / frame_dur)))
    pre_w = max(2, int(round(0.045 / frame_dur)))
    post_w = max(3, int(round(0.070 / frame_dur)))

    for s_f, e_f in segments:
        # Snap segment start to nearby onset peak within +/-2 frames if not already on onset.
        snapped_s = s_f
        has_onset_at_start = any(abs(s_f - o) <= 1 for o in onset_set)
        if not has_onset_at_start:
            nearby_onsets = [o for o in onset_set if abs(o - s_f) <= 2]
            if len(nearby_onsets) == 1 and (e_f - nearby_onsets[0]) >= 2:
                snapped_s = nearby_onsets[0]
                has_onset_at_start = True

        start_sec = snapped_s * frame_dur
        end_sec = e_f * frame_dur
        dur = end_sec - start_sec
        if dur < min_note_dur:
            continue

        body_s = (
            snapped_s + transient_skip_frames
            if dur > 0.080 and (e_f - snapped_s) > transient_skip_frames + 1
            else snapped_s
        )
        pitch_slice = midi_float[body_s:e_f]
        prob_slice = voiced_prob[body_s:e_f]
        rms_slice = rms[snapped_s:e_f]

        valid_p = np.isfinite(pitch_slice)
        if not np.any(valid_p):
            continue

        med_midi = int(round(_weighted_median(pitch_slice[valid_p], prob_slice[valid_p])))
        seg_peak_rms = float(np.max(rms_slice))
        vel = float(np.clip(seg_peak_rms / max(ref_95, 1e-6), 0.1, 1.0))
        conf = float(np.clip(np.mean(prob_slice[valid_p]), 0.0, 1.0))

        # Suppress spurious sub-threshold ghost blips and decay tails.
        if conf < 0.14:
            continue
        if dur < 0.12 and conf < 0.22 and vel < 0.35:
            continue

        raw_notes.append(
            (
                NoteEvent(
                    midi=med_midi,
                    start_sec=round(start_sec, 4),
                    end_sec=round(end_sec, 4),
                    velocity=round(vel, 3),
                    confidence=round(conf, 3),
                ),
                has_onset_at_start,
            )
        )

    if not raw_notes:
        return []

    # Merge adjacent spurious splits of the exact same MIDI note unless an attack onset occurred.
    merged: list[NoteEvent] = [raw_notes[0][0]]
    for curr, has_onset in raw_notes[1:]:
        prev = merged[-1]
        gap = curr.start_sec - prev.end_sec
        should_merge = False
        if curr.midi == prev.midi and gap < 0.055:
            if not has_onset:
                should_merge = True
            else:
                b_f = int(round(curr.start_sec / frame_dur))
                flux_slice = onset_env[max(0, b_f - 2) : min(n_frames, b_f + 3)]
                peak_flux = float(np.max(flux_slice)) if len(flux_slice) > 0 else 0.0
                before_slice = rms[max(0, b_f - pre_w) : max(1, b_f)]
                after_slice = rms[b_f : min(n_frames, b_f + post_w)]
                has_rms_reattack = True
                if len(before_slice) > 0 and len(after_slice) > 0:
                    trough = float(np.min(before_slice))
                    reattack_peak = float(np.max(after_slice))
                    has_rms_reattack = reattack_peak >= trough * 1.15
                if peak_flux < flux_floor and not has_rms_reattack:
                    should_merge = True
        if should_merge:
            merged[-1] = NoteEvent(
                midi=prev.midi,
                start_sec=prev.start_sec,
                end_sec=curr.end_sec,
                velocity=round(max(prev.velocity, curr.velocity), 3),
                confidence=round(0.5 * (prev.confidence + curr.confidence), 3),
            )
        else:
            merged.append(curr)

    # Octave-glitch cleanup: fix isolated +12 semitone 2nd-harmonic pops between same-octave neighbors.
    cleaned = list(merged)
    for idx in range(1, len(cleaned) - 1):
        prev_n = cleaned[idx - 1]
        curr_n = cleaned[idx]
        next_n = cleaned[idx + 1]
        if (
            curr_n.end_sec - curr_n.start_sec < 0.30
            and curr_n.midi - prev_n.midi >= 11
            and curr_n.midi - next_n.midi >= 11
            and abs(prev_n.midi - next_n.midi) <= 5
        ):
            s_idx = int(curr_n.start_sec * sr)
            e_idx = min(len(y_lp), int(curr_n.end_sec * sr))
            seg_audio = y_lp[s_idx:e_idx]
            f_curr = float(librosa.midi_to_hz(curr_n.midi))
            f_sub = float(librosa.midi_to_hz(curr_n.midi - 12))
            p_curr = _goertzel_power(seg_audio, sr, f_curr)
            p_sub = _goertzel_power(seg_audio, sr, f_sub)
            if p_sub > p_curr * 0.35:
                cleaned[idx] = curr_n.model_copy(update={"midi": curr_n.midi - 12})

    return cleaned
