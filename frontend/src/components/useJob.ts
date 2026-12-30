import { useEffect, useState } from "react";
import { api } from "../api";
import type { Job } from "../types";

const FINAL = ["done", "failed", "cancelled", "interrupted"];

/** Subscribes to a job via SSE, falling back to polling. */
export function useJob(jobId: number | null | undefined) {
  const [job, setJob] = useState<Job | null>(null);
  useEffect(() => {
    if (!jobId) {
      setJob(null);
      return;
    }
    let closed = false;
    let timer: number | undefined;
    const poll = async () => {
      try {
        const j = await api<Job>(`/api/jobs/${jobId}`);
        if (closed) return;
        setJob(j);
        if (!FINAL.includes(j.status)) timer = window.setTimeout(poll, 1500);
      } catch {
        if (!closed) timer = window.setTimeout(poll, 4000);
      }
    };
    let es: EventSource | null = null;
    if ("EventSource" in window) {
      es = new EventSource(`/api/jobs/${jobId}/events`);
      es.onmessage = (e) => {
        const j = JSON.parse(e.data) as Job | null;
        if (j) setJob(j);
        if (!j || FINAL.includes(j.status)) es?.close();
      };
      es.onerror = () => {
        es?.close();
        if (!closed) poll();
      };
    } else poll();
    return () => {
      closed = true;
      es?.close();
      if (timer) clearTimeout(timer);
    };
  }, [jobId]);
  return job;
}

export const isFinal = (j: Job | null) => !!j && FINAL.includes(j.status);
