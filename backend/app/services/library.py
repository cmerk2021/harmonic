"""Query helpers over the local song DB — used by the API and by LLM tools."""
from __future__ import annotations

import random
from collections import Counter
from typing import Any, Iterable, Optional

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from ..models import Song, UserSongStat

MAX_LIMIT = 100


def user_stats(db: Session, user_id: Optional[int]) -> dict[str, UserSongStat]:
    if user_id is None:
        return {}
    rows = db.execute(select(UserSongStat).where(UserSongStat.user_id == user_id)).scalars().all()
    return {r.song_id: r for r in rows}


def song_compact(s: Song, stat: Optional[UserSongStat] = None) -> dict[str, Any]:
    """Compact representation for LLM tools."""
    d: dict[str, Any] = {
        "id": s.id,
        "title": s.title,
        "artist": s.artist,
        "year": s.year,
        "dur": s.duration,
        "bpm": round(s.bpm) if s.bpm else None,
        "key": s.camelot,
        "energy": round(s.energy, 2) if s.energy is not None else None,
        "genres": (s.genres or [])[:3] + (s.subgenres or [])[:2],
        "moods": (s.moods or [])[:4],
    }
    plays = stat.play_count if stat else s.play_count
    d["plays"] = plays
    if stat and stat.starred:
        d["starred"] = True
    return {k: v for k, v in d.items() if v not in (None, [], "")}


def song_full(s: Song, stat: Optional[UserSongStat] = None) -> dict[str, Any]:
    return {
        "id": s.id, "title": s.title, "artist": s.artist, "album": s.album, "album_artist": s.album_artist,
        "year": s.year, "track": s.track, "disc": s.disc, "duration": s.duration, "tag_genres": s.tag_genres or [],
        "suffix": s.suffix, "bitrate": s.bitrate,
        "play_count": stat.play_count if stat else s.play_count,
        "last_played": (stat.last_played if stat else s.last_played),
        "starred": stat.starred if stat else s.starred,
        "rating": stat.rating if stat else s.rating,
        "cover_art": s.cover_art, "status": s.status, "error": s.error, "learned_at": s.learned_at,
        "bpm": s.bpm, "key": s.key, "scale": s.scale, "camelot": s.camelot, "energy": s.energy,
        "danceability": s.danceability, "valence": s.valence, "loudness": s.loudness,
        "instrumentalness": s.instrumentalness, "moods": s.moods or [], "genres": s.genres or [],
        "subgenres": s.subgenres or [], "api_tags": s.api_tags or [], "vibe_text": s.vibe_text,
        "decade": s.decade, "language": s.language, "sources": s.sources or {}, "classifier": s.classifier or {},
    }


def song_flow(s: Song) -> dict[str, Any]:
    """Fields needed for transition scoring."""
    return {"id": s.id, "artist": s.artist, "bpm": s.bpm, "camelot": s.camelot, "energy": s.energy,
            "genres": s.genres or [], "subgenres": s.subgenres or [], "moods": s.moods or [],
            "valence": s.valence, "decade": s.decade}


def _lower_set(xs: Optional[Iterable[str]]) -> set[str]:
    return {x.strip().lower() for x in (xs or []) if x and x.strip()}


def search_songs(
    db: Session,
    user_id: Optional[int] = None,
    *,
    genres: Optional[list[str]] = None,
    exclude_genres: Optional[list[str]] = None,
    moods: Optional[list[str]] = None,
    bpm_min: Optional[float] = None,
    bpm_max: Optional[float] = None,
    key: Optional[str] = None,
    energy_min: Optional[float] = None,
    energy_max: Optional[float] = None,
    year_min: Optional[int] = None,
    year_max: Optional[int] = None,
    artist: Optional[str] = None,
    query: Optional[str] = None,
    min_plays: Optional[int] = None,
    max_plays: Optional[int] = None,
    starred: Optional[bool] = None,
    exclude_ids: Optional[list[str]] = None,
    learned_only: bool = True,
    limit: int = 25,
    sort: str = "random",
    seed: Optional[int] = None,
) -> list[Song]:
    q = select(Song).where(Song.removed.is_(False))
    if learned_only:
        q = q.where(Song.status == "learned")
    if bpm_min is not None:
        q = q.where(Song.bpm >= bpm_min)
    if bpm_max is not None:
        q = q.where(Song.bpm <= bpm_max)
    if energy_min is not None:
        q = q.where(Song.energy >= energy_min)
    if energy_max is not None:
        q = q.where(Song.energy <= energy_max)
    if year_min is not None:
        q = q.where(Song.year >= year_min)
    if year_max is not None:
        q = q.where(Song.year <= year_max)
    if key:
        q = q.where(func.upper(Song.camelot) == key.strip().upper())
    if artist:
        q = q.where(or_(Song.artist.ilike(f"%{artist}%"), Song.album_artist.ilike(f"%{artist}%")))
    if query:
        like = f"%{query}%"
        q = q.where(or_(Song.title.ilike(like), Song.artist.ilike(like), Song.album.ilike(like), Song.vibe_text.ilike(like)))
    rows = list(db.execute(q).scalars().all())

    want_g, bad_g, want_m = _lower_set(genres), _lower_set(exclude_genres), _lower_set(moods)
    excl = set(exclude_ids or [])
    stats = user_stats(db, user_id)

    def genre_set(s: Song) -> set[str]:
        return _lower_set((s.genres or []) + (s.subgenres or []) + (s.tag_genres or []))

    def match_any(wanted: set[str], have: set[str]) -> bool:
        return any(w == h or w in h for w in wanted for h in have)

    out: list[Song] = []
    for s in rows:
        if s.id in excl:
            continue
        gs = genre_set(s)
        if want_g and not match_any(want_g, gs):
            continue
        if bad_g and match_any(bad_g, gs):
            continue
        if want_m and not match_any(want_m, _lower_set(s.moods)):
            continue
        st = stats.get(s.id)
        plays = st.play_count if st else (0 if user_id is not None else s.play_count)
        if min_plays is not None and plays < min_plays:
            continue
        if max_plays is not None and plays > max_plays:
            continue
        if starred is not None and bool(st.starred if st else False) != starred:
            continue
        out.append(s)

    def plays_of(s: Song) -> int:
        st = stats.get(s.id)
        return st.play_count if st else 0

    if sort == "random":
        random.Random(seed).shuffle(out)
    elif sort in ("bpm", "bpm_desc"):
        out.sort(key=lambda s: s.bpm or 0, reverse=sort.endswith("desc"))
    elif sort in ("energy", "energy_desc"):
        out.sort(key=lambda s: s.energy or 0, reverse=sort.endswith("desc"))
    elif sort in ("year", "year_desc"):
        out.sort(key=lambda s: s.year or 0, reverse=sort.endswith("desc"))
    elif sort == "plays_desc":
        out.sort(key=plays_of, reverse=True)
    elif sort == "plays_asc":
        out.sort(key=plays_of)
    else:
        out.sort(key=lambda s: (s.artist.lower(), s.album.lower(), s.disc or 0, s.track or 0))
    return out[: max(1, min(int(limit or 25), MAX_LIMIT))]


def counts(db: Session) -> dict[str, int]:
    rows = db.execute(select(Song.status, func.count()).where(Song.removed.is_(False)).group_by(Song.status)).all()
    c = {k: v for k, v in rows}
    total = sum(c.values())
    return {"total": total, "learned": c.get("learned", 0), "unlearned": c.get("unlearned", 0),
            "learning": c.get("learning", 0), "failed": c.get("failed", 0)}


def facet(db: Session, field: str, learned_only: bool = True, limit: int = 200) -> list[tuple[str, int]]:
    q = select(getattr(Song, field)).where(Song.removed.is_(False))
    if learned_only:
        q = q.where(Song.status == "learned")
    cnt: Counter[str] = Counter()
    display: dict[str, str] = {}
    for (vals,) in db.execute(q):
        for v in vals or []:
            if not v:
                continue
            k = v.strip().lower()
            cnt[k] += 1
            display.setdefault(k, v.strip())
    return [(display[k], n) for k, n in cnt.most_common(limit)]


def artist_counts(db: Session, limit: int = 200) -> list[tuple[str, int]]:
    rows = db.execute(
        select(Song.artist, func.count()).where(Song.removed.is_(False), Song.status == "learned")
        .group_by(Song.artist).order_by(func.count().desc()).limit(limit)
    ).all()
    return [(a, n) for a, n in rows]


def overview(db: Session) -> dict[str, Any]:
    c = counts(db)
    bpm_buckets: Counter[str] = Counter()
    decade_c: Counter[int] = Counter()
    energy_b: Counter[str] = Counter()
    for bpm, dec, en in db.execute(select(Song.bpm, Song.decade, Song.energy).where(Song.status == "learned", Song.removed.is_(False))):
        if bpm:
            lo = int(bpm // 10 * 10)
            bpm_buckets[f"{lo}-{lo + 9}"] += 1
        if dec:
            decade_c[dec] += 1
        if en is not None:
            energy_b[f"{min(int(en * 5), 4) / 5:.1f}"] += 1
    return {
        "counts": c,
        "top_genres": facet(db, "genres", limit=25),
        "top_moods": facet(db, "moods", limit=25),
        "bpm_distribution": dict(sorted(bpm_buckets.items(), key=lambda kv: int(kv[0].split("-")[0]))),
        "decades": dict(sorted(decade_c.items())),
        "energy_distribution": dict(sorted(energy_b.items())),
    }


def listening_profile(db: Session, user_id: int) -> dict[str, Any]:
    stats = user_stats(db, user_id)
    if not stats:
        return {"note": "No listening data for this user yet."}
    ids = list(stats.keys())
    songs = {s.id: s for s in db.execute(select(Song).where(Song.id.in_(ids), Song.removed.is_(False))).scalars()}
    art: Counter[str] = Counter()
    gen: Counter[str] = Counter()
    moods: Counter[str] = Counter()
    played = 0
    starred: list[dict[str, Any]] = []
    for sid, st in stats.items():
        s = songs.get(sid)
        if not s:
            continue
        if st.play_count:
            played += 1
            art[s.artist] += st.play_count
            for g in (s.genres or s.tag_genres or [])[:3]:
                gen[g.lower()] += st.play_count
            for m in (s.moods or [])[:3]:
                moods[m.lower()] += st.play_count
        if st.starred and len(starred) < 20:
            starred.append({"id": s.id, "title": s.title, "artist": s.artist})
    top = sorted(((st.play_count, sid) for sid, st in stats.items() if st.play_count), reverse=True)[:15]
    return {
        "songs_played": played,
        "total_songs": len(songs),
        "top_artists": art.most_common(15),
        "top_genres": gen.most_common(15),
        "top_moods": moods.most_common(10),
        "most_played": [{"id": sid, "title": songs[sid].title, "artist": songs[sid].artist, "plays": n} for n, sid in top if sid in songs],
        "starred": starred,
    }


def profile_of(songs: list[Song]) -> dict[str, Any]:
    """Enrichment profile of a set of songs (for extend/edit)."""
    learned = [s for s in songs if s.status == "learned"]
    def stats(vals: list[float]) -> Optional[dict[str, float]]:
        vals = sorted(v for v in vals if v is not None)
        if not vals:
            return None
        return {"min": round(vals[0], 2), "median": round(vals[len(vals) // 2], 2), "max": round(vals[-1], 2)}
    g: Counter[str] = Counter()
    m: Counter[str] = Counter()
    a: Counter[str] = Counter()
    d: Counter[int] = Counter()
    for s in learned:
        g.update(x.lower() for x in (s.genres or []) + (s.subgenres or []))
        m.update(x.lower() for x in s.moods or [])
        a[s.artist] += 1
        if s.decade:
            d[s.decade] += 1
    return {
        "tracks": len(songs), "learned_tracks": len(learned),
        "bpm": stats([s.bpm for s in learned if s.bpm]),
        "energy": stats([s.energy for s in learned if s.energy is not None]),
        "valence": stats([s.valence for s in learned if s.valence is not None]),
        "genres": g.most_common(10), "moods": m.most_common(10), "artists": a.most_common(10),
        "decades": dict(sorted(d.items())),
    }
