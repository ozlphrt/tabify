import { JobStatus, TranscriptionResult } from "../api/client";
import demoResultJson from "./demoResult.json";

export const DEMO_JOB_ID = "demo-groove";

export function createDemoJobStatus(): JobStatus {
  const result = demoResultJson as unknown as TranscriptionResult;
  return {
    job_id: DEMO_JOB_ID,
    status: "done",
    stage: "done",
    progress: 1,
    message: "Built-in demo ready",
    error: null,
    result,
  };
}
