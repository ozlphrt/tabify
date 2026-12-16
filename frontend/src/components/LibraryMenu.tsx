import React, { useEffect, useRef, useState } from "react";
import { ChevronDown, ListMusic } from "lucide-react";
import { JobSummary, SeparationQuality } from "../api/client";

interface LibraryMenuProps {
  jobs: JobSummary[];
  activeJobId: string | null;
  onSelectJob: (jobId: string) => void;
}

function qualityShortLabel(q?: SeparationQuality | string): string {
  if (q === "turbo") return "Turbo";
  if (q === "high") return "High";
  if (q === "studio") return "Studio";
  return "Fast";
}

export const LibraryMenu: React.FC<LibraryMenuProps> = ({
  jobs,
  activeJobId,
  onSelectJob,
}) => {
  const [open, setOpen] = useState(false);
  const wrapRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (!open) return;
    const handleMouseDown = (e: MouseEvent) => {
      if (wrapRef.current && !wrapRef.current.contains(e.target as Node)) {
        setOpen(false);
      }
    };
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") setOpen(false);
    };
    window.addEventListener("mousedown", handleMouseDown);
    window.addEventListener("keydown", handleKeyDown);
    return () => {
      window.removeEventListener("mousedown", handleMouseDown);
      window.removeEventListener("keydown", handleKeyDown);
    };
  }, [open]);

  return (
    <div className="library-menu-wrap" ref={wrapRef}>
      <button
        type="button"
        className={`sheet-util-btn ${open ? "is-active" : ""}`}
        aria-haspopup="menu"
        aria-expanded={open}
        onClick={() => setOpen((v) => !v)}
        title="Open processed tracks library"
      >
        <ListMusic size={13} />
        <span>Library</span>
        <span className="library-menu-count">{jobs.length}</span>
        <ChevronDown
          size={13}
          className={`library-chevron ${open ? "is-open" : ""}`}
        />
      </button>

      {open && (
        <div className="library-dropdown" role="menu" aria-label="Processed tracks library">
          {jobs.length === 0 ? (
            <div className="library-dropdown-empty">No tracks processed yet.</div>
          ) : (
            <ul className="library-dropdown-list">
              {jobs.map((item) => {
                const isActive = activeJobId === item.job_id;
                const isError = item.status === "error";
                return (
                  <li key={item.job_id}>
                    <button
                      type="button"
                      role="menuitem"
                      className={`library-dropdown-item ${isActive ? "is-active" : ""} ${
                        isError ? "is-error" : ""
                      }`}
                      onClick={() => {
                        onSelectJob(item.job_id);
                        setOpen(false);
                      }}
                    >
                      <span className="library-dropdown-title">{item.title}</span>
                      <span className="library-dropdown-meta">
                        {item.status === "done"
                          ? `${qualityShortLabel(item.separation_quality).toUpperCase()} · ${Math.round(
                              item.duration_sec,
                            )}s · ${Math.round(item.bpm)} BPM`
                          : item.status.toUpperCase()}
                      </span>
                    </button>
                  </li>
                );
              })}
            </ul>
          )}
        </div>
      )}
    </div>
  );
};
