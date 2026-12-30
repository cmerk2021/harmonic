from __future__ import annotations

import logging
from collections import Counter
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import current_user
from ..models import PendingRemoval, PlaylistHistory, Song, User
from ..services import library
from ..services import settings as settings_svc
from ..services.builder import start_build, thresholds
from ..services.constraints import flow_check
from ..services.covers import cover_path, generate_cover, store_cover
from ..services.editor import EditError, apply_removals, set_removal_decisions, start_edit, undo_last
from ..services.subsonic import SubsonicError
from ..services.users import client_for

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api", tags=["playlists"])


class BuildIn(BaseModel):
    description: str = ""
    name: Optional[str] = None
    target_minutes: Optional[float] = Field(None, gt=0, le=1000)
    target_count: Optional[int] = Field(None, gt=0, le=500)
    min_minutes: Optional[float] = Field(None, gt=0, le=1440)
    max_minutes: Optional[float] = Field(None, gt=0, le=1440)
    bpm_min: Optional[float] = None
    bpm_max: Optional[float] = None
    include_genres: list[str] = []
    exclude_genres: list[str] = []
    moods: list[str] = []
    year_min: Optional[int] = None
    year_max: Optional[int] = None
    energy_min: Optional[float] = None
    energy_max: Optional[float] = None
    discovery: float = Field(0.5, ge=0, le=1)
    optimize_flow: bool = True
    generate_cover: bool = True
    history_id: Optional[int] = None
    tweak: Optional[str] = None
    previous_ids: Optional[list[str]] = None


class ExtendIn(BaseModel):
    playlist_id: str
    target_minutes: Optional[float] = Field(None, gt=0, le=1000)
    add_count: Optional[int] = Field(None, gt=0, le=300)
    discovery: float = Field(0.6, ge=0, le=1)
    description: str = ""
    optimize_flow: bool = True
    generate_cover: bool = True


class EditIn(BaseModel):
    playlist_id: str
    instruction: str = Field(min_length=2)
    add_count: Optional[int] = Field(None, gt=0, le=200)
    discovery: float = Field(0.5, ge=0, le=1)
    optimize_flow: bool = True


def hist_dict(h: PlaylistHistory, db: Session, user_id: int, with_songs: bool = True) -> dict[str, Any]:
    d: dict[str, Any] = {"id": h.id, "kind": h.kind, "status": h.status, "name": h.name, "description": h.description, "params": h.params,
                         "tracks": h.tracks, "transitions": h.transitions, "summary": h.summary, "navidrome_playlist_id": h.navidrome_playlist_id,
                         "cover": f"/api/covers/{h.cover_path}" if h.cover_path else None, "cover_uploaded": h.cover_uploaded, "created_at": h.created_at}
    if with_songs:
        ids = set(h.tracks or []) | set((h.summary or {}).get("before") or []) | set((h.summary or {}).get("proposed_removals") or [])
        stats = library.user_stats(db, user_id)
        d["songs"] = {s.id: library.song_full(s, stats.get(s.id)) for s in db.execute(select(Song).where(Song.id.in_(ids))).scalars()}
        if h.kind == "edit":
            rows = db.execute(select(PendingRemoval).where(PendingRemoval.history_id == h.id)).scalars().all()
            d["removals"] = [{"id": r.id, "song_id": r.song_id, "reason": r.reason, "status": r.status} for r in rows]
        d["total_seconds"] = sum((d["songs"].get(i) or {}).get("duration") or 0 for i in h.tracks or [])
    return d


def _own(db: Session, hid: int, user: User) -> PlaylistHistory:
    h = db.get(PlaylistHistory, hid)
    if not h or h.user_id != user.id:
        raise HTTPException(404, "Not found")
    return h


@router.post("/build")
def build(body: BuildIn, user: User = Depends(current_user)) -> dict:
    if not body.description.strip() and not body.tweak:
        raise HTTPException(422, "Describe the playlist you want")
    has_dur = bool(body.target_minutes or body.min_minutes or body.max_minutes)
    if has_dur and body.target_count:
        raise HTTPException(422, "Choose either a duration or a track count")
    if body.min_minutes and body.max_minutes and body.min_minutes > body.max_minutes:
        raise HTTPException(422, "Minimum duration must not exceed the maximum")
    if not has_dur and not body.target_count:
        body.target_count = 20
    return {"job_id": start_build(user.id, {**body.model_dump(), "mode": "create"})}


@router.post("/extend")
def extend(body: ExtendIn, user: User = Depends(current_user)) -> dict:
    if not body.target_minutes and not body.add_count:
        body.add_count = 10
    return {"job_id": start_build(user.id, {**body.model_dump(), "mode": "extend"})}


@router.get("/navidrome/playlists")
async def nd_playlists(user: User = Depends(current_user)) -> dict:
    try:
        pls = await client_for(user).get_playlists()
    except SubsonicError as exc:
        raise HTTPException(502, str(exc))
    out = [{"id": p["id"], "name": p.get("name"), "songCount": p.get("songCount", 0), "duration": p.get("duration", 0),
            "owner": p.get("owner"), "coverArt": p.get("coverArt"), "comment": p.get("comment")} for p in pls]
    return {"playlists": [p for p in out if not p["owner"] or p["owner"] == user.username], "all": out}


@router.get("/navidrome/playlists/{pid}")
async def nd_playlist(pid: str, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    try:
        pl = await client_for(user).get_playlist(pid)
    except SubsonicError as exc:
        raise HTTPException(502, str(exc))
    ids = [e["id"] for e in pl["entry"]]
    stats = library.user_stats(db, user.id)
    songs = {s.id: library.song_full(s, stats.get(s.id)) for s in db.execute(select(Song).where(Song.id.in_(ids))).scalars()}
    tracks = [songs.get(e["id"]) or {"id": e["id"], "title": e.get("title"), "artist": e.get("artist"), "album": e.get("album"),
                                     "duration": e.get("duration"), "cover_art": e.get("coverArt"), "status": "unknown"} for e in pl["entry"]]
    pending = db.execute(select(PendingRemoval).where(PendingRemoval.playlist_id == pid, PendingRemoval.user_id == user.id,
                                                      PendingRemoval.status == "pending")).scalars().all()
    prof_songs = list(db.execute(select(Song).where(Song.id.in_(ids))).scalars())
    return {"id": pl["id"], "name": pl.get("name"), "owner": pl.get("owner"), "comment": pl.get("comment"), "coverArt": pl.get("coverArt"),
            "tracks": tracks, "unlearned": sum(1 for t in tracks if t.get("status") != "learned"),
            "profile": library.profile_of(prof_songs),
            "pending_removals": [{"id": r.id, "song_id": r.song_id, "reason": r.reason, "history_id": r.history_id,
                                  "song": songs.get(r.song_id)} for r in pending]}


@router.post("/edit")
def edit(body: EditIn, user: User = Depends(current_user)) -> dict:
    return {"job_id": start_edit(user.id, body.model_dump())}


class RemovalDecision(BaseModel):
    playlist_id: str
    approve: list[int] = []
    reject: list[int] = []


@router.post("/edit/removals")
async def decide_removals(body: RemovalDecision, user: User = Depends(current_user)) -> dict:
    """The ONLY path that removes songs: requires explicit approval ids from the UI."""
    approved = set_removal_decisions(user.id, body.approve, body.reject)
    if not approved:
        return {"removed": [], "message": "Rejected." if body.reject else "Nothing approved."}
    try:
        res = await apply_removals(client_for(user), user.id, body.playlist_id, approved)
    except (EditError, SubsonicError) as exc:
        raise HTTPException(409, str(exc))
    return res


@router.post("/edit/undo/{playlist_id}")
async def undo(playlist_id: str, user: User = Depends(current_user)) -> dict:
    try:
        return await undo_last(client_for(user), user.id, playlist_id)
    except (EditError, SubsonicError) as exc:
        raise HTTPException(409, str(exc))


# ------------------------------------------------------------------ history

@router.get("/history")
def history(db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    rows = db.query(PlaylistHistory).filter(PlaylistHistory.user_id == user.id).order_by(PlaylistHistory.id.desc()).limit(300).all()
    return {"items": [hist_dict(h, db, user.id, with_songs=False) for h in rows]}


@router.get("/history/{hid}")
def history_item(hid: int, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    return hist_dict(_own(db, hid, user), db, user.id)


@router.delete("/history/{hid}")
def history_delete(hid: int, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    """Deletes the local history entry only — never the Navidrome playlist."""
    h = _own(db, hid, user)
    db.delete(h)
    db.commit()
    return {"ok": True}


class TracksIn(BaseModel):
    tracks: list[str]
    name: Optional[str] = None


@router.put("/history/{hid}/tracks")
def update_tracks(hid: int, body: TracksIn, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    """Reorder/remove tracks in a draft (user edits before saving). Only ids from the draft may be kept."""
    h = _own(db, hid, user)
    if h.kind == "edit":
        raise HTTPException(400, "Edits are applied directly")
    allowed = set(h.tracks or [])
    tracks = [t for t in dict.fromkeys(body.tracks) if t in allowed]
    h.tracks = tracks
    if body.name:
        h.name = body.name.strip()[:200]
    st = settings_svc.get_all(db)
    overall, trans, _ = flow_check(db, tracks, thresholds(st))
    h.transitions = trans
    summ = dict(h.summary or {})
    if summ.get("flow_score") is not None:
        summ["flow_score"] = overall
    h.summary = summ
    db.commit()
    return hist_dict(h, db, user.id)


@router.post("/history/{hid}/cover")
async def regen_cover(hid: int, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    h = _own(db, hid, user)
    st = settings_svc.get_all(db)
    songs = list(db.execute(select(Song).where(Song.id.in_(h.tracks or []))).scalars())
    moods = [m for m, _ in Counter(m for s in songs for m in s.moods or []).most_common(6)]
    genres = [g for g, _ in Counter(g for s in songs for g in s.genres or []).most_common(6)]
    en = [s.energy for s in songs if s.energy is not None]
    png, method = await generate_cover(st, name=h.name, description=h.description or (h.params or {}).get("description", ""),
                                       moods=moods, genres=genres, energy=sum(en) / len(en) if en else None)
    h.cover_path = store_cover(png)
    h.cover_uploaded = False
    db.commit()
    return {"cover": f"/api/covers/{h.cover_path}", "method": method}


@router.post("/history/{hid}/save")
async def save(hid: int, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    h = _own(db, hid, user)
    if h.kind == "edit":
        raise HTTPException(400, "Edits are already applied")
    if not h.tracks:
        raise HTTPException(400, "Playlist is empty")
    client = client_for(user)
    try:
        pl = await client.create_playlist(h.name, list(h.tracks))
        pid = pl.get("id")
        if not pid:  # very old servers don't return the playlist; find it by name
            pid = next((p["id"] for p in reversed(await client.get_playlists()) if p.get("name") == h.name), None)
        if pid:
            comment = (h.description or (h.params or {}).get("description") or "").strip()
            await client.update_playlist(pid, comment=(comment + "\n\nMade with Harmonic").strip())
    except SubsonicError as exc:
        raise HTTPException(502, f"Could not save to Navidrome: {exc}")
    h.navidrome_playlist_id = pid
    h.status = "saved"
    db.commit()
    cover_msg = None
    if h.cover_path:
        cover_msg = await _upload_cover(h, user, db)
    return {"playlist_id": pid, "cover_message": cover_msg, "cover_uploaded": h.cover_uploaded}


async def _upload_cover(h: PlaylistHistory, user: User, db: Session) -> str:
    p = cover_path(h.cover_path or "")
    if not p or not h.navidrome_playlist_id:
        return "No cover to upload."
    try:
        await client_for(user).upload_playlist_cover(h.navidrome_playlist_id, p.read_bytes())
        h.cover_uploaded = True
        db.commit()
        return "Cover uploaded to Navidrome."
    except Exception as exc:  # noqa: BLE001
        log.info("cover upload failed: %s", exc)
        return (f"Your Navidrome server doesn't support playlist cover upload ({exc}). "
                "The cover is stored in Harmonic and shown here.")


@router.post("/history/{hid}/upload-cover")
async def upload_cover(hid: int, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    h = _own(db, hid, user)
    msg = await _upload_cover(h, user, db)
    return {"message": msg, "cover_uploaded": h.cover_uploaded}


class EditCoverIn(BaseModel):
    playlist_id: str


@router.post("/playlists/{pid}/cover")
async def edit_cover(pid: str, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    """Regenerate the cover of an existing (edited) playlist — only on explicit user request."""
    client = client_for(user)
    pl = await client.get_playlist(pid)
    ids = [e["id"] for e in pl["entry"]]
    h = PlaylistHistory(user_id=user.id, kind="edit", status="applied", name=pl.get("name", ""), description=pl.get("comment") or "",
                        params={"playlist_id": pid, "instruction": "Regenerate cover"}, tracks=ids, navidrome_playlist_id=pid,
                        summary={"before": ids, "after": ids, "text": "Regenerated cover."})
    db.add(h)
    db.commit()
    res = await regen_cover(h.id, db, user)
    msg = await _upload_cover(h, user, db)
    return {**res, "message": msg, "cover_uploaded": h.cover_uploaded}


@router.get("/covers/{name}")
def get_cover(name: str, user: User = Depends(current_user)) -> FileResponse:
    p = cover_path(name)
    if not p:
        raise HTTPException(404, "Cover not found")
    return FileResponse(p, media_type="image/png", headers={"Cache-Control": "private, max-age=31536000, immutable"})
