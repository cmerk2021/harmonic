import { useEffect, useRef } from "react";
import type { Job } from "../types";
import { Spinner } from "./ui";

export function JobLog({ job, title = "Your DJ is at work" }: { job: Job | null; title?: string }) {
  const ref = useRef<HTMLOListElement>(null);
  useEffect(() => {
    ref.current?.scrollTo({ top: ref.current.scrollHeight, behavior: "smooth" });
  }, [job?.events.length]);
  if (!job) return null;
  const running = ["running", "queued", "paused"].includes(job.status);
  return (
    <div className="card animate-fadein">
      <div className="mb-3 flex items-center gap-3">
        {running ? <Spinner className="h-5 w-5 text-brand-500" /> : job.status === "done" ? <span className="text-emerald-500">✓</span> : <span className="text-red-500">!</span>}
        <h2 className="font-semibold">{running ? title : job.status === "done" ? "Finished" : `Job ${job.status}`}</h2>
      </div>
      <ol ref={ref} className="max-h-64 space-y-1.5 overflow-auto text-sm" aria-live="polite">
        {job.events.map((e, i) => (
          <li key={i} className={`flex gap-2 ${e.level === "error" ? "text-red-500" : e.level === "warn" ? "text-amber-500" : ""}`}>
            <span className="muted tabular-nums">{e.t.slice(11, 19)}</span>
            <span>{e.text}</span>
          </li>
        ))}
      </ol>
      {job.status === "failed" && job.error && <p className="mt-3 text-sm text-red-500">{job.error}</p>}
    </div>
  );
}
