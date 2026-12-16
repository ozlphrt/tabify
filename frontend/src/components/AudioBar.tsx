import React, { useEffect, useRef, useState } from "react";
import { Pause, Play, Sparkles, Speaker, Volume2 } from "lucide-react";
import { getAudioUrl, TabNote } from "../api/client";
import { BassTone, TabSynthScheduler } from "../audio/bassSynth";

type PlaybackMode = "original" | "bass" | "no_bass" | "synth";

const SPEAKER_EQ_STORAGE_KEY = "tabify_speaker_eq";

interface SpeakerEqGraph {
  ctx: AudioContext;
  source: MediaElementAudioSourceNode;
  hp1: BiquadFilterNode;
  hp2: BiquadFilterNode;
  midPeak: BiquadFilterNode;
  outputGain: GainNode;
}

interface AudioBarProps {
  jobId: string;
  durationSec: number;
  notes: TabNote[];
  hasNoBassStem: boolean;
  bassTone: BassTone;
  onBassToneChange: (tone: BassTone) => void;
  currentTime: number;
  seekRequestSec: number | null;
  onTimeUpdate: (sec: number) => void;
  synthOnly?: boolean;
}

function formatTime(sec: number): string {
  const safe = Math.max(0, Math.floor(sec));
  const m = Math.floor(safe / 60);
  const s = safe % 60;
  return `${m}:${String(s).padStart(2, "0")}`;
}

export const AudioBar: React.FC<AudioBarProps> = ({
  jobId,
  durationSec,
  notes,
  hasNoBassStem,
  bassTone,
  onBassToneChange,
  currentTime,
  seekRequestSec,
  onTimeUpdate,
  synthOnly = false,
}) => {
  const audioRef = useRef<HTMLAudioElement | null>(null);
  const schedulerRef = useRef<TabSynthScheduler | null>(null);
  const currentTimeRef = useRef(currentTime);
  currentTimeRef.current = currentTime;

  const [mode, setMode] = useState<PlaybackMode>(synthOnly ? "synth" : "original");
  const [synthOverlay, setSynthOverlay] = useState(false);
  const [speakerEq, setSpeakerEq] = useState<boolean>(() => {
    try {
      return window.localStorage.getItem(SPEAKER_EQ_STORAGE_KEY) === "1";
    } catch {
      return false;
    }
  });
  const [isPlaying, setIsPlaying] = useState(false);
  const [playbackRate, setPlaybackRate] = useState<0.75 | 1.0>(1.0);
  const [actualDuration, setActualDuration] = useState(durationSec);
  const pendingResumeRef = useRef<{ time: number; play: boolean } | null>(null);
  const eqGraphRef = useRef<SpeakerEqGraph | null>(null);

  const ensureEqGraph = (): SpeakerEqGraph | null => {
    if (eqGraphRef.current) return eqGraphRef.current;
    const el = audioRef.current;
    if (!el) return null;
    try {
      const Ctx =
        window.AudioContext ||
        (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext;
      const ctx = new Ctx();
      const source = ctx.createMediaElementSource(el);

      const hp1 = ctx.createBiquadFilter();
      hp1.type = "highpass";
      hp1.frequency.value = 105;
      hp1.Q.value = 0.707;

      const hp2 = ctx.createBiquadFilter();
      hp2.type = "highpass";
      hp2.frequency.value = 105;
      hp2.Q.value = 0.707;

      const midPeak = ctx.createBiquadFilter();
      midPeak.type = "peaking";
      midPeak.frequency.value = 320;
      midPeak.Q.value = 0.9;
      midPeak.gain.value = 4.5;

      const outputGain = ctx.createGain();
      outputGain.gain.value = 0.85;

      source.connect(hp1);
      hp1.connect(hp2);
      hp2.connect(midPeak);
      midPeak.connect(outputGain);
      outputGain.connect(ctx.destination);

      eqGraphRef.current = { ctx, source, hp1, hp2, midPeak, outputGain };
      return eqGraphRef.current;
    } catch {
      return null;
    }
  };

  const applyEqState = (enabled: boolean) => {
    if (enabled) {
      const g = ensureEqGraph();
      if (!g) return;
      if (g.ctx.state === "suspended") {
        void g.ctx.resume();
      }
      const now = g.ctx.currentTime;
      g.hp1.type = "highpass";
      g.hp1.frequency.setValueAtTime(105, now);
      g.hp1.Q.setValueAtTime(0.707, now);
      g.hp2.type = "highpass";
      g.hp2.frequency.setValueAtTime(105, now);
      g.hp2.Q.setValueAtTime(0.707, now);
      g.midPeak.gain.setValueAtTime(4.5, now);
      g.outputGain.gain.setValueAtTime(0.85, now);
    } else if (eqGraphRef.current) {
      const g = eqGraphRef.current;
      const now = g.ctx.currentTime;
      g.hp1.type = "allpass";
      g.hp2.type = "allpass";
      g.midPeak.gain.setValueAtTime(0, now);
      g.outputGain.gain.setValueAtTime(1.0, now);
    }
  };

  if (!schedulerRef.current) {
    schedulerRef.current = new TabSynthScheduler();
  }

  useEffect(() => {
    setActualDuration(durationSec);
  }, [durationSec]);

  useEffect(() => {
    schedulerRef.current?.setNotes(notes);
  }, [notes]);

  useEffect(() => {
    if (audioRef.current) {
      audioRef.current.playbackRate = playbackRate;
    }
    schedulerRef.current?.setPlaybackRate(playbackRate);
  }, [playbackRate]);

  useEffect(() => {
    schedulerRef.current?.setTone(bassTone);
  }, [bassTone]);

  useEffect(() => {
    schedulerRef.current?.stop();
    setIsPlaying(false);
    setMode(synthOnly ? "synth" : "original");
    setSynthOverlay(false);
    onTimeUpdate(0);
  }, [jobId, synthOnly, onTimeUpdate]);

  useEffect(() => {
    if (!isPlaying || mode === "synth") return;
    let rafId = 0;
    const tick = () => {
      if (audioRef.current && !audioRef.current.paused) {
        onTimeUpdate(audioRef.current.currentTime);
      }
      rafId = window.requestAnimationFrame(tick);
    };
    rafId = window.requestAnimationFrame(tick);
    return () => {
      window.cancelAnimationFrame(rafId);
    };
  }, [isPlaying, mode, onTimeUpdate]);

  useEffect(() => {
    try {
      window.localStorage.setItem(SPEAKER_EQ_STORAGE_KEY, speakerEq ? "1" : "0");
    } catch {
      // Ignore storage failures
    }
    applyEqState(speakerEq);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [speakerEq]);

  useEffect(() => {
    return () => {
      schedulerRef.current?.stop();
      const g = eqGraphRef.current;
      if (g) {
        try {
          g.source.disconnect();
        } catch {
          // Ignore disconnect cleanup error
        }
        void g.ctx.close();
        eqGraphRef.current = null;
      }
    };
  }, []);

  useEffect(() => {
    if (seekRequestSec === null) return;
    if (mode === "synth") {
      schedulerRef.current?.seekStandalone(seekRequestSec);
      onTimeUpdate(seekRequestSec);
    } else if (audioRef.current) {
      audioRef.current.currentTime = seekRequestSec;
      onTimeUpdate(seekRequestSec);
    }
  }, [seekRequestSec, mode, onTimeUpdate]);

  useEffect(() => {
    const sched = schedulerRef.current;
    if (!sched) return;

    if (!isPlaying) {
      if (mode !== "synth") {
        sched.stop();
      }
      return;
    }

    if (mode === "synth") {
      return;
    }

    if (synthOverlay && (mode === "no_bass" || mode === "bass")) {
      sched.startSynced({
        getAudioTime: () => audioRef.current?.currentTime ?? currentTimeRef.current,
        playbackRate,
        tone: bassTone,
      });
    } else {
      sched.stop();
    }
  }, [isPlaying, mode, synthOverlay, playbackRate, bassTone]);

  const togglePlay = async () => {
    if (mode === "synth") {
      if (isPlaying) {
        schedulerRef.current?.stop();
        setIsPlaying(false);
      } else {
        const startAt = currentTime >= actualDuration - 0.05 ? 0 : currentTime;
        schedulerRef.current?.startStandalone({
          startSec: startAt,
          durationSec: actualDuration,
          playbackRate,
          tone: bassTone,
          onTimeUpdate,
          onEnded: () => setIsPlaying(false),
        });
        setIsPlaying(true);
      }
      return;
    }

    const el = audioRef.current;
    if (!el) return;
    if (el.paused) {
      if (speakerEq) {
        applyEqState(true);
      } else if (eqGraphRef.current?.ctx.state === "suspended") {
        void eqGraphRef.current.ctx.resume();
      }
      try {
        await el.play();
        setIsPlaying(true);
      } catch {
        setIsPlaying(false);
      }
    } else {
      el.pause();
      setIsPlaying(false);
    }
  };

  const switchMode = (nextMode: PlaybackMode) => {
    if (nextMode === mode) return;
    if (synthOnly && nextMode !== "synth") return;
    if (nextMode === "no_bass" && !hasNoBassStem) return;

    const wasPlaying = isPlaying;
    const atTime =
      mode === "synth"
        ? currentTime
        : (audioRef.current?.currentTime ?? currentTime);

    if (mode === "synth") {
      schedulerRef.current?.stop();
    } else if (audioRef.current) {
      audioRef.current.pause();
    }

    if (nextMode === "synth") {
      setMode("synth");
      if (wasPlaying) {
        const startAt = atTime >= actualDuration - 0.05 ? 0 : atTime;
        schedulerRef.current?.startStandalone({
          startSec: startAt,
          durationSec: actualDuration,
          playbackRate,
          tone: bassTone,
          onTimeUpdate,
          onEnded: () => setIsPlaying(false),
        });
        setIsPlaying(true);
      } else {
        setIsPlaying(false);
      }
      return;
    }

    const el = audioRef.current;
    pendingResumeRef.current = { time: atTime, play: wasPlaying };
    if (nextMode === mode && el) {
      el.currentTime = atTime;
    }
    setMode(nextMode);
  };

  const handleLoadedMetadata = () => {
    const el = audioRef.current;
    if (!el) return;
    if (Number.isFinite(el.duration) && el.duration > 0) {
      setActualDuration(el.duration);
    }
    el.playbackRate = playbackRate;
    if (pendingResumeRef.current) {
      const { time, play } = pendingResumeRef.current;
      pendingResumeRef.current = null;
      el.currentTime = Math.min(time, el.duration || time);
      onTimeUpdate(el.currentTime);
      if (play) {
        void el.play().then(() => setIsPlaying(true));
      } else {
        setIsPlaying(false);
      }
    }
  };

  const audioStem: "original" | "bass" | "no_bass" =
    mode === "synth" ? "original" : mode;
  const showOverlayToggle = mode === "no_bass" || mode === "bass";

  return (
    <div className="transport-deck">
      {!synthOnly && (
        <audio
          ref={audioRef}
          crossOrigin="anonymous"
          src={getAudioUrl(jobId, audioStem)}
          onLoadedMetadata={handleLoadedMetadata}
          onTimeUpdate={(e) => {
            if (mode !== "synth") {
              onTimeUpdate(e.currentTarget.currentTime);
            }
          }}
          onEnded={() => {
            if (mode !== "synth") {
              setIsPlaying(false);
            }
          }}
          onPause={() => {
            if (mode !== "synth" && !pendingResumeRef.current) {
              setIsPlaying(false);
            }
          }}
          onPlay={() => {
            if (mode !== "synth") {
              if (speakerEq) {
                applyEqState(true);
              } else if (eqGraphRef.current?.ctx.state === "suspended") {
                void eqGraphRef.current.ctx.resume();
              }
              setIsPlaying(true);
            }
          }}
        />
      )}

      <div className="transport-left">
        <button
          type="button"
          className="transport-play-btn"
          onClick={() => void togglePlay()}
          title={isPlaying ? "Pause" : "Play"}
        >
          {isPlaying ? <Pause size={16} /> : <Play size={16} />}
        </button>

        <div className="transport-time">
          {formatTime(currentTime)} <span className="time-dim">/ {formatTime(actualDuration)}</span>
        </div>

        <input
          type="range"
          className="transport-scrubber"
          min={0}
          max={Math.max(0.1, actualDuration)}
          step={0.05}
          value={Math.min(currentTime, actualDuration)}
          onChange={(e) => {
            const next = Number(e.target.value);
            if (mode === "synth") {
              schedulerRef.current?.seekStandalone(next);
            } else if (audioRef.current) {
              audioRef.current.currentTime = next;
            }
            onTimeUpdate(next);
          }}
          aria-label="Seek audio position"
        />
      </div>

      <div className="transport-right">
        <div className="hw-segmented" role="group" aria-label="Audio playback source">
          <button
            type="button"
            disabled={synthOnly}
            className={mode === "original" ? "is-active" : ""}
            onClick={() => switchMode("original")}
            title={synthOnly ? "Requires local backend audio stems" : "Full mix"}
          >
            <Volume2 size={13} /> Mix
          </button>
          <button
            type="button"
            disabled={synthOnly}
            className={mode === "bass" ? "is-active" : ""}
            onClick={() => switchMode("bass")}
            title={synthOnly ? "Requires local backend stems" : "Cleaned isolated bass stem"}
          >
            Bass
          </button>
          <button
            type="button"
            disabled={synthOnly || !hasNoBassStem}
            className={mode === "no_bass" ? "is-active" : ""}
            onClick={() => switchMode("no_bass")}
            title={
              synthOnly
                ? "Requires local backend stems"
                : hasNoBassStem
                  ? "Full band minus bass — play along"
                  : "Available when stem separation is enabled"
            }
          >
            No-Bass
          </button>
          <button
            type="button"
            className={mode === "synth" ? "is-active" : ""}
            onClick={() => switchMode("synth")}
            title="Sampled electric bass playing the active tab"
          >
            <Sparkles size={12} /> Tab Synth
          </button>
        </div>

        {showOverlayToggle && (
          <button
            type="button"
            className={`hw-toggle-btn ${synthOverlay ? "is-active" : ""}`}
            onClick={() => setSynthOverlay((v) => !v)}
            title="Layer the sampled electric bass over this stem"
          >
            + Synth
          </button>
        )}

        {(mode === "synth" || (showOverlayToggle && synthOverlay)) && (
          <div className="hw-segmented" role="group" aria-label="Sampled bass tone">
            <button
              type="button"
              className={bassTone === "finger" ? "is-active" : ""}
              onClick={() => onBassToneChange("finger")}
            >
              Finger
            </button>
            <button
              type="button"
              className={bassTone === "pick" ? "is-active" : ""}
              onClick={() => onBassToneChange("pick")}
            >
              Pick
            </button>
          </div>
        )}

        <button
          type="button"
          disabled={mode === "synth"}
          className={`hw-toggle-btn ${mode !== "synth" && speakerEq ? "is-active" : ""}`}
          onClick={() => setSpeakerEq((v) => !v)}
          title={
            mode === "synth"
              ? "Speaker EQ applies to Mix / Bass / No-Bass stems"
              : "Cut sub-bass (<105 Hz) & boost warm harmonics (320 Hz) for cleaner laptop/PC speakers"
          }
        >
          <Speaker size={12} /> Speaker EQ
        </button>

        <div className="hw-segmented" role="group" aria-label="Playback speed">
          <button
            type="button"
            className={playbackRate === 0.75 ? "is-active" : ""}
            onClick={() => setPlaybackRate(0.75)}
          >
            0.75×
          </button>
          <button
            type="button"
            className={playbackRate === 1.0 ? "is-active" : ""}
            onClick={() => setPlaybackRate(1.0)}
          >
            1.0×
          </button>
        </div>
      </div>
    </div>
  );
};
