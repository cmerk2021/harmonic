"""Edit existing playlists in natural language.

Safety model:
* Additions are applied directly (no approval).
* The LLM has NO remove tool. It can only *propose* removals, which are stored as
  PendingRemoval rows. Only :func:`apply_removals` removes tracks and it requires
  rows the user approved through the UI.
* Every modification is preceded by a fresh re-fetch (never trust stale indexes)
  and a local snapshot so it can be undone.
"""
from __future__ import annotations

import json
import logging
from typing import Any, Optional

from sqlalchemy import select

from ..db import session_scope
from ..models import PendingRemoval, PlaylistHistory, PlaylistSnapshot, Song, User
from . import library
from . import settings as settings_svc
from .builder import discovery_text, make_backend, thresholds
from .jobs import JobControl, manager
from .llm import Tool, ToolResult, run_tool_loop
from .musictheory import Thresholds, score_transition
from .subsonic import NavidromeClient, SubsonicError
from .tools import STR_LIST, shared_tools
from .users import client_for

log = logging.getLogger(__name__)


class EditError(Exception):
    pass


def _entry_ids(pl: dict[str, Any]) -> list[str]:
    return [e["id"] for e in pl.get("entry", [])]


def snapshot(user_id: int, playlist_id: str, tracks: list[str], history_id: Optional[int] = None) -> int:
    with session_scope() as db:
        s = PlaylistSnapshot(user_id=user_id, playlist_id=playlist_id, tracks=list(tracks), history_id=history_id)
        db.add(s)
        db.flush()
        return s.id


def best_insert_positions(db: Any, current: list[str], new_ids: list[str], th: Thresholds) -> list[str]:
    """Greedy insertion of each new song at the position with the best surrounding flow."""
    ids = list(current)
    songs = {s.id: library.song_flow(s) for s in db.execute(select(Song).where(Song.id.in_(set(current) | set(new_ids)))).scalars()}

    def flow(i: str) -> dict[str, Any]:
        return songs.get(i) or {"id": i}

    for nid in new_ids:
        best_pos, best_cost = len(ids), float("inf")
        for pos in range(len(ids) + 1):
            prev = flow(ids[pos - 1]) if pos > 0 else None
            nxt = flow(ids[pos]) if pos < len(ids) else None
            cost = 0.0
            if prev:
                cost += 1 - score_transition(0, prev, flow(nid), th).score
            if nxt:
                cost += 1 - score_transition(0, flow(nid), nxt, th).score
            if prev and nxt:
                cost -= 1 - score_transition(0, prev, nxt, th).score  # the transition we break
            if cost < best_cost - 1e-9:
                best_cost, best_pos = cost, pos
        ids.insert(best_pos, nid)
    return ids


async def apply_additions(client: NavidromeClient, user_id: int, playlist_id: str, add_ids: list[str],
                          optimize_flow: bool, th: Thresholds, history_id: Optional[int] = None) -> dict[str, Any]:
    """Re-fetch, snapshot, apply additions, verify."""
    pl = await client.get_playlist(playlist_id)
    before = _entry_ids(pl)
    existing = set(before)
    add_ids = [i for i in dict.fromkeys(add_ids) if i not in existing]
    if not add_ids:
        return {"before": before, "after": before, "added": [], "snapshot_id": None}
    snap_id = snapshot(user_id, playlist_id, before, history_id)
    if optimize_flow and before:
        with session_scope() as db:
            new_order = best_insert_positions(db, before, add_ids, th)
        await client.replace_playlist_tracks(playlist_id, new_order)
        expected = new_order
    else:
        await client.update_playlist(playlist_id, add=add_ids)
        expected = before + add_ids
    after = _entry_ids(await client.get_playlist(playlist_id))
    if after != expected:
        if sorted(after) == sorted(expected):
            log.warning("playlist %s order differs from expected after edit", playlist_id)
        else:
            # Roll back to the snapshot to stay safe.
            await client.replace_playlist_tracks(playlist_id, before)
            raise EditError("Navidrome did not apply the changes as expected; the playlist was restored.")
    return {"before": before, "after": after, "added": add_ids, "snapshot_id": snap_id}


async def apply_removals(client: NavidromeClient, user_id: int, playlist_id: str, removal_ids: list[int]) -> dict[str, Any]:
    """Apply ONLY removals the user approved in the UI. Maps by song id on a fresh fetch."""
    with session_scope() as db:
        rows = db.execute(select(PendingRemoval).where(PendingRemoval.id.in_(removal_ids), PendingRemoval.user_id == user_id,
                                                       PendingRemoval.playlist_id == playlist_id)).scalars().all()
        approved = [r for r in rows if r.status == "approved"]
        if not approved:
            raise EditError("No approved removals — nothing was removed.")
        song_ids = {r.song_id for r in approved}
        hist_id = approved[0].history_id
        row_ids = [r.id for r in approved]
    pl = await client.get_playlist(playlist_id)  # fresh: never trust stale indexes
    before = _entry_ids(pl)
    # Duplicates: an approved removal removes every occurrence of that song.
    indexes = [i for i, sid in enumerate(before) if sid in song_ids]
    snap_id = snapshot(user_id, playlist_id, before, hist_id)
    if indexes:
        await client.update_playlist(playlist_id, remove_indexes=indexes)
    after = _entry_ids(await client.get_playlist(playlist_id))
    expected = [sid for sid in before if sid not in song_ids]
    if after != expected:
        await client.replace_playlist_tracks(playlist_id, before)
        raise EditError("Playlist changed unexpectedly during removal; it was restored. Please retry.")
    with session_scope() as db:
        for r in db.execute(select(PendingRemoval).where(PendingRemoval.id.in_(row_ids))).scalars():
            r.status = "applied"
        if hist_id:
            h = db.get(PlaylistHistory, hist_id)
            if h:
                summ = dict(h.summary or {})
                summ["removed"] = list(dict.fromkeys((summ.get("removed") or []) + list(song_ids)))
                summ["after"] = after
                h.summary = summ
    return {"before": before, "after": after, "removed": sorted(song_ids), "snapshot_id": snap_id}


async def undo_last(client: NavidromeClient, user_id: int, playlist_id: str) -> dict[str, Any]:
    with session_scope() as db:
        snap = db.execute(select(PlaylistSnapshot).where(PlaylistSnapshot.user_id == user_id, PlaylistSnapshot.playlist_id == playlist_id,
                                                         PlaylistSnapshot.restored.is_(False)).order_by(PlaylistSnapshot.id.desc())).scalars().first()
        if not snap:
            raise EditError("Nothing to undo for this playlist.")
        tracks, snap_id = list(snap.tracks), snap.id
    current = _entry_ids(await client.get_playlist(playlist_id))
    await client.replace_playlist_tracks(playlist_id, tracks)
    after = _entry_ids(await client.get_playlist(playlist_id))
    if after != tracks:
        raise EditError("Undo did not verify; please check the playlist in Navidrome.")
    with session_scope() as db:
        s = db.get(PlaylistSnapshot, snap_id)
        if s:
            s.restored = True
        db.add(PlaylistHistory(user_id=user_id, kind="edit", status="applied", name="Undo",
                               params={"playlist_id": playlist_id, "instruction": "Undo last change"},
                               tracks=after, summary={"before": current, "after": after, "undo_of_snapshot": snap_id}))
    return {"before": current, "after": after}


EDIT_SYSTEM = """You are Harmonic, a DJ editing the user's existing playlist using ONLY songs from their library.
Workflow:
1. Study the playlist's current profile (provided) and, if needed, call get_playlist_tracks.
2. Use the search tools to find fitting songs not already in the playlist.
3. Call add_songs with the ids to add (only ids returned by tools). Adding is the default action.
4. If the instruction implies removing songs (e.g. "remove the slow ones", "less repetitive"), call propose_removals with the song ids
   and a short reason each. Removals are only PROPOSED to the user; you cannot remove anything yourself.
5. Finally call finish_edit with a one-sentence summary.
{cap}
{flow}
{discovery}"""


async def run_edit(ctl: JobControl, params: dict[str, Any]) -> dict[str, Any]:
    user_id: int = params["user_id"]
    playlist_id: str = params["playlist_id"]
    flow_on = bool(params.get("optimize_flow", True))
    with session_scope() as db:
        st = settings_svc.get_all(db)
        user = db.get(User, user_id)
        assert user
        client = client_for(user)
    backend = make_backend(st)
    th = thresholds(st)
    cap_setting = int(st.get("edit_max_add") or 25)
    requested = params.get("add_count")
    cap = min(int(requested), cap_setting) if requested else cap_setting
    ctl.event("Reading your playlist…")
    pl = await client.get_playlist(playlist_id)
    current = _entry_ids(pl)
    with session_scope() as db:
        songs = list(db.execute(select(Song).where(Song.id.in_(current))).scalars())
        prof = library.profile_of(songs)
        compact = {s.id: library.song_compact(s) for s in songs}
    with session_scope() as db:
        h = PlaylistHistory(user_id=user_id, kind="edit", status="applied", name=pl.get("name", ""), description=params.get("instruction", ""),
                            params={k: v for k, v in params.items() if k != "user_id"}, tracks=current, summary={"before": current})
        db.add(h)
        db.flush()
        hist_id = h.id

    state: dict[str, Any] = {"adds": [], "positions": {}, "removals": [], "summary": ""}

    def playlist_now() -> set[str]:
        return set(current) | set(state["adds"])

    async def get_tracks(a: dict[str, Any]) -> ToolResult:
        if str(a.get("playlist_id", playlist_id)) != playlist_id:
            return ToolResult({"error": "You can only inspect the playlist being edited."}, error=True)
        tracks = [compact.get(i) or {"id": i, "note": "not learned"} for i in current]
        return ToolResult({"name": pl.get("name"), "tracks": tracks[:150], "total": len(tracks)})

    async def add_songs(a: dict[str, Any]) -> ToolResult:
        ids = [str(x) for x in a.get("song_ids") or []]
        errors, accepted = [], []
        with session_scope() as db:
            found = {s.id: s for s in db.execute(select(Song).where(Song.id.in_(ids))).scalars()}
        for sid in dict.fromkeys(ids):
            s = found.get(sid)
            if not s or s.removed:
                errors.append(f"{sid}: unknown id (never invent ids)")
            elif s.status != "learned":
                errors.append(f"{sid}: not learned, cannot be added")
            elif sid in playlist_now():
                errors.append(f"{sid}: already in the playlist")
            elif len(state["adds"]) >= cap:
                errors.append(f"{sid}: add limit of {cap} songs reached")
            else:
                state["adds"].append(sid)
                accepted.append(sid)
                if a.get("position_hint") is not None:
                    state["positions"][sid] = a.get("position_hint")
        if accepted:
            ctl.event(f"Queued {len(accepted)} song(s) to add.")
        return ToolResult({"added": accepted, "errors": errors, "total_queued": len(state["adds"]), "remaining_capacity": cap - len(state["adds"])},
                          error=bool(errors and not accepted))

    async def propose(a: dict[str, Any]) -> ToolResult:
        ids = [str(x) for x in a.get("song_ids") or []]
        reasons = a.get("reasons") or []
        accepted, errors = [], []
        for i, sid in enumerate(ids):
            if sid not in current:
                errors.append(f"{sid}: not in this playlist")
                continue
            if any(r["song_id"] == sid for r in state["removals"]):
                continue
            state["removals"].append({"song_id": sid, "reason": str(reasons[i]) if i < len(reasons) else ""})
            accepted.append(sid)
        if accepted:
            ctl.event(f"Proposed {len(accepted)} removal(s) for your approval.")
        return ToolResult({"proposed": accepted, "errors": errors, "note": "These are pending user approval; they are NOT removed."})

    async def finish(a: dict[str, Any]) -> ToolResult:
        state["summary"] = str(a.get("summary") or "")
        return ToolResult({"ok": True}, done=True)

    tools = shared_tools(user_id, extra_exclude=playlist_now) + [
        Tool("get_playlist_tracks", "Current tracks of the playlist being edited.", {"type": "object", "properties": {"playlist_id": {"type": "string"}}},
             get_tracks, lambda a: "Reviewing the current tracks…"),
        Tool("add_songs", f"Add songs to the playlist (applied by the server after you finish). Max {cap} total.",
             {"type": "object", "properties": {"song_ids": STR_LIST, "position_hint": {"type": "integer", "description": "optional 0-based position"}}, "required": ["song_ids"]},
             add_songs, lambda a: f"Adding {len(a.get('song_ids') or [])} songs…"),
        Tool("propose_removals", "Propose songs for removal. The USER must approve; nothing is removed by this call.",
             {"type": "object", "properties": {"song_ids": STR_LIST, "reasons": STR_LIST}, "required": ["song_ids"]},
             propose, lambda a: f"Suggesting {len(a.get('song_ids') or [])} songs to remove…"),
        Tool("finish_edit", "Finish the edit with a short summary.", {"type": "object", "properties": {"summary": {"type": "string"}}, "required": ["summary"]},
             finish, lambda a: "Wrapping up…"),
    ]
    cap_txt = (f"Add exactly about {requested} songs." if requested else "Decide how many songs to add (it may be 0 if the instruction is only about removal).") + f" Never more than {cap}."
    flow_txt = "New songs will be inserted where they fit the surrounding flow (BPM, key, energy)." if flow_on else "New songs will be appended at the end."
    messages = [
        {"role": "system", "content": EDIT_SYSTEM.format(cap=cap_txt, flow=flow_txt, discovery=discovery_text(float(params.get("discovery", 0.5))))},
        {"role": "user", "content": f"Playlist “{pl.get('name')}” ({len(current)} tracks). Profile: {json.dumps(prof, default=str)}\n\n"
                                    f"Instruction: {params.get('instruction', '')}"},
    ]
    loop_error: Optional[str] = None
    try:
        await run_tool_loop(backend, messages, tools, max_rounds=int(st.get("max_tool_rounds") or 15), on_event=lambda t: ctl.event(t), nudge_tool="finish_edit")
    except Exception as exc:  # noqa: BLE001
        loop_error = str(exc)
        if not state["adds"] and not state["removals"]:
            with session_scope() as db:
                h = db.get(PlaylistHistory, hist_id)
                if h:
                    db.delete(h)
            raise
        ctl.event(f"The DJ didn't finish cleanly ({exc}); applying what it queued.", level="warn")

    applied: dict[str, Any] = {"before": current, "after": current, "added": []}
    if state["adds"]:
        ctl.event(f"Applying {len(state['adds'])} addition(s) to Navidrome…")
        applied = await apply_additions(client, user_id, playlist_id, state["adds"], flow_on, th, hist_id)
    with session_scope() as db:
        for r in state["removals"]:
            db.add(PendingRemoval(user_id=user_id, history_id=hist_id, playlist_id=playlist_id, song_id=r["song_id"], reason=r["reason"][:500]))
        h = db.get(PlaylistHistory, hist_id)
        n_add, n_rem = len(applied["added"]), len(state["removals"])
        text = f"Added {n_add} song{'s' if n_add != 1 else ''}"
        if n_rem:
            text += f", {n_rem} removal{'s' if n_rem != 1 else ''} awaiting your approval"
        text += "."
        if h:
            h.tracks = applied["after"]
            h.summary = {"before": applied["before"], "after": applied["after"], "added": applied["added"], "removed": [],
                         "proposed_removals": [r["song_id"] for r in state["removals"]], "text": text,
                         "llm_summary": state["summary"], "warning": loop_error}
    ctl.event(text)
    return {"history_id": hist_id, "text": text}


def start_edit(user_id: int, params: dict[str, Any]) -> int:
    return manager.submit("edit", run_edit, {**params, "user_id": user_id}, user_id=user_id)


def set_removal_decisions(user_id: int, approve_ids: list[int], reject_ids: list[int]) -> list[int]:
    """Record the user's decisions (called only from the authenticated UI route)."""
    with session_scope() as db:
        rows = db.execute(select(PendingRemoval).where(PendingRemoval.user_id == user_id,
                                                       PendingRemoval.id.in_(list(approve_ids) + list(reject_ids)))).scalars().all()
        approved = []
        for r in rows:
            if r.status != "pending":
                continue
            if r.id in approve_ids:
                r.status = "approved"
                approved.append(r.id)
            else:
                r.status = "rejected"
        return approved
