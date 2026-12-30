import { useEffect, useState } from "react";
import { api, fmtMinutes } from "../api";
import type { NdPlaylist } from "../types";
import { Art, Empty, ErrorBox, Loading } from "./ui";

export function PlaylistPicker({ value, onChange, refreshKey }: { value: string | null; onChange: (id: string, pl: NdPlaylist) => void; refreshKey?: number }) {
  const [pls, setPls] = useState<NdPlaylist[] | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [q, setQ] = useState("");
  const load = () => {
    setErr(null);
    api<{ playlists: NdPlaylist[] }>("/api/navidrome/playlists")
      .then((r) => setPls(r.playlists))
      .catch((e) => setErr(e.message));
  };
  useEffect(load, [refreshKey]);
  if (err) return <ErrorBox error={err} onRetry={load} />;
  if (!pls) return <Loading text="Loading your Navidrome playlists…" />;
  if (!pls.length) return <Empty title="No playlists found">Create one in the Create tab first.</Empty>;
  const shown = pls.filter((p) => p.name.toLowerCase().includes(q.toLowerCase()));
  return (
    <div>
      <label htmlFor="plq" className="sr-only">
        Filter playlists
      </label>
      <input id="plq" className="input mb-3" placeholder="Filter playlists…" value={q} onChange={(e) => setQ(e.target.value)} />
      <ul className="max-h-[420px] space-y-1 overflow-auto pr-1" role="listbox" aria-label="Playlists">
        {shown.map((p) => (
          <li key={p.id}>
            <button
              role="option"
              aria-selected={value === p.id}
              onClick={() => onChange(p.id, p)}
              className={`flex w-full items-center gap-3 rounded-xl p-2 text-left transition focus:outline-none focus-visible:ring-2 focus-visible:ring-brand-400 ${
                value === p.id ? "bg-brand-600/15 ring-1 ring-brand-500/40" : "hover:bg-zinc-100 dark:hover:bg-white/5"
              }`}
            >
              <Art id={p.coverArt} size={44} />
              <span className="min-w-0">
                <span className="block truncate font-semibold">{p.name}</span>
                <span className="block text-xs muted">
                  {p.songCount} songs · {fmtMinutes(p.duration)}
                </span>
              </span>
            </button>
          </li>
        ))}
      </ul>
    </div>
  );
}
