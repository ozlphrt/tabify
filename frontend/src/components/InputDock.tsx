import React, { useEffect, useRef, useState } from "react";
import {
  FileAudio,
  Link2,
  Mic,
  MonitorSpeaker,
  Radio,
  Square,
  UploadCloud,
} from "lucide-react";
import { SeparationQuality, TUNING_OPTIONS, TuningId } from "../api/client";

export type InputTab = "upload" | "url" | "record" | "live";

interface InputDockProps {
  activeTab: InputTab;
  onTabChange: (tab: InputTab) => void;
  tuning: TuningId;
  onTuningChange: (tuning: TuningId) => void;
  skipSeparation: boolean;
  onSkipSeparationChange: (skip: boolean) => void;
  separationQuality: SeparationQuality;
  onSeparationQualityChange: (q: SeparationQuality) => void;
  busy: boolean;
  onSubmitFile: (params: {
    file: Blob;
    filename: string;
    startSec: number | null;
    durationSec: number | null;
    skipSeparation: boolean;
    separationQuality: SeparationQuality;
    title?: string;
  }) => void;
  onSubmitUrl: (params: {
    url: string;
    startSec: number | null;
    durationSec: number | null;
    skipSeparation: boolean;
    separationQuality: SeparationQuality;
  }) => void;
}

export const InputDock: React.FC<InputDockProps> = ({
  activeTab,
  onTabChange,
  tuning,
  onTuningChange,
  skipSeparation,
  onSkipSeparationChange,
  separationQuality,
  onSeparationQualityChange,
  busy,
  onSubmitFile,
  onSubmitUrl,
}) => {
  const [dragOver, setDragOver] = useState(false);
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const [urlInput, setUrlInput] = useState("");

  const [recordSource, setRecordSource] = useState<"mic" | "system">("mic");
  const [recording, setRecording] = useState(false);
  const [recordSeconds, setRecordSeconds] = useState(0);
  const [recordLevel, setRecordLevel] = useState(0);
  const [recordError, setRecordError] = useState<string | null>(null);

  const recStreamRef = useRef<MediaStream | null>(null);
  const recorderRef = useRef<MediaRecorder | null>(null);
  const recChunksRef = useRef<BlobPart[]>([]);
  const recTimerRef = useRef<number | null>(null);
  const recAudioCtxRef = useRef<AudioContext | null>(null);
  const recRafRef = useRef<number | null>(null);

  const cleanupRecording = () => {
    if (recTimerRef.current !== null) {
      window.clearInterval(recTimerRef.current);
      recTimerRef.current = null;
    }
    if (recRafRef.current !== null) {
      window.cancelAnimationFrame(recRafRef.current);
      recRafRef.current = null;
    }
    if (recAudioCtxRef.current) {
      void recAudioCtxRef.current.close();
      recAudioCtxRef.current = null;
    }
    recStreamRef.current?.getTracks().forEach((t) => t.stop());
    recStreamRef.current = null;
    setRecording(false);
    setRecordLevel(0);
  };

  useEffect(() => {
    return () => {
      cleanupRecording();
    };
  }, []);

  const handleFileChosen = (file: File | undefined | null) => {
    if (!file || busy) return;
    onSubmitFile({
      file,
      filename: file.name,
      startSec: null,
      durationSec: null,
      skipSeparation,
      separationQuality,
    });
  };

  const handleUrlSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    if (!urlInput.trim() || busy) return;
    onSubmitUrl({
      url: urlInput.trim(),
      startSec: null,
      durationSec: null,
      skipSeparation,
      separationQuality,
    });
  };

  const startRecording = async () => {
    setRecordError(null);
    try {
      let stream: MediaStream;
      if (recordSource === "mic") {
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
          throw new Error("No audio track shared. Check 'Share audio' in the browser prompt.");
        }
        stream = new MediaStream(audioTracks);
      }

      recStreamRef.current = stream;
      recChunksRef.current = [];
      const mimeType = MediaRecorder.isTypeSupported("audio/webm;codecs=opus")
        ? "audio/webm;codecs=opus"
        : "audio/webm";
      const rec = new MediaRecorder(stream, { mimeType });
      recorderRef.current = rec;

      rec.ondataavailable = (e) => {
        if (e.data.size > 0) recChunksRef.current.push(e.data);
      };
      rec.onstop = () => {
        const blob = new Blob(recChunksRef.current, { type: mimeType });
        cleanupRecording();
        if (blob.size > 0) {
          onSubmitFile({
            file: blob,
            filename: "recorded-clip.webm",
            startSec: null,
            durationSec: null,
            skipSeparation,
            separationQuality,
            title: `Recorded Clip (${recordSource === "mic" ? "Mic" : "System"})`,
          });
        }
      };

      const AudioCtx =
        window.AudioContext ||
        (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext;
      const audioCtx = new AudioCtx();
      recAudioCtxRef.current = audioCtx;
      const src = audioCtx.createMediaStreamSource(stream);
      const analyser = audioCtx.createAnalyser();
      analyser.fftSize = 1024;
      src.connect(analyser);
      const buf = new Float32Array(analyser.fftSize);
      const updateMeter = () => {
        analyser.getFloatTimeDomainData(buf);
        let sum = 0;
        for (let i = 0; i < buf.length; i++) sum += buf[i] * buf[i];
        const rms = Math.sqrt(sum / buf.length);
        setRecordLevel(Math.min(100, Math.round((rms / 0.18) * 100)));
        recRafRef.current = window.requestAnimationFrame(updateMeter);
      };
      updateMeter();

      rec.start(250);
      setRecording(true);
      setRecordSeconds(0);
      recTimerRef.current = window.setInterval(() => {
        setRecordSeconds((s) => s + 1);
      }, 1000);
    } catch (err) {
      setRecordError(err instanceof Error ? err.message : "Failed to start recording.");
      cleanupRecording();
    }
  };

  const stopRecording = () => {
    if (recorderRef.current && recorderRef.current.state !== "inactive") {
      recorderRef.current.stop();
    }
  };

  return (
    <section className="rack-section">
      <div className="rack-tabs" role="tablist" aria-label="Audio input source">
        <button
          type="button"
          role="tab"
          aria-selected={activeTab === "upload"}
          className={activeTab === "upload" ? "is-active" : ""}
          onClick={() => onTabChange("upload")}
        >
          <UploadCloud size={13} /> File
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={activeTab === "url"}
          className={activeTab === "url" ? "is-active" : ""}
          onClick={() => onTabChange("url")}
        >
          <Link2 size={13} /> Link
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={activeTab === "record"}
          className={activeTab === "record" ? "is-active" : ""}
          onClick={() => onTabChange("record")}
        >
          <Mic size={13} /> Rec
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={activeTab === "live"}
          className={activeTab === "live" ? "is-active" : ""}
          onClick={() => onTabChange("live")}
        >
          <Radio size={13} /> Live
        </button>
      </div>

      <div className="rack-params">
        <label className="rack-field rack-span-2">
          <span>Tuning</span>
          <select
            value={tuning}
            onChange={(e) => onTuningChange(e.target.value as TuningId)}
            disabled={busy}
          >
            {TUNING_OPTIONS.map((opt) => (
              <option key={opt.id} value={opt.id}>
                {opt.label}
              </option>
            ))}
          </select>
        </label>

        {activeTab !== "live" && !skipSeparation && (
          <label
            className="rack-field rack-span-2"
            title="Turbo (ONNX GPU ~20s) · Fast (hdemucs_mmi ~1m) · High (htdemucs_ft bass ~1.5m) · Studio (GPU + Transformer ensemble ~2m)"
          >
            <span>Separation Quality</span>
            <select
              value={separationQuality}
              onChange={(e) => onSeparationQualityChange(e.target.value as SeparationQuality)}
              disabled={busy}
            >
              <option value="turbo">Turbo (ONNX GPU · ~20s)</option>
              <option value="fast">Fast (hdemucs_mmi · ~1m)</option>
              <option value="high">High (htdemucs_ft bass · ~1.5m)</option>
              <option value="studio">Studio (GPU + Transformer Ensemble · ~2m)</option>
            </select>
          </label>
        )}

        {activeTab !== "live" && (
          <label
            className="rack-checkbox rack-span-2"
            title="Skip stem separation if uploading a solo bass recording"
          >
            <input
              type="checkbox"
              checked={skipSeparation}
              onChange={(e) => onSkipSeparationChange(e.target.checked)}
              disabled={busy}
            />
            <span>Already isolated bass track</span>
          </label>
        )}
      </div>

      {activeTab === "upload" && (
        <div
          className={`rack-dropzone ${dragOver ? "is-drag-over" : ""} ${busy ? "is-disabled" : ""}`}
          onDragOver={(e) => {
            e.preventDefault();
            setDragOver(true);
          }}
          onDragLeave={() => setDragOver(false)}
          onDrop={(e) => {
            e.preventDefault();
            setDragOver(false);
            handleFileChosen(e.dataTransfer.files?.[0]);
          }}
          onClick={() => !busy && fileInputRef.current?.click()}
        >
          <input
            ref={fileInputRef}
            type="file"
            accept=".mp3,.wav,.m4a,.ogg,.flac,.webm,audio/*"
            hidden
            onChange={(e) => handleFileChosen(e.target.files?.[0])}
          />
          <FileAudio size={20} />
          <div>
            <strong>Drop audio file or browse</strong>
            <span>MP3, WAV, M4A, OGG, FLAC</span>
          </div>
        </div>
      )}

      {activeTab === "url" && (
        <form className="rack-url-form" onSubmit={handleUrlSubmit}>
          <input
            type="url"
            placeholder="https://youtube.com/watch?v=..."
            value={urlInput}
            onChange={(e) => setUrlInput(e.target.value)}
            disabled={busy}
            required
          />
          <button type="submit" className="hw-primary-btn" disabled={busy || !urlInput.trim()}>
            Transcribe Link
          </button>
        </form>
      )}

      {activeTab === "record" && (
        <div className="rack-record">
          <div className="hw-segmented">
            <button
              type="button"
              disabled={recording || busy}
              className={recordSource === "mic" ? "is-active" : ""}
              onClick={() => setRecordSource("mic")}
            >
              <Mic size={13} /> Mic
            </button>
            <button
              type="button"
              disabled={recording || busy}
              className={recordSource === "system" ? "is-active" : ""}
              onClick={() => setRecordSource("system")}
            >
              <MonitorSpeaker size={13} /> System
            </button>
          </div>

          {!recording ? (
            <button
              type="button"
              className="hw-primary-btn"
              disabled={busy}
              onClick={() => void startRecording()}
            >
              <Mic size={14} /> Start Recording
            </button>
          ) : (
            <button type="button" className="hw-danger-btn" onClick={stopRecording}>
              <Square size={13} /> Stop &amp; Transcribe ({recordSeconds}s)
            </button>
          )}

          <div className="hw-meter-track" aria-label="Input audio level">
            <div className="hw-meter-fill" style={{ width: `${recordLevel}%` }} />
          </div>
          {recordError && <div className="hw-error">{recordError}</div>}
        </div>
      )}

      {activeTab === "live" && (
        <p className="rack-live-note">
          Live Bass Monitor is open on the main stage. Select a track from Library or switch tabs
          above to return to sheet playback.
        </p>
      )}
    </section>
  );
};
