import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { api, fmtDate } from "../api";
import { PlaylistDiff } from "../components/Diff";
import { PlaylistPreview } from "../components/PlaylistPreview";
import { useToast } from "../components/Toast";
import { Empty, ErrorBox, Loading, Modal, PageHeader } from "../components/ui";
import type { HistoryItem } from "../types";

export default function HistoryPage() {
  const toast = useToast();
  const nav = useNavigate();
  const [items, setItems] = useState<HistoryItem[] | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [open, setOpen] = useState<HistoryItem | null>(null);
  const [detail, setDetail] = useState<HistoryItem | null>(null);
  const [filter, setFilter] = useState("");
  const load = () =>
    api<{ items: HistoryItem[] }>("/api/history")
      .then((r) => setItems(r.items))
      .catch((e) => setErr(e.message));
  useEffect(() => {
    load();
  }, []);
  useEffect(() => {
    setDetail(null);
    if (open?.kind === "edit") api<HistoryItem>(`/api/history/${open.id}`).then(setDetail);
  }, [open]);
  const del = async (h: HistoryItem) => {
    if (!confirm(`Delete “${h.name}” from Harmonic history? (Your Navidrome playlist is not affected.)`)) return;
    try {
      await api(`/api/history/${h.id}`, { method: "DELETE" });
      setItems((x) => x?.filter((i) => i.id !== h.id) ?? null);
      toast("success", "Deleted from history");
    } catch (e: any) {
      toast("error", e.message);
    }
  };
  const regen = (h: HistoryItem) => {
    if (h.kind === "create") nav("/create", { state: { params: h.params, autorun: true } });
    else if (h.kind === "extend") nav("/extend");
    else nav("/edit");
  };
  if (err) return <ErrorBox error={err} onRetry={load} />;
  if (!items) return <Loading />;
  const shown = items.filter((i) => !filter || i.kind === filter);
  return (
    <div>
      <PageHeader
        title="History"
        subtitle="Everything your DJ has made or changed."
        actions={
          <select aria-label="Filter by type" className="input w-40" value={filter} onChange={(e) => setFilter(e.target.value)}>
            <option value="">All</option>
            <option value="create">Created</option>
            <option value="extend">Extended</option>
            <option value="edit">Edits</option>
          </select>
        }
      />
      {shown.length === 0 && <Empty title="Nothing here yet">Playlists you create, extend or edit will show up here.</Empty>}
      <ul className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
        {shown.map((h) => (
          <li key={h.id} className="card flex gap-4 p-4">
            {h.cover ? (
              <img src={h.cover} alt="" className="h-20 w-20 shrink-0 rounded-xl object-cover" />
            ) : (
              <div className="grid h-20 w-20 shrink-0 place-items-center rounded-xl bg-gradient-to-br from-brand-600/60 to-accent-500/60 text-2xl text-white" aria-hidden="true">
                {h.kind === "edit" ? "✎" : "♫"}
              </div>
            )}
            <div className="min-w-0 flex-1">
              <div className="flex items-center gap-2">
                <span className="chip uppercase">{h.kind}</span>
                <span className={`chip ${h.status === "saved" || h.status === "applied" ? "bg-emerald-500/15 text-emerald-600" : ""}`}>{h.status}</span>
              </div>
              <h3 className="mt-1 truncate font-semibold">{h.name || "Untitled"}</h3>
              <p className="truncate text-xs muted">{h.kind === "edit" ? h.summary?.text || h.params?.instruction : `${h.tracks.length} tracks`}</p>
              <p className="text-xs muted">{fmtDate(h.created_at)}</p>
              <div className="mt-2 flex flex-wrap gap-1">
                <button className="btn-ghost px-2 py-1 text-xs" onClick={() => setOpen(h)}>
                  Open
                </button>
                {h.kind !== "edit" && (
                  <button className="btn-ghost px-2 py-1 text-xs" onClick={() => regen(h)}>
                    Re-generate
                  </button>
                )}
                <button className="btn-ghost px-2 py-1 text-xs text-red-500" onClick={() => del(h)}>
                  Delete
                </button>
              </div>
            </div>
          </li>
        ))}
      </ul>
      <Modal open={!!open} onClose={() => { setOpen(null); load(); }} title={open?.name || ""}>
        {open && open.kind !== "edit" && <PlaylistPreview historyId={open.id} />}
        {open && open.kind === "edit" && (
          <div>
            <p className="text-sm">
              <strong>Instruction:</strong> {open.params?.instruction}
            </p>
            <p className="mb-4 text-sm muted">{open.summary?.text}</p>
            {detail ? <PlaylistDiff before={detail.summary?.before || []} after={detail.summary?.after || detail.tracks} songs={detail.songs || {}} /> : <Loading />}
            {detail?.removals && detail.removals.length > 0 && (
              <div className="mt-4 text-sm">
                <strong>Removal proposals:</strong>
                <ul className="mt-1 space-y-1">
                  {detail.removals.map((r) => (
                    <li key={r.id}>
                      {detail.songs?.[r.song_id]?.title ?? r.song_id} — <span className="chip">{r.status}</span> <span className="muted">{r.reason}</span>
                    </li>
                  ))}
                </ul>
              </div>
            )}
          </div>
        )}
      </Modal>
    </div>
  );
}
