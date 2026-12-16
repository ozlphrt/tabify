import { JobStatus, SkillLevel, TabMeasure, TabNote } from "../api/client";
import { formatAsciiTab } from "../utils/asciiTab";

export const DEMO_JOB_ID = "demo-groove";

const BPM = 104;
const STEP_SEC = 60 / BPM / 4; // 16th-note duration (~0.14423s)
const BAR_SEC = STEP_SEC * 16;

interface RawDemoNote {
  bar: number;
  step: number;
  dur: number;
  sIdx: number;
  fret: number;
  midi: number;
  noteName: string;
  vel: number;
}

const STRING_NAMES = ["E", "A", "D", "G"];

function buildMeasures(
  level: SkillLevel,
  rawNotes: RawDemoNote[],
  totalBars = 8,
): { measures: TabMeasure[]; allNotes: TabNote[] } {
  const byBar = new Map<number, TabNote[]>();
  const allNotes: TabNote[] = [];

  rawNotes.forEach((r, idx) => {
    const startSec = Number((((r.bar - 1) * 16 + r.step) * STEP_SEC).toFixed(4));
    const endSec = Number((startSec + r.dur * STEP_SEC * 0.92).toFixed(4));
    const note: TabNote = {
      id: `demo-${level}-${idx}`,
      string_index: r.sIdx,
      string_name: STRING_NAMES[r.sIdx] ?? "E",
      fret: r.fret,
      midi: r.midi,
      note_name: r.noteName,
      measure: r.bar,
      step_in_measure: r.step,
      duration_steps: r.dur,
      start_sec: startSec,
      end_sec: endSec,
      velocity: r.vel,
      octave_adjusted: false,
    };
    const arr = byBar.get(r.bar) ?? [];
    arr.push(note);
    byBar.set(r.bar, arr);
    allNotes.push(note);
  });

  const measures: TabMeasure[] = [];
  for (let b = 1; b <= totalBars; b += 1) {
    measures.push({
      measure: b,
      start_sec: Number(((b - 1) * BAR_SEC).toFixed(4)),
      end_sec: Number((b * BAR_SEC).toFixed(4)),
      notes: byBar.get(b) ?? [],
    });
  }

  return { measures, allNotes };
}

// Original: E minor funk-rock groove (16th-note syncopation, frets 0-7)
const ORIGINAL_PATTERN: RawDemoNote[] = [
  // Bar 1: E root groove
  { bar: 1, step: 0, dur: 3, sIdx: 0, fret: 0, midi: 28, noteName: "E1", vel: 0.95 },
  { bar: 1, step: 3, dur: 2, sIdx: 0, fret: 0, midi: 28, noteName: "E1", vel: 0.72 },
  { bar: 1, step: 6, dur: 2, sIdx: 0, fret: 3, midi: 31, noteName: "G1", vel: 0.85 },
  { bar: 1, step: 8, dur: 2, sIdx: 1, fret: 2, midi: 35, noteName: "B1", vel: 0.88 },
  { bar: 1, step: 11, dur: 2, sIdx: 2, fret: 2, midi: 40, noteName: "E2", vel: 0.84 },
  { bar: 1, step: 14, dur: 2, sIdx: 2, fret: 0, midi: 38, noteName: "D2", vel: 0.78 },
  // Bar 2: C - D turnaround
  { bar: 2, step: 0, dur: 4, sIdx: 1, fret: 3, midi: 36, noteName: "C2", vel: 0.94 },
  { bar: 2, step: 6, dur: 2, sIdx: 1, fret: 3, midi: 36, noteName: "C2", vel: 0.80 },
  { bar: 2, step: 8, dur: 3, sIdx: 1, fret: 5, midi: 38, noteName: "D2", vel: 0.90 },
  { bar: 2, step: 12, dur: 2, sIdx: 1, fret: 5, midi: 38, noteName: "D2", vel: 0.82 },
  { bar: 2, step: 14, dur: 2, sIdx: 0, fret: 3, midi: 31, noteName: "G1", vel: 0.76 },
  // Bar 3: E octave + pentatonic fill
  { bar: 3, step: 0, dur: 3, sIdx: 0, fret: 0, midi: 28, noteName: "E1", vel: 0.96 },
  { bar: 3, step: 4, dur: 2, sIdx: 2, fret: 2, midi: 40, noteName: "E2", vel: 0.86 },
  { bar: 3, step: 6, dur: 2, sIdx: 2, fret: 0, midi: 38, noteName: "D2", vel: 0.82 },
  { bar: 3, step: 8, dur: 2, sIdx: 1, fret: 2, midi: 35, noteName: "B1", vel: 0.88 },
  { bar: 3, step: 10, dur: 2, sIdx: 1, fret: 0, midi: 33, noteName: "A1", vel: 0.80 },
  { bar: 3, step: 12, dur: 2, sIdx: 0, fret: 3, midi: 31, noteName: "G1", vel: 0.85 },
  { bar: 3, step: 15, dur: 1, sIdx: 0, fret: 2, midi: 30, noteName: "F#1", vel: 0.72 },
  // Bar 4: B7 dominant lift
  { bar: 4, step: 0, dur: 4, sIdx: 1, fret: 2, midi: 35, noteName: "B1", vel: 0.92 },
  { bar: 4, step: 6, dur: 2, sIdx: 2, fret: 1, midi: 39, noteName: "D#2", vel: 0.82 },
  { bar: 4, step: 8, dur: 3, sIdx: 2, fret: 4, midi: 42, noteName: "F#2", vel: 0.88 },
  { bar: 4, step: 12, dur: 2, sIdx: 1, fret: 2, midi: 35, noteName: "B1", vel: 0.84 },
  { bar: 4, step: 14, dur: 2, sIdx: 0, fret: 3, midi: 31, noteName: "G1", vel: 0.79 },
  // Bar 5: Repeat motif
  { bar: 5, step: 0, dur: 3, sIdx: 0, fret: 0, midi: 28, noteName: "E1", vel: 0.95 },
  { bar: 5, step: 3, dur: 2, sIdx: 0, fret: 0, midi: 28, noteName: "E1", vel: 0.75 },
  { bar: 5, step: 6, dur: 2, sIdx: 0, fret: 3, midi: 31, noteName: "G1", vel: 0.86 },
  { bar: 5, step: 8, dur: 2, sIdx: 1, fret: 5, midi: 38, noteName: "D2", vel: 0.89 },
  { bar: 5, step: 10, dur: 2, sIdx: 1, fret: 7, midi: 40, noteName: "E2", vel: 0.90 },
  { bar: 5, step: 14, dur: 2, sIdx: 1, fret: 5, midi: 38, noteName: "D2", vel: 0.80 },
  // Bar 6: G - A climb
  { bar: 6, step: 0, dur: 4, sIdx: 0, fret: 3, midi: 31, noteName: "G1", vel: 0.93 },
  { bar: 6, step: 6, dur: 2, sIdx: 0, fret: 3, midi: 31, noteName: "G1", vel: 0.80 },
  { bar: 6, step: 8, dur: 3, sIdx: 1, fret: 0, midi: 33, noteName: "A1", vel: 0.91 },
  { bar: 6, step: 12, dur: 2, sIdx: 1, fret: 2, midi: 35, noteName: "B1", vel: 0.84 },
  { bar: 6, step: 14, dur: 2, sIdx: 1, fret: 3, midi: 36, noteName: "C2", vel: 0.82 },
  // Bar 7: C - D drive
  { bar: 7, step: 0, dur: 3, sIdx: 1, fret: 3, midi: 36, noteName: "C2", vel: 0.93 },
  { bar: 7, step: 4, dur: 2, sIdx: 1, fret: 3, midi: 36, noteName: "C2", vel: 0.82 },
  { bar: 7, step: 8, dur: 3, sIdx: 1, fret: 5, midi: 38, noteName: "D2", vel: 0.94 },
  { bar: 7, step: 12, dur: 2, sIdx: 2, fret: 0, midi: 38, noteName: "D2", vel: 0.85 },
  { bar: 7, step: 14, dur: 2, sIdx: 1, fret: 2, midi: 35, noteName: "B1", vel: 0.82 },
  // Bar 8: Em resolve + pick-up
  { bar: 8, step: 0, dur: 6, sIdx: 0, fret: 0, midi: 28, noteName: "E1", vel: 0.97 },
  { bar: 8, step: 8, dur: 2, sIdx: 0, fret: 3, midi: 31, noteName: "G1", vel: 0.86 },
  { bar: 8, step: 10, dur: 2, sIdx: 1, fret: 0, midi: 33, noteName: "A1", vel: 0.84 },
  { bar: 8, step: 12, dur: 4, sIdx: 1, fret: 2, midi: 35, noteName: "B1", vel: 0.90 },
];

// Intermediate: clean 8th-note groove (frets 0-5)
const INTERMEDIATE_PATTERN: RawDemoNote[] = [
  { bar: 1, step: 0, dur: 4, sIdx: 0, fret: 0, midi: 28, noteName: "E1", vel: 0.95 },
  { bar: 1, step: 6, dur: 2, sIdx: 0, fret: 3, midi: 31, noteName: "G1", vel: 0.85 },
  { bar: 1, step: 8, dur: 4, sIdx: 1, fret: 2, midi: 35, noteName: "B1", vel: 0.88 },
  { bar: 1, step: 14, dur: 2, sIdx: 2, fret: 0, midi: 38, noteName: "D2", vel: 0.78 },
  { bar: 2, step: 0, dur: 6, sIdx: 1, fret: 3, midi: 36, noteName: "C2", vel: 0.94 },
  { bar: 2, step: 8, dur: 4, sIdx: 1, fret: 5, midi: 38, noteName: "D2", vel: 0.90 },
  { bar: 2, step: 14, dur: 2, sIdx: 0, fret: 3, midi: 31, noteName: "G1", vel: 0.76 },
  { bar: 3, step: 0, dur: 4, sIdx: 0, fret: 0, midi: 28, noteName: "E1", vel: 0.96 },
  { bar: 3, step: 4, dur: 4, sIdx: 2, fret: 2, midi: 40, noteName: "E2", vel: 0.86 },
  { bar: 3, step: 8, dur: 4, sIdx: 1, fret: 2, midi: 35, noteName: "B1", vel: 0.88 },
  { bar: 3, step: 12, dur: 4, sIdx: 0, fret: 3, midi: 31, noteName: "G1", vel: 0.85 },
  { bar: 4, step: 0, dur: 6, sIdx: 1, fret: 2, midi: 35, noteName: "B1", vel: 0.92 },
  { bar: 4, step: 8, dur: 4, sIdx: 2, fret: 4, midi: 42, noteName: "F#2", vel: 0.88 },
  { bar: 4, step: 12, dur: 4, sIdx: 1, fret: 2, midi: 35, noteName: "B1", vel: 0.84 },
  { bar: 5, step: 0, dur: 4, sIdx: 0, fret: 0, midi: 28, noteName: "E1", vel: 0.95 },
  { bar: 5, step: 6, dur: 2, sIdx: 0, fret: 3, midi: 31, noteName: "G1", vel: 0.86 },
  { bar: 5, step: 8, dur: 4, sIdx: 1, fret: 5, midi: 38, noteName: "D2", vel: 0.89 },
  { bar: 5, step: 12, dur: 4, sIdx: 2, fret: 2, midi: 40, noteName: "E2", vel: 0.88 },
  { bar: 6, step: 0, dur: 6, sIdx: 0, fret: 3, midi: 31, noteName: "G1", vel: 0.93 },
  { bar: 6, step: 8, dur: 4, sIdx: 1, fret: 0, midi: 33, noteName: "A1", vel: 0.91 },
  { bar: 6, step: 12, dur: 4, sIdx: 1, fret: 2, midi: 35, noteName: "B1", vel: 0.84 },
  { bar: 7, step: 0, dur: 6, sIdx: 1, fret: 3, midi: 36, noteName: "C2", vel: 0.93 },
  { bar: 7, step: 8, dur: 4, sIdx: 1, fret: 5, midi: 38, noteName: "D2", vel: 0.94 },
  { bar: 7, step: 14, dur: 2, sIdx: 1, fret: 2, midi: 35, noteName: "B1", vel: 0.82 },
  { bar: 8, step: 0, dur: 8, sIdx: 0, fret: 0, midi: 28, noteName: "E1", vel: 0.97 },
  { bar: 8, step: 8, dur: 4, sIdx: 0, fret: 3, midi: 31, noteName: "G1", vel: 0.86 },
  { bar: 8, step: 12, dur: 4, sIdx: 1, fret: 2, midi: 35, noteName: "B1", vel: 0.90 },
];

// Beginner: Quarter-note root anchors, open strings & frets 0-5
const BEGINNER_PATTERN: RawDemoNote[] = [
  { bar: 1, step: 0, dur: 8, sIdx: 0, fret: 0, midi: 28, noteName: "E1", vel: 0.95 },
  { bar: 1, step: 8, dur: 8, sIdx: 1, fret: 2, midi: 35, noteName: "B1", vel: 0.88 },
  { bar: 2, step: 0, dur: 8, sIdx: 1, fret: 3, midi: 36, noteName: "C2", vel: 0.94 },
  { bar: 2, step: 8, dur: 8, sIdx: 2, fret: 0, midi: 38, noteName: "D2", vel: 0.90 },
  { bar: 3, step: 0, dur: 8, sIdx: 0, fret: 0, midi: 28, noteName: "E1", vel: 0.96 },
  { bar: 3, step: 8, dur: 8, sIdx: 0, fret: 3, midi: 31, noteName: "G1", vel: 0.85 },
  { bar: 4, step: 0, dur: 16, sIdx: 1, fret: 2, midi: 35, noteName: "B1", vel: 0.92 },
  { bar: 5, step: 0, dur: 8, sIdx: 0, fret: 0, midi: 28, noteName: "E1", vel: 0.95 },
  { bar: 5, step: 8, dur: 8, sIdx: 2, fret: 0, midi: 38, noteName: "D2", vel: 0.89 },
  { bar: 6, step: 0, dur: 8, sIdx: 0, fret: 3, midi: 31, noteName: "G1", vel: 0.93 },
  { bar: 6, step: 8, dur: 8, sIdx: 1, fret: 0, midi: 33, noteName: "A1", vel: 0.91 },
  { bar: 7, step: 0, dur: 8, sIdx: 1, fret: 3, midi: 36, noteName: "C2", vel: 0.93 },
  { bar: 7, step: 8, dur: 8, sIdx: 2, fret: 0, midi: 38, noteName: "D2", vel: 0.94 },
  { bar: 8, step: 0, dur: 8, sIdx: 0, fret: 0, midi: 28, noteName: "E1", vel: 0.97 },
  { bar: 8, step: 8, dur: 8, sIdx: 1, fret: 2, midi: 35, noteName: "B1", vel: 0.90 },
];

export function createDemoJobStatus(): JobStatus {
  const title = "Midnight Pocket (Interactive Demo)";
  const tuningNotes = ["E", "A", "D", "G"];
  const beg = buildMeasures("beginner", BEGINNER_PATTERN);
  const inter = buildMeasures("intermediate", INTERMEDIATE_PATTERN);
  const orig = buildMeasures("original", ORIGINAL_PATTERN);

  const fretted = (notes: TabNote[]) => notes.map((n) => n.fret);

  return {
    job_id: DEMO_JOB_ID,
    status: "done",
    stage: "done",
    progress: 1,
    message: "Interactive demo ready",
    error: null,
    result: {
      job_id: DEMO_JOB_ID,
      title,
      duration_sec: Number((8 * BAR_SEC).toFixed(2)),
      bpm: BPM,
      time_signature: "4/4",
      detected_key: "E minor",
      tuning: "standard_4",
      tuning_notes: tuningNotes,
      separation_used: false,
      separation_quality: "fast",
      has_no_bass_stem: false,
      timings: {},
      confidence: {
        overall: 94,
        label: "High",
        pitch: 96,
        rhythm: 93,
        stem_clarity: 92,
      },
      arrangements: {
        beginner: {
          level: "beginner",
          label: "Beginner",
          description: "Main beats & root anchors, optimized for open strings and frets 0–5.",
          grid_resolution: 4,
          note_count: beg.allNotes.length,
          min_fret: Math.min(...fretted(beg.allNotes)),
          max_fret: Math.max(...fretted(beg.allNotes)),
          measures: beg.measures,
          ascii_tab: formatAsciiTab({
            measures: beg.measures,
            tuningNotes,
            bpm: BPM,
            title,
            levelLabel: "Beginner",
          }),
        },
        intermediate: {
          level: "intermediate",
          label: "Intermediate",
          description: "Core 8th-note groove & passing tones with comfortable hand shifts.",
          grid_resolution: 8,
          note_count: inter.allNotes.length,
          min_fret: Math.min(...fretted(inter.allNotes)),
          max_fret: Math.max(...fretted(inter.allNotes)),
          measures: inter.measures,
          ascii_tab: formatAsciiTab({
            measures: inter.measures,
            tuningNotes,
            bpm: BPM,
            title,
            levelLabel: "Intermediate",
          }),
        },
        original: {
          level: "original",
          label: "Original",
          description: "Full 16th-note rhythmic fidelity across the fretboard.",
          grid_resolution: 16,
          note_count: orig.allNotes.length,
          min_fret: Math.min(...fretted(orig.allNotes)),
          max_fret: Math.max(...fretted(orig.allNotes)),
          measures: orig.measures,
          ascii_tab: formatAsciiTab({
            measures: orig.measures,
            tuningNotes,
            bpm: BPM,
            title,
            levelLabel: "Original",
          }),
        },
      },
    },
  };
}
