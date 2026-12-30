import { ReactNode, useState } from "react";
import { artUrl } from "../api";

export function Spinner({ className = "h-5 w-5" }: { className?: string }) {
  return (
    <svg className={`animate-spin ${className}`} viewBox="0 0 24 24" aria-hidden="true">
      <circle cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="3" fill="none" opacity=".25" />
      <path d="M22 12a10 10 0 0 1-10 10" stroke="currentColor" strokeWidth="3" fill="none" />
    </svg>
  );
}

export function Loading({ text = "Loading…" }: { text?: string }) {
  return (
    <div className="flex items-center gap-3 p-8 muted" role="status">
      <Spinner /> {text}
    </div>
  );
}

export function ErrorBox({ error, onRetry }: { error: string; onRetry?: () => void }) {
  return (
    <div role="alert" className="rounded-xl border border-red-500/30 bg-red-500/10 p-4 text-sm text-red-700 dark:text-red-300">
      <div className="font-semibold">Something went wrong</div>
      <div className="mt-1">{error}</div>
      {onRetry && (
        <button className="btn-secondary mt-3" onClick={onRetry}>
          Try again
        </button>
      )}
    </div>
  );
}

export function Empty({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <div className="rounded-2xl border border-dashed border-zinc-300 p-10 text-center dark:border-white/15">
      <div className="text-lg font-semibold">{title}</div>
      {children && <div className="mt-2 text-sm muted">{children}</div>}
    </div>
  );
}

export function PageHeader({ title, subtitle, actions }: { title: string; subtitle?: ReactNode; actions?: ReactNode }) {
  return (
    <div className="mb-6 flex flex-wrap items-end justify-between gap-4">
      <div>
        <h1 className="text-3xl font-extrabold tracking-tight">{title}</h1>
        {subtitle && <p className="mt-1 muted">{subtitle}</p>}
      </div>
      {actions && <div className="flex flex-wrap gap-2">{actions}</div>}
    </div>
  );
}

export function Art({ id, size = 64, className = "" }: { id?: string | null; size?: number; className?: string }) {
  const [err, setErr] = useState(false);
  const url = artUrl(id, size > 100 ? 600 : 150);
  return url && !err ? (
    <img
      src={url}
      alt=""
      loading="lazy"
      onError={() => setErr(true)}
      className={`shrink-0 rounded-lg object-cover ${className}`}
      style={{ width: size, height: size }}
    />
  ) : (
    <div
      className={`shrink-0 rounded-lg bg-gradient-to-br from-brand-600/60 to-accent-500/60 ${className}`}
      style={{ width: size, height: size }}
      aria-hidden="true"
    />
  );
}

export function Toggle({ checked, onChange, label, hint }: { checked: boolean; onChange: (v: boolean) => void; label: string; hint?: string }) {
  return (
    <label className="flex cursor-pointer items-start gap-3">
      <button
        type="button"
        role="switch"
        aria-checked={checked}
        onClick={() => onChange(!checked)}
        className={`mt-0.5 relative h-6 w-11 shrink-0 rounded-full transition focus:outline-none focus-visible:ring-2 focus-visible:ring-brand-400 ${
          checked ? "bg-brand-600" : "bg-zinc-300 dark:bg-white/20"
        }`}
      >
        <span className={`absolute top-0.5 h-5 w-5 rounded-full bg-white shadow transition ${checked ? "left-[22px]" : "left-0.5"}`} />
      </button>
      <span>
        <span className="text-sm font-medium">{label}</span>
        {hint && <span className="block text-xs muted">{hint}</span>}
      </span>
    </label>
  );
}

export function DiscoverySlider({ value, onChange }: { value: number; onChange: (v: number) => void }) {
  return (
    <div>
      <label className="label" htmlFor="discovery">
        Discovery vs Familiar
      </label>
      <input id="discovery" type="range" min={0} max={1} step={0.05} value={value} onChange={(e) => onChange(+e.target.value)} className="w-full" />
      <div className="flex justify-between text-xs muted">
        <span>Familiar favourites</span>
        <span className="font-semibold text-brand-500">{Math.round(value * 100)}%</span>
        <span>Rarely played</span>
      </div>
    </div>
  );
}

export function MultiSelect({
  label,
  options,
  value,
  onChange,
  placeholder = "Type to filter…",
}: {
  label: string;
  options: [string, number][];
  value: string[];
  onChange: (v: string[]) => void;
  placeholder?: string;
}) {
  const [q, setQ] = useState("");
  const [open, setOpen] = useState(false);
  const filtered = options.filter(([o]) => !value.includes(o) && o.toLowerCase().includes(q.toLowerCase())).slice(0, 40);
  const id = `ms-${label.replace(/\W/g, "")}`;
  return (
    <div className="relative">
      <label className="label" htmlFor={id}>
        {label}
      </label>
      <div className="flex min-h-[42px] flex-wrap gap-1 rounded-xl border border-zinc-300 bg-white p-1.5 focus-within:ring-2 focus-within:ring-brand-500/30 dark:border-white/15 dark:bg-black/30">
        {value.map((v) => (
          <span key={v} className="chip gap-1 bg-brand-600/15 text-brand-700 dark:text-brand-300">
            {v}
            <button type="button" aria-label={`Remove ${v}`} onClick={() => onChange(value.filter((x) => x !== v))} className="hover:text-red-500">
              ×
            </button>
          </span>
        ))}
        <input
          id={id}
          className="min-w-[80px] flex-1 bg-transparent px-1 text-sm outline-none"
          value={q}
          placeholder={value.length ? "" : placeholder}
          onChange={(e) => {
            setQ(e.target.value);
            setOpen(true);
          }}
          onFocus={() => setOpen(true)}
          onBlur={() => setTimeout(() => setOpen(false), 150)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && q.trim()) {
              e.preventDefault();
              onChange([...value, filtered[0]?.[0] ?? q.trim()]);
              setQ("");
            }
          }}
        />
      </div>
      {open && filtered.length > 0 && (
        <ul className="absolute z-20 mt-1 max-h-56 w-full overflow-auto rounded-xl border border-zinc-200 bg-white p-1 shadow-xl dark:border-white/10 dark:bg-zinc-900" role="listbox">
          {filtered.map(([o, n]) => (
            <li key={o}>
              <button
                type="button"
                className="flex w-full justify-between rounded-lg px-2 py-1.5 text-left text-sm hover:bg-zinc-100 dark:hover:bg-white/10"
                onMouseDown={(e) => {
                  e.preventDefault();
                  onChange([...value, o]);
                  setQ("");
                }}
              >
                <span>{o}</span>
                <span className="muted">{n}</span>
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

export function NumberPair({
  label,
  min,
  max,
  onMin,
  onMax,
  step = 1,
  placeholder = ["min", "max"],
}: {
  label: string;
  min: number | "";
  max: number | "";
  onMin: (v: number | "") => void;
  onMax: (v: number | "") => void;
  step?: number;
  placeholder?: [string, string];
}) {
  const id = label.replace(/\W/g, "");
  return (
    <div>
      <span className="label">{label}</span>
      <div className="flex items-center gap-2">
        <input aria-label={`${label} minimum`} id={id} type="number" step={step} className="input" value={min} placeholder={placeholder[0]} onChange={(e) => onMin(e.target.value === "" ? "" : +e.target.value)} />
        <span className="muted">–</span>
        <input aria-label={`${label} maximum`} type="number" step={step} className="input" value={max} placeholder={placeholder[1]} onChange={(e) => onMax(e.target.value === "" ? "" : +e.target.value)} />
      </div>
    </div>
  );
}

export function Modal({ open, onClose, title, children }: { open: boolean; onClose: () => void; title: string; children: ReactNode }) {
  if (!open) return null;
  return (
    <div className="fixed inset-0 z-40 flex items-end justify-center bg-black/60 p-0 backdrop-blur-sm sm:items-center sm:p-4" onClick={onClose} role="dialog" aria-modal="true" aria-label={title}>
      <div className="max-h-[92vh] w-full max-w-2xl animate-fadein overflow-auto rounded-t-2xl bg-white p-6 shadow-2xl dark:bg-zinc-900 sm:rounded-2xl" onClick={(e) => e.stopPropagation()}>
        <div className="mb-4 flex items-start justify-between gap-4">
          <h2 className="text-xl font-bold">{title}</h2>
          <button className="btn-ghost px-2 py-1" onClick={onClose} aria-label="Close">
            ✕
          </button>
        </div>
        {children}
      </div>
    </div>
  );
}
