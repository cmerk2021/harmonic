import { useCallback, useEffect, useState } from "react";
import { api } from "../api";
import { PlaylistDiff } from "../components/Diff";
import { JobLog } from "../components/JobLog";
import { PlaylistPicker } from "../components/PlaylistPicker";
import { useToast } from "../components/Toast";
import { TrackRow } from "../components/TrackList";
import { DiscoverySlider, ErrorBox, Loading, PageHeader, Spinner, Toggle } from "../components/ui";
import { isFinal, useJob } from "../components/useJob";
import type { HistoryItem, Song } from "../types";

interface PlDetail {
  id: string;
  name: string;
  tracks: Song[];
  unlearned: number;
  pending_removals: { id: number; song_id: string; reason: string; history_id: number; song?: Song }[];
}

const EXAMPLES = ["Add more indie rock", "Add more calm songs", "Make it less repetitive", "Remove the slow ones"];

export default function EditPage() {
  const toast = useToast();
  const [pid, setPid] = useState<string | null>(null);
  const [pl, setPl] = useState<PlDetail | null>(null);
  const [plErr, setPlErr] = useState<string | null>(null);
  const [instruction, setInstruction] = useState("");
  const [addCount, setAddCount] = useState<number | "">("");
  const [disc, setDisc] = useState(0.5);
  const [flow, setFlow] = useState(true);
  const [jobId, setJobId] = useState<number | null>(null);
  const [result, setResult] = useState<HistoryItem | null>(null);
  const [checked, setChecked] = useState<Set<number>>(new Set());
  const [busy, setBusy] = useState<string | null>(null);
  const [refresh, setRefresh] = useState(0);
  const job = useJob(jobId);

  const loadPl = useCallback(() => {
    if (!pid) return;
    setPlErr(null);
    api<PlDetail>(`/api/navidrome/playlists/${pid}`)
      .then((r) => {
        setPl(r);
        setChecked(new Set(r.pending_removals.map((x) => x.id)));
      })
      .catch((e) => setPlErr(e.message));
  }, [pid]);
  useEffect(() => {
    setPl(null);
    setResult(null);
    setJobId(null);
    loadPl();
  }, [pid, loadPl]);

  useEffect(() => {
    if (!job || !isFinal(job)) return;
    if (job.status === "done") {
      api<HistoryItem>(`/api/history/${job.result.history_id}`).then(setResult);
      toast("success", job.result.text);
      loadPl();
      setRefresh((x) => x + 1);
    } else toast("error", job.error || "Edit failed");
  }, [job?.status]); // eslint-disable-line react-hooks/exhaustive-deps

  const run = async () => {
    if (!pid || !instruction.trim()) return;
    setResult(null);
    try {
      const r = await api<{ job_id: number }>("/api/edit", {
        body: { playlist_id: pid, instruction, add_count: addCount === "" ? null : addCount, discovery: disc, optimize_flow: flow },
      });
      setJobId(r.job_id);
    } catch (e: any) {
      toast("error", e.message);
    }
  };
  const decide = async (approveAll: boolean) => {
    if (!pl) return;
    const ids = pl.pending_removals.map((r) => r.id);
    const approve = approveAll ? ids.filter((i) => checked.has(i)) : [];
    const reject = approveAll ? ids.filter((i) => !checked.has(i)) : ids;
    setBusy("removals");
    try {
      const r = await api<any>("/api/edit/removals", { body: { playlist_id: pl.id, approve, reject } });
      toast("success", r.removed?.length ? `Removed ${r.removed.length} song(s).` : r.message || "Done");
      if (r.before && r.after) setResult((res) => (res ? { ...res, summary: { ...res.summary, before: r.before, after: r.after } } : res));
      loadPl();
    } catch (e: any) {
      toast("error", e.message);
    } finally {
      setBusy(null);
    }
  };
  const undo = async () => {
    if (!pid) return;
    setBusy("undo");
    try {
      await api(`/api/edit/undo/${pid}`, { method: "POST" });
      toast("success", "Restored the playlist to before the last change.");
      setResult(null);
      loadPl();
    } catch (e: any) {
      toast("error", e.message);
    } finally {
      setBusy(null);
    }
  };
  const regenCover = async () => {
    if (!pid) return;
    setBusy("cover");
    try {
      const r = await api<{ message: string; cover_uploaded: boolean; cover: string }>(`/api/playlists/${pid}/cover`, { method: "POST" });
      toast(r.cover_uploaded ? "success" : "info", r.message);
    } catch (e: any) {
      toast("error", e.message);
    } finally {
      setBusy(null);
    }
  };
  const running = job && !isFinal(job);
  const songsMap: Record<string, Song> = { ...(result?.songs || {}) };
  pl?.tracks.forEach((t) => (songsMap[t.id] = songsMap[t.id] || t));

  return (
    <div>
      <PageHeader title="Edit" subtitle="Change an existing playlist in plain English. Additions apply directly; removals always need your approval." />
      <div className="grid gap-6 lg:grid-cols-[minmax(0,360px)_1fr]">
        <section className="card h-fit">
          <h2 className="mb-3 font-semibold">Your playlists</h2>
          <PlaylistPicker value={pid} onChange={(id) => setPid(id)} refreshKey={refresh} />
        </section>
        <div className="min-w-0 space-y-6">
          {!pid && <p className="muted">Pick a playlist to start editing.</p>}
          {plErr && <ErrorBox error={plErr} onRetry={loadPl} />}
          {pid && !pl && !plErr && <Loading />}
          {pl && (
            <>
              <section className="card space-y-4">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <h2 className="text-xl font-bold">{pl.name}</h2>
                  <div className="flex gap-2">
                    <button className="btn-secondary" onClick={undo} disabled={!!busy || !!running}>
                      {busy === "undo" && <Spinner className="h-4 w-4" />} Undo last change
                    </button>
                    <button className="btn-secondary" onClick={regenCover} disabled={!!busy}>
                      {busy === "cover" && <Spinner className="h-4 w-4" />} Regenerate cover
                    </button>
                  </div>
                </div>
                <div>
                  <label className="label" htmlFor="instr">
                    Instruction
                  </label>
                  <textarea id="instr" className="input min-h-[80px]" value={instruction} onChange={(e) => setInstruction(e.target.value)} placeholder="What should change?" />
                  <div className="mt-2 flex flex-wrap gap-1">
                    {EXAMPLES.map((x) => (
                      <button key={x} className="chip hover:bg-brand-600/20" onClick={() => setInstruction(x)}>
                        {x}
                      </button>
                    ))}
                  </div>
                </div>
                <div className="grid gap-4 sm:grid-cols-2">
                  <div>
                    <label className="label" htmlFor="addc">
                      Songs to add (optional)
                    </label>
                    <input id="addc" type="number" min={1} className="input" placeholder="Let the DJ decide" value={addCount} onChange={(e) => setAddCount(e.target.value === "" ? "" : +e.target.value)} />
                  </div>
                  <DiscoverySlider value={disc} onChange={setDisc} />
                </div>
                <Toggle checked={flow} onChange={setFlow} label="Optimize track order / flow" hint="Insert new songs where they fit the surrounding flow instead of appending." />
                <button className="btn-primary" onClick={run} disabled={!!running || !instruction.trim()}>
                  {running && <Spinner className="h-4 w-4" />} Apply instruction
                </button>
              </section>

              {job && !isFinal(job) && <JobLog job={job} title="Editing your playlist" />}
              {job?.status === "failed" && <JobLog job={job} />}

              {pl.pending_removals.length > 0 && (
                <section className="card border-amber-500/40" aria-labelledby="pr">
                  <h3 id="pr" className="font-semibold">
                    Proposed removals <span className="chip ml-1">{pl.pending_removals.length}</span>
                  </h3>
                  <p className="mb-3 text-sm muted">Nothing is removed until you approve it.</p>
                  <ul className="space-y-1">
                    {pl.pending_removals.map((r) => (
                      <li key={r.id} className="flex items-center gap-3">
                        <input
                          type="checkbox"
                          aria-label={`Approve removal of ${r.song?.title ?? r.song_id}`}
                          className="h-4 w-4 accent-red-600"
                          checked={checked.has(r.id)}
                          onChange={(e) => {
                            const n = new Set(checked);
                            e.target.checked ? n.add(r.id) : n.delete(r.id);
                            setChecked(n);
                          }}
                        />
                        <div className="min-w-0 flex-1">
                          <TrackRow s={r.song} />
                          {r.reason && <p className="ml-14 text-xs italic muted">“{r.reason}”</p>}
                        </div>
                      </li>
                    ))}
                  </ul>
                  <div className="mt-4 flex gap-2">
                    <button className="btn-danger" disabled={!!busy || checked.size === 0} onClick={() => decide(true)}>
                      {busy === "removals" && <Spinner className="h-4 w-4" />} Approve selected
                    </button>
                    <button className="btn-secondary" disabled={!!busy} onClick={() => decide(false)}>
                      Reject all
                    </button>
                  </div>
                </section>
              )}

              {result && (
                <section className="card animate-fadein">
                  <h3 className="font-semibold">Result</h3>
                  <p className="mb-1 text-sm">{result.summary?.text}</p>
                  {result.summary?.llm_summary && <p className="mb-4 text-sm italic muted">{result.summary.llm_summary}</p>}
                  <PlaylistDiff before={result.summary?.before || []} after={result.summary?.after || []} songs={songsMap} />
                </section>
              )}

              {!result && (
                <section className="card">
                  <h3 className="mb-2 font-semibold">
                    Current tracks <span className="chip">{pl.tracks.length}</span>
                  </h3>
                  {pl.unlearned > 0 && <p className="mb-2 text-xs text-amber-600">{pl.unlearned} track(s) are not learned yet.</p>}
                  <ol className="space-y-0.5">
                    {pl.tracks.map((t, i) => (
                      <li key={`${t.id}-${i}`}>
                        <TrackRow s={t} index={i} />
                      </li>
                    ))}
                  </ol>
                </section>
              )}
            </>
          )}
        </div>
      </div>
    </div>
  );
}
