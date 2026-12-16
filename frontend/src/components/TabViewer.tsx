import React, { useEffect, useMemo, useRef, useState } from "react";
import { Code2, LayoutGrid } from "lucide-react";
import { SkillArrangement, SkillLevel, TabNote } from "../api/client";
import { formatAsciiTab } from "../utils/asciiTab";
import { SkillSwitcher } from "./SkillSwitcher";

interface TabViewerProps {
  arrangement: SkillArrangement;
  arrangements: Record<SkillLevel, SkillArrangement>;
  activeLevel: SkillLevel;
  onSkillLevelChange: (level: SkillLevel) => void;
  showNeck: boolean;
  onToggleNeck: () => void;
  tuningNotes: string[];
  title?: string;
  bpm: number;
  durationSec: number;
  currentTime: number;
  selectedNoteId: string | null;
  onSelectNote: (note: TabNote) => void;
}

interface MeasureWindow {
  startSec: number;
  endSec: number;
}

const MEASURES_PER_ROW = 4;

export const TabViewer: React.FC<TabViewerProps> = ({
  arrangement,
  arrangements,
  activeLevel,
  onSkillLevelChange,
  showNeck,
  onToggleNeck,
  tuningNotes,
  title = "Bassline",
  bpm,
  durationSec,
  currentTime,
  selectedNoteId,
  onSelectNote,
}) => {
  const [viewMode, setViewMode] = useState<"interactive" | "ascii">("interactive");
  const [sheetWidth, setSheetWidth] = useState<number>(0);
  const sheetRef = useRef<HTMLDivElement | null>(null);
  const activeRowRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    const el = sheetRef.current;
    if (!el) return;
    setSheetWidth(el.clientWidth);
    if (typeof ResizeObserver === "undefined") return;
    const ro = new ResizeObserver((entries) => {
      for (const entry of entries) {
        if (entry.contentRect.width > 0) {
          setSheetWidth(entry.contentRect.width);
        }
      }
    });
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  const safeBpm = Number.isFinite(bpm) && bpm >= 40 ? bpm : 120;
  const safeDuration =
    Number.isFinite(durationSec) && durationSec > 0 ? durationSec : 0;

  const measureWindows = useMemo<MeasureWindow[]>(() => {
    const measures = arrangement.measures;
    if (measures.length === 0) return [];

    const hasExactWindows = measures.every(
      (m) =>
        typeof m.start_sec === "number" &&
        typeof m.end_sec === "number" &&
        Number.isFinite(m.start_sec) &&
        Number.isFinite(m.end_sec) &&
        m.end_sec > m.start_sec,
    );
    if (hasExactWindows) {
      return measures.map((m) => ({
        startSec: m.start_sec as number,
        endSec: m.end_sec as number,
      }));
    }

    const barDur = (4 * 60) / safeBpm;

    const rawStarts: (number | null)[] = measures.map((m) => {
      if (m.notes.length === 0) return null;
      const downbeat = m.notes.find((n) => n.step_in_measure === 0);
      if (downbeat) return downbeat.start_sec;
      const estimates = m.notes
        .map((n) => n.start_sec - (n.step_in_measure / 16) * barDur)
        .sort((a, b) => a - b);
      const mid = Math.floor(estimates.length / 2);
      return estimates.length % 2 === 1
        ? estimates[mid]
        : (estimates[mid - 1] + estimates[mid]) / 2;
    });

    const knownIndices = rawStarts
      .map((val, idx) => (val !== null ? idx : -1))
      .filter((idx) => idx >= 0);

    const filledStarts: number[] = new Array(measures.length).fill(0);
    if (knownIndices.length === 0) {
      for (let i = 0; i < measures.length; i += 1) {
        filledStarts[i] = i * barDur;
      }
    } else {
      const firstKnown = knownIndices[0];
      for (let i = 0; i < firstKnown; i += 1) {
        filledStarts[i] = Math.max(
          0,
          (rawStarts[firstKnown] as number) - (firstKnown - i) * barDur,
        );
      }
      for (let k = 0; k < knownIndices.length; k += 1) {
        const idx = knownIndices[k];
        filledStarts[idx] = Math.max(0, rawStarts[idx] as number);
        if (k + 1 < knownIndices.length) {
          const nextIdx = knownIndices[k + 1];
          const startVal = rawStarts[idx] as number;
          const endVal = rawStarts[nextIdx] as number;
          const span = nextIdx - idx;
          for (let j = idx + 1; j < nextIdx; j += 1) {
            const t = (j - idx) / span;
            filledStarts[j] = Math.max(0, startVal + t * (endVal - startVal));
          }
        }
      }
      const lastKnown = knownIndices[knownIndices.length - 1];
      for (let i = lastKnown + 1; i < measures.length; i += 1) {
        filledStarts[i] =
          (rawStarts[lastKnown] as number) + (i - lastKnown) * barDur;
      }
    }

    const monotonicStarts: number[] = [];
    for (let i = 0; i < measures.length; i += 1) {
      if (i === 0) {
        monotonicStarts.push(Math.max(0, filledStarts[0]));
      } else {
        monotonicStarts.push(
          Math.max(monotonicStarts[i - 1] + 0.05, filledStarts[i]),
        );
      }
    }

    return measures.map((_, i) => {
      const startSec = monotonicStarts[i];
      const endSec =
        i < measures.length - 1
          ? monotonicStarts[i + 1]
          : Math.max(startSec + barDur, safeDuration || startSec + barDur);
      return { startSec, endSec };
    });
  }, [arrangement.measures, safeBpm, safeDuration]);

  let activeNoteId: string | null = null;
  let noteMatchedMeasureIdx = -1;
  arrangement.measures.forEach((m, idx) => {
    for (const n of m.notes) {
      if (currentTime >= n.start_sec && currentTime < n.end_sec) {
        activeNoteId = n.id;
        noteMatchedMeasureIdx = idx;
      }
    }
  });
  if (!activeNoteId) {
    arrangement.measures.forEach((m, idx) => {
      for (const n of m.notes) {
        if (currentTime >= n.start_sec && currentTime <= n.end_sec + 0.025) {
          activeNoteId = n.id;
          noteMatchedMeasureIdx = idx;
        }
      }
    });
  }

  const isPlaybackActive = currentTime > 0.001 || activeNoteId !== null;
  let activeMeasureIdx = -1;
  if (isPlaybackActive && measureWindows.length > 0) {
    activeMeasureIdx = measureWindows.findIndex(
      (w) => currentTime >= w.startSec && currentTime < w.endSec,
    );
    if (activeMeasureIdx === -1) {
      if (noteMatchedMeasureIdx >= 0) {
        activeMeasureIdx = noteMatchedMeasureIdx;
      } else if (currentTime >= measureWindows[measureWindows.length - 1].startSec) {
        activeMeasureIdx = measureWindows.length - 1;
      } else if (currentTime < measureWindows[0].startSec) {
        activeMeasureIdx = 0;
      }
    }
  }

  const activeMeasureNum =
    activeMeasureIdx >= 0 ? arrangement.measures[activeMeasureIdx].measure : null;
  const activeRowIdx =
    activeMeasureIdx >= 0 ? Math.floor(activeMeasureIdx / MEASURES_PER_ROW) : -1;

  let measureFillPct = 0;
  let playheadPct = 0;
  if (activeMeasureIdx >= 0) {
    const win = measureWindows[activeMeasureIdx];
    const span = Math.max(0.05, win.endSec - win.startSec);
    const measureFrac = Math.max(
      0,
      Math.min(1, (currentTime - win.startSec) / span),
    );
    measureFillPct = measureFrac * 100;
    playheadPct = Math.max(
      0,
      Math.min(100, ((measureFrac * 16 + 0.5) / 16) * 100),
    );
  }

  const currentBarOrdinal =
    activeMeasureIdx >= 0 ? activeMeasureIdx + 1 : arrangement.measures.length > 0 ? 1 : 0;

  useEffect(() => {
    if (viewMode === "interactive" && activeRowIdx >= 0 && activeRowRef.current) {
      activeRowRef.current.scrollIntoView({
        behavior: "smooth",
        block: "center",
      });
    }
  }, [activeRowIdx, viewMode]);

  const stringOrder = [3, 2, 1, 0];
  const rows: typeof arrangement.measures[] = [];
  for (let i = 0; i < arrangement.measures.length; i += MEASURES_PER_ROW) {
    rows.push(arrangement.measures.slice(i, i + MEASURES_PER_ROW));
  }

  const maxAsciiChars =
    sheetWidth > 0 ? Math.max(36, Math.floor((sheetWidth - 36) / 9.0)) : 76;

  const responsiveAscii = useMemo(() => {
    if (!arrangement.measures || arrangement.measures.length === 0) {
      return arrangement.ascii_tab;
    }
    return formatAsciiTab({
      measures: arrangement.measures,
      tuningNotes,
      bpm: safeBpm,
      title,
      levelLabel: arrangement.label,
      maxChars: maxAsciiChars,
    });
  }, [
    arrangement.measures,
    arrangement.label,
    arrangement.ascii_tab,
    tuningNotes,
    safeBpm,
    title,
    maxAsciiChars,
  ]);

  return (
    <div className="paper-sheet" ref={sheetRef}>
      <div className="paper-sheet-top">
        <div className="paper-sheet-bar">
          <SkillSwitcher
            arrangements={arrangements}
            activeLevel={activeLevel}
            onChange={onSkillLevelChange}
          />

          <div className="paper-sheet-status">
            <span className="sheet-progress-bar-num">
              Bar {currentBarOrdinal} / {arrangement.measures.length}
            </span>
            <span className="mono-count">{arrangement.note_count} notes</span>
          </div>

          <div className="paper-sheet-actions">
            <button
              type="button"
              className={`sheet-util-btn ${showNeck ? "is-active" : ""}`}
              onClick={onToggleNeck}
              title="Show or hide bass neck diagram"
            >
              Neck
            </button>
            <div className="paper-mode-switch" role="group" aria-label="Tablature view mode">
              <button
                type="button"
                className={viewMode === "interactive" ? "is-active" : ""}
                onClick={() => setViewMode("interactive")}
              >
                <LayoutGrid size={13} /> Sheet
              </button>
              <button
                type="button"
                className={viewMode === "ascii" ? "is-active" : ""}
                onClick={() => setViewMode("ascii")}
              >
                <Code2 size={13} /> ASCII
              </button>
            </div>
          </div>
        </div>
      </div>

      {viewMode === "ascii" ? (
        <pre className="paper-ascii">{responsiveAscii}</pre>
      ) : (
        <div className="paper-staves">
          {rows.map((rowMeasures, rowIdx) => (
            <div
              key={rowIdx}
              ref={rowIdx === activeRowIdx ? activeRowRef : undefined}
              className="tab-row"
            >
              <div className="tab-string-labels" aria-hidden="true">
                <div className="measure-spacer" />
                {stringOrder.map((sIdx) => (
                  <div key={sIdx} className="tab-string-name">
                    {tuningNotes[sIdx] ?? ""}
                  </div>
                ))}
              </div>

              <div className="tab-row-measures">
                {rowMeasures.map((m) => {
                  const isActiveMeasure = activeMeasureNum === m.measure;
                  return (
                    <div
                      key={m.measure}
                      className={`tab-measure ${isActiveMeasure ? "is-playing-measure" : ""}`}
                    >
                      <div className="tab-measure-header">
                        {isActiveMeasure && (
                          <div
                            className="measure-progress-fill"
                            style={{ width: `${measureFillPct}%` }}
                            aria-hidden="true"
                          />
                        )}
                        <span className="measure-num">{m.measure}</span>
                        <div className="beat-ticks" aria-hidden="true">
                          {[0, 4, 8, 12].map((b) => (
                            <span
                              key={b}
                              className="beat-tick"
                              style={{ left: `${((b + 0.5) / 16) * 100}%` }}
                            />
                          ))}
                        </div>
                      </div>

                      <div className="tab-measure-lines">
                        {isActiveMeasure && (
                          <div
                            className="measure-playhead"
                            style={{ left: `${playheadPct}%` }}
                            aria-hidden="true"
                          />
                        )}
                        {stringOrder.map((sIdx) => {
                          const notesOnString = m.notes.filter(
                            (n) => n.string_index === sIdx,
                          );
                          return (
                            <div key={sIdx} className="tab-string-line">
                              <div className="tab-wire" />
                              {notesOnString.map((note) => {
                                const isActive =
                                  note.id === activeNoteId || note.id === selectedNoteId;
                                const leftPct = ((note.step_in_measure + 0.5) / 16) * 100;
                                return (
                                  <button
                                    key={note.id}
                                    type="button"
                                    className={`tab-note-pill ${isActive ? "is-active" : ""}`}
                                    style={{ left: `${leftPct}%` }}
                                    onClick={() => onSelectNote(note)}
                                    title={`${note.note_name} · ${note.string_name} string fret ${note.fret} (${note.start_sec.toFixed(2)}s)`}
                                  >
                                    {note.fret}
                                  </button>
                                );
                              })}
                            </div>
                          );
                        })}
                      </div>
                    </div>
                  );
                })}
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
};
