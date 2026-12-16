import React, { useCallback, useEffect, useState } from "react";
import {
  Moon,
  PanelLeftClose,
  PanelLeftOpen,
  Sun,
} from "lucide-react";
import {
  cancelJob,
  checkBackendHealth,
  fetchJobStatus,
  getAudioUrl,
  getExportUrl,
  JobStatus,
  JobSummary,
  listJobs,
  SeparationQuality,
  SkillLevel,
  submitUrlForTranscription,
  TabNote,
  TUNING_OPTIONS,
  TuningId,
  uploadAudioForTranscription,
} from "./api/client";
import { BassTone, previewBassNote } from "./audio/bassSynth";
import { createDemoJobStatus, DEMO_JOB_ID } from "./data/demoTrack";
import { formatAsciiTab } from "./utils/asciiTab";
import { AudioBar } from "./components/AudioBar";
import { ExportMenu } from "./components/ExportMenu";
import { FretboardMini } from "./components/FretboardMini";
import { InputDock, InputTab } from "./components/InputDock";
import { JobProgressCard } from "./components/JobProgressCard";
import { LibraryMenu } from "./components/LibraryMenu";
import { LiveListenPanel } from "./components/LiveListenPanel";
import { TabViewer } from "./components/TabViewer";

const THEME_STORAGE_KEY = "tabify_theme";

function qualityShortLabel(q: SeparationQuality | undefined): string {
  if (q === "studio") return "Studio";
  if (q === "high") return "High";
  if (q === "turbo") return "Turbo";
  return "Fast";
}

function formatDurationShort(sec: number): string {
  const safe = Math.max(0, Math.round(sec));
  const m = Math.floor(safe / 60);
  const s = safe % 60;
  return `${m}:${String(s).padStart(2, "0")}`;
}

export const App: React.FC = () => {
  const [inputTab, setInputTab] = useState<InputTab>("upload");
  const [tuning, setTuning] = useState<TuningId>("standard_4");
  const [skipSeparation, setSkipSeparation] = useState(false);
  const [separationQuality, setSeparationQuality] = useState<SeparationQuality>("fast");
  const [activeLevel, setActiveLevel] = useState<SkillLevel>("beginner");
  const [bassTone, setBassTone] = useState<BassTone>("finger");
  const [sidebarCollapsed, setSidebarCollapsed] = useState(false);
  const [showNeck, setShowNeck] = useState(false);
  const [theme, setTheme] = useState<"dark" | "light">(() => {
    try {
      return window.localStorage.getItem(THEME_STORAGE_KEY) === "dark" ? "dark" : "light";
    } catch {
      return "light";
    }
  });

  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    try {
      window.localStorage.setItem(THEME_STORAGE_KEY, theme);
    } catch {
      // Ignore storage errors
    }
  }, [theme]);

  const [job, setJob] = useState<JobStatus | null>(null);
  const [recentJobs, setRecentJobs] = useState<JobSummary[]>([]);
  const [backendOnline, setBackendOnline] = useState<boolean | null>(null);
  const [lastPollOkAt, setLastPollOkAt] = useState<number | null>(null);
  const [pollError, setPollError] = useState<string | null>(null);
  const [submitError, setSubmitError] = useState<string | null>(null);
  const [currentTime, setCurrentTime] = useState(0);
  const [seekRequestSec, setSeekRequestSec] = useState<number | null>(null);
  const [selectedNote, setSelectedNote] = useState<TabNote | null>(null);

  const busy = job?.status === "queued" || job?.status === "running";

  const refreshRecentJobs = useCallback(async () => {
    const items = await listJobs();
    if (items.length > 0) {
      setRecentJobs(items);
    }
  }, []);

  useEffect(() => {
    let alive = true;
    const isLocalHost =
      window.location.hostname === "localhost" || window.location.hostname === "127.0.0.1";
    void checkBackendHealth().then((online) => {
      if (!alive) return;
      setBackendOnline(online);
      if (online) {
        void refreshRecentJobs();
      }
      if (!isLocalHost) {
        setJob((curr) => curr ?? createDemoJobStatus());
      }
    });
    return () => {
      alive = false;
    };
  }, [refreshRecentJobs]);

  useEffect(() => {
    if (!job || (job.status !== "queued" && job.status !== "running")) return;
    const jobId = job.job_id;
    let cancelled = false;
    const timer = window.setInterval(async () => {
      try {
        const next = await fetchJobStatus(jobId);
        if (!cancelled) {
          setJob(next);
          setLastPollOkAt(Date.now());
          setPollError(null);
          if (next.status === "done") {
            setSelectedNote(null);
            setCurrentTime(0);
            void refreshRecentJobs();
          }
        }
      } catch (err) {
        if (!cancelled) {
          setPollError(err instanceof Error ? err.message : "Lost connection to backend.");
        }
      }
    }, 800);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
    };
  }, [job?.job_id, job?.status, refreshRecentJobs]);

  const handleSubmitFile = async (params: {
    file: Blob;
    filename: string;
    startSec: number | null;
    durationSec: number | null;
    skipSeparation: boolean;
    separationQuality: SeparationQuality;
    title?: string;
  }) => {
    setSubmitError(null);
    setSelectedNote(null);
    if (backendOnline === false) {
      const onlineNow = await checkBackendHealth();
      setBackendOnline(onlineNow);
      if (!onlineNow) {
        setSubmitError(
          "Local Python backend is not running. Run .\\start.ps1 locally for full-song AI separation, or use the built-in demo & Live Monitor right here in the browser.",
        );
        return;
      }
    }
    if (inputTab === "live") setInputTab("upload");
    try {
      const created = await uploadAudioForTranscription({
        file: params.file,
        filename: params.filename,
        tuning,
        startSec: params.startSec,
        durationSec: params.durationSec,
        skipSeparation: params.skipSeparation,
        separationQuality: params.separationQuality,
        title: params.title,
      });
      setJob(created);
      setLastPollOkAt(Date.now());
      setPollError(null);
      void refreshRecentJobs();
    } catch (err) {
      setSubmitError(err instanceof Error ? err.message : "Upload failed.");
    }
  };

  const handleSubmitUrl = async (params: {
    url: string;
    startSec: number | null;
    durationSec: number | null;
    skipSeparation: boolean;
    separationQuality: SeparationQuality;
  }) => {
    setSubmitError(null);
    setSelectedNote(null);
    if (backendOnline === false) {
      const onlineNow = await checkBackendHealth();
      setBackendOnline(onlineNow);
      if (!onlineNow) {
        setSubmitError(
          "Local Python backend is not running. Run .\\start.ps1 locally for YouTube/URL separation, or use the built-in demo & Live Monitor right here in the browser.",
        );
        return;
      }
    }
    try {
      const created = await submitUrlForTranscription({
        url: params.url,
        tuning,
        startSec: params.startSec,
        durationSec: params.durationSec,
        skipSeparation: params.skipSeparation,
        separationQuality: params.separationQuality,
      });
      setJob(created);
      setLastPollOkAt(Date.now());
      setPollError(null);
      void refreshRecentJobs();
    } catch (err) {
      setSubmitError(err instanceof Error ? err.message : "URL submission failed.");
    }
  };

  const handleLoadRecentJob = async (jobId: string) => {
    try {
      setSubmitError(null);
      if (inputTab === "live") setInputTab("upload");
      const loaded = await fetchJobStatus(jobId);
      setJob(loaded);
      setSelectedNote(null);
      setCurrentTime(0);
    } catch (err) {
      setSubmitError(err instanceof Error ? err.message : "Could not load job.");
    }
  };

  const handleCancelQueuedJob = async () => {
    if (!job) return;
    const updated = await cancelJob(job.job_id);
    if (updated) {
      setJob(updated);
    } else {
      setJob(null);
    }
    void refreshRecentJobs();
  };

  const handleTimeUpdate = useCallback((sec: number) => {
    setCurrentTime(sec);
  }, []);

  const result = job?.status === "done" ? job.result : null;
  const activeArrangement = result ? result.arrangements[activeLevel] : null;
  const activeNotes: TabNote[] = activeArrangement
    ? activeArrangement.measures.flatMap((m) => m.notes)
    : [];

  let playingNote: TabNote | null = null;
  if (activeArrangement) {
    for (const m of activeArrangement.measures) {
      for (const n of m.notes) {
        if (currentTime >= n.start_sec && currentTime < n.end_sec) {
          playingNote = n;
        }
      }
    }
    if (!playingNote) {
      for (const m of activeArrangement.measures) {
        for (const n of m.notes) {
          if (currentTime >= n.start_sec && currentTime <= n.end_sec + 0.025) {
            playingNote = n;
          }
        }
      }
    }
  }
  const inspectedNote = playingNote ?? selectedNote;

  const handleCopyAscii = async (): Promise<boolean> => {
    if (!activeArrangement || !result) return false;
    try {
      const ascii =
        activeArrangement.measures.length > 0
          ? formatAsciiTab({
              measures: activeArrangement.measures,
              tuningNotes: result.tuning_notes,
              bpm: result.bpm,
              title: result.title,
              levelLabel: activeArrangement.label,
              maxChars: 80,
            })
          : activeArrangement.ascii_tab;
      await navigator.clipboard.writeText(ascii);
      return true;
    } catch {
      return false;
    }
  };

  const tuningDef = TUNING_OPTIONS.find((t) => t.id === tuning) ?? TUNING_OPTIONS[0];
  const themeToggleBtn = (
    <button
      type="button"
      className="sheet-util-btn theme-toggle-btn"
      onClick={() => setTheme((prev) => (prev === "dark" ? "light" : "dark"))}
      aria-label={theme === "dark" ? "Switch to light theme" : "Switch to dark theme"}
      title={theme === "dark" ? "Switch to Light Studio Theme" : "Switch to Dark Studio Theme"}
    >
      {theme === "dark" ? <Sun size={14} /> : <Moon size={14} />}
    </button>
  );

  return (
    <div className={`app-workspace ${sidebarCollapsed ? "is-collapsed" : ""}`}>
      {!sidebarCollapsed && (
        <aside className="studio-sidebar" aria-label="Controls and library">
          <div className="sidebar-brand">
            <div className="brand-wordmark">
              <span className="brand-mark" aria-hidden="true" />
              <span className="brand-name">TABIFY</span>
              <span className="brand-sub">BASS WORKBENCH</span>
            </div>
            <button
              type="button"
              className="sidebar-toggle-btn"
              onClick={() => setSidebarCollapsed(true)}
              title="Collapse controls sidebar"
            >
              <PanelLeftClose size={16} />
            </button>
          </div>

          <InputDock
            activeTab={inputTab}
            onTabChange={setInputTab}
            tuning={tuning}
            onTuningChange={setTuning}
            skipSeparation={skipSeparation}
            onSkipSeparationChange={setSkipSeparation}
            separationQuality={separationQuality}
            onSeparationQualityChange={setSeparationQuality}
            busy={busy}
            onSubmitFile={(p) => void handleSubmitFile(p)}
            onSubmitUrl={(p) => void handleSubmitUrl(p)}
          />

          {submitError && <div className="hw-error">{submitError}</div>}

          {job && (job.status === "queued" || job.status === "running") && (
            <JobProgressCard
              job={job}
              lastPollOkAt={lastPollOkAt}
              pollError={pollError}
              blockingJob={
                recentJobs.find((j) => j.status === "running" && j.job_id !== job.job_id) ?? null
              }
              onSelectBlockingJob={(id) => void handleLoadRecentJob(id)}
              onCancel={job.status === "queued" ? () => void handleCancelQueuedJob() : undefined}
            />
          )}

          {job?.status === "error" && (
            <div className="hw-error">
              <strong>Failed:</strong> {job.error || job.message}
            </div>
          )}
        </aside>
      )}

      <section className="stage-main">
        {inputTab === "live" ? (
          <>
            <header className="sheet-header">
              <div className="sheet-header-left">
                {sidebarCollapsed && (
                  <button
                    type="button"
                    className="sheet-util-btn"
                    onClick={() => setSidebarCollapsed(false)}
                    title="Show controls sidebar"
                  >
                    <PanelLeftOpen size={15} />
                  </button>
                )}
                <div>
                  <h1 className="sheet-title">Live Bass Monitor</h1>
                  <div className="sheet-meta">
                    <span>Tuning: {tuningDef.label}</span>
                    <span>·</span>
                    <span>36–395 Hz real-time YIN pitch tracking</span>
                  </div>
                </div>
              </div>

              <div className="sheet-header-right">
                <LibraryMenu
                  jobs={recentJobs}
                  activeJobId={job?.job_id ?? null}
                  onSelectJob={(id) => void handleLoadRecentJob(id)}
                />
                {themeToggleBtn}
              </div>
            </header>

            <div className="stage-scroll">
              <LiveListenPanel
                tuning={tuning}
                activeLevel={activeLevel}
                onSkillLevelChange={setActiveLevel}
                onCaptureClip={(blob, title) =>
                  void handleSubmitFile({
                    file: blob,
                    filename: "live-capture.webm",
                    startSec: null,
                    durationSec: null,
                    skipSeparation,
                    separationQuality,
                    title,
                  })
                }
              />
            </div>
          </>
        ) : result && activeArrangement ? (
          <>
            <header className="sheet-header">
              <div className="sheet-header-left">
                {sidebarCollapsed && (
                  <button
                    type="button"
                    className="sheet-util-btn"
                    onClick={() => setSidebarCollapsed(false)}
                    title="Show controls sidebar"
                  >
                    <PanelLeftOpen size={15} />
                  </button>
                )}
                <div>
                  <h1 className="sheet-title">{result.title}</h1>
                  <div className="sheet-meta">
                    <span>{result.bpm} BPM</span>
                    <span>·</span>
                    <span>{result.detected_key}</span>
                    <span>·</span>
                    <span>{result.time_signature}</span>
                    <span>·</span>
                    <span>{result.tuning_notes.join("-")}</span>
                    <span>·</span>
                    <span>{formatDurationShort(result.duration_sec)}</span>
                    {result.separation_used && (
                      <>
                        <span>·</span>
                        <span>{qualityShortLabel(result.separation_quality)}</span>
                      </>
                    )}
                    {result.confidence && (
                      <>
                        <span>·</span>
                        <span
                          className={`sheet-conf-pill conf-${result.confidence.label.toLowerCase()}`}
                          title={`Pitch ${result.confidence.pitch}% · Rhythm ${result.confidence.rhythm}% · Bass stem ${result.confidence.stem_clarity}%`}
                        >
                          Confidence {result.confidence.overall}% ({result.confidence.label})
                        </span>
                      </>
                    )}
                  </div>
                </div>
              </div>

              <div className="sheet-header-right">
                <ExportMenu
                  onCopyAscii={handleCopyAscii}
                  musicXmlUrl={getExportUrl(result.job_id, activeLevel, "musicxml")}
                  noBassUrl={
                    result.has_no_bass_stem ? getAudioUrl(result.job_id, "no_bass") : null
                  }
                  noBassFilename={
                    result.job_id === DEMO_JOB_ID
                      ? "fretomize-track-1-no-bass.mp3"
                      : `${result.job_id}-no-bass.wav`
                  }
                />
                <LibraryMenu
                  jobs={recentJobs}
                  activeJobId={job?.job_id ?? null}
                  onSelectJob={(id) => void handleLoadRecentJob(id)}
                />
                {themeToggleBtn}
              </div>
            </header>

            <div className="stage-scroll">
              <TabViewer
                arrangement={activeArrangement}
                arrangements={result.arrangements}
                activeLevel={activeLevel}
                onSkillLevelChange={(lvl) => {
                  setActiveLevel(lvl);
                  setSelectedNote(null);
                }}
                showNeck={showNeck}
                onToggleNeck={() => setShowNeck((v) => !v)}
                tuningNotes={result.tuning_notes}
                title={result.title}
                bpm={result.bpm}
                durationSec={result.duration_sec}
                currentTime={currentTime}
                selectedNoteId={selectedNote?.id ?? null}
                onSelectNote={(note) => {
                  setSelectedNote(note);
                  previewBassNote(note.midi, note.velocity, bassTone);
                  setSeekRequestSec(note.start_sec);
                  window.setTimeout(() => setSeekRequestSec(null), 50);
                }}
              />
            </div>

            <div className="stage-dock">
              {showNeck && (
                <FretboardMini
                  tuning={result.tuning}
                  activeStringIndex={inspectedNote?.string_index ?? null}
                  activeFret={inspectedNote?.fret ?? null}
                  activeNoteName={inspectedNote?.note_name ?? null}
                />
              )}

              <AudioBar
                jobId={result.job_id}
                durationSec={result.duration_sec}
                notes={activeNotes}
                hasNoBassStem={Boolean(result.has_no_bass_stem)}
                bassTone={bassTone}
                onBassToneChange={setBassTone}
                currentTime={currentTime}
                seekRequestSec={seekRequestSec}
                onTimeUpdate={handleTimeUpdate}
              />
            </div>
          </>
        ) : (
          <>
            <header className="sheet-header">
              <div className="sheet-header-left">
                {sidebarCollapsed && (
                  <button
                    type="button"
                    className="sheet-util-btn"
                    onClick={() => setSidebarCollapsed(false)}
                    title="Show controls sidebar"
                  >
                    <PanelLeftOpen size={15} />
                  </button>
                )}
                <div>
                  <h1 className="sheet-title">Bass Tab Sheet</h1>
                  <div className="sheet-meta">
                    <span>Drop a song on the left or choose one from Library at top right</span>
                  </div>
                </div>
              </div>

              <div className="sheet-header-right">
                <LibraryMenu
                  jobs={recentJobs}
                  activeJobId={job?.job_id ?? null}
                  onSelectJob={(id) => void handleLoadRecentJob(id)}
                />
                {themeToggleBtn}
              </div>
            </header>

            <div className="stage-scroll stage-empty-wrap">
              <div className="empty-sheet-card">
                <div className="empty-staff" aria-hidden="true">
                  <span>G</span>
                  <span>D</span>
                  <span>A</span>
                  <span>E</span>
                </div>
                <h2>Ready when you are</h2>
                <p>
                  Upload an MP3/WAV, paste a link, record your bass, or switch to{" "}
                  <strong>Live</strong> in the left rack. Tabs appear here on a clean sheet with
                  Beginner, Intermediate, and Original fingerings.
                </p>
                <div style={{ display: "flex", flexWrap: "wrap", gap: "8px", marginTop: "16px" }}>
                  <button
                    type="button"
                    className="hw-primary-btn"
                    onClick={() => {
                      setJob(createDemoJobStatus());
                      setSelectedNote(null);
                      setCurrentTime(0);
                    }}
                  >
                    Load Demo: 70s Studio Funk
                  </button>
                  {recentJobs.find((j) => j.status === "done") && (
                    <button
                      type="button"
                      className="sheet-util-btn"
                      onClick={() => {
                        const latestDone = recentJobs.find((j) => j.status === "done");
                        if (latestDone) void handleLoadRecentJob(latestDone.job_id);
                      }}
                    >
                      Open latest: {recentJobs.find((j) => j.status === "done")?.title}
                    </button>
                  )}
                </div>
              </div>
            </div>
          </>
        )}
      </section>
    </div>
  );
};

export default App;
