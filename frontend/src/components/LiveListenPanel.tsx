import React, { useEffect, useRef, useState } from "react";
import { Mic, MonitorSpeaker, Radio, Sparkles, Square } from "lucide-react";
import { SkillLevel, TUNING_OPTIONS, TuningId } from "../api/client";
import { LivePitchReading, startLiveBassMonitor } from "../audio/livePitch";
import { FretboardMini } from "./FretboardMini";

interface LiveNoteEntry {
  id: number;
  stringIndex: number;
  fret: number;
  noteName: string;
}

interface LiveListenPanelProps {
  tuning: TuningId;
  activeLevel: SkillLevel;
  onSkillLevelChange: (level: SkillLevel) => void;
  onCaptureClip: (blob: Blob, title: string) => void;
}

const MAX_HISTORY = 24;

export const LiveListenPanel: React.FC<LiveListenPanelProps> = ({
  tuning,
  activeLevel,
  onSkillLevelChange,
  onCaptureClip,
}) => {
  const [sourceKind, setSourceKind] = useState<"mic" | "system">("mic");
  const [listening, setListening] = useState(false);
  const [capturing, setCapturing] = useState(false);
  const [captureSec, setCaptureSec] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const [reading, setReading] = useState<LivePitchReading | null>(null);
  const [history, setHistory] = useState<LiveNoteEntry[]>([]);

  const streamRef = useRef<MediaStream | null>(null);
  const monitorRef = useRef<{ stop: () => void } | null>(null);
  const recorderRef = useRef<MediaRecorder | null>(null);
  const chunksRef = useRef<BlobPart[]>([]);
  const timerRef = useRef<number | null>(null);
  const tuningRef = useRef(tuning);
  const levelRef = useRef(activeLevel);
  const lastPushRef = useRef<{ midi: number; at: number } | null>(null);
  const nextIdRef = useRef(1);

  tuningRef.current = tuning;
  levelRef.current = activeLevel;

  const stopAll = () => {
    if (recorderRef.current && recorderRef.current.state !== "inactive") {
      recorderRef.current.stop();
    }
    recorderRef.current = null;
    if (timerRef.current !== null) {
      window.clearInterval(timerRef.current);
      timerRef.current = null;
    }
    monitorRef.current?.stop();
    monitorRef.current = null;
    streamRef.current?.getTracks().forEach((t) => t.stop());
    streamRef.current = null;
    setListening(false);
    setCapturing(false);
    setCaptureSec(0);
  };

  useEffect(() => {
    return () => {
      monitorRef.current?.stop();
      streamRef.current?.getTracks().forEach((t) => t.stop());
      if (timerRef.current !== null) window.clearInterval(timerRef.current);
    };
  }, []);

  const startListening = async () => {
    setError(null);
    try {
      let stream: MediaStream;
      if (sourceKind === "mic") {
        stream = await navigator.mediaDevices.getUserMedia({
          audio: {
            echoCancellation: false,
            noiseSuppression: false,
            autoGainControl: false,
          },
        });
      } else {
        const displayStream = await navigator.mediaDevices.getDisplayMedia({
          audio: true,
          video: true,
        });
        displayStream.getVideoTracks().forEach((vt) => vt.stop());
        const audioTracks = displayStream.getAudioTracks();
        if (audioTracks.length === 0) {
          throw new Error(
            "No audio track was shared. Enable 'Share audio' in the browser prompt.",
          );
        }
        stream = new MediaStream(audioTracks);
      }

      streamRef.current = stream;
      setListening(true);
      setHistory([]);
      lastPushRef.current = null;

      monitorRef.current = startLiveBassMonitor({
        stream,
        getTuning: () => tuningRef.current,
        getSkillLevel: () => levelRef.current,
        onReading: (r) => {
          setReading(r);
          if (
            r.midi !== null &&
            r.stringIndex !== null &&
            r.fret !== null &&
            r.noteName !== null
          ) {
            const now = performance.now();
            const prev = lastPushRef.current;
            if (!prev || prev.midi !== r.midi || now - prev.at > 480) {
              lastPushRef.current = { midi: r.midi, at: now };
              const entry: LiveNoteEntry = {
                id: nextIdRef.current++,
                stringIndex: r.stringIndex,
                fret: r.fret,
                noteName: r.noteName,
              };
              setHistory((old) => [...old.slice(-(MAX_HISTORY - 1)), entry]);
            }
          }
        },
      });
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not access audio input.");
      stopAll();
    }
  };

  const toggleCapture = () => {
    const stream = streamRef.current;
    if (!stream) return;

    if (capturing && recorderRef.current) {
      recorderRef.current.stop();
      return;
    }

    chunksRef.current = [];
    const mimeType = MediaRecorder.isTypeSupported("audio/webm;codecs=opus")
      ? "audio/webm;codecs=opus"
      : "audio/webm";
    const rec = new MediaRecorder(stream, { mimeType });
    recorderRef.current = rec;
    rec.ondataavailable = (e) => {
      if (e.data.size > 0) chunksRef.current.push(e.data);
    };
    rec.onstop = () => {
      if (timerRef.current !== null) {
        window.clearInterval(timerRef.current);
        timerRef.current = null;
      }
      setCapturing(false);
      setCaptureSec(0);
      const blob = new Blob(chunksRef.current, { type: mimeType });
      if (blob.size > 0) {
        stopAll();
        onCaptureClip(blob, `Live Capture (${sourceKind === "mic" ? "Mic" : "System"})`);
      }
    };
    rec.start(250);
    setCapturing(true);
    setCaptureSec(0);
    timerRef.current = window.setInterval(() => {
      setCaptureSec((s) => s + 1);
    }, 1000);
  };

  const tuningDef = TUNING_OPTIONS.find((t) => t.id === tuning) ?? TUNING_OPTIONS[0];
  const levelPct = Math.min(100, Math.round(((reading?.rms ?? 0) / 0.15) * 100));

  return (
    <div className="live-panel">
      <div className="live-controls-row">
        <div className="paper-mode-switch">
          <button
            type="button"
            disabled={listening}
            className={sourceKind === "mic" ? "is-active" : ""}
            onClick={() => setSourceKind("mic")}
          >
            <Mic size={14} /> Microphone
          </button>
          <button
            type="button"
            disabled={listening}
            className={sourceKind === "system" ? "is-active" : ""}
            onClick={() => setSourceKind("system")}
          >
            <MonitorSpeaker size={14} /> System / Tab Audio
          </button>
        </div>

        <div className="paper-mode-switch" title="Live fret preference">
          {(["beginner", "intermediate", "original"] as SkillLevel[]).map((lvl) => (
            <button
              key={lvl}
              type="button"
              className={activeLevel === lvl ? "is-active" : ""}
              onClick={() => onSkillLevelChange(lvl)}
            >
              {lvl[0].toUpperCase() + lvl.slice(1)}
            </button>
          ))}
        </div>

        <div className="live-action-btns">
          {!listening ? (
            <button
              type="button"
              className="hw-primary-btn"
              onClick={() => void startListening()}
            >
              <Radio size={15} /> Start Live Listen
            </button>
          ) : (
            <>
              <button
                type="button"
                className={capturing ? "hw-danger-btn" : "hw-primary-btn"}
                onClick={toggleCapture}
              >
                <Sparkles size={15} />
                {capturing
                  ? `Finish & Transcribe (${captureSec}s)`
                  : "Capture & Deep-Transcribe"}
              </button>
              <button type="button" className="sheet-util-btn" onClick={stopAll}>
                <Square size={14} /> Stop
              </button>
            </>
          )}
        </div>
      </div>

      <p className="live-hint">
        Live Listen detects dominant monophonic bass notes in real time (best on clean bass or
        isolated tracks). For full songs with drums and vocals, click{" "}
        <strong>Capture &amp; Deep-Transcribe</strong> to run stem separation + 3-level tabs.
      </p>

      {error && <div className="hw-error">{error}</div>}

      <div className="live-readout-grid">
        <div className="live-note-card">
          <span className="live-note-label">Detected Note</span>
          <div className="live-note-big">{reading?.noteName ?? "—"}</div>
          <div className="live-note-sub">
            {reading?.stringName !== null && reading?.fret !== null && reading?.stringName
              ? `${reading.stringName} string · Fret ${reading.fret} (${reading.freqHz?.toFixed(1)} Hz)`
              : listening
                ? "Listening for bass frequencies (36–395 Hz)..."
                : "Press Start Live Listen"}
          </div>
          <div className="meter-track" aria-hidden="true">
            <div className="meter-fill" style={{ width: `${levelPct}%` }} />
          </div>
        </div>

        <div className="live-scroll-tab">
          <div className="live-scroll-title">Live Scrolling Bass Tab</div>
          <div className="live-scroll-lines">
            {[3, 2, 1, 0].map((sIdx) => (
              <div key={sIdx} className="live-scroll-row">
                <span className="live-str-name">{tuningDef.strings[sIdx].name}</span>
                <div className="live-str-track">
                  {history.map((entry) => (
                    <span
                      key={entry.id}
                      className={`live-step-cell ${
                        entry.stringIndex === sIdx ? "has-note" : ""
                      }`}
                    >
                      {entry.stringIndex === sIdx ? entry.fret : "—"}
                    </span>
                  ))}
                </div>
              </div>
            ))}
          </div>
        </div>
      </div>

      <FretboardMini
        tuning={tuning}
        activeStringIndex={reading?.stringIndex ?? null}
        activeFret={reading?.fret ?? null}
        activeNoteName={reading?.noteName ?? null}
      />
    </div>
  );
};
