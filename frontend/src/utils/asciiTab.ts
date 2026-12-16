import { TabMeasure, TabNote } from "../api/client";

export interface FormatAsciiTabParams {
  measures: TabMeasure[];
  tuningNotes: string[];
  bpm: number;
  title: string;
  levelLabel: string;
  maxChars?: number;
  maxMeasuresPerLine?: number;
}

interface RenderedMeasure {
  segments: string[];
  barWidth: number;
  markerLabel: string;
}

/**
 * Render aligned 4-string bass ASCII tablature packed dynamically to fit `maxChars` width.
 */
export function formatAsciiTab({
  measures,
  tuningNotes,
  bpm,
  title,
  levelLabel,
  maxChars = 80,
  maxMeasuresPerLine = 4,
}: FormatAsciiTabParams): string {
  const safeBpm = Number.isFinite(bpm) && bpm > 0 ? Math.round(bpm) : 120;
  const labels = [0, 1, 2, 3].map((s) => (tuningNotes[s] ?? "").padEnd(2, " "));
  const header =
    `${title} — ${levelLabel} Bass Tab\n` +
    `Tempo: ${safeBpm} BPM | Time: 4/4 | Tuning: ${tuningNotes.join("-")}\n`;

  if (!measures || measures.length === 0) {
    const emptyLines = [3, 2, 1, 0].map((s) => `${labels[s]}|----------------|`);
    return `${header}\n${emptyLines.join("\n")}`;
  }

  const hasOddSteps = measures.some((m) =>
    m.notes.some((n) => n.step_in_measure % 2 === 1),
  );
  const stepStride = hasOddSteps ? 1 : 2;
  const steps: number[] = [];
  for (let step = 0; step < 16; step += stepStride) {
    steps.push(step);
  }

  const rendered: RenderedMeasure[] = measures.map((m) => {
    const byStep = new Map<string, TabNote>();
    for (const note of m.notes) {
      byStep.set(`${note.string_index}:${note.step_in_measure}`, note);
    }

    const mCells: string[][] = [["-"], ["-"], ["-"], ["-"]];
    let mWidth = 1;

    for (const step of steps) {
      const stepTexts = [0, 1, 2, 3].map((s) => {
        const match = byStep.get(`${s}:${step}`);
        return match ? String(match.fret) : "";
      });
      const colW = Math.max(1, ...stepTexts.map((t) => t.length));
      for (let s = 0; s < 4; s += 1) {
        mCells[s].push(stepTexts[s].padEnd(colW, "-") + "-");
      }
      mWidth += colW + 1;
    }

    return {
      segments: [0, 1, 2, 3].map((s) => mCells[s].join("") + "|"),
      barWidth: mWidth + 1,
      markerLabel: `M${m.measure}`,
    };
  });

  const prefixLen = 3; // 2-char string label + "|"
  const effectiveMax = Math.max(24, maxChars);
  const chunks: string[] = [header];

  let idx = 0;
  while (idx < rendered.length) {
    const row: RenderedMeasure[] = [];
    let lineLen = prefixLen;

    while (idx < rendered.length && row.length < maxMeasuresPerLine) {
      const next = rendered[idx];
      if (row.length > 0 && lineLen + next.barWidth > effectiveMax) {
        break;
      }
      row.push(next);
      lineLen += next.barWidth;
      idx += 1;
    }

    const markers =
      "  " + row.map((pm) => pm.markerLabel.padEnd(pm.barWidth, " ")).join("");
    chunks.push(markers.trimEnd());
    for (let s = 3; s >= 0; s -= 1) {
      chunks.push(`${labels[s]}|${row.map((pm) => pm.segments[s]).join("")}`);
    }
    chunks.push("");
  }

  return chunks.join("\n").trimEnd() + "\n";
}
