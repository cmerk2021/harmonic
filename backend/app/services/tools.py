"""Shared LLM tools executed server-side against the SQLite DB."""
from __future__ import annotations

from typing import Any, Callable, Optional

from sqlalchemy import select

from ..db import session_scope
from ..models import Song
from . import library
from .llm import Tool, ToolResult
from .musictheory import similarity_distance

STR_LIST = {"type": "array", "items": {"type": "string"}}


def _fmt_range(a: Any, b: Any, unit: str = "") -> str:
    if a is not None and b is not None:
        return f"{a}-{b}{unit}"
    if a is not None:
        return f"{a}+{unit}"
    if b is not None:
        return f"up to {b}{unit}"
    return ""


def summarize_search(a: dict[str, Any]) -> str:
    bits = []
    r = _fmt_range(a.get("bpm_min"), a.get("bpm_max"), " BPM")
    if r:
        bits.append(r)
    if a.get("moods"):
        bits.append("/".join(a["moods"][:3]))
    if a.get("genres"):
        bits.append("/".join(a["genres"][:3]))
    y = _fmt_range(a.get("year_min"), a.get("year_max"))
    if y:
        bits.append(f"from {y}")
    if a.get("artist"):
        bits.append(f"by {a['artist']}")
    if a.get("query"):
        bits.append(f"matching “{a['query']}”")
    if a.get("max_plays") is not None and a["max_plays"] <= 2:
        bits.append("(rarely played)")
    return "Searching for " + (" ".join(bits) if bits else "songs") + " tracks…"


def shared_tools(user_id: int, extra_exclude: Optional[Callable[[], set[str]]] = None) -> list[Tool]:
    async def overview(_: dict[str, Any]) -> ToolResult:
        with session_scope() as db:
            return ToolResult(library.overview(db))

    async def search(a: dict[str, Any]) -> ToolResult:
        args = {k: a.get(k) for k in ("genres", "exclude_genres", "moods", "bpm_min", "bpm_max", "key", "energy_min", "energy_max",
                                       "year_min", "year_max", "artist", "query", "min_plays", "max_plays", "starred", "sort", "seed")}
        excl = set(a.get("exclude_ids") or [])
        if extra_exclude:
            excl |= extra_exclude()
        with session_scope() as db:
            rows = library.search_songs(db, user_id, exclude_ids=list(excl), limit=int(a.get("limit") or 25),
                                        **{k: v for k, v in args.items() if v is not None and v != []})
            stats = library.user_stats(db, user_id)
            res = [library.song_compact(s, stats.get(s.id)) for s in rows]
        return ToolResult({"count": len(res), "songs": res} if res else {"count": 0, "songs": [], "hint": "No matches. Loosen filters."})

    async def similar(a: dict[str, Any]) -> ToolResult:
        sid = str(a["song_id"])
        limit = max(1, min(int(a.get("limit") or 15), 50))
        excl = set(a.get("exclude_ids") or [])
        if extra_exclude:
            excl |= extra_exclude()
        with session_scope() as db:
            base = db.get(Song, sid)
            if not base:
                return ToolResult({"error": f"Unknown song id {sid}"}, error=True)
            bf = library.song_flow(base)
            cands = db.execute(select(Song).where(Song.status == "learned", Song.removed.is_(False), Song.id != sid)).scalars().all()
            scored = sorted(((similarity_distance(bf, library.song_flow(c)), c) for c in cands if c.id not in excl), key=lambda x: x[0])[:limit]
            stats = library.user_stats(db, user_id)
            res = [{**library.song_compact(c, stats.get(c.id)), "distance": round(d, 3)} for d, c in scored]
        return ToolResult({"seed": library.song_compact(base), "similar": res})

    async def details(a: dict[str, Any]) -> ToolResult:
        ids = [str(x) for x in (a.get("ids") or [])][:30]
        with session_scope() as db:
            rows = db.execute(select(Song).where(Song.id.in_(ids))).scalars().all()
            stats = library.user_stats(db, user_id)
            found = {s.id for s in rows}
            out = []
            for s in rows:
                d = library.song_full(s, stats.get(s.id))
                for k in ("classifier", "sources", "cover_art", "error", "suffix", "bitrate", "learned_at", "last_played", "api_tags"):
                    d.pop(k, None)
                out.append({k: v for k, v in d.items() if v not in (None, [], "")})
        return ToolResult({"songs": out, "unknown_ids": [i for i in ids if i not in found]})

    async def artists(a: dict[str, Any]) -> ToolResult:
        with session_scope() as db:
            rows = library.artist_counts(db, limit=min(int(a.get("limit") or 100), 300))
        q = (a.get("query") or "").lower()
        return ToolResult({"artists": [[n, c] for n, c in rows if q in n.lower()]})

    def facet_tool(field: str) -> Callable[[dict[str, Any]], Any]:
        async def h(a: dict[str, Any]) -> ToolResult:
            with session_scope() as db:
                rows = library.facet(db, field, limit=min(int(a.get("limit") or 100), 300))
                if field == "genres":
                    sub = library.facet(db, "subgenres", limit=100)
                    return ToolResult({"genres": rows, "subgenres": sub})
            return ToolResult({field: rows})
        return h

    async def profile(_: dict[str, Any]) -> ToolResult:
        with session_scope() as db:
            return ToolResult(library.listening_profile(db, user_id))

    return [
        Tool("get_library_overview", "Counts, top genres/moods, BPM, decade and energy distributions of the learned library.",
             {"type": "object", "properties": {}}, overview, lambda a: "Looking over your library…"),
        Tool("search_songs", "Search learned songs. All filters optional and combined with AND. genres/moods match any of the listed values. "
             "Use max_plays to find rarely played songs, min_plays/starred for favourites. Returns compact rows with id.",
             {"type": "object", "properties": {
                 "genres": STR_LIST, "exclude_genres": STR_LIST, "moods": STR_LIST,
                 "bpm_min": {"type": "number"}, "bpm_max": {"type": "number"},
                 "key": {"type": "string", "description": "Camelot key e.g. 8A"},
                 "energy_min": {"type": "number"}, "energy_max": {"type": "number"},
                 "year_min": {"type": "integer"}, "year_max": {"type": "integer"},
                 "artist": {"type": "string"}, "query": {"type": "string", "description": "free text over title/artist/album/vibe"},
                 "min_plays": {"type": "integer"}, "max_plays": {"type": "integer"}, "starred": {"type": "boolean"},
                 "exclude_ids": STR_LIST, "limit": {"type": "integer", "description": "max 100, default 25"},
                 "sort": {"type": "string", "enum": ["random", "bpm", "bpm_desc", "energy", "energy_desc", "year", "year_desc", "plays_desc", "plays_asc", "artist"]},
                 "seed": {"type": "integer"}}}, search, summarize_search),
        Tool("get_similar_songs", "Songs most similar to a given song (BPM, Camelot key, energy, mood and genre overlap).",
             {"type": "object", "properties": {"song_id": {"type": "string"}, "limit": {"type": "integer"}, "exclude_ids": STR_LIST}, "required": ["song_id"]},
             similar, lambda a: "Finding songs similar to a pick…"),
        Tool("get_song_details", "Full enrichment details for up to 30 song ids.",
             {"type": "object", "properties": {"ids": STR_LIST}, "required": ["ids"]}, details, lambda a: f"Inspecting {len(a.get('ids') or [])} songs…"),
        Tool("list_artists", "Artists with learned-song counts.", {"type": "object", "properties": {"query": {"type": "string"}, "limit": {"type": "integer"}}},
             artists, lambda a: "Browsing artists…"),
        Tool("list_genres", "Genres and subgenres with counts.", {"type": "object", "properties": {"limit": {"type": "integer"}}},
             facet_tool("genres"), lambda a: "Checking which genres you have…"),
        Tool("list_moods", "Moods with counts.", {"type": "object", "properties": {"limit": {"type": "integer"}}},
             facet_tool("moods"), lambda a: "Checking which moods you have…"),
        Tool("get_user_listening_profile", "The acting user's top artists/genres/moods, most played and starred songs.",
             {"type": "object", "properties": {}}, profile, lambda a: "Reading your listening profile…"),
    ]
