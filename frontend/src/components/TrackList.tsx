import { useState } from "react";
import { fmtDuration } from "../api";
import type { Song, Transition } from "../types";
import { TransitionBadge } from "./FlowChart";
import { Art } from "./ui";

export function SongChips({ s }: { s: Song }) {
  return (
    <div className="mt-1 flex flex-wrap gap-1">
      {s.bpm ? <span className="chip">{Math.round(s.bpm)} BPM</span> : null}
      {s.camelot ? <span className="chip">{s.camelot}</span> : null}
      {s.energy != null ? <span className="chip">⚡ {Math.round(s.energy * 100)}</span> : null}
      {(s.genres || []).slice(0, 2).map((g) => (
        <span key={g} className="chip bg-brand-600/10 text-brand-700 dark:text-brand-300">
          {g}
        </span>
      ))}
      {(s.moods || []).slice(0, 2).map((m) => (
        <span key={m} className="chip bg-accent-500/10 text-accent-500">
          {m}
        </span>
      ))}
    </div>
  );
}

export function TrackRow({ s, index, right, highlight }: { s?: Song; index?: number; right?: React.ReactNode; highlight?: "add" | "remove" }) {
  return (
    <div
      className={`flex items-center gap-3 rounded-xl px-2 py-2 ${
        highlight === "add" ? "bg-emerald-500/10 ring-1 ring-emerald-500/30" : highlight === "remove" ? "bg-red-500/10 line-through opacity-70 ring-1 ring-red-500/30" : ""
      }`}
    >
      {index != null && <span className="w-6 text-right text-xs tabular-nums muted">{index + 1}</span>}
      <Art id={s?.cover_art} size={44} />
      <div className="min-w-0 flex-1">
        <div className="truncate text-sm font-semibold">{s?.title ?? "Unknown song"}</div>
        <div className="truncate text-xs muted">
          {s?.artist}
          {s?.album ? ` · ${s.album}` : ""}
          {s?.year ? ` · ${s.year}` : ""}
        </div>
        {s && s.status === "learned" && <SongChips s={s} />}
        {s && s.status !== "learned" && <span className="chip mt-1 bg-amber-500/15 text-amber-600">not learned</span>}
      </div>
      <span className="hidden text-xs tabular-nums muted sm:block">{fmtDuration(s?.duration)}</span>
      {right}
    </div>
  );
}

/** Editable, drag-and-drop reorderable track list. */
export function EditableTrackList({
  ids,
  songs,
  transitions,
  onChange,
  showTransitions,
  editable = true,
  newIds,
}: {
  ids: string[];
  songs: Record<string, Song>;
  transitions?: Transition[];
  onChange?: (ids: string[]) => void;
  showTransitions?: boolean;
  editable?: boolean;
  newIds?: Set<string>;
}) {
  const [drag, setDrag] = useState<number | null>(null);
  const [over, setOver] = useState<number | null>(null);
  const tByIdx = new Map((transitions || []).map((t) => [`${t.from_id}>${t.to_id}`, t]));
  const move = (from: number, to: number) => {
    if (!onChange || from === to || to < 0 || to >= ids.length) return;
    const next = [...ids];
    const [x] = next.splice(from, 1);
    next.splice(to, 0, x);
    onChange(next);
  };
  return (
    <ol className="space-y-0.5">
      {ids.map((id, i) => (
        <li key={id}>
          <div
            draggable={editable}
            onDragStart={() => setDrag(i)}
            onDragOver={(e) => {
              e.preventDefault();
              setOver(i);
            }}
            onDragEnd={() => {
              setDrag(null);
              setOver(null);
            }}
            onDrop={(e) => {
              e.preventDefault();
              if (drag != null) move(drag, i);
              setDrag(null);
              setOver(null);
            }}
            className={`group rounded-xl transition ${over === i && drag !== i ? "ring-2 ring-brand-500" : ""} ${drag === i ? "opacity-40" : ""} ${
              editable ? "cursor-grab active:cursor-grabbing" : ""
            } hover:bg-zinc-100 dark:hover:bg-white/5`}
          >
            <TrackRow
              s={songs[id]}
              index={i}
              highlight={newIds?.has(id) ? "add" : undefined}
              right={
                editable && (
                  <div className="flex items-center gap-0.5 opacity-100 sm:opacity-0 sm:group-hover:opacity-100 sm:group-focus-within:opacity-100">
                    <button className="btn-ghost px-2 py-1" aria-label="Move up" onClick={() => move(i, i - 1)} disabled={i === 0}>
                      ↑
                    </button>
                    <button className="btn-ghost px-2 py-1" aria-label="Move down" onClick={() => move(i, i + 1)} disabled={i === ids.length - 1}>
                      ↓
                    </button>
                    <button className="btn-ghost px-2 py-1 text-red-500" aria-label="Remove track" onClick={() => onChange?.(ids.filter((x) => x !== id))}>
                      ✕
                    </button>
                  </div>
                )
              }
            />
          </div>
          {showTransitions && i < ids.length - 1 && <TransitionBadge t={tByIdx.get(`${id}>${ids[i + 1]}`)} />}
        </li>
      ))}
    </ol>
  );
}
