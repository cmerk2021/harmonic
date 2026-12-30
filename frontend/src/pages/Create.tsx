import { FormEvent, useEffect, useState } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import { api } from "../api";
import { JobLog } from "../components/JobLog";
import { LearnedWarning } from "../components/LearnedWarning";
import { PlaylistPreview } from "../components/PlaylistPreview";
import { useToast } from "../components/Toast";
import { DiscoverySlider, MultiSelect, NumberPair, PageHeader, Spinner, Toggle } from "../components/ui";
import { useFacets } from "../components/useFacets";
import { isFinal, useJob } from "../components/useJob";
import type { HistoryItem } from "../types";

type N = number | "";
export interface BuildForm {
  description: string;
  name: string;
  lengthMode: "minutes" | "count";
  durationMode: "about" | "min" | "max" | "range";
  target_minutes: N;
  min_minutes: N;
  max_minutes: N;
  target_count: N;
  bpm_min: N;
  bpm_max: N;
  include_genres: string[];
  exclude_genres: string[];
  moods: string[];
  year_min: N;
  year_max: N;
  energy_min: number;
  energy_max: number;
  discovery: number;
  optimize_flow: boolean;
  generate_cover: boolean;
}

const DEFAULT: BuildForm = {
  description: "",
  name: "",
  lengthMode: "minutes",
  durationMode: "about",
  target_minutes: 60,
  min_minutes: 60,
  max_minutes: 120,
  target_count: 20,
  bpm_min: "",
  bpm_max: "",
  include_genres: [],
  exclude_genres: [],
  moods: [],
  year_min: "",
  year_max: "",
  energy_min: 0,
  energy_max: 1,
  discovery: 0.5,
  optimize_flow: true,
  generate_cover: true,
};

export function formFromParams(p: Record<string, any>): BuildForm {
  return {
    ...DEFAULT,
    description: p.description ?? "",
    name: p.name ?? "",
    lengthMode: p.target_count && !p.target_minutes && !p.min_minutes && !p.max_minutes ? "count" : "minutes",
    durationMode: p.min_minutes && p.max_minutes ? "range" : p.min_minutes ? "min" : p.max_minutes ? "max" : "about",
    target_minutes: p.target_minutes ?? 60,
    min_minutes: p.min_minutes ?? 60,
    max_minutes: p.max_minutes ?? 120,
    target_count: p.target_count ?? 20,
    bpm_min: p.bpm_min ?? "",
    bpm_max: p.bpm_max ?? "",
    include_genres: p.include_genres ?? [],
    exclude_genres: p.exclude_genres ?? [],
    moods: p.moods ?? [],
    year_min: p.year_min ?? "",
    year_max: p.year_max ?? "",
    energy_min: p.energy_min ?? 0,
    energy_max: p.energy_max ?? 1,
    discovery: p.discovery ?? 0.5,
    optimize_flow: p.optimize_flow ?? true,
    generate_cover: p.generate_cover ?? true,
  };
}

function toPayload(f: BuildForm) {
  const n = (v: N) => (v === "" ? null : v);
  return {
    description: f.description,
    name: f.name || null,
    target_minutes: f.lengthMode === "minutes" && f.durationMode === "about" ? n(f.target_minutes) : null,
    min_minutes: f.lengthMode === "minutes" && (f.durationMode === "min" || f.durationMode === "range") ? n(f.min_minutes) : null,
    max_minutes: f.lengthMode === "minutes" && (f.durationMode === "max" || f.durationMode === "range") ? n(f.max_minutes) : null,
    target_count: f.lengthMode === "count" ? n(f.target_count) : null,
    bpm_min: n(f.bpm_min),
    bpm_max: n(f.bpm_max),
    include_genres: f.include_genres,
    exclude_genres: f.exclude_genres,
    moods: f.moods,
    year_min: n(f.year_min),
    year_max: n(f.year_max),
    energy_min: f.energy_min > 0 ? f.energy_min : null,
    energy_max: f.energy_max < 1 ? f.energy_max : null,
    discovery: f.discovery,
    optimize_flow: f.optimize_flow,
    generate_cover: f.generate_cover,
  };
}

function MinutesInput({ label, value, onChange }: { label: string; value: N; onChange: (v: N) => void }) {
  return <input aria-label={label} type="number" min={1} max={1440} className="input" value={value} onChange={(e) => onChange(e.target.value === "" ? "" : +e.target.value)} />;
}

const hm = (m: number) => (m >= 60 ? `${Math.floor(m / 60)} h${m % 60 ? ` ${Math.round(m % 60)} min` : ""}` : `${m} min`);

function durationHint(f: BuildForm): string {
  const v = (x: N) => (x === "" ? 0 : x);
  switch (f.durationMode) {
    case "min":
      return `At least ${hm(v(f.min_minutes))}. The DJ aims just over that (up to ${hm(Math.round(v(f.min_minutes) * 1.25))}).`;
    case "max":
      return `No more than ${hm(v(f.max_minutes))}. The DJ fills it close to the cap (at least ${hm(Math.round(v(f.max_minutes) * 0.8))}).`;
    case "range":
      return v(f.min_minutes) > v(f.max_minutes) ? "Minimum is larger than maximum." : `Between ${hm(v(f.min_minutes))} and ${hm(v(f.max_minutes))}.`;
    default:
      return `About ${hm(v(f.target_minutes))} (±5%), based on real track lengths.`;
  }
}

export default function CreatePage() {
  const loc = useLocation();
  const nav = useNavigate();
  const toast = useToast();
  const facets = useFacets();
  const [f, setF] = useState<BuildForm>(DEFAULT);
  const [jobId, setJobId] = useState<number | null>(null);
  const [historyId, setHistoryId] = useState<number | null>(null);
  const [busy, setBusy] = useState(false);
  const job = useJob(jobId);
  const set = <K extends keyof BuildForm>(k: K, v: BuildForm[K]) => setF((x) => ({ ...x, [k]: v }));

  useEffect(() => {
    const st = loc.state as { params?: Record<string, any>; autorun?: boolean } | null;
    if (st?.params) {
      const form = formFromParams(st.params);
      setF(form);
      setHistoryId(null);
      setJobId(null);
      if (st.autorun) run(toPayload(form));
      nav(loc.pathname, { replace: true, state: null });
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [loc.state]);

  useEffect(() => {
    if (job && isFinal(job)) {
      if (job.status === "done" && job.result?.history_id) setHistoryId(job.result.history_id);
      if (job.status === "failed") toast("error", job.error || "Build failed");
    }
  }, [job?.status]); // eslint-disable-line react-hooks/exhaustive-deps

  const run = async (payload: Record<string, any>) => {
    setBusy(true);
    setHistoryId(null);
    try {
      const r = await api<{ job_id: number }>("/api/build", { body: payload });
      setJobId(r.job_id);
    } catch (e: any) {
      toast("error", e.message);
    } finally {
      setBusy(false);
    }
  };
  const submit = (e: FormEvent) => {
    e.preventDefault();
    run(toPayload(f));
  };
  const running = job && !isFinal(job);
  const genreOpts = facets ? [...facets.genres, ...facets.subgenres] : [];

  return (
    <div>
      <PageHeader title="Create" subtitle="Describe a playlist and your DJ will build it from your library." />
      <LearnedWarning />
      <div className="grid gap-6 lg:grid-cols-[minmax(0,420px)_1fr]">
        <form onSubmit={submit} className="card h-fit space-y-5">
          <div>
            <label className="label" htmlFor="desc">
              Describe your playlist *
            </label>
            <textarea
              id="desc"
              className="input min-h-[110px]"
              required
              placeholder="e.g. Sunset rooftop party — warm disco and nu-funk that slowly builds into upbeat house"
              value={f.description}
              onChange={(e) => set("description", e.target.value)}
            />
          </div>
          <div>
            <label className="label" htmlFor="name">
              Playlist name (optional)
            </label>
            <input id="name" className="input" placeholder="Let the DJ suggest one" value={f.name} onChange={(e) => set("name", e.target.value)} />
          </div>
          <fieldset className="space-y-2">
            <legend className="label">Target length</legend>
            <div className="flex rounded-xl bg-zinc-100 p-1 dark:bg-white/5" role="radiogroup" aria-label="Length by">
              {(["minutes", "count"] as const).map((m) => (
                <button
                  key={m}
                  type="button"
                  role="radio"
                  aria-checked={f.lengthMode === m}
                  onClick={() => set("lengthMode", m)}
                  className={`flex-1 rounded-lg px-3 py-1.5 text-sm font-semibold transition ${f.lengthMode === m ? "bg-white shadow dark:bg-white/15" : "muted"}`}
                >
                  {m === "minutes" ? "Duration" : "Track count"}
                </button>
              ))}
            </div>
            {f.lengthMode === "minutes" ? (
              <>
                <div className="flex items-center gap-2">
                  <select aria-label="Duration goal" className="input w-36" value={f.durationMode} onChange={(e) => set("durationMode", e.target.value as BuildForm["durationMode"])}>
                    <option value="about">About</option>
                    <option value="min">At least</option>
                    <option value="max">No more than</option>
                    <option value="range">Between</option>
                  </select>
                  {f.durationMode === "about" && <MinutesInput label="Minutes" value={f.target_minutes} onChange={(v) => set("target_minutes", v)} />}
                  {(f.durationMode === "min" || f.durationMode === "range") && <MinutesInput label="Minimum minutes" value={f.min_minutes} onChange={(v) => set("min_minutes", v)} />}
                  {f.durationMode === "range" && <span className="muted">–</span>}
                  {(f.durationMode === "max" || f.durationMode === "range") && <MinutesInput label="Maximum minutes" value={f.max_minutes} onChange={(v) => set("max_minutes", v)} />}
                  <span className="text-sm muted">min</span>
                </div>
                <p className="text-xs muted">{durationHint(f)}</p>
              </>
            ) : (
              <input aria-label="Track count" type="number" min={1} max={500} className="input" value={f.target_count} onChange={(e) => set("target_count", e.target.value === "" ? "" : +e.target.value)} />
            )}
          </fieldset>
          <NumberPair label="BPM range" min={f.bpm_min} max={f.bpm_max} onMin={(v) => set("bpm_min", v)} onMax={(v) => set("bpm_max", v)} />
          <MultiSelect label="Include genres" options={genreOpts} value={f.include_genres} onChange={(v) => set("include_genres", v)} />
          <MultiSelect label="Exclude genres" options={genreOpts} value={f.exclude_genres} onChange={(v) => set("exclude_genres", v)} />
          <MultiSelect label="Moods" options={facets?.moods ?? []} value={f.moods} onChange={(v) => set("moods", v)} />
          <NumberPair
            label="Era / years"
            min={f.year_min}
            max={f.year_max}
            onMin={(v) => set("year_min", v)}
            onMax={(v) => set("year_max", v)}
            placeholder={[String(facets?.year_min ?? "from"), String(facets?.year_max ?? "to")]}
          />
          <div>
            <span className="label">
              Energy range: {Math.round(f.energy_min * 100)}–{Math.round(f.energy_max * 100)}
            </span>
            <div className="flex items-center gap-3">
              <input aria-label="Minimum energy" type="range" min={0} max={1} step={0.05} value={f.energy_min} onChange={(e) => set("energy_min", Math.min(+e.target.value, f.energy_max))} className="w-full" />
              <input aria-label="Maximum energy" type="range" min={0} max={1} step={0.05} value={f.energy_max} onChange={(e) => set("energy_max", Math.max(+e.target.value, f.energy_min))} className="w-full" />
            </div>
          </div>
          <DiscoverySlider value={f.discovery} onChange={(v) => set("discovery", v)} />
          <Toggle
            checked={f.optimize_flow}
            onChange={(v) => set("optimize_flow", v)}
            label="Optimize track order / flow"
            hint="Smooth BPM, harmonic key and energy transitions with a deliberate arc."
          />
          <label className="flex items-center gap-2 text-sm">
            <input type="checkbox" checked={f.generate_cover} onChange={(e) => set("generate_cover", e.target.checked)} className="h-4 w-4 accent-brand-600" />
            Generate cover art
          </label>
          <button className="btn-primary w-full py-3 text-base" disabled={busy || !!running || !f.description.trim() || (f.lengthMode === "minutes" && f.durationMode === "range" && f.min_minutes !== "" && f.max_minutes !== "" && f.min_minutes > f.max_minutes)}>
            {(busy || running) && <Spinner className="h-4 w-4" />} {running ? "Building…" : "Build playlist"}
          </button>
        </form>
        <div className="min-w-0 space-y-6">
          {job && (!isFinal(job) || job.status !== "done" || !historyId) && <JobLog job={job} />}
          {historyId && (
            <PlaylistPreview
              key={historyId}
              historyId={historyId}
              onRegenerate={() => run(toPayload(f))}
              onTweak={(h: HistoryItem, instruction) => run({ ...toPayload(f), history_id: h.id, tweak: instruction, previous_ids: h.tracks, name: h.name })}
            />
          )}
          {!job && !historyId && (
            <div className="grid h-full min-h-[300px] place-items-center rounded-3xl border border-dashed border-zinc-300 p-10 text-center dark:border-white/10">
              <div>
                <div className="text-5xl" aria-hidden="true">
                  🎧
                </div>
                <p className="mt-3 font-semibold">Your playlist will appear here</p>
                <p className="mt-1 text-sm muted">You'll see the DJ's progress live, then preview, tweak and save.</p>
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
