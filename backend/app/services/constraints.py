"""Server-side enforcement of playlist constraints (the LLM's output is never trusted)."""
from __future__ import annotations

import random
from collections import Counter
from dataclasses import dataclass, field
from typing import Any, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Song
from .musictheory import Thresholds, bad_transitions, score_order
from .library import song_flow


@dataclass
class Constraints:
    target_minutes: Optional[float] = None
    target_count: Optional[int] = None
    min_minutes: Optional[float] = None
    max_minutes: Optional[float] = None
    bpm_min: Optional[float] = None
    bpm_max: Optional[float] = None
    exclude_genres: list[str] = field(default_factory=list)
    include_genres: list[str] = field(default_factory=list)  # soft (guidance only)
    year_min: Optional[int] = None
    year_max: Optional[int] = None
    energy_min: Optional[float] = None
    energy_max: Optional[float] = None
    max_per_artist: int = 2
    required_ids: list[str] = field(default_factory=list)  # e.g. original songs for Extend
    forbidden_ids: list[str] = field(default_factory=list)  # e.g. songs already in playlist for Edit
    tolerance: float = 0.05

    @classmethod
    def from_params(cls, p: dict[str, Any], max_per_artist: int = 2) -> "Constraints":
        return cls(
            target_minutes=p.get("target_minutes") or None,
            target_count=p.get("target_count") or None,
            min_minutes=p.get("min_minutes") or None,
            max_minutes=p.get("max_minutes") or None,
            bpm_min=p.get("bpm_min"), bpm_max=p.get("bpm_max"),
            exclude_genres=list(p.get("exclude_genres") or []),
            include_genres=list(p.get("include_genres") or []),
            year_min=p.get("year_min"), year_max=p.get("year_max"),
            energy_min=p.get("energy_min"), energy_max=p.get("energy_max"),
            max_per_artist=int(p.get("max_per_artist") or max_per_artist),
        )


@dataclass
class ValidationResult:
    ok: bool
    ids: list[str]
    errors: list[str]
    warnings: list[str]
    total_seconds: int = 0


def _genre_hit(s: Song, wanted: list[str]) -> bool:
    have = {g.lower() for g in (s.genres or []) + (s.subgenres or []) + (s.tag_genres or [])}
    return any(w.lower() == h or w.lower() in h for w in wanted for h in have)


# When only one bound is given we still need a sensible goal, otherwise "at most 2 h"
# could be satisfied by a single song and "at least 1 h" by a 6 h playlist.
MAX_ONLY_FLOOR = 0.80  # "at most X": total must be >= 80% of X
MIN_ONLY_CEILING = 1.25  # "at least X": total must be <= 125% of X


def duration_window(c: Constraints) -> Optional[tuple[float, float]]:
    """Allowed (lo, hi) total seconds, or None if no duration goal."""
    if c.min_minutes or c.max_minutes:
        lo = (c.min_minutes or 0) * 60
        hi = (c.max_minutes or 0) * 60
        if c.min_minutes and c.max_minutes:
            if hi < lo:
                lo, hi = hi, lo
            if hi == lo:  # degenerate range -> treat as "about"
                return lo * (1 - c.tolerance), hi * (1 + c.tolerance)
            return lo, hi
        if c.min_minutes:
            return lo, lo * MIN_ONLY_CEILING
        return hi * MAX_ONLY_FLOOR, hi
    if c.target_minutes:
        t = c.target_minutes * 60
        return t * (1 - c.tolerance), t * (1 + c.tolerance)
    return None


def describe_duration(c: Constraints) -> Optional[str]:
    w = duration_window(c)
    if not w:
        return None
    lo, hi = w
    if c.min_minutes and c.max_minutes:
        goal = f"between {c.min_minutes:g} and {c.max_minutes:g} minutes"
    elif c.min_minutes:
        goal = f"at least {c.min_minutes:g} minutes"
    elif c.max_minutes:
        goal = f"no more than {c.max_minutes:g} minutes"
    else:
        goal = f"about {c.target_minutes:g} minutes"
    return f"{goal} (accepted total: {lo / 60:.1f}–{hi / 60:.1f} min, i.e. {int(lo)}–{int(hi)} seconds)"


def duration_error(total: int, c: Constraints) -> Optional[str]:
    w = duration_window(c)
    if not w:
        return None
    lo, hi = w
    if lo <= total <= hi:
        return None
    if total < lo:
        fix = f"Add about {int(lo - total)}+ seconds (~{(lo - total) / 60:.1f} min) of music."
    else:
        fix = f"Remove about {int(total - hi)}+ seconds (~{(total - hi) / 60:.1f} min) of music."
    return (f"Total duration is {total / 60:.1f} min ({total} s); the goal is {describe_duration(c)}. {fix} "
            "Use measure_playlist to check real track lengths before resubmitting.")


def validate(db: Session, song_ids: list[Any], c: Constraints) -> ValidationResult:
    errors: list[str] = []
    warnings: list[str] = []
    # Dedupe while preserving order; coerce to str.
    seen: set[str] = set()
    ids: list[str] = []
    dups = 0
    for x in song_ids:
        sid = str(x).strip()
        if sid in seen:
            dups += 1
            continue
        seen.add(sid)
        ids.append(sid)
    if dups:
        warnings.append(f"Removed {dups} duplicate id(s).")
    songs = {s.id: s for s in db.execute(select(Song).where(Song.id.in_(ids))).scalars()}
    required = set(c.required_ids)
    unknown = [i for i in ids if (i not in songs or songs[i].removed) and i not in required]
    if unknown:
        errors.append(f"Unknown song ids (do not invent ids; only use ids returned by tools): {unknown[:15]}")
    not_learned = [i for i in ids if i in songs and i not in required and songs[i].status != "learned"]
    if not_learned:
        errors.append(f"These songs are not learned yet and cannot be added: {not_learned[:15]}")
    forbidden = [i for i in ids if i in set(c.forbidden_ids)]
    if forbidden:
        errors.append(f"These songs are already in the playlist: {forbidden[:15]}")
    missing_req = [i for i in c.required_ids if i not in seen]
    if missing_req:
        errors.append(f"All original playlist songs must be kept. Missing: {missing_req[:15]}")
    valid = [songs[i] for i in ids if i in songs and not songs[i].removed]
    kept_unknown = [i for i in ids if i in required and i not in songs]
    added = [s for s in valid if s.id not in required]

    for s in added:
        problems = []
        if c.bpm_min is not None and (s.bpm is None or s.bpm < c.bpm_min):
            problems.append(f"BPM {s.bpm and round(s.bpm)} < {c.bpm_min}")
        if c.bpm_max is not None and (s.bpm is None or s.bpm > c.bpm_max):
            problems.append(f"BPM {s.bpm and round(s.bpm)} > {c.bpm_max}")
        if c.exclude_genres and _genre_hit(s, c.exclude_genres):
            problems.append("excluded genre")
        if c.year_min is not None and (s.year or 0) < c.year_min:
            problems.append(f"year {s.year} before {c.year_min}")
        if c.year_max is not None and (s.year or 9999) > c.year_max:
            problems.append(f"year {s.year} after {c.year_max}")
        if c.energy_min is not None and s.energy is not None and s.energy < c.energy_min - 0.05:
            problems.append(f"energy {s.energy:.2f} below {c.energy_min}")
        if c.energy_max is not None and s.energy is not None and s.energy > c.energy_max + 0.05:
            problems.append(f"energy {s.energy:.2f} above {c.energy_max}")
        if problems:
            errors.append(f"{s.id} ({s.artist} – {s.title}) violates constraints: {', '.join(problems)}")

    artists = Counter(s.artist.lower() for s in added if s.artist)
    over = [a for a, n in artists.items() if n > c.max_per_artist]
    if over:
        errors.append(f"Max {c.max_per_artist} added tracks per artist. Too many from: {over[:10]}")

    total = sum(s.duration for s in valid)
    dur_err = duration_error(total, c)
    if dur_err:
        errors.append(dur_err)
    elif duration_window(c) is None and c.target_count:
        n = len(valid) + len(kept_unknown)
        if n != c.target_count:
            errors.append(f"Playlist has {n} tracks; exactly {c.target_count} required.")
    if not valid:
        errors.append("The playlist is empty.")
    valid_ids = {s.id for s in valid}
    final_ids = [i for i in ids if i in valid_ids or i in kept_unknown]
    return ValidationResult(not errors, final_ids, errors, warnings, total)


def flow_check(db: Session, ids: list[str], th: Thresholds) -> tuple[float, list[dict[str, Any]], list[dict[str, Any]]]:
    songs = {s.id: s for s in db.execute(select(Song).where(Song.id.in_(ids))).scalars()}
    seq = [song_flow(songs[i]) for i in ids if i in songs]
    overall, trans = score_order(seq, th)
    return overall, [t.to_dict() for t in trans], [t.to_dict() for t in bad_transitions(trans)]


def shuffle_no_adjacent_artist(db: Session, ids: list[str], seed: Optional[int] = None) -> list[str]:
    songs = {s.id: s.artist.lower() for s in db.execute(select(Song).where(Song.id.in_(ids))).scalars()}
    rng = random.Random(seed)
    best = ids[:]
    for _ in range(20):
        cand = ids[:]
        rng.shuffle(cand)
        if all(songs.get(cand[i]) != songs.get(cand[i + 1]) for i in range(len(cand) - 1)):
            return cand
        best = cand
    return best
