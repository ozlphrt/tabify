import React, { useEffect, useRef, useState } from "react";
import { Activity, AlertTriangle, CheckCircle2, Clock, Hourglass, X } from "lucide-react";
import { JobStatus, JobSummary } from "../api/client";

interface JobProgressCardProps {
  job: JobStatus;
  lastPollOkAt: number | null;
  pollError: string | null;
  blockingJob?: JobSummary | null;
  onSelectBlockingJob?: (jobId: string) => void;
  onCancel?: () => void;
}

const STAGES: Array<{ key: string; label: string }> = [
  { key: "decoding", label: "Decode" },
  { key: "separating", label: "Separate" },
  { key: "transcribing", label: "Transcribe" },
  { key: "arranging", label: "Arrange" },
];

function formatDuration(sec: number): string {
  const safe = Math.max(0, Math.floor(sec));
  const m = Math.floor(safe / 60);
  const s = safe % 60;
  return `${m}:${String(s).padStart(2, "0")}`;
}

function stageIndex(stage: string): number {
  if (stage === "starting" || stage === "downloading" || stage === "queued") return -1;
  return STAGES.findIndex((s) => s.key === stage);
}

export const JobProgressCard: React.FC<JobProgressCardProps> = ({
  job,
  lastPollOkAt,
  pollError,
  blockingJob,
  onSelectBlockingJob,
  onCancel,
}) => {
  const [nowMs, setNowMs] = useState(() => Date.now());
  const localStartMsRef = useRef<number>(Date.now());
  const lastProgressChangeRef = useRef<{ sig: string; atMs: number }>({
    sig: "",
    atMs: Date.now(),
  });

  // Reset local clock baseline when job_id changes
  useEffect(() => {
    const now = Date.now();
    localStartMsRef.current = now;
    lastProgressChangeRef.current = {
      sig: `${job.stage}|${job.progress}|${job.detail ?? ""}|${job.message}`,
      atMs: now,
    };
  }, [job.job_id]);

  // Track when actual progress/message/detail last changed
  useEffect(() => {
    const sig = `${job.stage}|${job.progress}|${job.detail ?? ""}|${job.message}`;
    if (sig !== lastProgressChangeRef.current.sig) {
      lastProgressChangeRef.current = { sig, atMs: Date.now() };
    }
  }, [job.stage, job.progress, job.detail, job.message]);

  // 1-second tick so Elapsed timer & heartbeat age visibly advance every second
  useEffect(() => {
    const id = window.setInterval(() => {
      setNowMs(Date.now());
    }, 1000);
    return () => window.clearInterval(id);
  }, []);

  const pct = Math.max(4, Math.min(100, Math.round(job.progress * 100)));

  // Elapsed seconds: prefer backend elapsed_sec + time since last poll, fallback to local timer
  const sincePollSec = lastPollOkAt ? Math.max(0, (nowMs - lastPollOkAt) / 1000) : 0;
  const elapsedSec =
    job.elapsed_sec !== undefined
      ? job.elapsed_sec + sincePollSec
      : (nowMs - localStartMsRef.current) / 1000;

  // Age of last meaningful backend progress update
  const updateAgeSec =
    job.updated_at !== undefined && job.server_time !== undefined
      ? Math.max(0, job.server_time - job.updated_at + sincePollSec)
      : Math.max(0, (nowMs - lastProgressChangeRef.current.atMs) / 1000);

  const remainingEtaSec =
    job.eta_sec !== undefined && job.eta_sec !== null
      ? Math.max(0, job.eta_sec - sincePollSec)
      : null;

  const isQueued = job.status === "queued";
  const isStalled = !pollError && !isQueued && updateAgeSec > 90;
  const isHeavyStep = !pollError && !isQueued && !isStalled && updateAgeSec >= 12;
  const activeStageIdx = stageIndex(job.stage);
  const recentLogs = (job.logs ?? []).slice(-8);

  return (
    <section className="progress-card" aria-live="polite">
      <div className="progress-top">
        <div className="progress-title-wrap">
          <strong>{job.message}</strong>
          <div className="progress-health-row">
            {pollError ? (
              <span className="health-pill is-error">
                <AlertTriangle size={12} /> Backend unreachable
              </span>
            ) : isQueued ? (
              <span className="health-pill is-queued">
                <Hourglass size={12} />{" "}
                {blockingJob ? (
                  <>
                    Queued — waiting for:{" "}
                    {onSelectBlockingJob ? (
                      <button
                        type="button"
                        className="blocking-job-link"
                        onClick={() => onSelectBlockingJob(blockingJob.job_id)}
                        title={`Inspect running job (${blockingJob.job_id})`}
                      >
                        {blockingJob.title}
                      </button>
                    ) : (
                      blockingJob.title
                    )}
                  </>
                ) : (
                  "Queued — waiting for active job to finish"
                )}
              </span>
            ) : isStalled ? (
              <span className="health-pill is-warn">
                <AlertTriangle size={12} /> No progress for {Math.floor(updateAgeSec)}s — may be
                stalled
              </span>
            ) : (
              <span className="health-pill is-ok">
                <span className="heartbeat-dot" />
                Active · heartbeat OK
                {isHeavyStep && ` (heavy chunk · updated ${Math.floor(updateAgeSec)}s ago)`}
              </span>
            )}
            {isQueued && onCancel && (
              <button type="button" className="mini-cancel-btn" onClick={onCancel}>
                <X size={12} /> Cancel queued
              </button>
            )}
          </div>
        </div>
        <span className="progress-pct">{Math.round(job.progress * 100)}%</span>
      </div>

      <div className="progress-track">
        <div className="progress-fill is-active" style={{ width: `${pct}%` }} />
      </div>

      <div className="progress-metrics">
        <span className="metric-item">
          <Clock size={13} /> Elapsed: <strong>{formatDuration(elapsedSec)}</strong>
        </span>
        {remainingEtaSec !== null && (
          <span className="metric-item">
            ETA: <strong>~{formatDuration(remainingEtaSec)}</strong>
          </span>
        )}
        {job.detail ? (
          <span className="metric-item metric-detail">
            <Activity size={13} /> {job.detail}
          </span>
        ) : (
          <span className="metric-item">Stage: {job.stage}</span>
        )}
      </div>

      <div className="stage-stepper" aria-label="Pipeline stages">
        {STAGES.map((st, idx) => {
          const isDone = activeStageIdx > idx;
          const isCurrent = activeStageIdx === idx;
          return (
            <div
              key={st.key}
              className={`stage-step ${isDone ? "is-done" : ""} ${
                isCurrent ? "is-current" : ""
              }`}
            >
              {isDone ? <CheckCircle2 size={13} /> : <span className="stage-num">{idx + 1}</span>}
              <span>{st.label}</span>
            </div>
          );
        })}
      </div>

      {recentLogs.length > 0 && (
        <ul className="progress-log" aria-label="Activity log">
          {recentLogs.map((line, i) => (
            <li key={`${i}-${line}`}>{line}</li>
          ))}
        </ul>
      )}
    </section>
  );
};
