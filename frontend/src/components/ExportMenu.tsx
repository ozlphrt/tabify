import React, { useEffect, useRef, useState } from "react";
import { Check, ChevronDown, Copy, Download, FileCode2, Music } from "lucide-react";

interface ExportMenuProps {
  onCopyAscii: () => Promise<boolean> | boolean;
  musicXmlUrl?: string | null;
  noBassUrl?: string | null;
  noBassFilename?: string;
}

export const ExportMenu: React.FC<ExportMenuProps> = ({
  onCopyAscii,
  musicXmlUrl,
  noBassUrl,
  noBassFilename = "backing-no-bass.wav",
}) => {
  const [open, setOpen] = useState(false);
  const [copied, setCopied] = useState(false);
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

  const handleCopy = async () => {
    const ok = await onCopyAscii();
    if (ok) {
      setCopied(true);
      window.setTimeout(() => {
        setCopied(false);
        setOpen(false);
      }, 900);
    }
  };

  return (
    <div className="export-menu-wrap" ref={wrapRef}>
      <button
        type="button"
        className={`sheet-util-btn ${open ? "is-active" : ""}`}
        aria-haspopup="menu"
        aria-expanded={open}
        onClick={() => setOpen((v) => !v)}
        title="Export ASCII tab, MusicXML score, or Backing WAV"
      >
        <Download size={13} />
        <span>Export</span>
        <ChevronDown
          size={13}
          className={`library-chevron ${open ? "is-open" : ""}`}
        />
      </button>

      {open && (
        <div className="export-dropdown" role="menu" aria-label="Export bass tab">
          <button
            type="button"
            role="menuitem"
            className="export-dropdown-item"
            onClick={() => void handleCopy()}
          >
            {copied ? <Check size={14} /> : <Copy size={14} />}
            <span className="export-item-body">
              <strong>{copied ? "Copied to clipboard" : "Copy ASCII Tab"}</strong>
              <small>Plain-text bass tablature</small>
            </span>
          </button>

          {musicXmlUrl && (
            <a
              role="menuitem"
              className="export-dropdown-item"
              href={musicXmlUrl}
              download
              onClick={() => setOpen(false)}
            >
              <FileCode2 size={14} />
              <span className="export-item-body">
                <strong>Download MusicXML</strong>
                <small>Open in Guitar Pro, MuseScore, TuxGuitar</small>
              </span>
            </a>
          )}

          {noBassUrl && (
            <a
              role="menuitem"
              className="export-dropdown-item"
              href={noBassUrl}
              download={noBassFilename}
              onClick={() => setOpen(false)}
            >
              <Music size={14} />
              <span className="export-item-body">
                <strong>Download Backing Track</strong>
                <small>Mix without bass for play-along</small>
              </span>
            </a>
          )}
        </div>
      )}
    </div>
  );
};
