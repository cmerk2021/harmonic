import { useEffect, useState } from "react";
import { api } from "../api";
import { JobLog } from "../components/JobLog";
import { PlaylistPicker } from "../components/PlaylistPicker";
import { PlaylistPreview } from "../components/PlaylistPreview";
import { useToast } from "../components/Toast";
import { DiscoverySlider, PageHeader, Spinner, Toggle } from "../components/ui";
import { isFinal, useJob } from "../components/useJob";
import type { NdPlaylist } from "../types";

export default function ExtendPage() {
  const toast = useToast();
  const [pl, setPl] = useState<NdPlaylist | null>(null);
  const [unlearned, setUnlearned] = useState<number>(0);
  const [mode, setMode] = useState<"add" | "minutes">("add");
  const [add, setAdd] = useState(10);
  const [minutes, setMinutes] = useState(90);
  const [disc, setDisc] = useState(0.7);
  const [guidance, setGuidance] = useState("");
  const [flow, setFlow] = useState(true);
  const [cover, setCover] = useState(true);
  const [jobId, setJobId] = useState<number | null>(null);
  const [hid, setHid] = useState<number | null>(null);
  const job = useJob(jobId);

  useEffect(() => {
    if (!pl) return;
    setUnlearned(0);
    api<{ unlearned: number }>(`/api/navidrome/playlists/${pl.id}`)
      .then((r) => setUnlearned(r.unlearned))
      .catch(() => {});
    setMinutes(Math.round(pl.duration / 60) + 30);
  }, [pl?.id]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    if (job && isFinal(job)) {
      if (job.status === "done") setHid(job.result?.history_id);
      else toast("error", job.error || "Extend failed");
    }
  }, [job?.status]); // eslint-disable-line react-hooks/exhaustive-deps

  const run = async () => {
    if (!pl) return;
    setHid(null);
    try {
      const r = await api<{ job_id: number }>("/api/extend", {
        body: {
          playlist_id: pl.id,
          add_count: mode === "add" ? add : null,
          target_minutes: mode === "minutes" ? minutes : null,
          discovery: disc,
          description: guidance,
          optimize_flow: flow,
          generate_cover: cover,
        },
      });
      setJobId(r.job_id);
    } catch (e: any) {
      toast("error", e.message);
    }
  };
  const running = job && !isFinal(job);
  return (
    <div>
      <PageHeader title="Extend" subtitle="Grow an existing playlist with similar songs from your library. The original is never modified." />
      <div className="grid gap-6 lg:grid-cols-[minmax(0,420px)_1fr]">
        <div className="space-y-6">
          <section className="card">
            <h2 className="mb-3 font-semibold">1. Pick a playlist</h2>
            <PlaylistPicker value={pl?.id ?? null} onChange={(_, p) => setPl(p)} />
          </section>
          {pl && (
            <section className="card space-y-5">
              <h2 className="font-semibold">2. How should it grow?</h2>
              {unlearned > 0 && (
                <p role="alert" className="rounded-xl bg-amber-500/10 p-3 text-sm text-amber-700 dark:text-amber-300">
                  {unlearned} song(s) in this playlist aren't learned yet. The DJ will profile the playlist from the learned ones. Learn them in the Library tab for better results.
                </p>
              )}
              <fieldset>
                <legend className="label">Size</legend>
                <div className="flex gap-2">
                  <select aria-label="Size mode" className="input w-44" value={mode} onChange={(e) => setMode(e.target.value as any)}>
                    <option value="add">Songs to add</option>
                    <option value="minutes">Total minutes</option>
                  </select>
                  {mode === "add" ? (
                    <input aria-label="Songs to add" type="number" min={1} max={300} className="input" value={add} onChange={(e) => setAdd(+e.target.value)} />
                  ) : (
                    <input aria-label="Total minutes" type="number" min={1} className="input" value={minutes} onChange={(e) => setMinutes(+e.target.value)} />
                  )}
                </div>
              </fieldset>
              <DiscoverySlider value={disc} onChange={setDisc} />
              <div>
                <label className="label" htmlFor="guid">
                  Extra guidance (optional)
                </label>
                <textarea id="guid" className="input" placeholder="e.g. lean a bit more acoustic" value={guidance} onChange={(e) => setGuidance(e.target.value)} />
              </div>
              <Toggle checked={flow} onChange={setFlow} label="Optimize track order / flow" hint="Interleave new songs where they fit best." />
              <label className="flex items-center gap-2 text-sm">
                <input type="checkbox" checked={cover} onChange={(e) => setCover(e.target.checked)} className="h-4 w-4 accent-brand-600" /> Generate cover art
              </label>
              <button className="btn-primary w-full" onClick={run} disabled={!!running}>
                {running && <Spinner className="h-4 w-4" />} Build “{pl.name} Extended”
              </button>
            </section>
          )}
        </div>
        <div className="min-w-0 space-y-6">
          {job && !hid && <JobLog job={job} />}
          {hid && <PlaylistPreview key={hid} historyId={hid} onRegenerate={run} />}
        </div>
      </div>
    </div>
  );
}
