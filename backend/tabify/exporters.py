"""ASCII tablature and MusicXML 3.1 exporters for bass tabs."""

from __future__ import annotations

import html
import xml.etree.ElementTree as ET
from xml.dom import minidom

from .fretboard import TUNINGS
from .models import SkillLevel, TabMeasure, TabNote, TranscriptionResult

_PITCH_STEPS: list[tuple[str, int]] = [
    ("C", 0),
    ("C", 1),
    ("D", 0),
    ("D", 1),
    ("E", 0),
    ("F", 0),
    ("F", 1),
    ("G", 0),
    ("G", 1),
    ("A", 0),
    ("A", 1),
    ("B", 0),
]


def _midi_to_xml_pitch(midi: int) -> tuple[str, int, int]:
    step, alter = _PITCH_STEPS[midi % 12]
    octave = (midi // 12) - 1
    return step, alter, octave


def render_ascii_tab(
    measures: list[TabMeasure],
    tuning_notes: list[str],
    bpm: float,
    title: str,
    level_label: str,
    measures_per_line: int = 4,
    max_line_chars: int = 84,
) -> str:
    """Render aligned 4-string bass ASCII tablature wrapped cleanly to fit screen width."""
    # Pad string labels cleanly to 2 chars (e.g., "G ", "Eb").
    labels = [name.ljust(2) for name in tuning_notes]
    header = (
        f"{title} — {level_label} Bass Tab\n"
        f"Tempo: {bpm:.0f} BPM | Time: 4/4 | Tuning: {'-'.join(tuning_notes)}\n"
    )

    if not measures:
        empty_lines = [f"{labels[s]}|----------------|" for s in reversed(range(4))]
        return header + "\n" + "\n".join(empty_lines)

    has_odd_steps = any(
        (note.step_in_measure % 2) == 1
        for m in measures
        for note in m.notes
    )
    steps = range(16) if has_odd_steps else range(0, 16, 2)

    pre_rendered: list[tuple[dict[int, str], int, str]] = []
    for m in measures:
        by_step: dict[tuple[int, int], TabNote] = {}
        for note in m.notes:
            by_step[(note.string_index, note.step_in_measure)] = note

        m_cells: dict[int, list[str]] = {s: ["-"] for s in range(4)}
        m_width = 1  # leading '-'

        for step in steps:
            step_texts = {
                s: str(by_step[(s, step)].fret) if (s, step) in by_step else ""
                for s in range(4)
            }
            col_w = max([len(t) for t in step_texts.values()] + [1])
            for s in range(4):
                txt = step_texts[s]
                cell = txt.ljust(col_w, "-") + "-"
                m_cells[s].append(cell)
            m_width += col_w + 1

        segments = {s: "".join(m_cells[s]) + "|" for s in range(4)}
        pre_rendered.append((segments, m_width + 1, f"M{m.measure}"))

    chunks: list[str] = [header]
    prefix_len = 3  # 2-char label + "|"
    idx = 0

    while idx < len(pre_rendered):
        row: list[tuple[dict[int, str], int, str]] = []
        line_len = prefix_len
        while idx < len(pre_rendered) and len(row) < measures_per_line:
            seg, bar_w, label = pre_rendered[idx]
            if row and line_len + bar_w > max_line_chars:
                break
            row.append((seg, bar_w, label))
            line_len += bar_w
            idx += 1

        marker_parts = ["  "] + [label.ljust(bar_w) for _, bar_w, label in row]
        chunks.append("".join(marker_parts).rstrip())
        for s in reversed(range(4)):
            chunks.append(f"{labels[s]}|" + "".join(seg[s] for seg, _, _ in row))
        chunks.append("")

    return "\n".join(chunks).rstrip() + "\n"


def _note_type_for_duration(duration_steps: int) -> tuple[str, bool]:
    """Map duration in 16th-note divisions (4 = quarter) to MusicXML <type> + dot."""
    mapping: dict[int, tuple[str, bool]] = {
        16: ("whole", False),
        12: ("half", True),
        8: ("half", False),
        6: ("quarter", True),
        4: ("quarter", False),
        3: ("eighth", True),
        2: ("eighth", False),
        1: ("16th", False),
    }
    if duration_steps in mapping:
        return mapping[duration_steps]
    if duration_steps >= 12:
        return ("half", True)
    if duration_steps >= 8:
        return ("half", False)
    if duration_steps >= 6:
        return ("quarter", True)
    if duration_steps >= 4:
        return ("quarter", False)
    if duration_steps >= 2:
        return ("eighth", False)
    return ("16th", False)


def _split_clean_durations(total_steps: int) -> list[int]:
    """Split an arbitrary step duration into standard MusicXML rhythmic values."""
    allowed = [16, 12, 8, 6, 4, 3, 2, 1]
    parts: list[int] = []
    rem = total_steps
    while rem > 0:
        for val in allowed:
            if val <= rem:
                parts.append(val)
                rem -= val
                break
    return parts


def _append_rest(measure_el: ET.Element, steps: int) -> None:
    for part_steps in _split_clean_durations(steps):
        note_el = ET.SubElement(measure_el, "note")
        ET.SubElement(note_el, "rest")
        ET.SubElement(note_el, "duration").text = str(part_steps)
        note_type, dotted = _note_type_for_duration(part_steps)
        ET.SubElement(note_el, "type").text = note_type
        if dotted:
            ET.SubElement(note_el, "dot")


def export_musicxml(result: TranscriptionResult, level: SkillLevel) -> str:
    """Export a SkillArrangement to a valid MusicXML 3.1 bass TAB document."""
    arrangement = result.arrangements[level]
    tuning_defs = TUNINGS[result.tuning]

    score = ET.Element("score-partwise", version="3.1")
    work = ET.SubElement(score, "work")
    ET.SubElement(work, "work-title").text = html.unescape(
        f"{result.title} ({arrangement.label})"
    )

    identification = ET.SubElement(score, "identification")
    encoding = ET.SubElement(identification, "encoding")
    ET.SubElement(encoding, "software").text = "Tabify"

    part_list = ET.SubElement(score, "part-list")
    score_part = ET.SubElement(part_list, "score-part", id="P1")
    ET.SubElement(score_part, "part-name").text = "Bass Guitar"

    part = ET.SubElement(score, "part", id="P1")
    measures = arrangement.measures or []

    for idx, m in enumerate(measures):
        measure_el = ET.SubElement(part, "measure", number=str(m.measure))

        if idx == 0:
            attrs = ET.SubElement(measure_el, "attributes")
            ET.SubElement(attrs, "divisions").text = "4"

            time_el = ET.SubElement(attrs, "time")
            ET.SubElement(time_el, "beats").text = "4"
            ET.SubElement(time_el, "beat-type").text = "4"

            clef = ET.SubElement(attrs, "clef")
            ET.SubElement(clef, "sign").text = "TAB"
            ET.SubElement(clef, "line").text = "5"

            staff_details = ET.SubElement(attrs, "staff-details")
            ET.SubElement(staff_details, "staff-lines").text = "4"
            for line_idx, (_, open_midi) in enumerate(tuning_defs, start=1):
                st = ET.SubElement(staff_details, "staff-tuning", line=str(line_idx))
                t_step, t_alter, t_oct = _midi_to_xml_pitch(open_midi)
                ET.SubElement(st, "tuning-step").text = t_step
                if t_alter != 0:
                    ET.SubElement(st, "tuning-alter").text = str(t_alter)
                ET.SubElement(st, "tuning-octave").text = str(t_oct)

            direction = ET.SubElement(measure_el, "direction", placement="above")
            dir_type = ET.SubElement(direction, "direction-type")
            metronome = ET.SubElement(dir_type, "metronome")
            ET.SubElement(metronome, "beat-unit").text = "quarter"
            ET.SubElement(metronome, "per-minute").text = str(round(result.bpm))
            ET.SubElement(direction, "sound", tempo=str(round(result.bpm, 1)))

        cursor = 0
        ordered_notes = sorted(m.notes, key=lambda n: n.step_in_measure)
        for note in ordered_notes:
            if note.step_in_measure > cursor:
                _append_rest(measure_el, note.step_in_measure - cursor)
                cursor = note.step_in_measure

            if cursor >= 16:
                break

            avail = 16 - cursor
            dur = max(1, min(note.duration_steps, avail))

            step, alter, octave = _midi_to_xml_pitch(note.midi)
            xml_string = 4 - note.string_index  # MusicXML TAB string 1 = highest (G), 4 = lowest (E)

            parts = _split_clean_durations(dur)
            for p_idx, part_steps in enumerate(parts):
                note_el = ET.SubElement(measure_el, "note")
                pitch_el = ET.SubElement(note_el, "pitch")
                ET.SubElement(pitch_el, "step").text = step
                if alter != 0:
                    ET.SubElement(pitch_el, "alter").text = str(alter)
                ET.SubElement(pitch_el, "octave").text = str(octave)

                ET.SubElement(note_el, "duration").text = str(part_steps)
                if len(parts) > 1:
                    if p_idx == 0:
                        ET.SubElement(note_el, "tie", type="start")
                    elif p_idx == len(parts) - 1:
                        ET.SubElement(note_el, "tie", type="stop")
                    else:
                        ET.SubElement(note_el, "tie", type="stop")
                        ET.SubElement(note_el, "tie", type="start")

                note_type, dotted = _note_type_for_duration(part_steps)
                ET.SubElement(note_el, "type").text = note_type
                if dotted:
                    ET.SubElement(note_el, "dot")

                notations = ET.SubElement(note_el, "notations")
                technical = ET.SubElement(notations, "technical")
                ET.SubElement(technical, "string").text = str(xml_string)
                ET.SubElement(technical, "fret").text = str(note.fret)
                if len(parts) > 1:
                    if p_idx == 0:
                        ET.SubElement(notations, "tied", type="start")
                    elif p_idx == len(parts) - 1:
                        ET.SubElement(notations, "tied", type="stop")
                    else:
                        ET.SubElement(notations, "tied", type="stop")
                        ET.SubElement(notations, "tied", type="start")

            cursor += dur

        if cursor < 16:
            _append_rest(measure_el, 16 - cursor)

    raw_xml = ET.tostring(score, encoding="unicode")
    pretty = minidom.parseString(raw_xml).toprettyxml(indent="  ")
    return pretty
