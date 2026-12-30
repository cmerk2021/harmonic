import type { Song, Transition } from "../types";

/** Small SVG line chart of BPM and energy across the playlist, with per-transition markers. */
export function FlowChart({ ids, songs, transitions }: { ids: string[]; songs: Record<string, Song>; transitions: Transition[] }) {
  const pts = ids.map((id) => songs[id]).filter(Boolean);
  if (pts.length < 2) return null;
  const W = 600,
    H = 140,
    P = 14;
  const bpms = pts.map((s) => s.bpm ?? 0).filter(Boolean);
  const bmin = Math.min(...bpms, 200),
    bmax = Math.max(...bpms, 60);
  const x = (i: number) => P + (i * (W - 2 * P)) / (pts.length - 1);
  const yb = (b: number) => H - P - ((b - bmin) / Math.max(bmax - bmin, 1)) * (H - 2 * P);
  const ye = (e: number) => H - P - e * (H - 2 * P);
  const line = (vals: (number | null)[], f: (v: number) => number) =>
    vals
      .map((v, i) => (v == null ? null : `${x(i)},${f(v)}`))
      .filter(Boolean)
      .join(" ");
  const bad = new Set(transitions.filter((t) => t.problems.length).map((t) => t.index));
  return (
    <figure className="card">
      <figcaption className="mb-2 flex flex-wrap items-center gap-4 text-xs muted">
        <span className="font-semibold text-zinc-700 dark:text-zinc-200">Flow</span>
        <span className="flex items-center gap-1">
          <span className="h-0.5 w-4 bg-brand-500" /> BPM ({Math.round(bmin)}–{Math.round(bmax)})
        </span>
        <span className="flex items-center gap-1">
          <span className="h-0.5 w-4 bg-accent-500" /> Energy
        </span>
        <span className="flex items-center gap-1">
          <span className="h-2 w-2 rounded-full bg-amber-500" /> Rough transition
        </span>
      </figcaption>
      <svg viewBox={`0 0 ${W} ${H}`} className="h-36 w-full" role="img" aria-label="BPM and energy across the playlist">
        {[...bad].map((i) => (
          <rect key={i} x={x(i)} y={0} width={x(i + 1) - x(i)} height={H} fill="#f59e0b" opacity={0.12} />
        ))}
        <polyline fill="none" stroke="#8b5cf6" strokeWidth={2.5} points={line(pts.map((s) => s.bpm ?? null), yb)} strokeLinejoin="round" />
        <polyline fill="none" stroke="#ec4899" strokeWidth={2.5} points={line(pts.map((s) => s.energy ?? null), ye)} strokeLinejoin="round" strokeDasharray="5 4" />
        {pts.map((s, i) => s.bpm && <circle key={i} cx={x(i)} cy={yb(s.bpm)} r={2.5} fill="#8b5cf6" />)}
      </svg>
    </figure>
  );
}

export function TransitionBadge({ t }: { t?: Transition }) {
  if (!t) return null;
  const good = t.problems.length === 0;
  const parts = [
    t.bpm_delta != null ? `ΔBPM ${Math.round(t.bpm_delta)}` : null,
    t.camelot_distance != null ? `key ${t.camelot_distance === 0 ? "same" : `±${t.camelot_distance}`}` : null,
    t.energy_delta != null ? `Δenergy ${t.energy_delta.toFixed(2)}` : null,
  ].filter(Boolean);
  return (
    <div className={`ml-14 flex items-center gap-2 py-0.5 text-[11px] ${good ? "text-emerald-600 dark:text-emerald-400" : "text-amber-600 dark:text-amber-400"}`} title={t.problems.join(", ")}>
      <span aria-hidden="true">{good ? "↓" : "⚠"}</span>
      <span>{good ? parts.join(" · ") : t.problems.join(", ")}</span>
    </div>
  );
}
