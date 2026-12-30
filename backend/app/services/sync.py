"""Library sync: Navidrome -> local `songs` table. Never triggers analysis."""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime
from typing import Any, Optional

from sqlalchemy import select

from ..db import session_scope
from ..models import Song, User, UserSongStat, utcnow
from . import settings as settings_svc
from .jobs import JobControl, manager
from .users import admin_user, client_for

log = logging.getLogger(__name__)


def _dt(v: Optional[str]) -> Optional[datetime]:
    if not v:
        return None
    try:
        return datetime.fromisoformat(v.replace("Z", "+00:00")).replace(tzinfo=None)
    except ValueError:
        return None


def _genres(s: dict[str, Any]) -> list[str]:
    gs = [g.get("name") for g in s.get("genres") or [] if isinstance(g, dict) and g.get("name")]
    if not gs and s.get("genre"):
        gs = [x.strip() for x in str(s["genre"]).replace(";", ",").split(",") if x.strip()]
    return gs


def apply_song(row: Song, s: dict[str, Any]) -> None:
    row.title = s.get("title") or ""
    row.artist = s.get("artist") or s.get("displayArtist") or ""
    row.artist_id = s.get("artistId")
    row.album = s.get("album") or ""
    row.album_id = s.get("albumId")
    aa = s.get("albumArtists") or []
    row.album_artist = s.get("displayAlbumArtist") or (aa[0].get("name") if aa and isinstance(aa[0], dict) else None)
    row.year = s.get("year") or None
    row.track = s.get("track")
    row.disc = s.get("discNumber")
    row.duration = int(s.get("duration") or 0)
    row.tag_genres = _genres(s)
    row.suffix = s.get("suffix")
    row.bitrate = s.get("bitRate")
    row.play_count = int(s.get("playCount") or 0)
    row.last_played = _dt(s.get("played"))
    row.starred = bool(s.get("starred"))
    row.rating = int(s.get("userRating") or 0)
    row.cover_art = s.get("coverArt")
    row.musicbrainz_id = s.get("musicBrainzId") or None
    row.decade = (row.year // 10 * 10) if row.year else None
    row.removed = False
    row.synced_at = utcnow()


async def sync_user_stats(user_id: int) -> int:
    """Pull per-user play counts/stars (Navidrome tracks these per user)."""
    with session_scope() as db:
        user = db.get(User, user_id)
        if not user:
            return 0
        client = client_for(user)
    n = 0
    seen: dict[str, dict[str, Any]] = {}
    async for page in client.iter_songs():
        for s in page:
            if s.get("playCount") or s.get("starred") or s.get("userRating"):
                seen[s["id"]] = s
    with session_scope() as db:
        db.query(UserSongStat).filter(UserSongStat.user_id == user_id).delete()
        for sid, s in seen.items():
            db.add(UserSongStat(user_id=user_id, song_id=sid, play_count=int(s.get("playCount") or 0),
                                last_played=_dt(s.get("played")), starred=bool(s.get("starred")),
                                rating=int(s.get("userRating") or 0)))
            n += 1
        u = db.get(User, user_id)
        if u:
            u.stats_synced_at = utcnow()
    return n


async def run_sync(ctl: JobControl, params: dict[str, Any]) -> dict[str, Any]:
    with session_scope() as db:
        user = db.get(User, params["user_id"]) if params.get("user_id") else admin_user(db)
        if not user:
            raise RuntimeError("No user credentials available for sync — log in first.")
        client = client_for(user)
    ctl.event(f"Syncing library from Navidrome as {client.username}…")
    seen: set[str] = set()
    added = updated = 0
    async for page in client.iter_songs():
        if not await ctl.checkpoint():
            return {"cancelled": True}
        with session_scope() as db:
            existing = {s.id: s for s in db.execute(select(Song).where(Song.id.in_([p["id"] for p in page]))).scalars()}
            for s in page:
                if s.get("isDir") or s.get("type") not in (None, "music"):
                    continue
                seen.add(s["id"])
                row = existing.get(s["id"])
                if row is None:
                    row = Song(id=s["id"], status="unlearned", moods=[], genres=[], subgenres=[], api_tags=[], classifier={}, sources={})
                    db.add(row)
                    added += 1
                else:
                    updated += 1
                apply_song(row, s)
        ctl.update(synced=len(seen))
    if not seen:
        raise RuntimeError("Navidrome returned no songs. Is the library scanned?")
    with session_scope() as db:
        removed = 0
        for row in db.execute(select(Song).where(Song.removed.is_(False))).scalars():
            if row.id not in seen:
                row.removed = True
                removed += 1
        # Hard-delete songs gone for good (not referenced by enrichment we want to keep: we drop them).
        db.query(Song).filter(Song.removed.is_(True)).delete()
        settings_svc.set_internal(db, "last_sync", utcnow().isoformat(timespec="seconds"))
        user_ids = [u.id for u in db.query(User).all()]
    ctl.event(f"Library synced: {len(seen)} songs ({added} new, {removed} removed).")
    for uid in user_ids:
        try:
            n = await sync_user_stats(uid)
            ctl.event(f"Listening stats refreshed for user #{uid} ({n} songs with activity).")
        except Exception as exc:  # noqa: BLE001
            ctl.event(f"Could not refresh stats for user #{uid}: {exc}", level="warn")
    return {"songs": len(seen), "added": added, "updated": updated, "removed": removed}


def start_sync(user_id: Optional[int] = None) -> int:
    existing = manager.active("sync")
    if existing:
        return existing
    return manager.submit("sync", run_sync, {"user_id": user_id})


async def scheduler_loop() -> None:
    """Periodic sync based on `sync_interval_hours`."""
    await asyncio.sleep(30)
    while True:
        try:
            with session_scope() as db:
                hours = float(settings_svc.get(db, "sync_interval_hours") or 0)
                last = settings_svc.get_internal(db, "last_sync")
                has_admin = admin_user(db) is not None
            due = hours > 0 and has_admin and (
                not last or (utcnow() - datetime.fromisoformat(last)).total_seconds() >= hours * 3600)
            if due:
                log.info("Scheduled sync starting")
                start_sync()
        except Exception:  # noqa: BLE001
            log.exception("scheduler error")
        await asyncio.sleep(300)
