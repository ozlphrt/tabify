import React from "react";
import { TUNING_OPTIONS, TuningId } from "../api/client";

interface FretboardMiniProps {
  tuning: TuningId;
  activeStringIndex: number | null;
  activeFret: number | null;
  activeNoteName?: string | null;
}

const FRET_MARKERS = new Set([3, 5, 7, 9, 12, 15]);
const FRET_COUNT = 15;

export const FretboardMini: React.FC<FretboardMiniProps> = ({
  tuning,
  activeStringIndex,
  activeFret,
  activeNoteName,
}) => {
  const tuningDef = TUNING_OPTIONS.find((t) => t.id === tuning) ?? TUNING_OPTIONS[0];
  const stringOrder = [3, 2, 1, 0];

  return (
    <div className="neck-strip">
      <div className="neck-header">
        <span className="neck-title">Fretboard</span>
        <span className="neck-readout">
          {activeStringIndex !== null && activeFret !== null
            ? `${tuningDef.strings[activeStringIndex]?.name ?? ""} string · Fret ${activeFret}${
                activeNoteName ? ` · ${activeNoteName}` : ""
              }`
            : "Click or play any note"}
        </span>
      </div>

      <div className="neck-board" role="img" aria-label="4-string bass fretboard">
        {stringOrder.map((sIdx) => {
          const sInfo = tuningDef.strings[sIdx];
          const thickness = 1.4 + (3 - sIdx) * 0.65;
          return (
            <div key={sIdx} className="neck-row">
              <div
                className={`neck-cell nut-cell ${
                  activeStringIndex === sIdx && activeFret === 0 ? "is-active" : ""
                }`}
              >
                <span className="neck-string-label">{sInfo.name}</span>
                {activeStringIndex === sIdx && activeFret === 0 && (
                  <span className="neck-dot">0</span>
                )}
              </div>

              {Array.from({ length: FRET_COUNT }, (_, idx) => {
                const fret = idx + 1;
                const isActive = activeStringIndex === sIdx && activeFret === fret;
                return (
                  <div
                    key={fret}
                    className={`neck-cell ${isActive ? "is-active" : ""} ${
                      sIdx === 1 && FRET_MARKERS.has(fret) ? "has-inlay" : ""
                    }`}
                  >
                    <div
                      className="neck-wire"
                      style={{ height: `${thickness}px` }}
                    />
                    {isActive && <span className="neck-dot">{fret}</span>}
                  </div>
                );
              })}
            </div>
          );
        })}

        <div className="neck-fret-numbers">
          <div className="neck-fret-num nut-num">0</div>
          {Array.from({ length: FRET_COUNT }, (_, idx) => {
            const fret = idx + 1;
            return (
              <div
                key={fret}
                className={`neck-fret-num ${FRET_MARKERS.has(fret) ? "is-marker" : ""}`}
              >
                {FRET_MARKERS.has(fret) || fret === 1 ? fret : ""}
              </div>
            );
          })}
        </div>
      </div>
    </div>
  );
};
