export type TuningId = "standard_4" | "drop_d_4" | "half_step_down_4";
export type SkillLevel = "beginner" | "intermediate" | "original";
export type SeparationQuality = "turbo" | "fast" | "high" | "studio";

const CONFIGURED_API_BASE = (
  (import.meta as unknown as { env?: Record<string, string> }).env?.VITE_API_BASE ?? ""
).replace(/\/$/, "");

let activeApiBase = CONFIGURED_API_BASE;

const RAW_BASE_URL =
  (import.meta as unknown as { env?: Record<string, string> }).env?.BASE_URL ?? "/";
const BASE_URL = RAW_BASE_URL.endsWith("/") ? RAW_BASE_URL : `${RAW_BASE_URL}/`;

export async function checkBackendHealth(): Promise<boolean> {
  const isLocalHost =
    window.location.hostname === "localhost" || window.location.hostname === "127.0.0.1";
  const targetBase = CONFIGURED_API_BASE || (isLocalHost ? "" : "http://127.0.0.1:8000");
  try {
    const controller = new AbortController();
    const timer = window.setTimeout(() => controller.abort(), isLocalHost ? 5000 : 2500);
    const res = await fetch(`${targetBase}/api/health`, { signal: controller.signal });
    window.clearTimeout(timer);
    if (res.ok) {
      activeApiBase = targetBase;
      return true;
    }
    return false;
  } catch {
    return false;
  }
}

export interface TabNote {
  id: string;
  string_index: number;
  string_name: string;
  fret: number;
  midi: number;
  note_name: string;
  measure: number;
  step_in_measure: number;
  duration_steps: number;
  start_sec: number;
  end_sec: number;
  velocity: number;
  octave_adjusted: boolean;
}

export interface TabMeasure {
  measure: number;
  start_sec?: number | null;
  end_sec?: number | null;
  notes: TabNote[];
}

export interface SkillArrangement {
  level: SkillLevel;
  label: string;
  description: string;
  grid_resolution: number;
  note_count: number;
  min_fret: number;
  max_fret: number;
  measures: TabMeasure[];
  ascii_tab: string;
}

export interface TranscriptionConfidence {
  overall: number;
  label: "High" | "Medium" | "Low";
  pitch: number;
  rhythm: number;
  stem_clarity: number;
}

export interface TranscriptionResult {
  job_id: string;
  title: string;
  duration_sec: number;
  bpm: number;
  time_signature: string;
  detected_key: string;
  tuning: TuningId;
  tuning_notes: string[];
  separation_used: boolean;
  separation_quality?: SeparationQuality;
  has_no_bass_stem?: boolean;
  timings: Record<string, number>;
  confidence?: TranscriptionConfidence | null;
  arrangements: Record<SkillLevel, SkillArrangement>;
}

export interface JobStatus {
  job_id: string;
  status: "queued" | "running" | "done" | "error";
  stage: string;
  progress: number;
  message: string;
  error: string | null;
  result: TranscriptionResult | null;
  started_at?: number;
  updated_at?: number;
  elapsed_sec?: number;
  eta_sec?: number | null;
  detail?: string | null;
  logs?: string[];
  server_time?: number;
}

export const TUNING_OPTIONS: Array<{
  id: TuningId;
  label: string;
  strings: Array<{ name: string; openMidi: number }>;
}> = [
  {
    id: "standard_4",
    label: "Standard (E A D G)",
    strings: [
      { name: "E", openMidi: 28 },
      { name: "A", openMidi: 33 },
      { name: "D", openMidi: 38 },
      { name: "G", openMidi: 43 },
    ],
  },
  {
    id: "drop_d_4",
    label: "Drop D (D A D G)",
    strings: [
      { name: "D", openMidi: 26 },
      { name: "A", openMidi: 33 },
      { name: "D", openMidi: 38 },
      { name: "G", openMidi: 43 },
    ],
  },
  {
    id: "half_step_down_4",
    label: "Half-Step Down (Eb Ab Db Gb)",
    strings: [
      { name: "Eb", openMidi: 27 },
      { name: "Ab", openMidi: 32 },
      { name: "Db", openMidi: 37 },
      { name: "Gb", openMidi: 42 },
    ],
  },
];

export async function uploadAudioForTranscription(params: {
  file: Blob;
  filename: string;
  tuning: TuningId;
  startSec?: number | null;
  durationSec?: number | null;
  skipSeparation?: boolean;
  separationQuality?: SeparationQuality;
  title?: string;
}): Promise<JobStatus> {
  const form = new FormData();
  form.append("file", params.file, params.filename);
  form.append("tuning", params.tuning);
  if (params.startSec !== undefined && params.startSec !== null && !Number.isNaN(params.startSec)) {
    form.append("start_sec", String(params.startSec));
  }
  if (
    params.durationSec !== undefined &&
    params.durationSec !== null &&
    !Number.isNaN(params.durationSec)
  ) {
    form.append("duration_sec", String(params.durationSec));
  }
  form.append("skip_separation", params.skipSeparation ? "true" : "false");
  form.append("separation_quality", params.separationQuality ?? "fast");
  if (params.title) {
    form.append("title", params.title);
  }

  const res = await fetch(`${activeApiBase}/api/transcribe/upload`, {
    method: "POST",
    body: form,
  });
  if (!res.ok) {
    const detail = await res.text();
    throw new Error(detail || `Upload failed (${res.status})`);
  }
  return (await res.json()) as JobStatus;
}

export async function submitUrlForTranscription(params: {
  url: string;
  tuning: TuningId;
  startSec?: number | null;
  durationSec?: number | null;
  skipSeparation?: boolean;
  separationQuality?: SeparationQuality;
}): Promise<JobStatus> {
  const res = await fetch(`${activeApiBase}/api/transcribe/url`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      url: params.url,
      tuning: params.tuning,
      start_sec: params.startSec ?? null,
      duration_sec: params.durationSec ?? null,
      skip_separation: Boolean(params.skipSeparation),
      separation_quality: params.separationQuality ?? "fast",
    }),
  });
  if (!res.ok) {
    const detail = await res.text();
    throw new Error(detail || `URL request failed (${res.status})`);
  }
  return (await res.json()) as JobStatus;
}

export async function fetchJobStatus(jobId: string): Promise<JobStatus> {
  const res = await fetch(`${activeApiBase}/api/jobs/${encodeURIComponent(jobId)}`);
  if (!res.ok) {
    throw new Error(`Failed to fetch job status (${res.status})`);
  }
  return (await res.json()) as JobStatus;
}

export interface JobSummary {
  job_id: string;
  title: string;
  status: "queued" | "running" | "done" | "error";
  separation_quality: SeparationQuality;
  duration_sec: number;
  bpm: number;
  created_at: number;
}

export async function listJobs(): Promise<JobSummary[]> {
  try {
    const res = await fetch(`${activeApiBase}/api/jobs`);
    if (!res.ok) return [];
    return (await res.json()) as JobSummary[];
  } catch {
    return [];
  }
}

export async function cancelJob(jobId: string): Promise<JobStatus | null> {
  try {
    const res = await fetch(`${activeApiBase}/api/jobs/${encodeURIComponent(jobId)}/cancel`, {
      method: "POST",
    });
    if (!res.ok) return null;
    return (await res.json()) as JobStatus;
  } catch {
    return null;
  }
}

export function getAudioUrl(
  jobId: string,
  stem: "original" | "bass" | "bass_raw" | "no_bass",
): string {
  if (jobId === "demo-groove") {
    const fileStem = stem === "bass_raw" ? "bass" : stem;
    return `${BASE_URL}demo/${fileStem}.mp3`;
  }
  return `${activeApiBase}/api/jobs/${encodeURIComponent(jobId)}/audio/${stem}`;
}

export function getExportUrl(jobId: string, level: SkillLevel, ext: "txt" | "musicxml"): string {
  if (jobId === "demo-groove" && ext === "musicxml") {
    return `${BASE_URL}demo/${level}.musicxml`;
  }
  return `${activeApiBase}/api/jobs/${encodeURIComponent(jobId)}/export/${level}.${ext}`;
}
