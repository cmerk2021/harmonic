import { useEffect, useState } from "react";
import { api, fmtMinutes } from "../api";
import type { HistoryItem } from "../types";
import { FlowChart } from "./FlowChart";
import { useToast } from "./Toast";
import { EditableTrackList } from "./TrackList";
import { Spinner } from "./ui";

function goalText(p: Record<string, any> = {}): string | null {
  const m = (x: number) => fmtMinutes(x * 60);
  if (p.min_minutes && p.max_minutes) return `${m(p.min_minutes)}–${m(p.max_minutes)}`;
  if (p.min_minutes) return `≥ ${m(p.min_minutes)}`;
  if (p.max_minutes) return `≤ ${m(p.max_minutes)}`;
  if (p.target_minutes) return `~${m(p.target_minutes)}`;
  return null;
}

export function PlaylistPreview({
  historyId,
  onRegenerate,
  onTweak,
}: {
  historyId: number;
  onRegenerate?: (h: HistoryItem) => void;
  onTweak?: (h: HistoryItem, instruction: string) => void;
}) {
  const toast = useToast();
  const [h, setH] = useState<HistoryItem | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [tweak, setTweak] = useState("");
  const [name, setName] = useState("");

  useEffect(() => {
    setH(null);
    api<HistoryItem>(`/api/history/${historyId}`)
      .then((x) => {
        setH(x);
        setName(x.name);
      })
      .catch((e) => setErr(e.message));
  }, [historyId]);

  if (err) return <p className="text-red-500">{err}</p>;
  if (!h) return null;
  const flowOn = h.params?.optimize_flow !== false;
  const orig = new Set<string>(h.summary?.original_ids || []);
  const newIds = h.kind === "extend" ? new Set(h.tracks.filter((t) => !orig.has(t))) : undefined;
  const saved = h.status === "saved";

  const updateTracks = async (tracks: string[], newName?: string) => {
    setH({ ...h, tracks });
    try {
      const r = await api<HistoryItem>(`/api/history/${h.id}/tracks`, { method: "PUT", body: { tracks, name: newName } });
      setH(r);
    } catch (e: any) {
      toast("error", e.message);
    }
  };
  const save = async () => {
    setBusy("save");
    try {
      if (name !== h.name) await updateTracks(h.tracks, name);
      const r = await api<{ playlist_id: string; cover_message?: string; cover_uploaded: boolean }>(`/api/history/${h.id}/save`, { method: "POST" });
      toast("success", `Saved “${name}” to Navidrome.`);
      if (r.cover_message && !r.cover_uploaded) toast("info", r.cover_message);
      setH({ ...h, name, status: "saved", navidrome_playlist_id: r.playlist_id, cover_uploaded: r.cover_uploaded });
    } catch (e: any) {
      toast("error", e.message);
    } finally {
      setBusy(null);
    }
  };
  const regenCover = async () => {
    setBusy("cover");
    try {
      const r = await api<{ cover: string; method: string }>(`/api/history/${h.id}/cover`, { method: "POST" });
      setH({ ...h, cover: r.cover, cover_uploaded: false });
      toast("success", `New cover generated (${r.method}).`);
      if (saved) {
        const u = await api<{ message: string; cover_uploaded: boolean }>(`/api/history/${h.id}/upload-cover`, { method: "POST" });
        toast(u.cover_uploaded ? "success" : "info", u.message);
      }
    } catch (e: any) {
      toast("error", e.message);
    } finally {
      setBusy(null);
    }
  };

  return (
    <div className="animate-fadein space-y-5">
      <div className="card flex flex-col gap-5 sm:flex-row">
        <div className="relative shrink-0">
          {h.cover ? (
            <img src={h.cover} alt={`Cover for ${h.name}`} className="h-48 w-48 rounded-2xl object-cover shadow-xl sm:h-56 sm:w-56" />
          ) : (
            <div className="grid h-48 w-48 place-items-center rounded-2xl bg-gradient-to-br from-brand-600 to-accent-500 text-white sm:h-56 sm:w-56">No cover</div>
          )}
          <button className="btn-secondary absolute bottom-2 right-2 px-2 py-1 text-xs" onClick={regenCover} disabled={!!busy}>
            {busy === "cover" ? <Spinner className="h-4 w-4" /> : "↻"} Cover
          </button>
        </div>
        <div className="min-w-0 flex-1">
          <span className="chip uppercase">{h.kind === "extend" ? "Extended" : "New playlist"}</span>
          <label className="sr-only" htmlFor="plname">
            Playlist name
          </label>
          <input
            id="plname"
            className="mt-2 w-full bg-transparent text-3xl font-extrabold tracking-tight outline-none focus:ring-0"
            value={name}
            onChange={(e) => setName(e.target.value)}
            disabled={saved}
          />
          <p className="mt-1 text-sm muted">{h.description}</p>
          <div className="mt-3 flex flex-wrap gap-2 text-sm">
            <span className="chip">{h.tracks.length} tracks</span>
            <span className="chip">{fmtMinutes(h.total_seconds || 0)}</span>
            {goalText(h.params) && <span className="chip">Goal: {goalText(h.params)}</span>}
            {h.summary?.flow_score != null && <span className="chip">Flow score {Math.round(h.summary.flow_score * 100)}</span>}
            {(h.summary?.genres || []).slice(0, 3).map((g: string) => (
              <span key={g} className="chip bg-brand-600/10 text-brand-700 dark:text-brand-300">
                {g}
              </span>
            ))}
            {(h.summary?.moods || []).slice(0, 3).map((g: string) => (
              <span key={g} className="chip bg-accent-500/10 text-accent-500">
                {g}
              </span>
            ))}
          </div>
          <div className="mt-5 flex flex-wrap gap-2">
            {!saved ? (
              <button className="btn-primary" onClick={save} disabled={!!busy || !h.tracks.length}>
                {busy === "save" && <Spinner className="h-4 w-4" />} Save to Navidrome
              </button>
            ) : (
              <span className="chip bg-emerald-500/15 px-3 py-1.5 text-sm text-emerald-600">✓ Saved to Navidrome{h.cover_uploaded ? " with cover" : ""}</span>
            )}
            {onRegenerate && (
              <button className="btn-secondary" onClick={() => onRegenerate(h)} disabled={!!busy}>
                Regenerate
              </button>
            )}
          </div>
          {onTweak && !saved && (
            <form
              className="mt-4 flex gap-2"
              onSubmit={(e) => {
                e.preventDefault();
                if (tweak.trim()) onTweak(h, tweak.trim());
              }}
            >
              <label htmlFor="tweak" className="sr-only">
                Tweak instruction
              </label>
              <input id="tweak" className="input" placeholder="Tweak: e.g. “more 80s synth, fewer ballads”" value={tweak} onChange={(e) => setTweak(e.target.value)} />
              <button className="btn-secondary" disabled={!tweak.trim()}>
                Tweak
              </button>
            </form>
          )}
        </div>
      </div>
      {flowOn && <FlowChart ids={h.tracks} songs={h.songs || {}} transitions={h.transitions} />}
      <div className="card">
        <div className="mb-2 flex items-center justify-between">
          <h3 className="font-semibold">Tracks</h3>
          {!saved && <span className="text-xs muted">Drag to reorder · ✕ to remove</span>}
        </div>
        {newIds && <p className="mb-2 text-xs muted">Highlighted tracks are new additions.</p>}
        <EditableTrackList ids={h.tracks} songs={h.songs || {}} transitions={h.transitions} onChange={(t) => updateTracks(t)} showTransitions={flowOn} editable={!saved} newIds={newIds} />
      </div>
    </div>
  );
}
