"""Data schemas for Tabify transcription and tablature generation."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

TuningId = Literal["standard_4", "drop_d_4", "half_step_down_4"]
SkillLevel = Literal["beginner", "intermediate", "original"]
SeparationQuality = Literal["turbo", "fast", "high", "studio"]


class NoteEvent(BaseModel):
    """A raw monophonic bass note detected from audio."""

    midi: int = Field(..., ge=0, le=127)
    start_sec: float = Field(..., ge=0.0)
    end_sec: float = Field(..., ge=0.0)
    velocity: float = Field(..., ge=0.0, le=1.0)
    confidence: float = Field(..., ge=0.0, le=1.0)


class QuantizedNote(BaseModel):
    """A note snapped onto a 16th-note measure grid prior to fretboard fingering."""

    midi: int = Field(..., ge=0, le=127)
    measure: int = Field(..., ge=1)
    step_in_measure: int = Field(..., ge=0, le=15)
    duration_steps: int = Field(..., ge=1)
    start_sec: float = Field(..., ge=0.0)
    end_sec: float = Field(..., ge=0.0)
    velocity: float = Field(..., ge=0.0, le=1.0)
    salience: float = Field(..., ge=0.0)


class TabNote(BaseModel):
    """A playable bass tablature note with string, fret, and timing metadata."""

    id: str
    string_index: int = Field(..., ge=0, le=3)  # 0=E (lowest), 1=A, 2=D, 3=G (highest)
    string_name: str
    fret: int = Field(..., ge=0, le=24)
    midi: int = Field(..., ge=0, le=127)
    note_name: str
    measure: int = Field(..., ge=1)
    step_in_measure: int = Field(..., ge=0, le=15)
    duration_steps: int = Field(..., ge=1)
    start_sec: float = Field(..., ge=0.0)
    end_sec: float = Field(..., ge=0.0)
    velocity: float = Field(..., ge=0.0, le=1.0)
    octave_adjusted: bool = False


class TabMeasure(BaseModel):
    """A single 4/4 measure containing ordered TabNotes."""

    measure: int = Field(..., ge=1)
    start_sec: float | None = None
    end_sec: float | None = None
    notes: list[TabNote] = Field(default_factory=list)


class SkillArrangement(BaseModel):
    """A skill-level-specific bass tablature arrangement."""

    level: SkillLevel
    label: str
    description: str
    grid_resolution: int  # steps per measure: 4 (quarter), 8 (eighth), 16 (sixteenth)
    note_count: int
    min_fret: int
    max_fret: int
    measures: list[TabMeasure]
    ascii_tab: str


class TranscriptionConfidence(BaseModel):
    """Grounded quality breakdown combining pitch, rhythmic grid alignment, and bass stem clarity."""

    overall: int = Field(..., ge=0, le=100)
    label: Literal["High", "Medium", "Low"]
    pitch: int = Field(..., ge=0, le=100)
    rhythm: int = Field(..., ge=0, le=100)
    stem_clarity: int = Field(..., ge=0, le=100)


class TranscriptionResult(BaseModel):
    """Complete transcription output across all skill levels."""

    job_id: str
    title: str
    duration_sec: float
    bpm: float
    time_signature: str = "4/4"
    detected_key: str
    tuning: TuningId
    tuning_notes: list[str]
    separation_used: bool
    separation_quality: SeparationQuality = "fast"
    has_no_bass_stem: bool = False
    timings: dict[str, float] = Field(default_factory=dict)
    confidence: TranscriptionConfidence | None = None
    arrangements: dict[SkillLevel, SkillArrangement]
