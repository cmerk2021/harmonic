"""Playlist building (Create + Extend) via the LLM tool loop."""
from __future__ import annotations

import json
import logging
import random
from collections import Counter
from typing import Any, Optional

from sqlalchemy import select

from ..db import session_scope
from ..models import PlaylistHistory, Song, User
from . import library
from . import settings as settings_svc
from .constraints import Constraints, describe_duration, flow_check, shuffle_no_adjacent_artist, validate
from .jobs import JobControl, manager
from .llm import ChatBackend, LLMSettings, OpenAIBackend, Tool, ToolResult, run_tool_loop
from .musictheory import Thresholds
from .tools import STR_LIST, shared_tools

log = logging.getLogger(__name__)

# Tests may inject a fake backend factory.
BACKEND_FACTORY = None


def make_backend(st: dict[str, Any]) -> ChatBackend:
    if BACKEND_FACTORY is not None:
        return BACKEND_FACTORY(st)
    return OpenAIBackend(LLMSettings.from_settings(st))


def thresholds(st: dict[str, Any]) -> Thresholds:
    return Thresholds(float(st["transition_max_bpm_delta"]), int(st["transition_max_camelot"]),
                      float(st["transition_max_energy_delta"]), float(st["transition_min_genre_overlap"]))


FLOW_ON = """TRACK ORDER MATTERS. Write the playlist in its intended listening order:
- Smooth genre transitions; group related styles and move between them gradually.
- BPM: change gradually (aim for ≤ {bpm:.0f} BPM steps); half/double-time moves are fine when deliberate.
- Harmonic mixing: adjacent tracks should be Camelot-compatible (same number, ±1 on the same letter, or same number other letter).
- Energy: craft a deliberate arc (e.g. build-up → peak → cool-down) unless a consistent mood is requested; avoid energy jumps > {energy:.2f}.
- Never put the same artist back-to-back.
The server scores every transition and will send back rough ones for you to fix by reordering or swapping tracks."""
FLOW_OFF = "Track order does NOT matter — the server will shuffle the final list. Focus only on song selection."


def discovery_text(x: float) -> str:
    if x <= 0.2:
        return f"Discovery={x:.1f}: strongly favour FAMILIAR songs — ones the user plays often or has starred (use min_plays / starred / sort=plays_desc)."
    if x >= 0.8:
        return f"Discovery={x:.1f}: strongly favour DISCOVERY — rarely or never played songs (use max_plays=0..2 / sort=plays_asc), while matching the user's taste."
    return f"Discovery={x:.1f}: mix familiar favourites with rarely played songs (roughly {int((1 - x) * 100)}% familiar)."


def describe_params(p: dict[str, Any]) -> str:
    lines = []
    dur = describe_duration(Constraints.from_params(p))
    if dur:
        lines.append(f"- Target length (hard): total playlist duration {dur}. Any number of tracks is fine. "
                     "Use the real track lengths: each song's 'dur' is in seconds. Sum them (or call measure_playlist) before submitting.")
    elif p.get("target_count"):
        lines.append(f"- Target length: exactly {p['target_count']} tracks.")
    if p.get("bpm_min") or p.get("bpm_max"):
        lines.append(f"- BPM range (hard): {p.get('bpm_min') or 'any'} – {p.get('bpm_max') or 'any'}")
    if p.get("include_genres"):
        lines.append(f"- Genres to include: {', '.join(p['include_genres'])}")
    if p.get("exclude_genres"):
        lines.append(f"- Genres to EXCLUDE (hard): {', '.join(p['exclude_genres'])}")
    if p.get("moods"):
        lines.append(f"- Moods: {', '.join(p['moods'])}")
    if p.get("year_min") or p.get("year_max"):
        lines.append(f"- Years (hard): {p.get('year_min') or 'any'} – {p.get('year_max') or 'any'}")
    if p.get("energy_min") is not None or p.get("energy_max") is not None:
        lines.append(f"- Energy range (0-1, hard): {p.get('energy_min', 0)} – {p.get('energy_max', 1)}")
    return "\n".join(lines)


SYSTEM = """You are Harmonic, an expert DJ and playlist curator working ONLY with the user's own music library.
Use the tools to explore the library, then call `submit_playlist` with your final, ordered list of song ids.
Rules:
- Only use song ids returned by the tools. Never invent ids. Only learned songs are available.
- Respect every hard constraint. At most {max_per_artist} tracks per artist.
- Be efficient: a handful of searches is usually enough. Request larger result sets (limit 50-100) rather than many tiny searches.
- If validation fails, read the errors and resubmit a corrected list.
{flow}
{discovery}"""


def _target_from_extend(p: dict[str, Any], orig_seconds: int, orig_count: int) -> dict[str, Any]:
    out = dict(p)
    if p.get("add_count"):
        out["target_count"] = orig_count + int(p["add_count"])
        out.pop("target_minutes", None)
    elif p.get("target_minutes") or p.get("min_minutes") or p.get("max_minutes"):
        out["target_count"] = None
    return out


async def run_build(ctl: JobControl, params: dict[str, Any]) -> dict[str, Any]:
    user_id: int = params["user_id"]
    mode: str = params.get("mode", "create")
    flow_on = bool(params.get("optimize_flow", True))
    with session_scope() as db:
        st = settings_svc.get_all(db)
    backend = make_backend(st)
    th = thresholds(st)
    max_per_artist = int(params.get("max_per_artist") or st["max_per_artist"])
    cons = Constraints.from_params(params, max_per_artist)
    disc = float(params.get("discovery", 0.5))

    user_msg: list[str] = []
    orig_ids: list[str] = []
    if mode == "extend":
        from .users import client_for

        with session_scope() as db:
            user = db.get(User, user_id)
            assert user
            client = client_for(user)
        ctl.event("Reading the source playlist…")
        pl = await client.get_playlist(params["playlist_id"])
        orig_ids = []
        for e in pl.get("entry", []):
            if e["id"] not in orig_ids:
                orig_ids.append(e["id"])
        with session_scope() as db:
            songs = list(db.execute(select(Song).where(Song.id.in_(orig_ids))).scalars())
            prof = library.profile_of(songs)
            orig_secs = sum(int(e.get("duration") or 0) for e in pl.get("entry", []))
            unlearned = len(orig_ids) - prof["learned_tracks"]
            compact = [library.song_compact(s) for s in songs]
        if unlearned:
            ctl.event(f"{unlearned} source songs aren't learned yet; profiling from the {prof['learned_tracks']} learned ones.", level="warn")
        params = _target_from_extend(params, orig_secs, len(orig_ids))
        cons = Constraints.from_params(params, max_per_artist)
        cons.required_ids = orig_ids
        if not params.get("name"):
            params["name"] = f"{pl.get('name', 'Playlist')} Extended"
        user_msg.append(f"EXTEND the playlist “{pl.get('name')}” ({len(orig_ids)} tracks, {orig_secs // 60} min).")
        user_msg.append("Its enrichment profile: " + json.dumps(prof, default=str))
        user_msg.append("Original tracks (ALL must be kept; ids: " + json.dumps(orig_ids) + "):\n" + json.dumps(compact[:80], default=str))
        user_msg.append("Add similar songs from the library (use get_similar_songs on representative tracks and search_songs with the profile), "
                        "favouring songs the user has played little. Submit ALL original ids plus the new ones, "
                        "INTERLEAVED through the playlist (do not append the new songs as a block). Keep the playlist name as given.")
        if params.get("description"):
            user_msg.append("Extra guidance from the user: " + params["description"])
    else:
        user_msg.append("Build a playlist for this request:\n" + (params.get("description") or ""))
    user_msg.append(f"Playlist name: {params.get('name') or '(suggest a short, evocative name)'}")
    c = describe_params(params)
    if c:
        user_msg.append("Constraints:\n" + c)
    if params.get("previous_ids"):
        user_msg.append("A previous version of this playlist had these ids in order: " + json.dumps(params["previous_ids"]) +
                        "\nRevise it according to this follow-up instruction: " + (params.get("tweak") or ""))

    flow_txt = FLOW_ON.format(bpm=th.max_bpm_delta, energy=th.max_energy_delta) if flow_on else FLOW_OFF
    messages = [
        {"role": "system", "content": SYSTEM.format(max_per_artist=max_per_artist, flow=flow_txt, discovery=discovery_text(disc))},
        {"role": "user", "content": "\n\n".join(user_msg)},
    ]
    state: dict[str, Any] = {"flow_attempts": 0}
    flow_retries = int(st.get("flow_retries") or 2)

    async def submit(a: dict[str, Any]) -> ToolResult:
        ids = a.get("song_ids") or []
        with session_scope() as db:
            res = validate(db, ids, cons)
            if not res.ok:
                ctl.event(f"Draft had {len(res.errors)} problem(s); asking the DJ to fix them.")
                return ToolResult({"accepted": False, "errors": res.errors, "track_count": len(res.ids),
                                   "total_seconds": res.total_seconds, "total_minutes": round(res.total_seconds / 60, 1),
                                   "duration_goal": describe_duration(cons)}, error=True)
            if flow_on:
                overall, trans, bad = flow_check(db, res.ids, th)
                if bad and state["flow_attempts"] < flow_retries:
                    state["flow_attempts"] += 1
                    ctl.event(f"Checking flow: {len(bad)} rough transition(s); asking for a reorder.")
                    by_id = {s.id: s for s in db.execute(select(Song).where(Song.id.in_(res.ids))).scalars()}
                    issues = [{"position": t["index"] + 1, "from": f"{by_id[t['from_id']].artist} – {by_id[t['from_id']].title} ({t['from_id']})",
                               "to": f"{by_id[t['to_id']].artist} – {by_id[t['to_id']].title} ({t['to_id']})", "problems": t["problems"]} for t in bad[:20]]
                    return ToolResult({"accepted": False, "flow_score": overall, "rough_transitions": issues,
                                       "instruction": "Reorder or swap tracks to fix these transitions, then call submit_playlist again with the full list."}, error=True)
            ids_final = res.ids
        state["result"] = {"name": (a.get("name") or params.get("name") or "Harmonic Mix").strip()[:200],
                           "description": (a.get("description") or "").strip()[:1000], "ids": ids_final}
        return ToolResult({"accepted": True}, done=True)

    async def measure(a: dict[str, Any]) -> ToolResult:
        ids = [str(x) for x in a.get("song_ids") or []]
        with session_scope() as db:
            durs = {s.id: s.duration for s in db.execute(select(Song).where(Song.id.in_(ids))).scalars()}
        total = sum(durs.get(i, 0) for i in dict.fromkeys(ids))
        out: dict[str, Any] = {"track_count": len(dict.fromkeys(ids)), "total_seconds": total, "total_minutes": round(total / 60, 1),
                               "unknown_ids": [i for i in ids if i not in durs]}
        from .constraints import duration_window
        w = duration_window(cons)
        if w:
            out["goal"] = describe_duration(cons)
            out["status"] = "within goal" if w[0] <= total <= w[1] else ("too short" if total < w[0] else "too long")
            if total < w[0]:
                out["seconds_to_add_min"] = int(w[0] - total)
            elif total > w[1]:
                out["seconds_to_remove_min"] = int(total - w[1])
        return ToolResult(out)

    def summarize_submit(a: dict[str, Any]) -> str:
        return f"Submitting a draft with {len(a.get('song_ids') or [])} tracks…"

    tools = shared_tools(user_id) + [Tool(
        "measure_playlist", "Sum the real durations of a list of song ids and compare with the playlist's length goal.",
        {"type": "object", "properties": {"song_ids": STR_LIST}, "required": ["song_ids"]},
        measure, lambda a: f"Measuring the length of {len(a.get('song_ids') or [])} tracks…"), Tool(
        "submit_playlist", "Submit the final playlist. song_ids must be in listening order.",
        {"type": "object", "properties": {"name": {"type": "string"}, "description": {"type": "string", "description": "1-2 sentence description"},
                                          "song_ids": STR_LIST}, "required": ["name", "song_ids"]},
        submit, summarize_submit)]

    ctl.event("The DJ is thinking…")
    outcome = await run_tool_loop(backend, messages, tools, max_rounds=int(st.get("max_tool_rounds") or 15),
                                  on_event=lambda t: ctl.event(t))
    result = state["result"]
    ids: list[str] = result["ids"]
    if not flow_on:
        if mode == "extend":
            ids = interleave(orig_ids, [i for i in ids if i not in set(orig_ids)])
        else:
            with session_scope() as db:
                ids = shuffle_no_adjacent_artist(db, ids, seed=random.randint(0, 10**6))
    with session_scope() as db:
        overall, trans, _bad = flow_check(db, ids, th)
        songs = list(db.execute(select(Song).where(Song.id.in_(ids))).scalars())
        moods = Counter(m for s in songs for m in (s.moods or []))
        genres = Counter(g for s in songs for g in (s.genres or []))
        energies = [s.energy for s in songs if s.energy is not None]
        hist_id = params.get("history_id")
        h = db.get(PlaylistHistory, hist_id) if hist_id else None
        if h is None or h.user_id != user_id:
            h = PlaylistHistory(user_id=user_id, kind=mode)
            db.add(h)
        h.name, h.description = result["name"], result["description"]
        h.params = {k: v for k, v in params.items() if k not in ("previous_ids",)}
        h.tracks, h.transitions = ids, trans
        h.status = "draft"
        h.summary = {"flow_score": overall if flow_on else None, "rounds": outcome.rounds, "original_ids": orig_ids,
                     "moods": [m for m, _ in moods.most_common(6)], "genres": [g for g, _ in genres.most_common(6)],
                     "energy": sum(energies) / len(energies) if energies else None}
        db.flush()
        hid = h.id
    ctl.event(f"Done: “{result['name']}” with {len(ids)} tracks.")
    if params.get("generate_cover", True):
        ctl.event("Designing cover art…")
        try:
            from .covers import generate_cover, store_cover

            png, method = await generate_cover(st, name=result["name"], description=result["description"] or params.get("description", ""),
                                               moods=[m for m, _ in moods.most_common(6)], genres=[g for g, _ in genres.most_common(6)],
                                               energy=sum(energies) / len(energies) if energies else None)
            with session_scope() as db:
                h = db.get(PlaylistHistory, hid)
                if h:
                    h.cover_path = store_cover(png)
            ctl.event(f"Cover ready ({method}).")
        except Exception as exc:  # noqa: BLE001
            ctl.event(f"Cover generation failed: {exc}", level="warn")
    return {"history_id": hid}


def interleave(orig: list[str], added: list[str]) -> list[str]:
    """Spread `added` evenly through `orig`, preserving both orders."""
    if not orig:
        return added
    if not added:
        return orig
    out: list[str] = []
    n, m = len(orig), len(added)
    j = 0
    for i, o in enumerate(orig):
        out.append(o)
        target = round((i + 1) * m / n)
        while j < target:
            out.append(added[j])
            j += 1
    out.extend(added[j:])
    return out


def start_build(user_id: int, params: dict[str, Any]) -> int:
    params = {**params, "user_id": user_id}
    return manager.submit("build", run_build, params, user_id=user_id)
