import React from "react";

interface HardwareToggleProps {
  leftLabel: React.ReactNode;
  rightLabel: React.ReactNode;
  checked: boolean;
  onChange: (checked: boolean) => void;
  ariaLabel: string;
  title?: string;
}

export const HardwareToggle: React.FC<HardwareToggleProps> = ({
  leftLabel,
  rightLabel,
  checked,
  onChange,
  ariaLabel,
  title,
}) => {
  return (
    <div className="hw-toggle-pair" title={title}>
      <button
        type="button"
        className={`hw-toggle-lbl ${!checked ? "is-selected" : ""}`}
        onClick={() => onChange(false)}
      >
        {leftLabel}
      </button>
      <button
        type="button"
        role="switch"
        aria-checked={checked}
        aria-label={ariaLabel}
        className={`slide-sw ${checked ? "is-right" : ""}`}
        onClick={() => onChange(!checked)}
      >
        <span className="slide-thumb" aria-hidden="true">
          <i />
          <i />
          <i />
        </span>
      </button>
      <button
        type="button"
        className={`hw-toggle-lbl ${checked ? "is-selected" : ""}`}
        onClick={() => onChange(true)}
      >
        {rightLabel}
      </button>
    </div>
  );
};
