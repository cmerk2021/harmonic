from __future__ import annotations

import asyncio
import hashlib
import json
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import FileResponse, Response, StreamingResponse
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from ..config import config
from ..db import get_db, session_scope
from ..deps import admin_required, current_user
from ..models import Job, Song, User
from ..services import audio, library
from ..services import settings as settings_svc
from ..services.enrich import start_learn
from ..services.jobs import manager
from ..services.sync import start_sync
from ..services.users import client_for

router = APIRouter(prefix="/api", tags=["library"])


def job_dict(j: Optional[Job]) -> Optional[dict[str, Any]]:
    if not j:
        return None
    return {"id": j.id, "kind": j.kind, "status": j.status, "progress": j.progress or {}, "events": (j.events or [])[-60:],
            "result": j.result, "error": j.error, "created_at": j.created_at, "updated_at": j.updated_at, "params": j.params}


def _latest(db: Session, kind: str) -> Optional[Job]:
    return db.query(Job).filter(Job.kind == kind).order_by(Job.id.desc()).first()


@router.get("/library/status")
def status(db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    c = library.counts(db)
    pct = round(100 * c["learned"] / c["total"], 1) if c["total"] else 0
    return {"counts": c, "learned_pct": pct, "last_sync": settings_svc.get_internal(db, "last_sync"),
            "learn_job": job_dict(_latest(db, "learn")), "sync_job": job_dict(_latest(db, "sync")),
            "audio_available": audio.available(), "learned_warning_pct": settings_svc.get(db, "learned_warning_pct")}


@router.get("/library/songs")
def songs(
    q: Optional[str] = None, status: Optional[str] = None, genre: Optional[str] = None, mood: Optional[str] = None,
    bpm_min: Optional[float] = None, bpm_max: Optional[float] = None,
    sort: str = "artist", order: str = "asc", page: int = 1, page_size: int = Query(50, le=200),
    db: Session = Depends(get_db), user: User = Depends(current_user),
) -> dict:
    stmt = select(Song).where(Song.removed.is_(False))
    if q:
        like = f"%{q}%"
        stmt = stmt.where(or_(Song.title.ilike(like), Song.artist.ilike(like), Song.album.ilike(like)))
    if status:
        stmt = stmt.where(Song.status == status)
    if bpm_min is not None:
        stmt = stmt.where(Song.bpm >= bpm_min)
    if bpm_max is not None:
        stmt = stmt.where(Song.bpm <= bpm_max)
    if genre:
        stmt = stmt.where(or_(func.lower(Song.genres).like(f'%"{genre.lower()}%'), func.lower(Song.subgenres).like(f'%"{genre.lower()}%'),
                              func.lower(Song.tag_genres).like(f'%{genre.lower()}%')))
    if mood:
        stmt = stmt.where(func.lower(Song.moods).like(f'%"{mood.lower()}%'))
    cols = {"title": Song.title, "artist": Song.artist, "album": Song.album, "year": Song.year, "bpm": Song.bpm, "energy": Song.energy,
            "danceability": Song.danceability, "status": Song.status, "plays": Song.play_count, "duration": Song.duration, "key": Song.camelot}
    col = cols.get(sort, Song.artist)
    total = db.execute(select(func.count()).select_from(stmt.subquery())).scalar_one()
    stmt = stmt.order_by(col.desc() if order == "desc" else col.asc(), Song.album, Song.track)
    rows = db.execute(stmt.offset((max(page, 1) - 1) * page_size).limit(page_size)).scalars().all()
    stats = library.user_stats(db, user.id)
    return {"total": total, "page": page, "page_size": page_size, "items": [library.song_full(s, stats.get(s.id)) for s in rows]}


@router.get("/library/songs/{song_id}")
def song(song_id: str, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    s = db.get(Song, song_id)
    if not s:
        raise HTTPException(404, "Song not found")
    return library.song_full(s, library.user_stats(db, user.id).get(s.id))


@router.post("/library/songs/lookup")
def lookup(body: dict, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    ids = [str(i) for i in (body.get("ids") or [])][:1000]
    stats = library.user_stats(db, user.id)
    rows = {s.id: library.song_full(s, stats.get(s.id)) for s in db.execute(select(Song).where(Song.id.in_(ids))).scalars()}
    return {"songs": rows}


@router.get("/library/facets")
def facets(db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    years = db.execute(select(func.min(Song.year), func.max(Song.year)).where(Song.year > 0, Song.removed.is_(False))).one()
    decades = [d for (d,) in db.execute(select(Song.decade).where(Song.decade.isnot(None), Song.removed.is_(False)).distinct().order_by(Song.decade))]
    return {"genres": library.facet(db, "genres", learned_only=False), "subgenres": library.facet(db, "subgenres", learned_only=False),
            "moods": library.facet(db, "moods", learned_only=False), "year_min": years[0], "year_max": years[1], "decades": decades}


@router.post("/library/sync")
def sync_now(user: User = Depends(admin_required)) -> dict:
    return {"job_id": start_sync(user.id)}


@router.post("/library/learn")
def learn(user: User = Depends(admin_required)) -> dict:
    return {"job_id": start_learn()}


@router.post("/library/retry-failed")
def retry_failed(db: Session = Depends(get_db), user: User = Depends(admin_required)) -> dict:
    ids = [i for (i,) in db.execute(select(Song.id).where(Song.status == "failed"))]
    if not ids:
        raise HTTPException(400, "No failed songs")
    if manager.active("learn"):
        db.query(Song).filter(Song.id.in_(ids)).update({Song.status: "unlearned", Song.error: None}, synchronize_session=False)
        db.commit()
        raise HTTPException(409, "A learning job is running; failed songs were reset to unlearned and will be picked up next run.")
    return {"job_id": start_learn(ids)}


@router.post("/library/songs/{song_id}/relearn")
def relearn(song_id: str, db: Session = Depends(get_db), user: User = Depends(admin_required)) -> dict:
    if not db.get(Song, song_id):
        raise HTTPException(404, "Song not found")
    if manager.active("learn"):
        raise HTTPException(409, "A learning job is already running")
    return {"job_id": start_learn([song_id])}


@router.post("/jobs/{job_id}/{action}")
def job_action(job_id: int, action: str, user: User = Depends(current_user)) -> dict:
    with session_scope() as db:
        j = db.get(Job, job_id)
        if not j:
            raise HTTPException(404, "Job not found")
        if j.kind in ("learn", "sync") and not user.is_admin:
            raise HTTPException(403, "Admin only")
        if j.user_id and j.user_id != user.id and not user.is_admin:
            raise HTTPException(403, "Not your job")
    ctl = manager.controls.get(job_id)
    if not ctl:
        raise HTTPException(409, "Job is not running")
    if action == "pause":
        ctl.pause()
    elif action == "resume":
        ctl.resume()
    elif action == "cancel":
        ctl.cancel()
    else:
        raise HTTPException(400, "Unknown action")
    return {"ok": True}


@router.get("/jobs/{job_id}")
def job(job_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    j = db.get(Job, job_id)
    if not j or (j.user_id and j.user_id != user.id and not user.is_admin):
        raise HTTPException(404, "Job not found")
    return job_dict(j)  # type: ignore[return-value]


@router.get("/jobs/{job_id}/events")
async def job_events(job_id: int, request: Request, user: User = Depends(current_user)) -> StreamingResponse:
    """Server-Sent Events stream of job state (sends when changed)."""
    async def gen():  # type: ignore[no-untyped-def]
        last = None
        while True:
            if await request.is_disconnected():
                return
            with session_scope() as db:
                j = db.get(Job, job_id)
                data = json.dumps(job_dict(j), default=str) if j and (not j.user_id or j.user_id == user.id or user.is_admin) else "null"
            if data != last:
                yield f"data: {data}\n\n"
                last = data
            if data == "null" or json.loads(data)["status"] in ("done", "failed", "cancelled", "interrupted"):
                return
            await asyncio.sleep(1)
    return StreamingResponse(gen(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@router.get("/art/{cover_id}")
async def cover_art(cover_id: str, size: int = 300, user: User = Depends(current_user)) -> Response:
    """Proxy + disk cache for Navidrome cover art (browser never sees Navidrome credentials)."""
    size = max(32, min(size, 1000))
    key = hashlib.sha1(f"{cover_id}:{size}".encode()).hexdigest()
    path = config.art_cache_dir / key
    headers = {"Cache-Control": "private, max-age=604800"}
    if path.exists():
        return FileResponse(path, media_type="image/jpeg", headers=headers)
    try:
        data, ctype = await client_for(user).get_cover_art(cover_id, size)
    except Exception:  # noqa: BLE001
        raise HTTPException(404, "No art")
    config.art_cache_dir.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return Response(data, media_type=ctype, headers=headers)
