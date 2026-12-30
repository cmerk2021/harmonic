import { useCallback, useEffect, useState } from "react";
import { api, fmtDate, fmtDuration } from "../api";
import { useAuth } from "../auth";
import { useToast } from "../components/Toast";
import { SongChips } from "../components/TrackList";
import { Art, Empty, ErrorBox, Loading, Modal, PageHeader, Spinner } from "../components/ui";
import { isFinal, useJob } from "../components/useJob";
import type { Job, Song } from "../types";

interface Status {
  counts: { total: number; learned: number; unlearned: number; failed: number; learning: number };
  learned_pct: number;
  last_sync: string | null;
  learn_job: Job | null;
  sync_job: Job | null;
  audio_available: boolean;
}

function fmtEta(s?: number | null) {
  if (!s) return "—";
  const h = Math.floor(s / 3600),
    m = Math.round((s % 3600) / 60);
  return h ? `${h}h ${m}m` : `${m}m`;
}

export default function LibraryPage() {
  const { me } = useAuth();
  const toast = useToast();
  const [st, setSt] = useState<Status | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [tick, setTick] = useState(0);
  const learnRunning = st?.learn_job && ["running", "paused", "queued"].includes(st.learn_job.status) ? st.learn_job.id : null;
  const syncRunning = st?.sync_job && ["running", "queued"].includes(st.sync_job.status) ? st.sync_job.id : null;
  const learnJob = useJob(learnRunning);
  const syncJob = useJob(syncRunning);

  const load = useCallback(() => {
    api<Status>("/api/library/status")
      .then((s) => {
        setSt(s);
        setErr(null);
      })
      .catch((e) => setErr(e.message));
  }, []);
  useEffect(load, [load, tick]);
  // refresh counts periodically while a job runs, and when it finishes
  useEffect(() => {
    if (!learnRunning && !syncRunning) return;
    const t = setInterval(load, 5000);
    return () => clearInterval(t);
  }, [learnRunning, syncRunning, load]);
  useEffect(() => {
    if (isFinal(learnJob) || isFinal(syncJob)) {
      load();
      setTick((x) => x + 1);
    }
  }, [learnJob?.status, syncJob?.status, load]);

  const action = async (path: string, ok: string) => {
    try {
      await api(path, { method: "POST" });
      toast("success", ok);
      load();
    } catch (e: any) {
      toast("error", e.message);
    }
  };

  if (err) return <ErrorBox error={err} onRetry={load} />;
  if (!st) return <Loading />;
  const c = st.counts;
  const lj = learnJob ?? st.learn_job;
  const running = lj && ["running", "paused", "queued"].includes(lj.status);
  const p = lj?.progress || {};
  return (
    <div className="space-y-8">
      <section className="relative overflow-hidden rounded-3xl bg-gradient-to-br from-brand-700 via-brand-600 to-accent-500 p-8 text-white shadow-2xl shadow-brand-700/20 md:p-12">
        <div className="pointer-events-none absolute -right-20 -top-20 h-72 w-72 rounded-full bg-white/10 blur-3xl" />
        <p className="text-sm font-semibold uppercase tracking-widest text-white/70">Library</p>
        <h1 className="mt-2 text-4xl font-black leading-tight tracking-tight md:text-6xl">
          Your DJ knows <span className="tabular-nums">{Math.floor(st.learned_pct)}%</span>
          <br className="hidden sm:block" /> of your library
        </h1>
        <div className="mt-6 h-4 w-full overflow-hidden rounded-full bg-black/20" role="progressbar" aria-valuenow={st.learned_pct} aria-valuemin={0} aria-valuemax={100} aria-label="Learned percentage">
          <div className="h-full rounded-full bg-white transition-all duration-700" style={{ width: `${st.learned_pct}%` }} />
        </div>
        <dl className="mt-6 grid grid-cols-2 gap-4 sm:grid-cols-4">
          {[
            ["Learned", c.learned],
            ["Unlearned", c.unlearned + c.learning],
            ["Failed", c.failed],
            ["Total", c.total],
          ].map(([k, v]) => (
            <div key={k} className="rounded-2xl bg-white/10 p-4 backdrop-blur">
              <dt className="text-xs uppercase tracking-wide text-white/70">{k}</dt>
              <dd className="text-2xl font-bold tabular-nums">{(v as number).toLocaleString()}</dd>
            </div>
          ))}
        </dl>
        {me?.is_admin && (
          <div className="mt-6 flex flex-wrap gap-2">
            {!running ? (
              <button className="btn bg-white text-brand-700 hover:bg-white/90" disabled={!c.unlearned} onClick={() => action("/api/library/learn", "Learning started")}>
                Learn unlearned songs
              </button>
            ) : (
              <>
                {lj!.status === "paused" ? (
                  <button className="btn bg-white text-brand-700" onClick={() => action(`/api/jobs/${lj!.id}/resume`, "Resumed")}>
                    Resume
                  </button>
                ) : (
                  <button className="btn bg-white text-brand-700" onClick={() => action(`/api/jobs/${lj!.id}/pause`, "Paused")}>
                    Pause
                  </button>
                )}
                <button className="btn bg-white/15 text-white hover:bg-white/25" onClick={() => action(`/api/jobs/${lj!.id}/cancel`, "Cancelling…")}>
                  Cancel
                </button>
              </>
            )}
            <button className="btn bg-white/15 text-white hover:bg-white/25" disabled={!c.failed} onClick={() => action("/api/library/retry-failed", "Retrying failed songs")}>
              Retry failed
            </button>
            <button className="btn bg-white/15 text-white hover:bg-white/25" disabled={!!syncRunning} onClick={() => action("/api/library/sync", "Sync started")}>
              {syncRunning ? <Spinner className="h-4 w-4" /> : null} Sync now
            </button>
          </div>
        )}
        <p className="mt-4 text-sm text-white/70">
          Last sync: {fmtDate(st.last_sync)}
          {syncJob && !isFinal(syncJob) ? ` · syncing… ${syncJob.progress.synced ?? 0} songs` : ""}
          {!st.audio_available && " · Audio analysis unavailable in this build"}
        </p>
      </section>

      {running && (
        <section className="card animate-fadein" aria-live="polite">
          <div className="flex flex-wrap items-center justify-between gap-4">
            <div className="flex min-w-0 items-center gap-3">
              {lj!.status === "paused" ? <span className="chip">Paused</span> : <Spinner className="h-5 w-5 text-brand-500" />}
              <div className="min-w-0">
                <div className="text-xs muted">Now learning</div>
                <div className="truncate font-semibold">{p.current ? `${p.current.artist} – ${p.current.title}` : "Preparing…"}</div>
              </div>
            </div>
            <dl className="flex gap-6 text-sm">
              <div>
                <dt className="muted">Progress</dt>
                <dd className="font-semibold tabular-nums">
                  {(p.done ?? 0) + (p.failed ?? 0)} / {p.total ?? "?"}
                </dd>
              </div>
              <div>
                <dt className="muted">Speed</dt>
                <dd className="font-semibold tabular-nums">{p.rate ?? 0} songs/min</dd>
              </div>
              <div>
                <dt className="muted">ETA</dt>
                <dd className="font-semibold tabular-nums">{fmtEta(p.eta_seconds)}</dd>
              </div>
            </dl>
          </div>
          <div className="mt-4 h-2 overflow-hidden rounded-full bg-zinc-200 dark:bg-white/10">
            <div className="h-full bg-gradient-to-r from-brand-500 to-accent-500 transition-all" style={{ width: `${p.total ? (((p.done ?? 0) + (p.failed ?? 0)) / p.total) * 100 : 0}%` }} />
          </div>
        </section>
      )}

      <SongTable key={tick} canRelearn={!!me?.is_admin} />
    </div>
  );
}

const COLS: [string, string][] = [
  ["title", "Title"],
  ["artist", "Artist"],
  ["year", "Year"],
  ["bpm", "BPM"],
  ["key", "Key"],
  ["energy", "Energy"],
  ["status", "Status"],
];

function SongTable({ canRelearn }: { canRelearn: boolean }) {
  const toast = useToast();
  const [q, setQ] = useState("");
  const [dq, setDq] = useState("");
  const [status, setStatus] = useState("");
  const [genre, setGenre] = useState("");
  const [sort, setSort] = useState("artist");
  const [order, setOrder] = useState<"asc" | "desc">("asc");
  const [page, setPage] = useState(1);
  const [data, setData] = useState<{ total: number; items: Song[] } | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [sel, setSel] = useState<Song | null>(null);
  useEffect(() => {
    const t = setTimeout(() => setDq(q), 300);
    return () => clearTimeout(t);
  }, [q]);
  useEffect(() => setPage(1), [dq, status, genre, sort, order]);
  useEffect(() => {
    const p = new URLSearchParams({ sort, order, page: String(page), page_size: "50" });
    if (dq) p.set("q", dq);
    if (status) p.set("status", status);
    if (genre) p.set("genre", genre);
    setErr(null);
    api(`/api/library/songs?${p}`)
      .then(setData)
      .catch((e) => setErr(e.message));
  }, [dq, status, genre, sort, order, page]);
  const pages = data ? Math.max(1, Math.ceil(data.total / 50)) : 1;
  const relearn = async (id: string) => {
    try {
      await api(`/api/library/songs/${id}/relearn`, { method: "POST" });
      toast("success", "Re-learning started");
      setSel(null);
    } catch (e: any) {
      toast("error", e.message);
    }
  };
  return (
    <section>
      <PageHeader title="Songs" subtitle={data ? `${data.total.toLocaleString()} matching songs` : undefined} />
      <div className="mb-4 grid gap-3 sm:grid-cols-4">
        <div className="sm:col-span-2">
          <label htmlFor="q" className="sr-only">
            Search songs
          </label>
          <input id="q" className="input" placeholder="Search title, artist, album…" value={q} onChange={(e) => setQ(e.target.value)} />
        </div>
        <div>
          <label htmlFor="status" className="sr-only">
            Status filter
          </label>
          <select id="status" className="input" value={status} onChange={(e) => setStatus(e.target.value)}>
            <option value="">All statuses</option>
            <option value="unlearned">Unlearned only</option>
            <option value="learned">Learned</option>
            <option value="failed">Failed</option>
            <option value="learning">Learning</option>
          </select>
        </div>
        <div>
          <label htmlFor="genre" className="sr-only">
            Genre filter
          </label>
          <input id="genre" className="input" placeholder="Genre…" value={genre} onChange={(e) => setGenre(e.target.value)} />
        </div>
      </div>
      {err && <ErrorBox error={err} />}
      {!data && !err && <Loading />}
      {data && data.items.length === 0 && <Empty title="No songs found">{status || dq || genre ? "Try different filters." : "Run a library sync to import your songs from Navidrome."}</Empty>}
      {data && data.items.length > 0 && (
        <div className="card overflow-x-auto p-0">
          <table className="w-full min-w-[720px] text-sm">
            <thead className="border-b border-zinc-200 text-left text-xs uppercase tracking-wide muted dark:border-white/10">
              <tr>
                {COLS.map(([k, l]) => (
                  <th key={k} className="px-3 py-3 font-semibold" aria-sort={sort === k ? (order === "asc" ? "ascending" : "descending") : "none"}>
                    <button
                      className="hover:text-brand-500"
                      onClick={() => {
                        if (sort === k) setOrder(order === "asc" ? "desc" : "asc");
                        else {
                          setSort(k);
                          setOrder("asc");
                        }
                      }}
                    >
                      {l} {sort === k ? (order === "asc" ? "▲" : "▼") : ""}
                    </button>
                  </th>
                ))}
                <th className="px-3 py-3">Genres / moods</th>
              </tr>
            </thead>
            <tbody>
              {data.items.map((s) => (
                <tr key={s.id} className="cursor-pointer border-b border-zinc-100 last:border-0 hover:bg-zinc-50 dark:border-white/5 dark:hover:bg-white/5" onClick={() => setSel(s)}>
                  <td className="px-3 py-2">
                    <button className="flex items-center gap-3 text-left focus:outline-none focus-visible:underline" onClick={() => setSel(s)}>
                      <Art id={s.cover_art} size={36} />
                      <span className="line-clamp-1 font-medium">{s.title}</span>
                    </button>
                  </td>
                  <td className="px-3 py-2 muted">{s.artist}</td>
                  <td className="px-3 py-2 tabular-nums">{s.year || ""}</td>
                  <td className="px-3 py-2 tabular-nums">{s.bpm ? Math.round(s.bpm) : ""}</td>
                  <td className="px-3 py-2">{s.camelot || ""}</td>
                  <td className="px-3 py-2">{s.energy != null ? <Meter v={s.energy} /> : ""}</td>
                  <td className="px-3 py-2">
                    <StatusChip s={s.status} />
                  </td>
                  <td className="px-3 py-2">
                    <div className="flex flex-wrap gap-1">
                      {[...(s.genres || []).slice(0, 2), ...(s.moods || []).slice(0, 2)].map((g) => (
                        <span key={g} className="chip">
                          {g}
                        </span>
                      ))}
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {data && pages > 1 && (
        <div className="mt-4 flex items-center justify-center gap-3">
          <button className="btn-secondary" disabled={page <= 1} onClick={() => setPage(page - 1)}>
            Previous
          </button>
          <span className="text-sm muted">
            Page {page} of {pages}
          </span>
          <button className="btn-secondary" disabled={page >= pages} onClick={() => setPage(page + 1)}>
            Next
          </button>
        </div>
      )}
      <Modal open={!!sel} onClose={() => setSel(null)} title={sel?.title ?? ""}>
        {sel && <SongDetails s={sel} onRelearn={canRelearn ? () => relearn(sel.id) : undefined} />}
      </Modal>
    </section>
  );
}

function Meter({ v }: { v: number }) {
  return (
    <div className="h-1.5 w-16 overflow-hidden rounded-full bg-zinc-200 dark:bg-white/10" title={v.toFixed(2)}>
      <div className="h-full bg-gradient-to-r from-brand-500 to-accent-500" style={{ width: `${v * 100}%` }} />
    </div>
  );
}

export function StatusChip({ s }: { s: string }) {
  const cls =
    s === "learned"
      ? "bg-emerald-500/15 text-emerald-600 dark:text-emerald-400"
      : s === "failed"
        ? "bg-red-500/15 text-red-600 dark:text-red-400"
        : s === "learning"
          ? "bg-brand-500/15 text-brand-600"
          : "bg-zinc-500/15";
  return <span className={`chip ${cls}`}>{s}</span>;
}

function SongDetails({ s, onRelearn }: { s: Song; onRelearn?: () => void }) {
  const src = s.sources || {};
  const row = (k: string, label: string, v: any) =>
    v === null || v === undefined || v === "" || (Array.isArray(v) && !v.length) ? null : (
      <div className="flex justify-between gap-4 border-b border-zinc-100 py-1.5 text-sm dark:border-white/5">
        <dt className="muted">{label}</dt>
        <dd className="text-right">
          {Array.isArray(v) ? v.join(", ") : String(v)}
          {src[k] && <span className="ml-2 chip">{src[k]}</span>}
        </dd>
      </div>
    );
  return (
    <div>
      <div className="flex gap-4">
        <Art id={s.cover_art} size={120} />
        <div>
          <div className="text-lg font-semibold">{s.artist}</div>
          <div className="muted">
            {s.album}
            {s.year ? ` · ${s.year}` : ""}
          </div>
          <div className="mt-2 flex gap-2">
            <StatusChip s={s.status} />
            <span className="chip">{fmtDuration(s.duration)}</span>
          </div>
          {s.status === "learned" && <SongChips s={s} />}
        </div>
      </div>
      {s.vibe_text && <p className="mt-4 rounded-xl bg-brand-600/10 p-3 text-sm italic">“{s.vibe_text}”</p>}
      {s.error && <p className="mt-4 rounded-xl bg-red-500/10 p-3 text-sm text-red-600">Error: {s.error}</p>}
      <dl className="mt-4">
        {row("bpm", "BPM", s.bpm ? Math.round(s.bpm * 10) / 10 : null)}
        {row("key", "Key", s.key ? `${s.key} ${s.scale} (${s.camelot})` : null)}
        {row("energy", "Energy", s.energy?.toFixed(2))}
        {row("danceability", "Danceability", s.danceability?.toFixed(2))}
        {row("valence", "Valence", s.valence?.toFixed(2))}
        {row("loudness", "Loudness (LUFS)", s.loudness?.toFixed(1))}
        {row("instrumentalness", "Instrumentalness", s.instrumentalness?.toFixed(2))}
        {row("genres", "Genres", s.genres)}
        {row("subgenres", "Subgenres", s.subgenres)}
        {row("moods", "Moods", s.moods)}
        {row("language", "Language", s.language)}
        {row("", "Tag genres", s.tag_genres)}
        {row("api_tags", "Community tags", s.api_tags)}
        {row("", "Decade", s.decade ? `${s.decade}s` : null)}
        {row("", "Plays", s.play_count)}
        {row("", "Learned", s.learned_at ? fmtDate(s.learned_at) : null)}
      </dl>
      {onRelearn && (
        <button className="btn-secondary mt-4" onClick={onRelearn}>
          Re-learn this song
        </button>
      )}
    </div>
  );
}
