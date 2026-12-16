import React from "react";
import { SkillArrangement, SkillLevel } from "../api/client";

interface SkillSwitcherProps {
  arrangements: Record<SkillLevel, SkillArrangement>;
  activeLevel: SkillLevel;
  onChange: (level: SkillLevel) => void;
}

const LEVEL_ORDER: SkillLevel[] = ["beginner", "intermediate", "original"];

export const SkillSwitcher: React.FC<SkillSwitcherProps> = ({
  arrangements,
  activeLevel,
  onChange,
}) => {
  return (
    <div className="skill-bar" role="tablist" aria-label="Skill level arrangements">
      {LEVEL_ORDER.map((level) => {
        const arr = arrangements[level];
        const selected = activeLevel === level;
        return (
          <button
            key={level}
            type="button"
            role="tab"
            aria-selected={selected}
            className={`skill-tab ${selected ? "is-selected" : ""}`}
            onClick={() => onChange(level)}
            title={arr.description}
          >
            <span className="skill-tab-name">{arr.label}</span>
            <span className="skill-tab-meta">
              {arr.min_fret}–{arr.max_fret}f · {arr.note_count}n
            </span>
          </button>
        );
      })}
    </div>
  );
};
